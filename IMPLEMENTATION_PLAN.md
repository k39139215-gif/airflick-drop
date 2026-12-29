# AirFlick Drop implementation plan

**Goal:** Harden the existing local receiver and improve transfer throughput while preserving its port, URLs, endpoints, QR workflow, and visible product design.

**Architecture:** Keep Flask and the existing HTTP API surface. Add a private pairing credential provisioned through the existing local QR, an authenticated and validated chunk session, safe collision-free atomic file finalization, ranked local IPv4 discovery, and deterministic local-only test/benchmark tooling. Keep the optional remote tunnel outside the offline path.

**Global constraints:** Preserve port `5050`, current routes and response fields where practical, local QR use, Bump-to-Top behavior, and the existing UI. Do not claim device/offline/15 GB performance without physical or integrity evidence. Do not introduce a required cloud dependency.

**Execution status:** P0 and P1 hardening and protocol work are implemented with local/automated evidence, including stable local pairing, mDNS-preferred QR discovery, bounded endpoint recovery, removal of stale tunnel-cache diagnostics, CSP permission for local reconnect probes, and clearing stale mDNS state after discovery failure. P2 negotiation, periodic checkpoints, the Python loopback benchmark harness, a safe-default Windows PowerShell wrapper, and a conservative 15 GB integrity run are complete. The wrapper defaults to a 100 MB conservative loopback trial and writes outputs under a new ignored work/benchmarks/ directory. Larger runs must be explicitly selected. Physical Wi-Fi/hotspot testing, the fast-profile 15 GB trial, browser refresh resume, and storage power-loss durability remain unverified.

## Priority tasks

### P0 — Audit baseline and pairing boundary

**Files:** `AUDIT_REPORT.md`, `server.py`, `.gitignore`, remove tracked `.device_token`, `main_window.py`, `web/index.html`, `tests/test_server.py`.

- Generate a 256-bit token under per-user application data, rotate any old project-local credential, and test entropy/path/exclusion behavior.
- Put the token in the existing QR URL fragment/query, read and remove it promptly in the local page, retain it for authenticated requests, and preserve route/port/UI.
- Require auth for `/upload`, `/api/upload_chunk`, and `/api/upload_cancel`; use constant-time comparison and narrow CORS.
- Test missing, malformed, wrong, and valid credentials, local same-origin behavior, and approved hosted origin behavior.

### P0 — Safe chunk protocol and filesystem boundary

**Files:** `server.py`, `tests/test_server.py`.

- Validate transfer ID, filename, chunk index/count, expected file size, chunk size/digest, and authenticated owner.
- Serialize writes per transfer; reject gaps and conflicting duplicates; accept exact retries idempotently; cap active sessions/chunks and request size.
- Write private temporary files only under the dedicated temp root, verify complete size and chunk hashes, and never delete or replace a pre-existing destination.
- Finalize atomically to a collision-free name; retain response compatibility (`status`, `filename`, `count`, `bumped`, `files`).
- Exercise invalid IDs, traversal, missing/duplicate/corrupt/out-of-order chunks, collisions, concurrent calls, cancellation, and temp cleanup.

### P1 — Local discovery and browser workflow

**Files:** `server.py`, `main_window.py`, `web/index.html`, `web/sw.js`, `tests/test_server.py`.

- Enumerate usable IPv4 candidates with route-selected ordering; never display loopback as a phone URL. Keep port and URL pattern.
- Transfer every selected file sequentially, track per-file/aggregate progress, validate JSON completion, and show failure instead of false success.
- Verify local mode avoids external endpoint discovery; bump service-worker cache version without changing branding/layout.
- Test discovery ranking with mocked multi-adapter addresses and test multi-file endpoint behavior.

### P2 — Negotiated chunk sizing, durability checkpoints, and repeatable evidence

**Files:** `scripts/benchmark.py`, `scripts/benchmark_receiver.py`, `tests/test_server.py`, `tests/test_frontend_hash.js`, `benchmark_results.csv`, `benchmark_samples.csv`, `BENCHMARK_REPORT.md`.

- Preserve legacy 2 MiB clients; advertise configurable 8 MiB fast-LAN chunks through the existing diagnostics route and allow bounded 2–16 MiB negotiated uploads.
- Keep one sequential client request in flight. Keep staging handles open, fsync payload plus manifest on the first chunk, every configurable checkpoint interval, and before final verification/publication.
- On restart, validate all manifested chunks, truncate any uncheckpointed suffix, and allow the browser's existing retry to rewind to the server's durable index. Default crash window is at most three acknowledged chunks (6 MiB conservative, 24 MiB fast); final publication always waits on a complete durable checkpoint and both chunk and final-file SHA-256 validation.
- Create deterministic real files incrementally, measure wall time, RSS/CPU/disk counters, and compare source/destination SHA-256 for conservative and fast-LAN at 100 MB, 1 GB, and 5 GB.
- A current conservative 15 GB loopback run completed with a matching SHA-256. Fast 15 GB remains untested. Mode comparison at 100 MB, 1 GB, and 5 GB is single-trial loopback data; never use it as LAN/hotspot evidence.
- Record unavailable devices/scenarios honestly and preserve raw CSV rows.

### P3 — Operations and final gate

**Files:** `SECURITY_REMEDIATION_REPORT.md`, `FAILURE_RECOVERY_REPORT.md`, `COMPATIBILITY_REPORT.md`, `PRODUCTION_READINESS_REPORT.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/TROUBLESHOOTING.md`.

- Document tests, failure injection, platform boundaries, firewall guidance, launch commands, exact phone-to-laptop offline steps, and compatibility comparison.
- Mark untested physical-network conditions as not tested and give a verdict below “production ready” while P0/P1 or device/15 GB checks remain unverified.

## Self-review

- Routes and port are explicitly preserved; protocol behavior is tightened behind the same endpoints.
- Security, data-loss, offline bootstrap, multi-file, discovery, temp cleanup, and large-file measurement requirements each have an owning implementation or reporting task.
- Browser refresh/server restart resume and live hotspot/device validation remain explicit evidence gates; this plan does not treat session retry or a passing build as proof of those requirements.
