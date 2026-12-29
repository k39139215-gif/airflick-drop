"""Local-first AirFlick receiver.

The public HTTP paths and default port are intentionally stable. Pairing uses a
256-bit key embedded only in the locally displayed QR URL fragment; URL
fragments are not sent in HTTP requests or Referer headers.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

try:
    import psutil
except ImportError:
    psutil = None

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from tunnel import CloudflareTunnel, URL_CACHE_FILE

logging.getLogger("werkzeug").setLevel(logging.ERROR)

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(PROJECT_DIR, "web")
DESKTOP_DIR = os.environ.get("AIRFLICK_RECEIVE_DIR") or os.path.join(os.path.expanduser("~"), "Desktop")
APP_DATA_DIR = (os.environ.get("AIRFLICK_DATA_DIR") or os.environ.get("LOCALAPPDATA") or
                (os.path.join(os.path.expanduser("~"), "AppData", "Local") if os.name == "nt"
                 else os.path.join(os.path.expanduser("~"), ".local", "share")))
APP_DATA_DIR = os.path.join(APP_DATA_DIR, "AirFlickDrop")
STAGING_DIR = (os.environ.get("AIRFLICK_STAGING_DIR") or
               os.path.join(APP_DATA_DIR, ".airflick-staging"))
DEVICE_TOKEN_FILE = os.path.join(APP_DATA_DIR, "device_token")
DEFAULT_PORT = 5050
# Keep Waitress's per-connection spool limit. Larger reads reduce socket and
# temporary-file calls without reserving a full chunk for every idle client.
WAITRESS_OPTIONS = dict(threads=8, channel_timeout=600, recv_bytes=256 * 1024)
MAX_FILE_SIZE = 15 * 1024 * 1024 * 1024
CHUNK_SIZE = 2 * 1024 * 1024
# Chunk sizing is negotiated as an additive multipart field.  A missing field
# is deliberately the historical 2 MiB protocol, so old browser builds keep
# working unchanged.  Fast mode remains conservative enough for a LAN while
# allowing deployments to tune the preferred size with an environment value.
CONSERVATIVE_CHUNK_SIZE = CHUNK_SIZE
MAX_NEGOTIATED_CHUNK_SIZE = 16 * 1024 * 1024
try:
    FAST_CHUNK_SIZE = int(os.environ.get("AIRFLICK_FAST_CHUNK_SIZE", str(8 * 1024 * 1024)))
except ValueError:
    FAST_CHUNK_SIZE = 8 * 1024 * 1024
if not (CHUNK_SIZE <= FAST_CHUNK_SIZE <= MAX_NEGOTIATED_CHUNK_SIZE and
        FAST_CHUNK_SIZE % (1024 * 1024) == 0):
    FAST_CHUNK_SIZE = 8 * 1024 * 1024
TRANSFER_PROFILE = os.environ.get("AIRFLICK_TRANSFER_PROFILE", "fast").strip().lower()
if TRANSFER_PROFILE not in {"conservative", "fast"}:
    TRANSFER_PROFILE = "conservative"
try:
    CHECKPOINT_CHUNKS = min(8, max(1, int(os.environ.get("AIRFLICK_CHECKPOINT_CHUNKS", "4"))))
except ValueError:
    CHECKPOINT_CHUNKS = 4
MAX_ACTIVE_TRANSFERS = 4
TRANSFER_IDLE_SECONDS = 6 * 60 * 60
TRANSFER_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
TRANSFER_TRANSITIONS = {
    "CREATED": {"INITIALIZING", "CANCELLED", "FAILED"},
    "INITIALIZING": {"TRANSFERRING", "CANCELLED", "FAILED"},
    "TRANSFERRING": {"VERIFYING", "INTERRUPTED", "CANCELLED", "FAILED"},
    "INTERRUPTED": {"TRANSFERRING", "CANCELLED", "FAILED"},
    "VERIFYING": {"COMPLETED", "FAILED"},
    "COMPLETED": set(), "FAILED": set(), "CANCELLED": set(),
}


def get_device_token():
    """Load or atomically create a per-user, 256-bit pairing credential."""
    global APP_DATA_DIR, DEVICE_TOKEN_FILE
    try:
        os.makedirs(APP_DATA_DIR, mode=0o700, exist_ok=True)
    except OSError:
        fallback = os.path.join(tempfile.gettempdir(), f"AirFlickDrop-{os.environ.get('USERNAME', 'user')}")
        os.makedirs(fallback, mode=0o700, exist_ok=True)
        APP_DATA_DIR = fallback
        DEVICE_TOKEN_FILE = os.path.join(APP_DATA_DIR, "device_token")
    try:
        with open(DEVICE_TOKEN_FILE, "r", encoding="ascii") as token_file:
            token = token_file.read().strip()
        # Keep the local pairing credential stable until the user explicitly
        # resets it.  Rotating it by age made an installed mobile shortcut
        # silently lose authorization after 30 days and forced a new QR scan.
        if re.fullmatch(r"[0-9a-f]{64}", token):
            return token
    except (OSError, UnicodeError):
        pass

    token = secrets.token_hex(32)
    temp_path = DEVICE_TOKEN_FILE + ".tmp-" + secrets.token_hex(8)
    try:
        fd = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as token_file:
            token_file.write(token)
        try:
            os.replace(temp_path, DEVICE_TOKEN_FILE)
        except OSError:
            # Another process may have initialized the key concurrently.
            with open(DEVICE_TOKEN_FILE, "r", encoding="ascii") as token_file:
                existing = token_file.read().strip()
            if re.fullmatch(r"[0-9a-f]{64}", existing):
                token = existing
            else:
                raise
    finally:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
    return token


DEVICE_TOKEN = get_device_token()
app = Flask(__name__, static_folder=WEB_DIR)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE + 16 * 1024 * 1024
app.config["MAX_FORM_MEMORY_SIZE"] = 2 * 1024 * 1024

on_file_dropped_callback = None
current_tunnel = None
current_tunnel_url = None
server_port = DEFAULT_PORT
current_zc = None
current_service_info = None
_transfer_lock = threading.RLock()
_transfers = {}
_completed_transfers = {}
_destination_lock = threading.RLock()
_auth_failures = {}
_upload_slots = threading.BoundedSemaphore(4)


def _authorized():
    supplied = request.headers.get("X-AirFlick-Token", "")
    return isinstance(supplied, str) and hmac.compare_digest(supplied, DEVICE_TOKEN)


def _error(message, status):
    return jsonify({"error": message}), status


def _preferred_chunk_size():
    return FAST_CHUNK_SIZE if TRANSFER_PROFILE == "fast" else CONSERVATIVE_CHUNK_SIZE


def _allowed_cors_origin(origin):
    """Allow the hosted sender and private local origins used for reconnects."""
    if not isinstance(origin, str) or not origin:
        return False
    if origin == "https://k39139215-gif.github.io":
        return True
    try:
        parsed = urlsplit(origin)
        if parsed.scheme != "http" or not parsed.hostname:
            return False
        if parsed.hostname.endswith(".local"):
            return True
        return ipaddress.ip_address(parsed.hostname).is_private
    except ValueError:
        return False


def _parse_chunk_size(raw):
    """Return a bounded negotiated size, preserving absent legacy metadata."""
    if raw in (None, ""):
        return CHUNK_SIZE
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Invalid chunk size")
    if (value < CHUNK_SIZE or value > MAX_NEGOTIATED_CHUNK_SIZE or
            value % (1024 * 1024) != 0):
        raise ValueError("Invalid chunk size")
    return value


@app.before_request
def authenticate_writes():
    request.max_content_length = (MAX_NEGOTIATED_CHUNK_SIZE + 64 * 1024
                                  if request.path == "/api/upload_chunk"
                                  else MAX_FILE_SIZE + 16 * 1024 * 1024)
    if request.method == "OPTIONS":
        origin = request.headers.get("Origin")
        if origin not in (None, "") and not _allowed_cors_origin(origin):
            return _error("Origin is not allowed", 403)
        return None
    # Preserve Flask's method contract: authentication applies only to the
    # write methods actually registered for each transfer endpoint.
    if request.path in ("/upload", "/api/upload_chunk", "/api/upload_cancel") and request.method != "POST":
        return None
    if request.path in ("/upload", "/api/upload_chunk", "/api/upload_cancel") and not _authorized():
        now = time.time()
        address = request.remote_addr or "unknown"
        failures = [stamp for stamp in _auth_failures.get(address, []) if now - stamp < 60]
        if len(failures) >= 30:
            return _error("Too many failed pairing attempts", 429)
        failures.append(now)
        if len(_auth_failures) >= 2048 and address not in _auth_failures:
            _auth_failures.pop(next(iter(_auth_failures)))
        _auth_failures[address] = failures
        return _error("Pair this device using the QR code", 401)
    if request.path in ("/upload", "/api/upload_chunk"):
        if not _upload_slots.acquire(blocking=False):
            return _error("Receiver is busy; retry the upload shortly", 429)
        request.environ["airflick_upload_slot"] = True


@app.after_request
def set_response_headers(response):
    if request.environ.pop("airflick_upload_slot", False):
        _upload_slots.release()
    origin = request.headers.get("Origin")
    if _allowed_cors_origin(origin):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-AirFlick-Token, X-AirFlick-Meta"
        response.headers["Access-Control-Max-Age"] = "300"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    # Local recovery may need to probe a newly assigned private IPv4 or an
    # mDNS .local hostname. CSP cannot express private IPv4 ranges, so allow
    # HTTP fetches here and let the stricter CORS allowlist gate responses.
    response.headers["Content-Security-Policy"] = "default-src 'self' data: blob:; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' http: https://gist.githubusercontent.com https://*.trycloudflare.com; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    return response


@app.errorhandler(RequestEntityTooLarge)
def request_too_large(_error_value):
    return _error("Request exceeds the configured transfer size limit", 413)


@app.route("/upload", methods=["OPTIONS"])
@app.route("/api/upload_chunk", methods=["OPTIONS"])
@app.route("/api/upload_cancel", methods=["OPTIONS"])
def options_preflight():
    origin = request.headers.get("Origin")
    method = request.headers.get("Access-Control-Request-Method")
    requested_headers = {item.strip().lower() for item in request.headers.get("Access-Control-Request-Headers", "").split(",") if item.strip()}
    if origin and not _allowed_cors_origin(origin):
        return _error("Origin is not allowed", 403)
    if method and method != "POST":
        return _error("Method is not allowed", 405)
    if requested_headers - {"content-type", "x-airflick-token", "x-airflick-meta"}:
        return _error("Request headers are not allowed", 403)
    return "", 204


def bump_file_timestamp(filepath):
    try:
        now = time.time()
        os.utime(filepath, (now, now))
    except OSError:
        app.logger.warning("Unable to update received file timestamp")


def reveal_in_file_manager(_filepath):
    # Intentionally do not launch windows as a result of remote input.
    return None


def get_lan_ips():
    """Return usable local IPv4s, preferring the OS-selected outbound route."""
    candidates = set()
    route_ip = None
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        route_ip = probe.getsockname()[0]
    except OSError:
        pass
    finally:
        probe.close()

    try:
        for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM):
            candidates.add(result[4][0])
    except OSError:
        pass

    if route_ip:
        candidates.add(route_ip)
    if psutil is not None:
        try:
            statuses = psutil.net_if_stats()
            for interface, addresses in psutil.net_if_addrs().items():
                if not statuses.get(interface) or not statuses[interface].isup:
                    continue
                for address in addresses:
                    if address.family == socket.AF_INET:
                        candidates.add(address.address)
        except (OSError, AttributeError):
            pass
    usable = []
    for candidate in candidates:
        try:
            address = ipaddress.IPv4Address(candidate)
        except ipaddress.AddressValueError:
            continue
        if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
            continue
        usable.append(str(address))
    usable.sort(key=lambda ip: (ip != route_ip, not ipaddress.IPv4Address(ip).is_private, ip))
    return usable


def get_lan_ip():
    """Return the preferred reachable IPv4 address, or an empty value."""
    addresses = get_lan_ips()
    return addresses[0] if addresses else ""


def get_lan_hostname():
    """Return the stable mDNS hostname used for reconnects after DHCP changes."""
    label = re.sub(r"[^a-zA-Z0-9-]+", "-", socket.gethostname().split(".")[0])[:63].strip("-")
    return (label or "airflick") + ".local"


@app.route("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.route("/<path:filename>")
def static_assets(filename):
    return send_from_directory(WEB_DIR, filename)


@app.route("/api/tunnel_info", methods=["GET"])
def get_tunnel_info():
    addresses = get_lan_ips()
    primary = addresses[0] if addresses else ""
    mdns_hostname = get_lan_hostname()
    return jsonify({
        "status": "online",
        "tunnel_url": current_tunnel_url,
        "lan_ip": primary,
        "lan_ips": addresses,
        "lan_url": f"http://{primary}:{server_port}" if primary else None,
        "mdns_url": f"http://{mdns_hostname}:{server_port}",
        "mdns_available": bool(current_zc and current_service_info),
        "port": server_port,
        "transfer_profile": TRANSFER_PROFILE,
        "preferred_chunk_size": _preferred_chunk_size(),
        "conservative_chunk_size": CONSERVATIVE_CHUNK_SIZE,
        "fast_chunk_size": FAST_CHUNK_SIZE,
        "max_chunk_size": MAX_NEGOTIATED_CHUNK_SIZE,
        "checkpoint_chunks": CHECKPOINT_CHUNKS,
        "raw_chunks": True,
        # Public continuity hint for avoiding accidental reconnects to a different PC.
        "receiver_id": hashlib.sha256(("AirFlick receiver:" + DEVICE_TOKEN).encode()).hexdigest()[:32],
    })


def _safe_destination(filename):
    if (not isinstance(filename, str) or not filename or "\x00" in filename or
            "/" in filename or "\\" in filename):
        raise ValueError("Invalid filename")
    safe_name = secure_filename(filename)
    if not safe_name or safe_name in (".", ".."):
        raise ValueError("Invalid filename")
    return safe_name


def _allocate_destination(filename):
    os.makedirs(DESKTOP_DIR, exist_ok=True)
    name = _safe_destination(filename)
    base, extension = os.path.splitext(name)
    suffix = 0
    while True:
        candidate_name = name if suffix == 0 else f"{base} ({suffix}){extension}"
        candidate = Path(DESKTOP_DIR) / candidate_name
        if not os.path.lexists(candidate):
            return candidate
        suffix += 1


def _publish_without_overwrite(temporary, filename):
    """Publish once, reusing our hard link after a crash before completion."""
    with _destination_lock:
        name = _safe_destination(filename)
        base, extension = os.path.splitext(name)
        for suffix in range(10000):
            candidate_name = name if suffix == 0 else f"{base} ({suffix}){extension}"
            target = Path(DESKTOP_DIR) / candidate_name
            if os.path.lexists(target):
                # Chunk publication uses a same-volume hard link. If a process
                # stops after creating that link but before recording the
                # completed session, a retried final chunk must return the
                # existing artifact rather than create a collision copy.
                try:
                    if not os.path.islink(target) and os.path.samefile(temporary, target):
                        return target
                except OSError:
                    pass
                continue
            try:
                os.link(temporary, target)
                return target
            except FileExistsError:
                continue
        raise OSError("Unable to allocate a unique destination name")


def _ensure_staging_dir():
    os.makedirs(DESKTOP_DIR, exist_ok=True)
    if os.path.lexists(STAGING_DIR) and os.path.islink(STAGING_DIR):
        raise OSError("Transfer staging directory must not be a symbolic link")
    os.makedirs(STAGING_DIR, mode=0o700, exist_ok=True)
    if os.name == "nt":
        try:
            import ctypes
            attributes = ctypes.windll.kernel32.GetFileAttributesW(STAGING_DIR)
            if attributes != -1:
                ctypes.windll.kernel32.SetFileAttributesW(STAGING_DIR, attributes | 0x2)
        except (AttributeError, OSError):
            pass


def _notify_received(path, count, bumped):
    if on_file_dropped_callback:
        name = os.path.basename(path)
        display_name = name if count == 1 else f"{count} Files ({name}, ...)"
        on_file_dropped_callback(path, display_name, count, bumped)


@app.route("/upload", methods=["POST"])
@app.route("/upload", methods=["GET", "HEAD", "PUT", "DELETE", "PATCH"])
def upload_file():
    """Authenticated streamed multipart receive for legacy clients."""
    if request.method != "POST":
        return _error("Method is not allowed", 405)
    files = request.files.getlist("file") or request.files.getlist("files[]")
    if not files:
        return _error("No file part", 400)
    _ensure_staging_dir()
    staged = []
    published = []
    try:
        for upload in files:
            if not upload or not upload.filename:
                continue
            _safe_destination(upload.filename)
            fd, temporary = tempfile.mkstemp(prefix="airflick-", suffix=".part", dir=STAGING_DIR)
            digest = hashlib.sha256()
            size = 0
            try:
                with os.fdopen(fd, "wb") as destination:
                    while True:
                        block = upload.stream.read(1024 * 1024)
                        if not block:
                            break
                        size += len(block)
                        if size > MAX_FILE_SIZE:
                            raise ValueError("File exceeds the configured transfer size limit")
                        destination.write(block)
                        digest.update(block)
                    destination.flush()
                    os.fsync(destination.fileno())
                staged.append((temporary, upload.filename, _safe_destination(upload.filename), digest.hexdigest(), size))
            except Exception:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
                raise
        if not staged:
            return _error("No valid files received", 400)
        results = []
        collision_flags = []
        with _destination_lock:
            for temporary, filename, safe_name, digest, size in staged:
                target = _publish_without_overwrite(temporary, safe_name)
                published.append(str(target))
                results.append({"name": target.name, "size": size, "sha256": digest})
                collision_flags.append(target.name != safe_name)
            for temporary, *_ in staged:
                os.unlink(temporary)
            staged.clear()
        for path in published:
            bump_file_timestamp(path)
    except ValueError as error:
        for temporary, *_ in staged:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        for path in published:
            try:
                os.unlink(path)
            except OSError:
                pass
        return _error(str(error), 400)
    except RequestEntityTooLarge:
        for temporary, *_ in staged:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        for path in published:
            try:
                os.unlink(path)
            except OSError:
                pass
        return _error("Upload exceeds the configured size limit", 413)
    except OSError:
        for temporary, *_ in staged:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        for path in published:
            try:
                os.unlink(path)
            except OSError:
                pass
        return _error("Upload could not be saved; check available disk space and permissions", 507)

    _notify_received(published[0], len(results), any(collision_flags))
    return jsonify({"status": "success", "count": len(results), "bumped": any(collision_flags),
                    "files": [item["name"] for item in results], "filename": results[0]["name"],
                    "results": results})


def _cleanup_transfer(transfer_id, transfer):
    _transfers.pop(transfer_id, None)
    handle = transfer.pop("handle", None)
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass
    shutil.rmtree(transfer["directory"], ignore_errors=True)


def _transition_transfer(transfer, next_state):
    if next_state not in TRANSFER_TRANSITIONS.get(transfer["state"], set()):
        raise RuntimeError(f"Invalid transfer state transition: {transfer['state']} -> {next_state}")
    transfer["state"] = next_state


def _persist_transfer(transfer_id, transfer):
    manifest = {"transfer_id": transfer_id, "filename": transfer["filename"],
                "size": transfer["size"], "chunks": transfer["chunks"],
                "next": transfer["next"], "chunk_hashes": transfer["chunk_hashes"],
                "chunk_size": transfer["chunk_size"],
                "durable_next": transfer.get("durable_next", transfer["next"]),
                "updated": transfer["updated"], "state": transfer["state"]}
    descriptor, temporary = tempfile.mkstemp(prefix="manifest-", suffix=".tmp", dir=transfer["directory"])
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(manifest, output, separators=(",", ":"))
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, os.path.join(transfer["directory"], "session.json"))
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _restore_transfer(transfer_id, safe_name, total_size, total_chunks):
    """Rebuild an interrupted session only after rechecking every staged chunk."""
    directory = os.path.join(STAGING_DIR, transfer_id)
    manifest_path = os.path.join(directory, "session.json")
    temporary = os.path.join(directory, "payload.part")
    if not os.path.lexists(directory):
        return None
    if os.path.islink(directory) or os.path.islink(temporary) or os.path.islink(manifest_path):
        raise ValueError("Transfer staging path is invalid")
    try:
        with open(manifest_path, "r", encoding="utf-8") as source:
            manifest = json.load(source)
        next_chunk = manifest["next"]
        chunk_size = _parse_chunk_size(manifest.get("chunk_size"))
        durable_next = manifest.get("durable_next", next_chunk)
        hashes = manifest["chunk_hashes"]
        if (manifest["transfer_id"] != transfer_id or manifest["filename"] != safe_name or
                manifest["size"] != total_size or manifest["chunks"] != total_chunks or
                manifest["state"] != "TRANSFERRING" or isinstance(next_chunk, bool) or
                not isinstance(next_chunk, int) or not 0 < next_chunk <= total_chunks or
                not isinstance(durable_next, int) or durable_next != next_chunk or
                not isinstance(hashes, dict) or set(hashes) != {str(i) for i in range(next_chunk)} or
                time.time() - float(manifest["updated"]) > TRANSFER_IDLE_SECONDS):
            raise ValueError("Stored transfer session is stale or inconsistent")
        expected_size = min(next_chunk * chunk_size, total_size)
        if not os.path.isfile(temporary) or os.path.getsize(temporary) < expected_size:
            raise ValueError("Stored transfer size is inconsistent")
        # A crash can leave bytes written after the last durable manifest.  They
        # are never trusted: discard the uncheckpointed suffix before resume.
        if os.path.getsize(temporary) != expected_size:
            with open(temporary, "r+b") as payload:
                payload.truncate(expected_size)
                payload.flush()
                os.fsync(payload.fileno())
        digest = hashlib.sha256()
        with open(temporary, "rb") as payload:
            for index in range(next_chunk):
                block = payload.read(min(chunk_size, total_size - index * chunk_size))
                actual_hash = hashlib.sha256(block).hexdigest()
                if len(block) != min(chunk_size, total_size - index * chunk_size) or not hmac.compare_digest(
                        str(hashes[str(index)]), actual_hash):
                    raise ValueError("Stored transfer chunk failed verification")
                digest.update(block)
        return {"filename": safe_name, "size": total_size, "chunks": total_chunks,
                "next": next_chunk, "chunk_hashes": {int(i): h for i, h in hashes.items()},
                "chunk_size": chunk_size, "durable_next": next_chunk,
                "digest": digest, "received": expected_size, "directory": directory,
                "path": temporary, "updated": float(manifest["updated"]), "state": "TRANSFERRING",
                "handle": open(temporary, "r+b")}
    except (OSError, KeyError, TypeError, json.JSONDecodeError, OverflowError) as error:
        raise ValueError("Stored transfer session is invalid") from error


def _expire_transfers():
    now = time.time()
    for transfer_id, transfer in list(_transfers.items()):
        if now - transfer["updated"] > TRANSFER_IDLE_SECONDS:
            _cleanup_transfer(transfer_id, transfer)
    for transfer_id, transfer in list(_completed_transfers.items()):
        if now - transfer["updated"] > TRANSFER_IDLE_SECONDS:
            _completed_transfers.pop(transfer_id, None)
    # Also reap abandoned disk sessions after a receiver restart, when no
    # in-memory entry exists to drive the normal expiry path.
    try:
        with os.scandir(STAGING_DIR) as entries:
            for entry in entries:
                if (entry.name in _transfers or not TRANSFER_ID_PATTERN.fullmatch(entry.name) or
                        not entry.is_dir(follow_symlinks=False)):
                    continue
                try:
                    manifest = os.path.join(entry.path, "session.json")
                    age = now - os.path.getmtime(manifest if os.path.isfile(manifest) else entry.path)
                    if age > TRANSFER_IDLE_SECONDS:
                        shutil.rmtree(entry.path, ignore_errors=True)
                except OSError:
                    continue
    except OSError:
        return


def _checkpoint_transfer(transfer_id, transfer):
    """Make the currently received prefix durable, then publish its manifest."""
    handle = transfer.get("handle")
    if handle is None:
        handle = open(transfer["path"], "r+b")
        transfer["handle"] = handle
    handle.flush()
    os.fsync(handle.fileno())
    transfer["durable_next"] = transfer["next"]
    _persist_transfer(transfer_id, transfer)


@app.route("/api/upload_chunk", methods=["POST"])
@app.route("/api/upload_chunk", methods=["GET", "HEAD", "PUT", "DELETE", "PATCH"])
def upload_chunk_api():
    """Validate sequential chunks, verify integrity, and finalize without overwrite."""
    if request.method != "POST":
        return _error("Method is not allowed", 405)
    raw = request.mimetype == "application/octet-stream"
    if raw:
        encoded = request.headers.get("X-AirFlick-Meta", "")
        if not encoded or len(encoded) > 8192:
            return _error("Missing or oversized chunk metadata", 400)
        try:
            metadata = json.loads(unquote(encoded, errors="strict"))
        except (ValueError, RecursionError):
            return _error("Invalid chunk metadata", 400)
        if not isinstance(metadata, dict) or any(type(v) not in (str, int) for v in metadata.values()):
            return _error("Invalid chunk metadata", 400)
    else:
        metadata = request.form
    if raw and type(metadata.get("chunk_size")) is not int:
        return _error("Binary chunks require a declared chunk size", 400)
    legacy_chunk_request = not metadata.get("chunk_size")
    # Keep the historical body limit observable to old clients.  Fast-mode
    # clients opt in with the additive chunk_size field and are allowed up to
    # MAX_NEGOTIATED_CHUNK_SIZE instead.
    if legacy_chunk_request and request.content_length and request.content_length > CHUNK_SIZE + 64 * 1024:
        return _error("Upload chunk exceeds the configured request limit", 413)
    try:
        transfer_id = metadata.get("transfer_id", "")
        filename = metadata.get("filename", "")
        chunk_index = int(metadata.get("chunk_index", "-1"))
        total_chunks = int(metadata.get("total_chunks", "0"))
        total_size = int(metadata.get("total_size", "-1"))
        requested_chunk_size = _parse_chunk_size(metadata.get("chunk_size"))
    except (TypeError, ValueError):
        return _error("Invalid transfer metadata", 400)

    expected_hash = metadata.get("chunk_sha256", "")
    if (not isinstance(transfer_id, str) or not isinstance(filename, str) or
            not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)):
        return _error("Invalid transfer metadata", 400)
    chunk_file = None if raw else request.files.get("chunk")
    if (not TRANSFER_ID_PATTERN.fullmatch(transfer_id) or (not raw and not chunk_file) or
            chunk_index < 0 or total_chunks < 1 or total_chunks > 10000 or
            chunk_index >= total_chunks or total_size < 0 or total_size > MAX_FILE_SIZE):
        return _error("Invalid transfer metadata", 400)
    try:
        safe_name = _safe_destination(filename)
    except ValueError:
        return _error("Invalid filename", 400)
    expected_chunks = max(1, (total_size + requested_chunk_size - 1) // requested_chunk_size)
    if expected_chunks != total_chunks:
        return _error("Chunk count does not match declared file size", 400)

    expected_length = min(requested_chunk_size, max(0, total_size - chunk_index * requested_chunk_size))
    if raw and request.content_length is not None and request.content_length != expected_length:
        return _error("Chunk size does not match expected sequence", 400)
    stream = request.stream if raw else chunk_file.stream
    block = stream.read(expected_length + 1)
    if len(block) != expected_length:
        return _error("Chunk size does not match expected sequence", 400)
    digest = hashlib.sha256(block).hexdigest()
    if not hmac.compare_digest(expected_hash, digest):
        return _error("Chunk integrity check failed", 400)

    try:
        _ensure_staging_dir()
    except OSError:
        return _error("Transfer staging is unavailable", 507)
    with _transfer_lock:
        _expire_transfers()
        completed = _completed_transfers.get(transfer_id)
        if completed:
            if (chunk_index == total_chunks - 1 and completed["filename"] == safe_name and
                    completed["size"] == total_size and completed["last_chunk_hash"] == digest):
                return jsonify({**completed["result"], "duplicate": True})
            return _error("Transfer is already completed", 409)
        transfer = _transfers.get(transfer_id)
        if transfer is None:
            directory = os.path.join(STAGING_DIR, transfer_id)
            if chunk_index != 0 or os.path.lexists(directory):
                try:
                    transfer = _restore_transfer(transfer_id, safe_name, total_size, total_chunks)
                except ValueError:
                    shutil.rmtree(os.path.join(STAGING_DIR, transfer_id), ignore_errors=True)
                    return _error("Interrupted transfer could not be resumed safely", 409)
                if transfer is None:
                    return _error("Transfer must start at chunk zero", 409)
                if transfer["chunk_size"] != requested_chunk_size:
                    transfer.get("handle").close()
                    return _error("Chunk size does not match the interrupted session", 409)
                _transfers[transfer_id] = transfer
            else:
                if len(_transfers) >= MAX_ACTIVE_TRANSFERS:
                    return _error("Too many active transfers", 429)
                directory = os.path.join(STAGING_DIR, transfer_id)
                try:
                    os.mkdir(directory, 0o700)
                except FileExistsError:
                    return _error("Transfer session already exists", 409)
                except OSError:
                    return _error("Transfer staging is unavailable", 507)
                temporary = os.path.join(directory, "payload.part")
                try:
                    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
                    handle = os.fdopen(fd, "r+b")
                except OSError:
                    shutil.rmtree(directory, ignore_errors=True)
                    return _error("Transfer staging is unavailable", 507)
                transfer = {"filename": safe_name, "size": total_size, "chunks": total_chunks,
                            "next": 0, "chunk_hashes": {}, "digest": hashlib.sha256(),
                            "received": 0, "directory": directory, "path": temporary,
                            "updated": time.time(), "state": "CREATED",
                            "chunk_size": requested_chunk_size, "durable_next": 0,
                            "handle": handle}
                _transition_transfer(transfer, "INITIALIZING")
                _transition_transfer(transfer, "TRANSFERRING")
                _transfers[transfer_id] = transfer
        elif (transfer["filename"] != safe_name or transfer["size"] != total_size or
              transfer["chunks"] != total_chunks or transfer["chunk_size"] != requested_chunk_size or
              transfer["state"] != "TRANSFERRING"):
            return _error("Transfer metadata does not match the active session", 409)

        replaying_final_durable_chunk = False
        if chunk_index < transfer["next"]:
            if transfer["chunk_hashes"].get(chunk_index) == digest:
                if transfer["next"] == total_chunks and chunk_index == total_chunks - 1:
                    # A process may have stopped after durably checkpointing
                    # the final chunk but before publishing its verified file.
                    replaying_final_durable_chunk = True
                else:
                    return jsonify({"status": "chunk_saved", "chunk_index": chunk_index, "duplicate": True})
            else:
                return _error("Conflicting duplicate chunk", 409)
        if chunk_index != transfer["next"]:
            if not replaying_final_durable_chunk:
                return jsonify({"error": "Out-of-order chunk", "expected_chunk_index": transfer["next"],
                                "durable_next": transfer.get("durable_next", 0)}), 409

        try:
            if not replaying_final_durable_chunk:
                destination = transfer.get("handle")
                if destination is None:
                    destination = open(transfer["path"], "r+b")
                    destination.seek(0, os.SEEK_END)
                    transfer["handle"] = destination
                if destination.tell() != transfer["received"]:
                    destination.seek(transfer["received"])
                destination.write(block)
                transfer["digest"].update(block)
                transfer["received"] += len(block)
                transfer["chunk_hashes"][chunk_index] = digest
                transfer["next"] += 1
                transfer["updated"] = time.time()
                # Keep the manifest at the last fsynced prefix. This bounds
                # restart loss to CHECKPOINT_CHUNKS - 1 full chunks.
                if (transfer["next"] == 1 or transfer["next"] % CHECKPOINT_CHUNKS == 0 or
                        transfer["next"] == total_chunks):
                    _checkpoint_transfer(transfer_id, transfer)
            if transfer["next"] != total_chunks:
                return jsonify({"status": "chunk_saved", "chunk_index": chunk_index,
                                "received": transfer["received"], "total_size": total_size,
                                "chunk_size": transfer["chunk_size"],
                                "durable_next": transfer.get("durable_next", 0)})
            _transition_transfer(transfer, "VERIFYING")
            if transfer["received"] != total_size:
                _cleanup_transfer(transfer_id, transfer)
                return _error("Received size does not match declared file size", 400)
            # The final checkpoint above fsynced the active handle.  Close it
            # before readback and same-volume hard-link publication.
            handle = transfer.pop("handle", None)
            if handle is not None:
                handle.close()
            with open(transfer["path"], "rb") as complete_file:
                verified_digest = hashlib.file_digest(complete_file, "sha256").hexdigest()
            if not hmac.compare_digest(verified_digest, transfer["digest"].hexdigest()):
                _cleanup_transfer(transfer_id, transfer)
                return _error("Final file integrity verification failed", 400)
            target = _publish_without_overwrite(transfer["path"], safe_name)
            bump_file_timestamp(str(target))
            result = {"status": "completed", "bumped": target.name != safe_name, "filename": target.name,
                      "count": 1, "size": transfer["received"], "sha256": verified_digest}
            _transition_transfer(transfer, "COMPLETED")
            _completed_transfers[transfer_id] = {
                "filename": safe_name, "size": total_size,
                "last_chunk_hash": digest, "result": result, "updated": time.time(),
            }
            if len(_completed_transfers) > 256:
                oldest = min(_completed_transfers, key=lambda key: _completed_transfers[key]["updated"])
                _completed_transfers.pop(oldest, None)
            _cleanup_transfer(transfer_id, transfer)
        except OSError:
            _cleanup_transfer(transfer_id, transfer)
            return _error("Transfer could not be saved; check available disk space and permissions", 507)

    _notify_received(str(target), 1, target.name != safe_name)
    return jsonify(result)


@app.route("/api/upload_cancel", methods=["POST"])
@app.route("/api/upload_cancel", methods=["GET", "HEAD", "PUT", "DELETE", "PATCH"])
def upload_cancel_api():
    if request.method != "POST":
        return _error("Method is not allowed", 405)
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return _error("Invalid cancellation request", 400)
    transfer_id = data.get("transfer_id", "")
    if not isinstance(transfer_id, str) or not TRANSFER_ID_PATTERN.fullmatch(transfer_id):
        return _error("Invalid transfer ID", 400)
    with _transfer_lock:
        if transfer_id in _completed_transfers:
            return _error("A completed transfer cannot be cancelled", 409)
        transfer = _transfers.get(transfer_id)
        if transfer:
            _cleanup_transfer(transfer_id, transfer)
    return jsonify({"status": "cancelled"})


def stop_mdns_broadcast():
    global current_zc, current_service_info
    # Do not leave a stale advertisement marked available after an interface
    # change or when the current host has no usable address.
    if current_zc:
        try:
            try:
                current_zc.unregister_all_services()
            finally:
                current_zc.close()
        except Exception:
            pass
    current_zc = None
    current_service_info = None


def start_mdns_broadcast(port):
    global current_zc, current_service_info
    stop_mdns_broadcast()
    zeroconf = None
    try:
        from zeroconf import ServiceInfo, Zeroconf
        addresses = [socket.inet_aton(ip) for ip in get_lan_ips()]
        if not addresses:
            return None, None
        hostname = get_lan_hostname().removesuffix(".local")
        instance = hostname[:39] if port == DEFAULT_PORT else f"{hostname[:39]}-{port}"
        info = ServiceInfo("_http._tcp.local.", f"AirFlick Drop ({instance})._http._tcp.local.",
                           addresses=addresses, port=port, properties={"path": "/"},
                           server=f"{hostname}.local.")
        zeroconf = Zeroconf()
        zeroconf.register_service(info, allow_name_change=True)
        current_zc, current_service_info = zeroconf, info
        return zeroconf, info
    except Exception:
        if zeroconf is not None:
            try:
                zeroconf.close()
            except OSError:
                pass
        current_zc = None
        current_service_info = None
        app.logger.warning("Local mDNS advertisement is unavailable")
        return None, None


def run_server(callback=None, port=DEFAULT_PORT, enable_tunnel=False, *, advertise=True):
    global on_file_dropped_callback, current_tunnel, current_tunnel_url, server_port
    on_file_dropped_callback = callback
    server_port = port
    addresses = get_lan_ips()
    print(f"AirFlick HTTP Server on port {port}; local IPv4 addresses: {', '.join(addresses) or 'none detected'}")
    if advertise:
        start_mdns_broadcast(port)
    if enable_tunnel:
        current_tunnel = CloudflareTunnel(port)
        current_tunnel.start(lambda url: _set_tunnel_url(url))
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=port, **WAITRESS_OPTIONS)
    except ImportError:
        raise RuntimeError("Waitress is required. Run: python -m pip install -r requirements.txt") from None


def _set_tunnel_url(url):
    global current_tunnel_url
    current_tunnel_url = url


if __name__ == "__main__":
    run_server()
