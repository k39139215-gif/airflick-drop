import hashlib
import io
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DESKTOP_DIR", str(tmp_path / "Desktop"))
    monkeypatch.setattr(server, "STAGING_DIR", str(tmp_path / "Desktop" / ".airflick-staging"))
    monkeypatch.setattr(server, "_transfers", {})
    monkeypatch.setattr(server, "_completed_transfers", {})
    monkeypatch.setattr(server, "_auth_failures", {})
    server.app.config["TESTING"] = True
    with server.app.test_client() as test_client:
        yield test_client
    for transfer_id, transfer in list(server._transfers.items()):
        server._cleanup_transfer(transfer_id, transfer)


def auth_headers(token=None):
    return {"X-AirFlick-Token": token or server.DEVICE_TOKEN}


def upload_chunk(client, transfer_id, payload, *, filename="payload.bin", index=0,
                 count=1, size=None, token=None, digest=None, chunk_size=None):
    size = len(payload) if size is None else size
    form = {
        "transfer_id": transfer_id,
        "filename": filename,
        "chunk_index": str(index),
        "total_chunks": str(count),
        "total_size": str(size),
        "chunk_sha256": digest or hashlib.sha256(payload).hexdigest(),
        "chunk": (io.BytesIO(payload), filename),
    }
    if chunk_size is not None:
        form["chunk_size"] = str(chunk_size)
    return client.post("/api/upload_chunk", data=form, headers=auth_headers(token), content_type="multipart/form-data")


def test_index_and_existing_routes_are_preserved(client):
    assert client.get("/").status_code == 200
    assert b"AirFlick" in client.get("/").data
    info = client.get("/api/tunnel_info").get_json()
    assert info["port"] == 5050
    assert "lan_ip" in info and "lan_ips" in info and "lan_url" in info
    assert info["mdns_url"].startswith("http://")
    assert isinstance(info["mdns_available"], bool)
    expected_chunk_size = (server.FAST_CHUNK_SIZE if server.TRANSFER_PROFILE == "fast"
                           else server.CONSERVATIVE_CHUNK_SIZE)
    assert info["preferred_chunk_size"] == expected_chunk_size
    assert info["max_chunk_size"] == server.MAX_NEGOTIATED_CHUNK_SIZE
    assert client.options("/api/upload_chunk").status_code == 204


def test_fast_profile_is_advertised_as_an_additive_capability(client, monkeypatch):
    monkeypatch.setattr(server, "TRANSFER_PROFILE", "fast")
    info = client.get("/api/tunnel_info").get_json()
    assert info["status"] == "online"
    assert info["port"] == 5050
    assert info["transfer_profile"] == "fast"
    assert info["preferred_chunk_size"] == server.FAST_CHUNK_SIZE
    assert info["fast_chunk_size"] == server.FAST_CHUNK_SIZE


def test_stale_cached_tunnel_is_not_advertised_when_not_running(client, tmp_path, monkeypatch):
    cache = tmp_path / "stale-tunnel-url"
    cache.write_text("https://stale.trycloudflare.com", encoding="utf-8")
    monkeypatch.setattr(server, "URL_CACHE_FILE", str(cache))
    monkeypatch.setattr(server, "current_tunnel_url", None)
    info = client.get("/api/tunnel_info").get_json()
    assert info["tunnel_url"] is None


def test_write_endpoints_require_a_paired_256_bit_token(client):
    assert len(server.DEVICE_TOKEN) == 64
    assert client.post("/upload", data={"file": (io.BytesIO(b"x"), "x.txt")}).status_code == 401
    assert upload_chunk(client, "a" * 32, b"x", token="wrong").status_code == 401
    assert client.post("/api/upload_cancel", json={"transfer_id": "a" * 32}).status_code == 401
    assert not list(Path(server.DESKTOP_DIR).glob("*")) if Path(server.DESKTOP_DIR).exists() else True


