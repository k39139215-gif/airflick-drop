"""Run real, integrity-verified loopback transfer measurements.

This uses an isolated loopback copy of the AirFlick Flask app, never the user's
normal Desktop or live receiver. Loopback results are not LAN/hotspot evidence.
"""

import argparse
import csv
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import threading
import time
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import quote, urlsplit

import psutil

ROOT = Path(__file__).resolve().parents[1]
SIZES = [("100MB", 100_000_000), ("500MB", 500_000_000), ("1GB", 1_000_000_000),
         ("5GB", 5_000_000_000), ("10GB", 10_000_000_000), ("15GB", 15_000_000_000)]
FIELDS = ["scenario", "label", "size_bytes", "duration_seconds",
          "average_megabytes_per_second_decimal", "average_megabits_per_second_decimal",
          "peak_chunk_megabytes_per_second_decimal", "minimum_chunk_megabytes_per_second_decimal",
          "peak_receiver_rss_bytes", "receiver_post_transfer_rss_bytes", "receiver_cpu_seconds",
          "receiver_cpu_percent_avg", "receiver_cpu_percent_peak", "disk_read_bytes", "disk_write_bytes",
          "network_sent_bytes", "network_recv_bytes", "chunk_bytes", "retries", "failed_chunks",
          "final_size_bytes", "source_sha256", "destination_sha256", "verified", "attempt_status", "notes", "profile"]


