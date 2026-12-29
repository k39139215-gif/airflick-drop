# AirFlick Drop benchmark report

## Home Wi-Fi tuning on December 29, 2026

The median increased from **63.236 to 113.080 MB/s** (+78.82%) on Windows loopback. The table lists decimal MB/s in run order within each group. Each run transferred 100,000,000 bytes on one HTTP/1.1 connection with 8 MiB chunks. All ten source, server and saved-file SHA-256 values matched. No chunk failed or needed a retry.

| Receiver | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 | Median MB/s |
|---|---:|---:|---:|---:|---:|---:|
| Main at `dca9222`, multipart | 51.913 | 64.509 | 64.886 | 63.236 | 58.876 | 63.236 |
| Updated, binary | 113.080 | 105.852 | 113.785 | 113.719 | 109.987 | 113.080 |

Both builds used the updated benchmark driver, Python 3.12.10, Waitress 3.0.2 and a fresh receiver for each run. Five pairs alternated which build ran first. The timer includes reading the prepared file, client chunk hashing, HTTP uploads, server checkpoints, final readback and publication. It excludes discovery, setup and independent verification after the final response. These results measure the Python client and receiver on one PC. They cannot predict phone throughput, radio quality or browser performance.

### What changed

- Median receiver process writes fell from 300,015,812 to 200,002,718 bytes per 100 MB file. Binary chunks avoid the extra multipart staging copy. Waitress still spools large requests. Process I/O counters measure writes requested by software, not physical drive traffic. Median receiver CPU time fell from 1.234 to 0.656 seconds.
- Waitress now reads up to 256 KiB per socket call instead of 8 KiB. Its 512 KiB spool threshold and 600-second channel timeout remain unchanged. The driver verifies socket reuse. The Windows TCP buffer policy stays at its OS default.
- Three exploratory trials per binary chunk size produced medians of 48.575, 107.717 and 52.466 MB/s at 4, 8 and 16 MiB respectively. Results varied across trials. The default stays at 8 MiB. Updated multipart at 8 MiB reached 85.940 MB/s in the exploratory comparison.
- The transfer already synced the first, every fourth and final chunk. We removed an extra flush and redundant seek between checkpoints. The same durability schedule, validated rewind, retry budget and final on-disk hash remain. Parallel writes would break the receiver’s ordered recovery protocol. The sender instead hashes one chunk ahead, reuses hashes on retry and throttles progress updates to 10 Hz. Retry sleeps only affect failed requests.
- A separate Node timing of the plain HTTP JavaScript SHA-256 fallback over twelve 8 MiB blocks took 3.627 seconds before and 1.167 seconds after changing to typed arrays and indexed reads. This single diagnostic excludes network time and is separate from the table.

### Reproduce

Run `./scripts/benchmark.ps1 -Profile fast -Sizes 100MB -Trials 5` from the project directory. For the baseline, use the same two Python benchmark scripts with `server.py` and `tunnel.py` from `dca9222`, which do not advertise binary support. To match the table’s cold starts, use one trial per invocation and alternate the starting build by pair. The optional Python flag `--transport multipart` tests compatibility on the new server.

## Historical benchmark method

The older measurements below used a Werkzeug loopback receiver, multipart requests and one trial per size and profile. The original rows are in `benchmark_results.csv`. They are separate from the Waitress comparison above.

On Windows, scripts/benchmark.ps1 defaults to a conservative 100 MB loopback trial and creates a new timestamped output directory under ignored work/benchmarks/. Larger sizes and the fast profile require explicit selection. Results and raw samples from wrapper smoke tests are kept outside the checked-in CSVs. Metric headers use full unit names so PowerShell's case-insensitive CSV importer treats every column as distinct.

## Historical implementation measurements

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
