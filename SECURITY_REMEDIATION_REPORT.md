# Security remediation report

## Implemented and verified

- Replaced the committed eight-character device secret in the working checkout with a per-user 256-bit random credential; ignored local token files and removed the tracked token. The immutable repository history can still contain the old value, so rotate/revoke it at every external copy and consider a coordinated history rewrite if that value was ever active.
- Protected upload and cancellation endpoints with constant-time token comparison and bounded failed-pairing throttling. The 30-attempt limit is process-local and not a substitute for network firewall isolation.
- Added form shape, transfer ID, filename, size, sequence, chunk count, chunk hash, completed-session, active-session and concurrency validation. The receiver refuses oversized individual chunks before application processing and places a global request-body ceiling on the legacy multipart path.
- Kept per-chunk SHA-256 validation and final whole-file SHA-256 validation in conservative and negotiated fast transfers. Client-supplied chunk sizes are bounded to 2–16 MiB whole-MiB values; legacy requests without the additive size field remain subject to the prior 2 MiB request contract.
- Kept active staging handles open and limited transfer concurrency. Payload bytes are flushed/fsynced before an atomically replaced checkpoint manifest. First and final chunks always checkpoint, with periodic checkpoints between; with defaults, a crash can discard at most three acknowledged chunks (6 MiB conservative, 24 MiB fast), which must be resent. Restored chunks are rehashed before use, uncheckpointed tails are truncated, and final size/hash verification still precedes atomic no-overwrite publication.
- Made final hard-link publication idempotent across the crash window before completion-state recording: a retried final chunk reuses the already-published staging inode rather than creating a collision-suffixed copy. A dedicated simulated crash-window regression test passes.
- Fast profile is the current launcher/server default and advertises sequential 8 MiB chunks; set `AIRFLICK_TRANSFER_PROFILE=conservative` to use 2 MiB. The profile changes only preferred sequential chunk size; it does not weaken authentication, hashing, path/collision checks, finalization, or enable parallel writes.
- Stages under a restricted receiver directory, rejects a staging symlink, validates final size and SHA-256, and publishes by atomic same-volume hard-link without overwriting an existing destination. A collision receives a suffixed name. Disk errors remove staging without reporting completion.
- Restricts browser CORS preflight to the existing hosted sender plus HTTP origins on private IPs or `.local` hostnames, with methods/headers constrained; CSP permits the local HTTP reconnect probes and local same-origin requests remain supported. Adds no-store, nosniff, referrer, and CSP headers.
- Switched default WSGI serving to Waitress and made tunnel startup optional/off by default. Windows Firewall is not disabled or programmatically changed.
- Added regression tests for unauthenticated requests, invalid metadata, path manipulation, overwrite/collision behavior, corrupted chunks, restart manifest restoration, cancellation, throttling, oversized bodies, and CORS.

## Execution evidence

`python -m pytest -q --basetemp=work\pytest-after-fixes`: **46 passed**. `node tests\test_frontend_hash.js` passes SHA-256, size negotiation, persistent-pairing/reconnect guards, chunk geometry, and resume-hint checks; `node tests\test_service_worker.js` verifies the network-first app shell and that API/upload responses are never cached. The 100 MB, 1 GB, and 5 GB loopback transfers in each profile and current conservative 15 GB loopback transfer completed with matching source/destination SHA-256 and zero reported failed chunks. These checks do not establish production security, phone/browser behavior, or offline network compatibility.

## Remaining risks

- The local HTTP QR token is a bearer secret. A peer on an exposed/untrusted network could observe or relay requests; use a trusted private LAN and restrict firewall access. HTTPS is not configured for local URLs.
- The server binds IPv4 `0.0.0.0` so other devices can connect. Interface-specific binding is not implemented; use the Private-profile firewall restriction.
- mDNS rediscovery clears any previous advertisement before attempting a new registration, so unavailable interfaces do not leave stale availability state. The 256-bit local token remains stable until manually reset so browser/PWA storage does not silently expire. Per-device credentials, expiry, and revocation are not implemented; reset the local `device_token` while AirFlick is stopped to revoke every paired browser, then pair again. The token is a bearer secret and should only be exposed on a trusted private network.
- Rate limits and transfer ownership are tied to the single shared local pairing token and per-process state. Authenticated server-session restart recovery has been added but browser state is not persisted for automatic refresh/restart resume.
- The token formerly committed to history remains in historical Git objects. This checkout does not rewrite repository history or revoke external copies.
- Power-loss durability is unverified: payload and manifest files are fsynced, but their parent directory entry is not explicitly fsynced after atomic replacement/publication. Recovery tests simulate process-state loss, not storage power loss.
- No independent security assessment, Windows Firewall integration test, disk-full/permission-denial integration test, external network scan, or mobile penetration test was performed.
- Cloudflare/Gist behavior is optional remote-transfer surface. External HTTPS data is not part of local file transfer; credentials and URLs stored in historical artifacts must be separately reviewed before enabling remote mode.
