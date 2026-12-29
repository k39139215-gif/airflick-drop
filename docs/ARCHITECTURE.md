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
   - Automated registration on user machine startup (Windows `shell:startup`, macOS LaunchAgent, Linux desktop entry).

## Current evidence boundary

The default receiver uses Waitress on port `5050`, bound to IPv4 interfaces so another LAN client can connect. Restrict Windows Defender Firewall to trusted Private networks. The QR contains a 256-bit local token in the URL fragment, which browsers do not send to the server. After the first scan, the mobile page retains the credential in localStorage and uses the saved local endpoint/mDNS candidate when an installed home-screen shortcut is reopened; pairing remains bound to that browser origin. The hosted static page can query the public Gist for optional tunnel discovery; scanning the local QR stays on the local path. LAN/hotspot routes, offline operation, and mobile browser behavior require physical-device tests; loopback results do not validate those scenarios.