def test_chunk_transfer_verifies_sha256_and_never_overwrites(client):
    destination = Path(server.DESKTOP_DIR)
    destination.mkdir(parents=True)
    (destination / "payload.bin").write_bytes(b"user data")

    first = upload_chunk(client, "1" * 32, b"new bytes")
    assert first.status_code == 200
    result = first.get_json()
    assert result["status"] == "completed"
    assert result["filename"] == "payload (1).bin"
    saved = destination / result["filename"]
    assert saved.read_bytes() == b"new bytes"
    assert result["sha256"] == hashlib.sha256(saved.read_bytes()).hexdigest()
    assert (destination / "payload.bin").read_bytes() == b"user data"


def test_chunk_sequence_duplicate_and_conflict_validation(client):
    payload = b"first" + b" " * (server.CHUNK_SIZE - 5)
    final_chunk = b"last" + b" " * (10 - 4)
    total_size = server.CHUNK_SIZE + len(final_chunk)
    transfer_id = "2" * 32
    assert upload_chunk(client, transfer_id, final_chunk, index=1, count=2, size=total_size).status_code == 409
    assert upload_chunk(client, transfer_id, payload, index=0, count=2, size=total_size).status_code == 200
    duplicate = upload_chunk(client, transfer_id, payload, index=0, count=2, size=total_size)
    assert duplicate.status_code == 200 and duplicate.get_json()["duplicate"] is True
    conflict = upload_chunk(client, transfer_id, b"other" + b" " * (server.CHUNK_SIZE - 5), index=0, count=2, size=total_size)
    assert conflict.status_code == 409
    assert upload_chunk(client, transfer_id, final_chunk, index=1, count=2, size=total_size).status_code == 200
    assert (Path(server.DESKTOP_DIR) / "payload.bin").read_bytes() == payload + final_chunk


def test_invalid_transfer_ids_filenames_sizes_and_digests_are_rejected(client):
    assert upload_chunk(client, "../escape", b"x").status_code == 400
    assert upload_chunk(client, "3" * 32, b"x", filename="../escape.txt").status_code == 400
    assert upload_chunk(client, "4" * 32, b"x", size=2).status_code == 400
    assert upload_chunk(client, "5" * 32, b"x", digest="0" * 64).status_code == 400
    assert not (Path(server.DESKTOP_DIR) / "escape.txt").exists()


def test_multifile_upload_is_staged_and_duplicate_names_are_distinct(client):
    data = {
        "file": [
            (io.BytesIO(b"one"), "same.txt"),
            (io.BytesIO(b"two"), "same.txt"),
            (io.BytesIO(b"three"), "third.txt"),
        ]
    }
    response = client.post("/upload", data=data, headers=auth_headers(), content_type="multipart/form-data")
    assert response.status_code == 200
    result = response.get_json()
    assert result["count"] == 3
    assert result["files"] == ["same.txt", "same (1).txt", "third.txt"]
    assert result["results"][0]["sha256"] == hashlib.sha256(b"one").hexdigest()
    assert result["results"][1]["sha256"] == hashlib.sha256(b"two").hexdigest()
    assert result["results"][2]["sha256"] == hashlib.sha256(b"three").hexdigest()
    assert [(Path(server.DESKTOP_DIR) / name).read_bytes() for name in result["files"]] == [b"one", b"two", b"three"]


def test_cancel_only_removes_the_owned_staging_session(client):
    transfer_id = "6" * 32
    first_chunk = b"first" + b" " * (server.CHUNK_SIZE - 5)
    assert upload_chunk(client, transfer_id, first_chunk, index=0, count=2, size=server.CHUNK_SIZE + 10).status_code == 200
    partial = Path(server.STAGING_DIR) / transfer_id / "payload.part"
    assert partial.read_bytes() == first_chunk
    response = client.post("/api/upload_cancel", json={"transfer_id": transfer_id}, headers=auth_headers())
    assert response.status_code == 200
    assert not partial.exists()
    assert client.post("/api/upload_cancel", json={"transfer_id": "../../bad"}, headers=auth_headers()).status_code == 400


