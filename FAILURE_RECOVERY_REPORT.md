# Failure and recovery report

Recovery checks cover the server durability and browser retry changes in the current checkout. Validation: **50 pytest tests passed**, and both frontend Node checks passed. The service worker uses a cached local app shell only when navigation cannot reach the receiver; transfer and API requests are always sent to the network.

## Automated failure matrix

| Scenario | Result | Evidence / behavior |
|---|---|---|
| Missing or invalid pairing token | **PASSED** | Write and cancel routes return 401; failed attempts are bounded at 30 per source address per minute. |
| Invalid transfer ID, filename, size, chunk count/index/hash | **PASSED** | Validation rejects malformed metadata before staging or publication. |
| Out-of-order chunk | **PASSED** | Receiver returns 409 and does not append the chunk. |
| Exact duplicate chunk | **PASSED** | Idempotent 200 response; conflicting duplicate returns 409. |
| Corrupted staged bytes before final chunk | **PASSED** | Final SHA-256 mismatch returns 400 and removes the staging directory; no destination is published. |
| Incorrect final size | **PASSED** | Finalization refuses a received-size mismatch. |
| Existing destination filename | **PASSED** | Atomic collision-free name selection preserves the existing file. |
| Concurrent same transfer ID | **PASSED** | Per-transfer serialization prevents duplicate finalization and data corruption. |
| More than four active transfers | **PASSED** | New upload is rejected with 429; active sessions can be cancelled. |
| Cancellation of another/invalid session | **PASSED** | Transfer ID validation and owned staging lookup prevent arbitrary path removal. |
| Receiver process state lost/restarted | **PASSED (simulated state loss)** | Durable `session.json` is restored and each restored staged chunk is rehashed; the browser may safely retry chunk zero or rewind from a server-reported expected index. A real Windows process restart was not exercised. |
| Final chunk durable, process stops before publication | **PASSED (simulated)** | Retrying the same final chunk completes verification/publication without appending duplicate bytes. |
| Process stops after hard-link publication but before completion record/cleanup | **PASSED (simulated regression test)** | Retry re-verifies the staged bytes, identifies the existing destination as the same file, and completes with one published file rather than creating a collision copy. |
| Crash after uncheckpointed accepted chunks | **PASSED (simulated)** | Bytes beyond the latest durable prefix are truncated and requested again; tests assert the manifest and recovered payload boundaries. |
| Repeated chunk-size checkpoint cost | **PASSED (instrumented unit test)** | With a four-chunk interval, the first chunk checkpoints immediately and the next two do not add repeated fsync calls; the fourth checkpoints again. |
| Expired interrupted transfer | **PASSED** | Idle session is removed and resume is rejected with 409. |
| Disk publish failure | **PASSED** | Returns 507, removes staging, and leaves no destination artifact. |
| Staging directory symlink | **PASSED** | Symlink staging root is rejected. |
| Oversized chunk request | **PASSED** | Request-size guard returns 413 before transfer processing. |
| Malformed cancellation body | **PASSED** | Non-object JSON is rejected with 400. |
| Client browser refresh during transfer | **NOT TESTED** | Browser state is in-memory; automatic reattachment after refresh is not implemented. |
| Application restart with a live browser tab | **NOT TESTED** | Server manifest recovery is tested in-process; a real Windows process restart and browser retry were not run. |
| Wi-Fi/hotspot disconnect at 10/50/90% | **NOT TESTED** | Physical network hardware was unavailable. |
| Device sleep/wake, interface switch, DHCP/IP change | **NOT TESTED** | Requires a real Windows adapter and phone/router. |
| Disk full and Windows permission denial | **UNIT-SIMULATED** | Publish error path is covered with an injected `OSError`; no real full-volume or ACL test was run. |
| Android/iPhone multi-file browser workflow | **NOT TESTED** | No physical Android/iPhone was available. |

## Recovery boundary

The receiver writes a private append-only payload and checkpoints the durable prefix to an atomically replaced manifest. The first and final chunks always checkpoint; default interval is four, clamped from one to eight. A restart can recover only the durable prefix and discards uncheckpointed trailing bytes. At the default interval, at most three acknowledged chunks need retransmission: 6 MiB for conservative 2 MiB chunks or 24 MiB for fast 8 MiB chunks. Every restored prefix is rehashed, and publication still waits for final file verification. If the destination hard link was already created before a crash, retry reuses that same artifact. The browser can rewind while the tab and file handle survive. A browser refresh, phone sleep, or phone restart loses the transfer cursor/file handle, so automatic browser-level resume remains unsupported.

Durability evidence is limited to process-state-loss simulation. The manifest and payload are flushed/fsynced, but the parent directory entry is not explicitly fsynced after manifest replacement or destination publication. Sudden power-loss durability across all filesystems is not verified.

No corrupted or size-incomplete file is reported as completed by the tested server paths. Physical network fault injection, browser automation on mobile, Windows ACL/disk-full behavior, and real multi-device resume remain release gates.
