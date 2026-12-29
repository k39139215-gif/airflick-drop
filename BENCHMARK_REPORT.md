# AirFlick Drop benchmark report

## Scope and method

The current harness, `scripts/benchmark.py`, creates deterministic source files with streamed writes, transfers sequential multipart chunks to an isolated loopback receiver, samples receiver RSS/CPU and process/host I/O counters, then compares source/destination SHA-256 and final size. Loopback is not a LAN, hotspot, or mobile-device result. Units are decimal: MB/s = bytes / elapsed seconds / 1,000,000; Mbps = MB/s × 8. There was one trial per profile/size on Windows 11 (`10.0.26300`), Python 3.12.10, 12 logical CPUs, 16,396,124,160 bytes RAM. It is a measured comparison, not a repeated statistical benchmark.

The conservative and fast rows below were run with the same current harness. Conservative uses 2 MiB chunks; fast advertises 8 MiB. Uploads remain sequential. Raw rows are in `benchmark_results.csv`; 5,792 receiver sample rows are in `benchmark_samples.csv`; per-profile environment snapshots are under `work/benchmark-conservative`, `work/benchmark-fast`, and `work/benchmark-current-15gb`.

On Windows, scripts/benchmark.ps1 defaults to a conservative 100 MB loopback trial and creates a new timestamped output directory under ignored work/benchmarks/. Larger sizes and the fast profile require explicit selection. Results and raw samples from wrapper smoke tests are kept outside the checked-in CSVs. Metric headers use full unit names so PowerShell's case-insensitive CSV importer treats every column as distinct.

## Current implementation measurements

| Size | Mode / chunk | Duration | Avg MB/s | Mbps | Peak / min chunk MB/s | Peak RSS | CPU seconds | Process disk read / write | Retries / failed chunks | Final bytes | SHA-256 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB | conservative / 2 MiB | 1.865 s | 53.606 | 428.847 | 126.061 / 9.180 | 42,545,152 B | 0.953 | 200,000,000 / 200,025,487 B | 0 / 0 | 100,000,000 | matched |
| 100 MB | fast / 8 MiB | 1.383 s | 72.326 | 578.609 | 124.010 / 36.109 | 49,508,352 B | 0.781 | 200,000,000 / 200,002,718 B | 0 / 0 | 100,000,000 | matched |
| 1 GB | conservative / 2 MiB | 19.408 s | 51.526 | 412.209 | 127.529 / 0.988 | 42,643,456 B | 11.547 | 2,000,000,000 / 2,002,136,487 B | 0 / 0 | 1,000,000,000 | matched |
| 1 GB | fast / 8 MiB | 20.379 s | 49.069 | 392.555 | 139.193 / 1.224 | 49,590,272 B | 7.656 | 2,000,000,000 / 2,000,141,076 B | 0 / 0 | 1,000,000,000 | matched |
| 5 GB | conservative / 2 MiB | 122.660 s | 40.763 | 326.105 | 118.725 / 0.065 | 43,065,344 B | 58.266 | 9,999,610,368 / 10,052,053,559 B | 0 / 0 | 5,000,000,000 | matched |
| 5 GB | fast / 8 MiB | 97.740 s | 51.156 | 409.248 | 130.843 / 0.065 | 49,811,456 B | 38.391 | 9,999,610,368 / 10,002,937,679 B | 0 / 0 | 5,000,000,000 | matched |

Every row's source and destination SHA-256 matched. For these single loopback trials, fast mode was faster at 100 MB and 5 GB and slower at 1 GB; this does not establish a consistent multiplier or predict LAN/hotspot throughput. The higher peak RSS in fast mode is consistent with its larger request buffer and remains bounded by request/chunk sizing in these measurements.

## 15 GB and before/after reference

The current conservative-profile 15 GB loopback run completed **15,000,000,000 bytes** in **455.102 seconds**, averaging **32.960 MB/s** (263.677 Mbps decimal). Source and destination SHA-256 both equal `45e033e8245fb7d70942837c801f608b75824ddc54b534b070da145b56e5320e`; retries and failed chunks were both zero. The receiver peak RSS was 44,007,424 B and post-transfer RSS 39,845,888 B; receiver CPU time 189.062 s; measured process disk read/write counters were 30,000,000,000 / 30,472,515,611 B. `benchmark_results.csv` contains the raw result and `benchmark_samples.csv` its 3,668 per-sample rows. Environment snapshot is `work/benchmark-current-15gb/benchmark_environment-conservative.json`.

Historical 2 MiB baseline rows: 100 MB 1.962 s / 50.970 MB/s; 1 GB 30.595 s / 32.685 MB/s; 5 GB 296.125 s / 16.885 MB/s; 15 GB 855.971 s / 17.524 MB/s. The same-size 15 GB loopback run improved in elapsed time on this host, but these are single trials; background variance and other code changes prevent attributing the difference solely to chunking. The earlier 10 GB attempt stopped after 7,683,964,928 bytes staged and remains a failure, not a pass.

## Network and device scenario status

| Scenario | Status |
|---|---|
| Windows laptop ↔ Android over mobile hotspot | NOT TESTED — physical device required |
| Android hotspot → Windows laptop | NOT TESTED — physical device required |
| Windows hotspot → Android | NOT TESTED — physical device required |
| Windows laptop ↔ iPhone | NOT TESTED — physical device required |
| iPhone hotspot → Windows laptop | NOT TESTED — physical device required |
| Laptop ↔ isolated Wi-Fi router without internet | NOT TESTED — physical network required |
| Laptop ↔ Android over isolated router | NOT TESTED — physical device and network required |
| Cloudflare/tunnel | NOT BENCHMARKED — optional internet mode excluded |
| Loopback | TESTED — current 100 MB, 1 GB, 5 GB profiles and current conservative 15 GB; fast 15 GB not run |

Peak/minimum throughput is per-request chunk rate, not a NIC link-speed measurement. Disk I/O and network byte counts are OS process/host counters; they do not isolate physical storage throughput or provide a reliable loopback utilization percentage. RSS is the receiving process on this host, not total system RAM or browser/phone memory. No phone, offline LAN, thermal, signal-quality, or background-traffic measurements were available. Do not infer hotspot/mobile performance from these results.
