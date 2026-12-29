# Production readiness report

## Home Wi-Fi update on December 29, 2026

The updated suite passed 61 pytest tests and both Node suites. The Windows companion was launched offscreen with isolated receive paths and an isolated single-instance socket. The rendered name QR decoded correctly. LAN HTTP, mDNS discovery and an HTTP request by hostname succeeded on this PC. The served sender script ran under Node with simulated touch events and a worker adapter, transferring two files with matching SHA-256. An isolated Windows Startup folder test ran the generated VBS, verified the hidden companion and tray, and removed the startup entry. The existing installations remained running.

See [the benchmark report](BENCHMARK_REPORT.md) for the 100 MB Waitress comparison. A physical phone, a real sign-in after reboot, browser installation and a router DHCP change remain unverified.

## Earlier recovery verification on December 29, 2026

All **50 pytest tests passed**, including the 46 recovered tests and four new checks for port configuration, collision handling and QR sizing. Both Node suites passed. All 13 tracked Python files compiled. The JavaScript files, inline sender script, web manifest and PowerShell benchmark wrapper passed syntax checks. The earlier 100 MB benchmark runs in both profiles and the conservative 15 GB result remain historical loopback evidence.

The Windows batch file started the project Python environment from outside the checkout. With another checkout already listening on 5050, the companion selected 5051 and registered mDNS. Its rendered QR decoded in memory to the selected LAN address and the current per-user pairing credential. The test used Qt offscreen and separate receive and staging directories. The test runs exited through the companion's quit action, released the test port and left the original listener and startup entry unchanged.

The sender HTML, service worker, manifest and icon returned HTTP 200 and matched the files on disk over localhost, IPv4 loopback and the PC's own Wi-Fi address. Authenticated transfers of 65,537 bytes through `/api/upload_chunk` and 8,193 bytes through `/upload` matched the original SHA-256 on disk and in the receiver response. A temporary static copy of each synthetic payload was downloaded over HTTP, verified and removed. Received files remain private to the PC.

A separate Node integration check ran the served sender script with simulated touch events and an HTTP adapter against the live Wi-Fi address. Two consecutive flicks sent 10,979 bytes and 8,388,621 bytes in three chunks. Both files matched the source SHA-256 in the receiver response and on disk. The frontend suite also covers duplicate flicks, cancellation, delayed retries, stale reconnects and the retry limit.

In-app browser navigation timed out before rendering. An actual phone scan, browser gesture, external firewall traversal and a disconnected hotspot transfer remain unverified.

## Gate results