def test_cors_is_limited_to_the_optional_hosted_sender(client):
    trusted = client.options("/api/upload_chunk", headers={"Origin": "https://k39139215-gif.github.io"})
    assert trusted.status_code == 204
    assert trusted.headers["Access-Control-Allow-Origin"] == "https://k39139215-gif.github.io"
    untrusted = client.options("/api/upload_chunk", headers={"Origin": "https://evil.example"})
    assert untrusted.status_code == 403
    assert "Access-Control-Allow-Origin" not in untrusted.headers
    local = client.options("/api/upload_chunk", headers={"Origin": "http://10.0.0.9:5050"})
    assert local.status_code == 204
    assert local.headers["Access-Control-Allow-Origin"] == "http://10.0.0.9:5050"
    method_reject = client.options("/api/upload_chunk", headers={"Access-Control-Request-Method": "DELETE"})
    assert method_reject.status_code == 405


def test_get_lan_ips_excludes_loopback_and_prefers_route(monkeypatch):
    monkeypatch.setattr(server.socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.50.4", 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", 0)),
    ])

    class FakeSocket:
        def connect(self, _target): pass
        def getsockname(self): return ("10.0.0.2", 12345)
        def close(self): pass

    monkeypatch.setattr(server.socket, "socket", lambda *args: FakeSocket())
    assert server.get_lan_ips()[0] == "10.0.0.2"
    assert "127.0.0.1" not in server.get_lan_ips()


def test_bump_file_timestamp_updates_mtime(tmp_path):
    file_path = tmp_path / "timestamp.txt"
    file_path.write_text("AirFlick")
    past = time.time() - 3600
    os.utime(file_path, (past, past))
    server.bump_file_timestamp(str(file_path))
    assert abs(file_path.stat().st_mtime - time.time()) < 5


def test_get_device_token_rotates_short_secret(tmp_path, monkeypatch):
    token_file = tmp_path / "app" / "device_token"
    token_file.parent.mkdir()
    token_file.write_text("weak")
    monkeypatch.setattr(server, "APP_DATA_DIR", str(token_file.parent))
    monkeypatch.setattr(server, "DEVICE_TOKEN_FILE", str(token_file))
    token = server.get_device_token()
    assert len(token) == 64
    assert token_file.read_text() == token


def test_get_device_token_does_not_rotate_valid_pairing_after_age(tmp_path, monkeypatch):
    token_file = tmp_path / "app" / "device_token"
    token_file.parent.mkdir()
    original = "a" * 64
    token_file.write_text(original)
    old = time.time() - (365 * 24 * 60 * 60)
    os.utime(token_file, (old, old))
    monkeypatch.setattr(server, "APP_DATA_DIR", str(token_file.parent))
    monkeypatch.setattr(server, "DEVICE_TOKEN_FILE", str(token_file))
    assert server.get_device_token() == original
    assert token_file.read_text() == original


def test_final_on_disk_corruption_is_rejected_and_staging_is_removed(client):
    transfer_id = "7" * 32
    first = b"first" + b" " * (server.CHUNK_SIZE - 5)
    final = b"last" + b" " * 5
    total_size = server.CHUNK_SIZE + len(final)
    assert upload_chunk(client, transfer_id, first, count=2, size=total_size).status_code == 200
    partial = Path(server.STAGING_DIR) / transfer_id / "payload.part"
    with partial.open("r+b") as stream:
        stream.seek(0)
        stream.write(b"X")
        stream.flush()
    response = upload_chunk(client, transfer_id, final, index=1, count=2, size=total_size)
    assert response.status_code == 400
    assert response.get_json()["error"] == "Final file integrity verification failed"
    assert not partial.exists()
    assert not (Path(server.DESKTOP_DIR) / "payload.bin").exists()


def test_final_chunk_retry_is_idempotent_after_completion(client):
    transfer_id = "8" * 32
    payload = b"retry-me"
    first = upload_chunk(client, transfer_id, payload)
    assert first.status_code == 200
    retry = upload_chunk(client, transfer_id, payload)
    assert retry.status_code == 200
    assert retry.get_json()["duplicate"] is True
    assert retry.get_json()["sha256"] == hashlib.sha256(payload).hexdigest()


def test_write_methods_and_malformed_cancel_body_are_rejected(client):
    assert client.get("/upload").status_code == 405
    assert client.get("/api/upload_chunk").status_code == 405
    assert client.get("/api/upload_cancel").status_code == 405
    malformed = client.post("/api/upload_cancel", data="not-json", headers={**auth_headers(), "Content-Type": "application/json"})
    assert malformed.status_code == 400
    assert malformed.get_json()["error"] == "Invalid transfer ID"