def sha256_file(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as source:
        while block := source.read(1024 * 1024):
            result.update(block)
    return result.hexdigest()


def stream_file(path, size):
    pattern = bytes(range(256)) * 4096
    remaining = size
    with Path(path).open("wb") as target:
        while remaining:
            block = pattern[:min(remaining, len(pattern))]
            target.write(block)
            remaining -= len(block)
    return sha256_file(path)


def find_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def send_chunk(connection, raw, token, transfer_id, filename, index, total_chunks, total_size, chunk, digest, chunk_size):
    if raw:
        metadata = dict(transfer_id=transfer_id, filename=filename, chunk_index=index,
                        total_chunks=total_chunks, total_size=total_size, chunk_size=chunk_size,
                        chunk_sha256=digest)
        connection.request("POST", "/api/upload_chunk", chunk, {
            "Content-Type": "application/octet-stream", "X-AirFlick-Token": token,
            "X-AirFlick-Meta": quote(json.dumps(metadata, separators=(",", ":"))),
        })
        return read_response(connection)
    boundary = "----AirFlickBenchmarkBoundary7MA4YWxkTrZu0gW"
    parts = bytearray()
    for name, value in [("transfer_id", transfer_id), ("filename", filename),
                        ("chunk_index", str(index)), ("total_chunks", str(total_chunks)),
                        ("total_size", str(total_size)), ("chunk_size", str(chunk_size)),
                        ("chunk_sha256", digest)]:
        parts.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    parts.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"chunk\"; filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode())
    parts.extend(chunk)
    parts.extend(f"\r\n--{boundary}--\r\n".encode())
    connection.request("POST", "/api/upload_chunk", parts, {
        "Content-Type": f"multipart/form-data; boundary={boundary}", "X-AirFlick-Token": token,
    })
    return read_response(connection)


def read_response(connection):
    with connection.getresponse() as response:
        if response.status != 200:
            raise RuntimeError(f"Receiver returned HTTP {response.status}")
        return json.load(response)


def sample_process(process, stop, samples):
    while not stop.wait(.1):
        try:
            with process.oneshot():
                io = process.io_counters()
                cpu = process.cpu_times()
                network = psutil.net_io_counters()
                samples.append({"timestamp_utc": time.time(), "rss": process.memory_info().rss,
                                "cpu_percent": process.cpu_percent(None),
                                "cpu_seconds": cpu.user + cpu.system,
                                "disk_read_bytes": io.read_bytes, "disk_write_bytes": io.write_bytes,
                                "host_network_sent_bytes": network.bytes_sent,
                                "host_network_recv_bytes": network.bytes_recv})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return


def run_trial(base_url, token, receive_dir, source, size, proc, chunk_size, profile, transport="auto"):
    samples, stop = [], threading.Event()
    before_io, before_net, before_cpu = proc.io_counters(), psutil.net_io_counters(), proc.cpu_times()
    sampler = threading.Thread(target=sample_process, args=(proc, stop, samples), daemon=True)
    sampler.start()
    transfer_id = os.urandom(16).hex()
    count = max(1, (size + chunk_size - 1) // chunk_size)
    rates = []
    connection = HTTPConnection(urlsplit(base_url).netloc, timeout=600)
    try:
        with closing(connection), source.open("rb") as handle:
            connection.request("GET", "/api/tunnel_info")
            info = read_response(connection)
            raw = transport == "auto" and info.get("raw_chunks") is True
            sock = connection.sock
            started = time.perf_counter()
            for index in range(count):
                data = handle.read(chunk_size)
                chunk_started = time.perf_counter()
                response = send_chunk(connection, raw, token, transfer_id, source.name,
                                     index, count, size, data, hashlib.sha256(data).hexdigest(), chunk_size)
                if connection.sock is not sock or sock is None:
                    raise RuntimeError("Expected HTTP/1.1 connection reuse")
                expected = "completed" if index == count - 1 else "chunk_saved"
                if response.get("status") != expected:
                    raise RuntimeError(f"Unexpected response for chunk {index}: {response}")
                chunk_duration = time.perf_counter() - chunk_started
                if chunk_duration:
                    rates.append(len(data) / chunk_duration / 1_000_000)
            duration = time.perf_counter() - started
    finally:
        stop.set()
        sampler.join(timeout=2)
    time.sleep(.3)
    after_io, after_net, after_cpu = proc.io_counters(), psutil.net_io_counters(), proc.cpu_times()
    destination = receive_dir / response["filename"]
    source_hash, destination_hash = sha256_file(source), sha256_file(destination)
    try:
        post_rss = proc.memory_info().rss
    except psutil.NoSuchProcess:
        post_rss = samples[-1]["rss"] if samples else 0
    return {
        "scenario": "loopback", "label": source.stem, "profile": profile, "size_bytes": size,
        "duration_seconds": round(duration, 3),
        "average_megabytes_per_second_decimal": round(size / duration / 1e6, 3),
        "average_megabits_per_second_decimal": round(size / duration * 8 / 1e6, 3),
        "peak_chunk_megabytes_per_second_decimal": round(max(rates), 3),
        "minimum_chunk_megabytes_per_second_decimal": round(min(rates), 3),
        "peak_receiver_rss_bytes": max([s["rss"] for s in samples] or [post_rss]),
        "receiver_post_transfer_rss_bytes": post_rss,
        "receiver_cpu_seconds": round(after_cpu.user + after_cpu.system - before_cpu.user - before_cpu.system, 3),
        "receiver_cpu_percent_avg": round(sum(s["cpu_percent"] for s in samples) / len(samples), 2) if samples else 0,
        "receiver_cpu_percent_peak": round(max([s["cpu_percent"] for s in samples] or [0]), 2),
        "disk_read_bytes": max(0, after_io.read_bytes - before_io.read_bytes),
        "disk_write_bytes": max(0, after_io.write_bytes - before_io.write_bytes),
        "network_sent_bytes": max(0, after_net.bytes_sent - before_net.bytes_sent),
        "network_recv_bytes": max(0, after_net.bytes_recv - before_net.bytes_recv),
        "chunk_bytes": chunk_size, "retries": 0, "failed_chunks": 0,
        "final_size_bytes": destination.stat().st_size, "source_sha256": source_hash,
        "destination_sha256": destination_hash, "verified": source_hash == destination_hash == response.get("sha256"),
        "notes": "Waitress HTTP/1.1 reuse, " + ("raw" if raw else "multipart"),
        "destination_filename": destination.name,
        "_raw_samples": samples,
    }


def launch_receiver(work, profile):
    port = find_port()
    receive_dir = work / "receive"
    appdata = work / "appdata"
    receive_dir.mkdir(parents=True, exist_ok=True)
    appdata.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["AIRFLICK_DATA_DIR"] = str(appdata)
    environment["AIRFLICK_RECEIVE_DIR"] = str(receive_dir)
    environment["AIRFLICK_TRANSFER_PROFILE"] = profile
    process = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "benchmark_receiver.py"),
                                "--port", str(port), "--receive-dir", str(receive_dir)],
                               cwd=str(ROOT), env=environment, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, bufsize=1)
    line = process.stdout.readline()
    if not line:
        details = process.stderr.read()
        process.kill()
        raise RuntimeError(f"Loopback benchmark receiver did not start: {details}")
    ready = json.loads(line)
    return process, f"http://127.0.0.1:{port}", ready["device_token"], receive_dir, ready["chunk_size"], ready["pid"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=("auto", "multipart"), default="auto")
    parser.add_argument("--sizes", default=",".join(label for label, _ in SIZES))
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--profile", choices=("conservative", "fast"),
                        default=os.environ.get("AIRFLICK_TRANSFER_PROFILE", "conservative"))
    parser.add_argument("--work-dir", default=str(ROOT / "work" / "benchmark"))
    parser.add_argument("--results", default=str(ROOT / "benchmark_results.csv"))
    parser.add_argument("--samples", default=str(ROOT / "benchmark_samples.csv"))
    args = parser.parse_args()
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    environment = {"scenario": "loopback", "python": sys.version, "platform": platform.platform(),
                   "cpu_count": psutil.cpu_count(), "ram_total_bytes": psutil.virtual_memory().total,
                   "disk_free_bytes_at_start": psutil.disk_usage(str(work)).free,
                   "profile": args.profile, "decimal_units": True, "physical_networks_tested": False}
    results_path, samples_path = Path(args.results), Path(args.samples)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    samples_path.parent.mkdir(parents=True, exist_ok=True)
    environment["results_file"] = str(results_path)
    environment["samples_file"] = str(samples_path)
    (work / f"benchmark_environment-{args.profile}.json").write_text(json.dumps(environment, indent=2), encoding="utf-8")
    enabled = {label.strip() for label in args.sizes.split(",")}
    process, base_url, token, receive_dir, chunk_size, receiver_pid = launch_receiver(work, args.profile)
    environment["chunk_bytes"] = chunk_size
    (work / f"benchmark_environment-{args.profile}.json").write_text(json.dumps(environment, indent=2), encoding="utf-8")
    try:
        with results_path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=FIELDS)
            writer.writeheader()
            with samples_path.open("w", newline="", encoding="utf-8") as sample_file:
                sample_fields = ["label", "sample_index", "timestamp_utc", "receiver_rss_bytes",
                                 "receiver_cpu_percent", "receiver_cpu_seconds", "receiver_disk_read_bytes",
                                 "receiver_disk_write_bytes", "host_network_sent_bytes", "host_network_recv_bytes"]
                sample_writer = csv.DictWriter(sample_file, fieldnames=sample_fields)
                sample_writer.writeheader()
                process_handle = psutil.Process(receiver_pid)
                process_handle.cpu_percent(None)
                for label, size in SIZES:
                    if label not in enabled:
                        continue
                    if psutil.disk_usage(str(work)).free < 2 * size + 5_000_000_000:
                        print(f"SKIPPED {label}: insufficient free disk for source, destination, and headroom", flush=True)
                        continue
                    for trial in range(1, args.trials + 1):
                        current_label = f"{label}-{args.profile}-trial{trial}"
                        source = work / f"airflick-{label}-trial{trial}.bin"
                        print(f"Preparing {label} source by streaming writes", flush=True)
                        stream_file(source, size)
                        print(f"Transferring {label} over loopback HTTP", flush=True)
                        try:
                            result = run_trial(base_url, token, receive_dir, source, size, process_handle,
                                               chunk_size, args.profile, args.transport)
                        except KeyboardInterrupt:
                            writer.writerow({"scenario": "loopback", "label": current_label,
                                             "size_bytes": size, "chunk_bytes": chunk_size,
                                             "attempt_status": "INTERRUPTED", "notes": "Stopped before complete response and hash verification",
                                             "profile": args.profile})
                            output.flush()
                            raise
                        except Exception as error:
                            writer.writerow({"scenario": "loopback", "label": current_label,
                                             "size_bytes": size, "chunk_bytes": chunk_size,
                                             "attempt_status": "FAILED", "notes": type(error).__name__,
                                             "profile": args.profile})
                            output.flush()
                            raise
                        result["label"] = current_label
                        result["attempt_status"] = "COMPLETED_VERIFIED" if result["verified"] else "HASH_MISMATCH"
                        result.setdefault("notes", "")
                        writer.writerow({key: result[key] for key in FIELDS})
                        output.flush()
                        for index, sample in enumerate(result["_raw_samples"]):
                            sample_writer.writerow({"label": current_label, "sample_index": index,
                                                    "timestamp_utc": sample["timestamp_utc"],
                                                    "receiver_rss_bytes": sample["rss"],
                                                    "receiver_cpu_percent": sample["cpu_percent"],
                                                    "receiver_cpu_seconds": sample["cpu_seconds"],
                                                    "receiver_disk_read_bytes": sample["disk_read_bytes"],
                                                    "receiver_disk_write_bytes": sample["disk_write_bytes"],
                                                    "host_network_sent_bytes": sample["host_network_sent_bytes"],
                                                    "host_network_recv_bytes": sample["host_network_recv_bytes"]})
                        sample_file.flush()
                        print(json.dumps({key: value for key, value in result.items() if not key.startswith("_")}), flush=True)
                        if not result["verified"]:
                            raise RuntimeError("Receiver or saved file did not match the source SHA-256")
                        source.unlink(missing_ok=True)
                        (receive_dir / result["destination_filename"]).unlink(missing_ok=True)
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


if __name__ == "__main__":
    main()