| Gate | Status | Evidence or limitation |
|---|---|---|
| Secure pairing and authenticated writes | **PASS (automated)** | 256-bit random local token, stable until explicit reset, persisted for the local browser origin, constant-time comparison, auth throttling, and tests for missing/wrong/valid tokens. This is a shared bearer credential, not per-device revocable pairing. |
| Path and destination safety | **PASS (automated)** | Filename/ID validation, private staging, symlink defense, atomic no-overwrite publication, collision tests. |
| Chunk and final integrity | **PASS (automated)** | Sequence/duplicate/size/hash checks and final SHA-256 verification. |
| Server restart recovery | **PASS (simulated)** | Checkpoint restore, tail truncation, chunk-zero retry, and final durable-chunk replay covered. Browser cursor persistence is still absent. |
| Crash after destination publish | **PASS (simulated regression test)** | Retrying after a simulated crash immediately after the hard link is created reuses the existing destination and produces no duplicate. |
| Power-loss durability | **NOT VERIFIED** | Process-loss simulations pass. Parent-directory fsync after atomic manifest replacement/destination publication is not implemented or tested; no power-loss claim is made. |
| Offline architecture | **PARTIAL** | Default path is local IPv4 on port 5050 and tunnel/Gist use is optional. No physical offline hotspot/router transfer was available. |
| Dynamic interface discovery | **PASS (source/unit)** | Usable IPv4 enumeration and route preference are tested with mocks. Firewall/client isolation behavior is unverified. |
| Existing URL/API/QR compatibility | **PASS (automated/source)** | Routes and port preserved; additive mDNS discovery fields, stale-state recovery, CSP reconnect permission and stable-hostname QR are covered in source/tests; exact handset scan not tested. Stale optional tunnel cache is not advertised as active local connectivity. |
| Pairing retention and network retry | **PASS (automated/source)** | Validated token persists in browser local storage for the local origin; mDNS/IP endpoint recovery and bounded chunk retry are implemented. Real phone storage, DHCP changes, and hotspot reconnection remain untested. |
| Memory boundedness | **MEASURED (loopback)** | Current peak receiver RSS was 44,007,424 B at 15 GB conservative; 5 GB peaks were 43,065,344 B conservative and 49,811,456 B fast. Process RSS on this host only. |
| 15 GB transfer | **PASS (current conservative mode, loopback only)** | 15,000,000,000 bytes completed in 455.102 s at 32.960 MB/s decimal (263.677 Mbps); matching SHA-256, 0 retries, 0 failed chunks, peak receiver RSS 44,007,424 B. Fast-mode 15 GB was not run. |
| Current chunk profiles | **PASS (loopback only)** | 100 MB, 1 GB, and 5 GB each verified in conservative 2 MiB and fast 8 MiB modes. Fast mode was faster at 100 MB/5 GB and slightly slower at 1 GB in these single trials. |
| LAN/mobile throughput | **NOT TESTED** | Android, iPhone, hotspot, and isolated-router hardware were unavailable. |
| Failure injection and recovery | **PARTIAL** | Automated protocol and publish failures pass; physical disconnections, sleep/wake, disk-full and permissions remain untested. |
| Windows packaging/startup/firewall | **PARTIAL** | Batch launch and shutdown passed on this PC. Clean installation, boot and firewall traversal still need testing. |
| Independent security review | **NOT TESTED** | No external penetration test or deployed-network scan was performed. |

## Reported phone transfer and benchmark evidence

The user reported approximately 129 MB transferred in about 60 seconds (about 2.15 MB/s decimal). This is a user observation, not an independently instrumented or repeatable benchmark. The earlier ~17 MB/s number was a historical loopback baseline, not the user's Wi-Fi measurement. The current receiver API advertises the fast profile and 8 MiB chunks, but the 129 MB phone transfer has not yet been repeated against this confirmed build; no phone throughput conclusion is made.

## Benchmark evidence

`benchmark_results.csv` contains historical baseline rows, current 100 MB/1 GB/5 GB single-trial profile comparisons, and a current 15 GB conservative trial. `benchmark_samples.csv` contains current raw per-sample observations; it is retained in the original benchmark workspace and excluded from Git. The harness streamed source-file creation, sampled receiver RSS/CPU/I/O, and compared source and destination SHA-256. Environment: Windows 11, Python 3.12.10, 12 logical CPUs, approximately 16.4 GB RAM; units are decimal. Loopback results must not be interpreted as Wi-Fi, hotspot, or phone performance.

The earlier 10 GB attempt was manually interrupted after 7,683,964,928 bytes had been staged and therefore is not a successful transfer result. It is retained as a failure/recovery receipt in the working benchmark artifacts, not presented as a pass.

## Verdict

**READY FOR CONTROLLED BETA**

The local receiver, authentication boundary, chunk integrity, collision safety, simulated server restart checkpoints, current conservative transfers through 15 GB, and current profile comparisons through 5 GB have automated/local evidence. The project is not eligible for an unqualified production-ready declaration because physical offline network paths, Android/iPhone compatibility, Windows firewall/packaging, browser refresh resume, fast-mode 15 GB, and real disconnect recovery remain unverified. A controlled beta should be limited to trusted private networks; pair from the current QR and reset the local token if revocation is needed.

## Exit criteria for production

1. Run the 15 GB fast profile if desired, then complete the seven requested physical Windows/Android/iPhone/router scenarios with internet disabled and archive raw timings, hashes, signal and adapter details.
2. Automate browser refresh, process restart, hotspot disconnect and resume using at least one Android and one iPhone.
3. Run clean-machine Windows packaging, startup, firewall-private-profile and disk-full/ACL tests.
4. Add durable browser transfer metadata or document and accept the current reselect-to-retry behavior as a product decision.
5. Review and rotate any historical credentials before publishing or distributing the repository.
