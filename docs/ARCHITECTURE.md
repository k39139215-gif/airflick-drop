# AirFlick Drop Architecture

## System Overview

AirFlick Drop provides high-velocity, cross-platform file transfers between mobile devices (iOS Safari, Android Chrome) and desktop computers (Windows, macOS, Linux).

```
   [Mobile Phone] (Browser)
          │
          ├── (Optional remote mode) ──> Cloudflare Edge ──> [0.0.0.0:5050 Laptop Waitress]
          │
          └── (Primary offline mode) ──> [Detected local IPv4:5050 Laptop Waitress]
                                                                                 │
                                                                         [Desktop Target]
                                                                      (Silent bump-to-top)
```

## Key Modules

1. **`server.py`**:
   - Authenticated sequential chunk receiver; old clients retain 2 MiB chunks while `/api/tunnel_info` advertises the selected conservative/fast preference (2 MiB or configurable 2–16 MiB, default fast 8 MiB). Bounded sessions, per-chunk/final SHA-256 verification, collision-free atomic publication and disk-backed restart manifests remain in place. No parallel client uploads are enabled.
   - Active staging files remain open. The receiver checkpoints after the first chunk, each configured interval, and the final chunk. The default checkpoint interval is four chunks, so up to three already-acknowledged chunks may need retransmission after a crash; final bytes are fsynced before verification and publication.
   - Non-blocking `os.utime()` timestamp bump to bring transferred files to the top of desktop view.
   - `/api/tunnel_info` synchronization endpoint.

2. **`tunnel.py`**:
   - Manages optional `cloudflared`; the binary must be installed separately or already present. Startup and tests never download it automatically; Gist endpoint sync is opt-in via `AIRFLICK_GIST_SYNC=true`.
   - Spawns silent background tunnel process with `CREATE_NO_WINDOW`.
   - Extracts live HTTPS domain via regex and triggers callback.

3. **`main_window.py`**:
   - PyQt6 desktop companion.
   - Local LAN and QR mode is the default. Tunnel support remains optional and is not part of local transfers.
   - Single-instance IPC socket lock (`QLocalServer`). Before binding port `5050`, the GUI probes the existing `/api/tunnel_info` shape and only replaces an identifiable AirFlick Python listener when it is stale; other checkouts and unrelated port owners keep running. The companion chooses a free port and uses that port in the QR, advertised service and diagnostics.
   - Native system tray integration (`QSystemTrayIcon`).

4. **`autostart.py`**:
   - Opt-in registration at sign-in. On Windows, a checkout-specific Startup script runs the current interpreter’s `pythonw.exe` with `--startup`. The checkbox recognizes and can remove an older script belonging to this checkout. It leaves other installations alone.

## Local connection and upload negotiation

The default QR uses the computer’s mDNS name when registration succeeds, including on an alternate port. The IP QR remains selectable. The receiver refreshes the advertisement when interfaces change and retries failed registration after 30 seconds. The phone retains its pairing per origin and removes the QR fragment from the address bar. Discovery uses credential-free requests, rejects redirects and compares a public receiver identifier derived from the random token before switching local destinations. This identifies accidental address reuse. It does not authenticate a network peer against an active attacker. Plain HTTP still requires trusted Wi-Fi.

A positive `raw_chunks` capability selects an octet-stream body and a bounded, URL-encoded JSON metadata header named `X-AirFlick-Meta` on the existing upload route. Legacy senders can still post multipart data. Both paths share ordering, retry, size and checksum checks and the same checkpoint and publication logic. Waitress reads up to 256 KiB per receive call and retains its disk spool threshold. The receiver buffers one bounded chunk per active request. The sender uses WebCrypto when available or hashes large chunks in a worker, retaining digests for the current and following chunks.

## Current evidence boundary

The default receiver uses Waitress on port `5050`, bound to IPv4 interfaces so another LAN client can connect. Restrict Windows Defender Firewall to trusted Private networks. The QR contains a 256-bit local token in the URL fragment, which browsers do not send to the server. After the first scan, the mobile page retains the credential in localStorage and uses the saved local endpoint/mDNS candidate when an installed home-screen shortcut is reopened; pairing remains bound to that browser origin. The hosted static page can query the public Gist for optional tunnel discovery; scanning the local QR stays on the local path. LAN/hotspot routes, offline operation, and mobile browser behavior require physical-device tests; loopback results do not validate those scenarios.