def test_preflight_rejects_unapproved_headers(client):
    response = client.options("/api/upload_chunk", headers={
        "Origin": "https://k39139215-gif.github.io",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "X-Evil-Header",
    })
    assert response.status_code == 403


def test_chunk_body_limit_rejects_oversized_requests(client):
    response = upload_chunk(client, "e" * 32, b"x" * (3 * 1024 * 1024))
    assert response.status_code == 413


def test_chunk_size_negotiation_accepts_fast_mode_and_preserves_legacy(client):
    chunk_size = 8 * 1024 * 1024
    payload = b"fast" * (chunk_size // 4)
    response = upload_chunk(client, "f" * 32, payload, chunk_size=chunk_size)
    assert response.status_code == 200
    assert response.get_json()["sha256"] == hashlib.sha256(payload).hexdigest()
    assert (Path(server.DESKTOP_DIR) / "payload.bin").read_bytes() == payload

    # A 2 MiB client omitting the new field continues through the old contract.
    assert upload_chunk(client, "1a" * 16, b"legacy").status_code == 200
    invalid = upload_chunk(client, "2a" * 16, b"invalid", chunk_size=3 * 1024 * 1024 + 1)
    assert invalid.status_code == 400


def test_cancel_requires_a_json_object(client):
    response = client.post("/api/upload_cancel", json=["a" * 32], headers=auth_headers())
    assert response.status_code == 400


def test_auth_failure_throttle_is_bounded(client):
    statuses = [client.post("/api/upload_cancel", json={"transfer_id": "a" * 32},
                            headers={"X-AirFlick-Token": "wrong"}).status_code for _ in range(31)]
    assert statuses[:30] == [401] * 30
    assert statuses[30] == 429


def test_active_transfer_bound_and_cancellation(client):
    first = b"a" * server.CHUNK_SIZE
    total_size = server.CHUNK_SIZE + 1
    transfer_ids = [f"{index:032x}" for index in range(server.MAX_ACTIVE_TRANSFERS + 1)]
    for transfer_id in transfer_ids[:server.MAX_ACTIVE_TRANSFERS]:
        assert upload_chunk(client, transfer_id, first, count=2, size=total_size).status_code == 200
    rejected = upload_chunk(client, transfer_ids[-1], first, count=2, size=total_size)
    assert rejected.status_code == 429
    for transfer_id in transfer_ids[:server.MAX_ACTIVE_TRANSFERS]:
        assert client.post("/api/upload_cancel", json={"transfer_id": transfer_id}, headers=auth_headers()).status_code == 200


def test_expired_transfer_is_not_resumed(client, monkeypatch):
    transfer_id = "9" * 32
    first = b"a" * server.CHUNK_SIZE
    assert upload_chunk(client, transfer_id, first, count=2, size=server.CHUNK_SIZE + 1).status_code == 200
    monkeypatch.setattr(server, "TRANSFER_IDLE_SECONDS", 0)
    response = upload_chunk(client, transfer_id, b"b", index=1, count=2, size=server.CHUNK_SIZE + 1)
    assert response.status_code == 409
    assert not (Path(server.STAGING_DIR) / transfer_id).exists()


def test_transfer_manifest_resumes_after_receiver_process_state_is_lost(client):
    transfer_id = "d" * 32
    first = b"a" * server.CHUNK_SIZE
    final = b"end"
    total_size = len(first) + len(final)
    assert upload_chunk(client, transfer_id, first, count=2, size=total_size).status_code == 200
    manifest = Path(server.STAGING_DIR) / transfer_id / "session.json"
    assert manifest.exists()

    # Simulate a receiver restart: in-memory session hashes and state are gone.
    server._transfers.clear()
    completed = upload_chunk(client, transfer_id, final, index=1, count=2, size=total_size)
    assert completed.status_code == 200
    result = completed.get_json()
    saved = Path(server.DESKTOP_DIR) / result["filename"]
    assert saved.read_bytes() == first + final
    assert result["sha256"] == hashlib.sha256(first + final).hexdigest()
    assert result["status"] == "completed"


def test_checkpoint_period_and_crash_suffix_are_recovered_safely(client, monkeypatch):
    monkeypatch.setattr(server, "CHECKPOINT_CHUNKS", 4)
    transfer_id = "4d" * 16
    chunk = b"a" * server.CHUNK_SIZE
    size = server.CHUNK_SIZE * 6
    for index in range(3):
        assert upload_chunk(client, transfer_id, chunk, index=index, count=6, size=size).status_code == 200
    directory = Path(server.STAGING_DIR) / transfer_id
    manifest = __import__("json").loads((directory / "session.json").read_text())
    assert manifest["next"] == manifest["durable_next"] == 1
    assert (directory / "payload.part").stat().st_size == server.CHUNK_SIZE * 3

    # Simulate process loss: only the fsynced/manifested prefix survives. The
    # next retry is a duplicate of that prefix and is idempotent; uncheckpointed
    # chunks are deliberately discarded and must be resent.
    server._transfers.clear()
    resumed = upload_chunk(client, transfer_id, chunk, index=1, count=6, size=size)
    assert resumed.status_code == 200
    assert resumed.get_json()["chunk_index"] == 1
    assert (directory / "payload.part").stat().st_size == server.CHUNK_SIZE * 2
    # Chunk 2 is still accepted in order after replaying the durable prefix.
    assert upload_chunk(client, transfer_id, chunk, index=2, count=6, size=size).status_code == 200


def test_payload_and_manifest_fsync_are_periodic_not_per_chunk(client, monkeypatch):
    monkeypatch.setattr(server, "CHECKPOINT_CHUNKS", 4)
    real_fsync = server.os.fsync
    calls = []

    def counted_fsync(descriptor):
        calls.append(descriptor)
        return real_fsync(descriptor)

    monkeypatch.setattr(server.os, "fsync", counted_fsync)
    transfer_id = "8e" * 16
    chunk = b"f" * server.CHUNK_SIZE
    size = server.CHUNK_SIZE * 5
    for index in range(3):
        assert upload_chunk(client, transfer_id, chunk, index=index, count=5, size=size).status_code == 200
    # The first chunk is an immediate bootstrap checkpoint. The following two
    # are acknowledged without repeated payload and manifest fsyncs.
    assert len(calls) == 2
    assert upload_chunk(client, transfer_id, chunk, index=3, count=5, size=size).status_code == 200
    assert len(calls) == 4


def test_restart_retries_first_durable_chunk_after_lost_response(client):
    transfer_id = "6e" * 16
    first = b"a" * server.CHUNK_SIZE
    size = server.CHUNK_SIZE + 1
    assert upload_chunk(client, transfer_id, first, index=0, count=2, size=size).status_code == 200
    server._transfers.clear()
    replay = upload_chunk(client, transfer_id, first, index=0, count=2, size=size)
    assert replay.status_code == 200
    assert replay.get_json()["duplicate"] is True
    final = upload_chunk(client, transfer_id, b"b", index=1, count=2, size=size)
    assert final.status_code == 200
    result = final.get_json()
    assert (Path(server.DESKTOP_DIR) / result["filename"]).read_bytes() == first + b"b"


def test_restart_replay_final_durable_chunk_finishes_publication(client):
    import json

    transfer_id = "7f" * 16
    chunk = b"z" * server.CHUNK_SIZE
    directory = Path(server.STAGING_DIR) / transfer_id
    directory.mkdir(parents=True)
    payload = directory / "payload.part"
    payload.write_bytes(chunk)
    digest = hashlib.sha256(chunk).hexdigest()
    (directory / "session.json").write_text(json.dumps({
        "transfer_id": transfer_id, "filename": "payload.bin", "size": len(chunk),
        "chunks": 1, "next": 1, "durable_next": 1, "chunk_size": server.CHUNK_SIZE,
        "chunk_hashes": {"0": digest}, "updated": time.time(), "state": "TRANSFERRING",
    }))

    response = upload_chunk(client, transfer_id, chunk, index=0, count=1, size=len(chunk))
    assert response.status_code == 200
    result = response.get_json()
    assert result["status"] == "completed"
    assert result["sha256"] == digest
    assert (Path(server.DESKTOP_DIR) / result["filename"]).read_bytes() == chunk


def test_final_chunk_retry_after_link_publication_crash_reuses_existing_file(client, monkeypatch):
    transfer_id = "9f" * 16
    chunk = b"published once"
    real_publish = server._publish_without_overwrite
    calls = {"count": 0}

    def publish_then_crash(temporary, filename):
        target = real_publish(temporary, filename)
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("simulated process loss after hard-link publication")
        return target

    monkeypatch.setattr(server, "_publish_without_overwrite", publish_then_crash)
    with pytest.raises(RuntimeError, match="simulated process loss"):
        upload_chunk(client, transfer_id, chunk, index=0, count=1, size=len(chunk))

    original = Path(server.DESKTOP_DIR) / "payload.bin"
    assert original.read_bytes() == chunk
    server._transfers.clear()  # next request runs after reconstructed process state
    monkeypatch.setattr(server, "_publish_without_overwrite", real_publish)
    response = upload_chunk(client, transfer_id, chunk, index=0, count=1, size=len(chunk))
    assert response.status_code == 200
    assert response.get_json()["filename"] == "payload.bin"
    assert list(Path(server.DESKTOP_DIR).glob("payload*")) == [original]
    assert original.read_bytes() == chunk


def test_checkpoint_flushes_payload_before_manifest(monkeypatch, tmp_path):
    directory = tmp_path / "transfer"
    directory.mkdir()
    payload = directory / "payload.part"
    handle = payload.open("w+b")
    transfer = {"filename": "x", "size": 1, "chunks": 1, "next": 1,
                "chunk_hashes": {0: hashlib.sha256(b"x").hexdigest()}, "received": 1,
                "directory": str(directory), "path": str(payload), "updated": time.time(),
                "state": "TRANSFERRING", "chunk_size": server.CHUNK_SIZE,
                "durable_next": 0, "handle": handle}
    handle.write(b"x")
    real_persist = server._persist_transfer
    observed = {}
    def inspect_manifest(transfer_id, active):
        observed["size"] = payload.stat().st_size
        observed["durable_next"] = active["durable_next"]
        real_persist(transfer_id, active)
    monkeypatch.setattr(server, "_persist_transfer", inspect_manifest)
    server._checkpoint_transfer("5d" * 16, transfer)
    assert observed == {"size": 1, "durable_next": 1}
    handle.close()


def test_disk_publish_failure_returns_507_and_cleans_up(client, monkeypatch):
    transfer_id = "b" * 32
    monkeypatch.setattr(server, "_publish_without_overwrite", lambda *_args: (_ for _ in ()).throw(OSError("disk full")))
    response = upload_chunk(client, transfer_id, b"disk failure")
    assert response.status_code == 507
    assert not (Path(server.STAGING_DIR) / transfer_id).exists()
    assert not list(Path(server.DESKTOP_DIR).glob("disk failure*"))


def test_staging_uses_private_data_path_without_touching_desktop(tmp_path, monkeypatch):
    desktop = tmp_path / "Desktop"
    staging = tmp_path / "AirFlickDrop" / ".airflick-staging"
    monkeypatch.setattr(server, "DESKTOP_DIR", str(desktop))
    monkeypatch.setattr(server, "STAGING_DIR", str(staging))

    server._ensure_staging_dir()

    assert staging.is_dir()
    assert not (desktop / ".airflick-staging").exists()


def test_staging_symlink_is_rejected(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        staging.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable on this host")
    monkeypatch.setattr(server, "DESKTOP_DIR", str(tmp_path / "Desktop"))
    monkeypatch.setattr(server, "STAGING_DIR", str(staging))
    with pytest.raises(OSError, match="symbolic link"):
        server._ensure_staging_dir()
    assert not list(outside.iterdir())


def test_concurrent_same_transfer_is_serialized(client):
    transfer_id = "c" * 32
    payload = b"same-transfer"

    def submit():
        with server.app.test_client() as local_client:
            return upload_chunk(local_client, transfer_id, payload).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(lambda _unused: submit(), range(2)))
    assert statuses == [200, 200]
    saved = Path(server.DESKTOP_DIR) / "payload.bin"
    assert saved.read_bytes() == payload
    assert len(list(Path(server.DESKTOP_DIR).glob("payload*"))) == 1


def test_static_route_cannot_read_server_source(client):
    assert client.get("/server.py").status_code == 404
    assert client.get("/../../server.py").status_code == 404


def test_frontend_sha256_implementation_matches_node_crypto():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    script = Path(__file__).with_name("test_frontend_hash.js")
    result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_csp_allows_dynamic_http_local_reconnects(client):
    response = client.get("/")
    directives = dict(
        item.strip().split(None, 1)
        for item in response.headers["Content-Security-Policy"].split(";")
    )
    assert "http:" in directives["connect-src"]
    assert "'self'" in directives["connect-src"]


def test_mdns_failure_clears_previous_advertisement(monkeypatch):
    class FakeZeroconf:
        def unregister_all_services(self):
            pass
        def close(self):
            pass

    server.current_zc = FakeZeroconf()
    server.current_service_info = object()
    monkeypatch.setattr(server, "get_lan_ips", lambda: [])
    assert server.start_mdns_broadcast(5050) == (None, None)
    assert server.current_zc is None
    assert server.current_service_info is None


def raw_chunk(client, payload, **overrides):
    import json
    from urllib.parse import quote
    meta = dict(transfer_id="ac" * 16, filename="test file.bin", total_chunks=1, chunk_index=0,
                total_size=len(payload), chunk_size=server.CHUNK_SIZE,
                chunk_sha256=hashlib.sha256(payload).hexdigest())
    meta.update(overrides)
    return client.post("/api/upload_chunk", data=payload, content_type="application/octet-stream",
                       headers={**auth_headers(), "X-AirFlick-Meta": quote(json.dumps(meta))})


def test_raw_transport_matches_multipart_recovery_and_integrity(client):
    data = b"x" * server.CHUNK_SIZE
    meta = dict(total_chunks=2, total_size=len(data) + 4)
    assert raw_chunk(client, data, **meta).get_json()["durable_next"] == 1
    assert raw_chunk(client, data, **meta).get_json()["duplicate"]
    server._transfers.pop("ac" * 16)["handle"].close()
    assert raw_chunk(client, b"tail", **meta, chunk_index=1, chunk_sha256="0" * 64).status_code == 400
    final = raw_chunk(client, b"tail", **meta, chunk_index=1).get_json()
    assert final["sha256"] == hashlib.sha256(data + b"tail").hexdigest()
    assert (Path(server.DESKTOP_DIR) / final["filename"]).read_bytes() == data + b"tail"
    assert raw_chunk(client, b"tail", **meta, chunk_index=1).get_json()["duplicate"]


@pytest.mark.parametrize("bad", [dict(total_size=2), dict(filename="../file"), dict(chunk_index=0.5),
                                 dict(transfer_id=[]), dict(chunk_size=1), dict(chunk_sha256="bad")])
def test_raw_chunk_rejects_invalid_metadata(client, bad):
    assert raw_chunk(client, b"x", **bad).status_code == 400
    assert not server._transfers


def test_raw_capability_pairing_and_cors(client):
    info = client.get("/api/tunnel_info").get_json()
    assert info["raw_chunks"] is True
    assert info["receiver_id"] == hashlib.sha256(("AirFlick receiver:" + server.DEVICE_TOKEN).encode()).hexdigest()[:32]
    assert server.DEVICE_TOKEN not in str(info)
    assert client.post("/api/upload_chunk", data=b"x", content_type="application/octet-stream").status_code == 401
    response = client.options("/api/upload_chunk", headers={
        "Origin": "http://pc.local:5050", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type, x-airflick-meta, x-airflick-token"})
    assert response.status_code == 204
    assert "X-AirFlick-Meta" in response.headers["Access-Control-Allow-Headers"]
    assert raw_chunk(client, b"").get_json()["sha256"] == hashlib.sha256(b"").hexdigest()


def test_mdns_hostname_is_one_stable_dns_label(monkeypatch):
    monkeypatch.setattr(server.socket, "gethostname", lambda: "Home PC.local")
    assert server.get_lan_hostname() == "Home-PC.local"
