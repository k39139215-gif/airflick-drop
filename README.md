# ⚡ AirFlick Drop

<p align="center">
  <a href="https://github.com/k39139215-gif/airflick-drop/stargazers"><img src="https://img.shields.io/github/stars/k39139215-gif/airflick-drop?style=for-the-badge&color=6366f1" alt="Stars Badge"/></a>
  <a href="https://github.com/k39139215-gif/airflick-drop/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-emerald?style=for-the-badge" alt="MIT License"/></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/Python-3.11%2B-blue?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+"/></a>
  <a href="https://k39139215-gif.github.io/airflick-drop/"><img src="https://img.shields.io/badge/Live%20Web%20App-PWA%20Ready-violet?style=for-the-badge&logo=pwa" alt="Live Web App"/></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Android%20%7C%20iOS%20%7C%20macOS-amber?style=for-the-badge" alt="Platforms Supported"/>
</p>

> **A local-network file sender for Windows with Android and iOS browser clients as targets.**
> Transfer selected files from a mobile browser to your Windows laptop over the same Wi-Fi or hotspot network. The receiver streams chunks to disk and verifies the final SHA-256. A current-revision 15,000,000,000-byte loopback transfer was completed and hash-verified; physical phone/hotspot compatibility remains unvalidated.

<p align="center">
  <a href="https://k39139215-gif.github.io/airflick-drop/">
    <strong>🌐 Open Live Web App (Permanent Domain)</strong>
  </a>
</p>

---

## 🌟 The Cross-Ecosystem Breakdown

Apple AirDrop is brilliant inside the Apple walled garden, but completely breaks down across platforms:
- ❌ **iPhone ➔ Windows**: AirDrop does not exist on Windows. Users resort to slow cables, WhatsApp compression, or emailing files to themselves.
- ❌ **Android ➔ Mac**: Quick Share doesn't work on macOS.
- ❌ **Snapdrop / WebRTC Clones**: Disconnect constantly when networks switch, freeze on files over 500 MB, and require both devices on the exact same router.

**AirFlick Drop fixes all of them permanently:**
- 📱 **Send from ANY Phone**: iPhone (Safari), iPad, Android (Chrome, Samsung Internet) — **Zero apps to install**!
- 💻 **Receive on Windows**: Desktop companion with optional tray startup at sign-in, auto-detecting Wi-Fi/Hotspot transitions, and Desktop Bump-to-Top sorting.
- 🌐 **Local first**: The Windows companion starts in local network mode. The optional Cloudflare tunnel is a separate internet-based mode.

---

## 📊 Feature Comparison: Why AirFlick Drop?

| Feature | AirFlick Drop ⚡ | Apple AirDrop 🍎 | Samsung / Google Quick Share 📱 | Snapdrop / ShareDrop 🌐 |
| :--- | :---: | :---: | :---: | :---: |
| **Windows 10/11 Support** | ✅ **Native Companion** | ❌ No | ⚠️ Windows App Only | ⚠️ Browser Only |
| **iPhone ➔ Windows** | ✅ **Native Zero-Lag** | ❌ Impossible | ❌ Impossible | ⚠️ Drops connections |
| **Android ➔ Windows** | ✅ **Instant** | ❌ Impossible | ⚠️ Same account needed | ⚠️ WebRTC freezes |
| **Mobile App Install** | ❌ **Zero (PWA Web)** | ⚠️ Built-in iOS only | ⚠️ Android only | ❌ Zero |
| **Max File Size** | 15 GiB limit, 15 GB verified over loopback | ⚠️ ~4 GB practical | ⚠️ 3 GB limit | ❌ Crashes >500 MB |
| **Different Networks (5G)**| ✅ **Full 5G Support** | ❌ Same Wi-Fi only | ❌ Same Wi-Fi only | ❌ Same Wi-Fi only |
| **100% Offline (No Internet)**| Local Wi-Fi/hotspot path implemented; physical validation pending | ✅ Ad-hoc Wi-Fi | ⚠️ Needs Bluetooth handshake | ❌ Needs signaling server |
| **Desktop Auto-Sort** | ✅ **Smart Bump-to-Top** | ❌ Dumps into Downloads | ❌ Dumps into Downloads | ❌ Dumps into Downloads |
| **Device Pairing & Privacy** | 🛡️ **Cryptographic Token** | ⚠️ Broadcasts to contacts | ⚠️ Account required | ❌ Public / Unsecured |

---

## 🚀 Key Features

* **📱 Flick-to-Screen Gestures**: Drag the file card and flick upward toward your computer screen with real-time 3D tilt perspective, Web Audio synthesized whoosh effects, and physical haptic feedback.
* **📦 Chunked file streaming**: Uses sequential, authenticated chunks and disk-backed staging. The launcher and server default to fast mode with 8 MiB chunks; conservative 2 MiB mode remains available for unreliable networks. The configured size cap is 15 GiB; a conservative-profile loopback transfer of 15,000,000,000 bytes passed SHA-256 verification, while physical device-to-device validation remains pending. See `BENCHMARK_REPORT.md` for measured profile comparisons.
* **⏸ Pause, Resume & Cancel**: Real-time Transfer HUD with live MB/s speed, progress bar, `⏸ Pause` / `▶ Resume`, and `✕ Cancel` (with automatic partial file cleanup).
* **🚀 Smart Bump-to-Top on Desktop**: When a file lands on Desktop, AirFlick silently refreshes its timestamp to the current second so it immediately appears at the top of your Desktop grid.
* **🛡️ Paired uploads**: Server only accepts uploads; it contains **zero file-browsing or download endpoints**. Unpaired strangers are rejected with `401 Unauthorized`.
* **🔄 Local-first connectivity**: The desktop interface shows a local IPv4 URL and QR code. Optional Cloudflare tunneling is separate and requires internet connectivity.
* **Tray startup** is optional. Select **Start AirFlick in the tray when I sign in** to enable it. Clear it to remove this installation’s startup entry.

---

## 🛠️ Architecture

```
airflick-drop/
├── main_window.py      # PyQt6 desktop GUI (QR code, network change listener, tray)
├── server.py           # Flask HTTP chunked streaming server (CORS + Token auth)
├── tunnel.py           # Cloudflare Tunnel manager with auto-sync to cloud Gist
├── autostart.py        # Opt-in Windows Startup registration
├── web/                # Mobile client PWA web app (served via GitHub Pages)
│   ├── index.html      # Mobile UI with 3D flick physics & full-fit preview
│   ├── manifest.json   # PWA manifest with native AirFlick icon
│   ├── sw.js           # Offline service worker cache
│   └── icon.png        # 512x512 app icon
├── tests/              # Automated unit test suite (pytest)
│   ├── test_server.py  # Server endpoint tests
│   └── test_tunnel.py  # Tunnel binary and health tests
├── docs/               # System documentation
│   ├── ARCHITECTURE.md # Network topology & data flow
│   └── TROUBLESHOOTING.md # Comprehensive troubleshooting guide
└── scripts/
    └── doctor.py       # Automated diagnostic health-check CLI tool
```

---

## 🚀 Quickstart

### 1. Prerequisites
* Python 3.11+
* Windows 10/11, macOS, or Linux
* Any modern mobile browser (iOS Safari, Android Chrome, Samsung Internet)

### 2. Installation
```bash
git clone https://github.com/k39139215-gif/airflick-drop.git
cd airflick-drop
```

### 3. Run AirFlick
On Windows, double-click `Start_AirFlick.bat` in the project folder. The launcher uses the project's `.venv` and installs missing dependencies there on first use. Keep internet access available for that setup. A pre-existing startup entry for a different checkout is left in place.

The companion tries port `5050` by default. If another checkout or application owns the port, the companion selects an available alternative. Use the address in the new window. To request a different port, set `$env:AIRFLICK_PORT = '5051'` in PowerShell and run `.\Start_AirFlick.bat` from the project directory.

For a manual launch, install dependencies with `python -m pip install -r requirements.txt` and run `python main_window.py` in the same environment.

### 4. Connect Phone

1. Connect the phone and PC to the same trusted Wi-Fi or hotspot.
2. Scan the QR with the **.local** address in the current companion window. Open it in your regular browser and wait for **Pairing saved**. The plain IP address alone cannot pair a new browser.
3. Choose a file, flick up and wait for confirmation. Click **Open Desktop** in the companion to see the received file. AirFlick saves to `%USERPROFILE%\Desktop` by default. Windows may show a different Desktop if OneDrive redirects it.

### Save a home Wi-Fi shortcut

Tap **Add to Home Screen** on the paired page. Accept the browser prompt if available. Otherwise use Chrome’s **⋮ → Add to Home screen** on Android or Safari’s **Share → Add to Home Screen** on iPhone. If Safari offers **Open as Web App**, turn it off to reuse Safari’s storage. A bookmark in the same browser also works. Plain HTTP on a home network may only support a shortcut or bookmark. A standalone app can have separate site storage.

Keep the PC receiver running, or select **Start AirFlick in the tray when I sign in**. Closing the window leaves the receiver in the tray. Choosing **Quit AirFlick** stops it. Clearing the checkbox removes startup for this checkout. If another copy already starts at sign-in, disable it in that copy before opting in here so the same port is available each time.

Reopen the shortcut on the same trusted Wi-Fi. It checks the receiver on load, on return from the background and when connectivity returns. A loaded page can try the remembered local name and IP. The companion shows both addresses and flags Wi-Fi address changes. If the phone cannot resolve the name, select **Use IP QR** on the PC. An IP-only shortcut cannot load after that IP changes. Reserve the address on your router or switch to the name QR when available.

The pairing stays with the browser profile, scheme, hostname and port. Changing any of them, clearing site storage or resetting the PC token can require a fresh scan. Keep the QR private. Local HTTP is suitable only on a trusted network.

### Offline phone-to-laptop setup

1. While internet is available, run `Start_AirFlick.bat` (or `python main_window.py`) on Windows. The optional Cloudflare tunnel stays off by default.
2. Connect both devices to the same Wi-Fi router, or enable the phone hotspot and connect the Windows laptop to it. A hotspot must permit clients to reach each other; behavior varies by phone, carrier, Windows adapter, and firewall profile.
3. On Windows, allow AirFlick/Python through Windows Defender Firewall on **Private networks only**. Never disable the firewall globally.
4. Pair and save the shortcut as described above. Keep the QR private.
   To revoke all paired browsers, stop AirFlick, delete `%LOCALAPPDATA%\AirFlickDrop\device_token`, then restart AirFlick and scan its new QR.
5. Select one or more files and flick. If the laptop changes networks, the app tries the stable local mDNS name before falling back to the last known IP. If the hotspot blocks local client traffic, the app shows a reconnect error instead of leaving the flick suspended.

### Transfer profile and durability settings

The Windows launcher and server default to the fast profile, which advertises sequential 8 MiB chunks; this can improve throughput on a fast LAN but does not guarantee faster transfers on every phone or hotspot. To prefer the conservative 2 MiB profile for an unreliable network, set `AIRFLICK_TRANSFER_PROFILE=conservative` before launching. Fast mode reads `AIRFLICK_FAST_CHUNK_SIZE` (default `8388608`, 8 MiB); valid values are whole MiB sizes from 2 through 16 MiB. The browser reads the preferred size from the existing `/api/tunnel_info` endpoint. Older receivers or unreachable diagnostics endpoints use 2 MiB. Both profiles accept old 2 MiB clients. Current receivers accept binary chunks without multipart staging. The sender hashes the next chunk while uploading the current one, keeps writes sequential and limits progress updates to ten per second. See [benchmark results](BENCHMARK_REPORT.md) for measurements.

`AIRFLICK_CHECKPOINT_CHUNKS` controls the maximum number of chunks between durable checkpoints, default `4` and clamped to `1..8`. The first chunk and final chunk always checkpoint immediately. Each checkpoint flushes/fsyncs staged bytes before atomically persisting the resume manifest. If the receiver crashes after it acknowledged chunks beyond the latest checkpoint, those trailing chunks are discarded on resume and must be resent. With defaults, this means at most three chunks: 6 MiB in conservative mode or 24 MiB in fast mode. Every completed file is checkpointed before final size/SHA-256 verification and collision-safe publication.

Windows PowerShell example (launch from this folder):

```powershell
$env:AIRFLICK_TRANSFER_PROFILE = 'fast'
$env:AIRFLICK_FAST_CHUNK_SIZE = '8388608'
$env:AIRFLICK_CHECKPOINT_CHUNKS = '4'
python main_window.py
```

To use conservative 2 MiB chunks, set `AIRFLICK_TRANSFER_PROFILE=conservative` before startup.

Offline physical hotspot/router tests and iPhone/Android hardware tests were not available in this environment. Only loopback transfer benchmarks are recorded; consult `BENCHMARK_REPORT.md` before interpreting sizes or speed claims.

### Windows loopback benchmark

The PowerShell runner performs a 100 MB conservative loopback smoke trial by default. It writes the result CSV, raw samples, and isolated receiver data to a new timestamped directory under the ignored work/benchmarks/ folder, leaving the checked-in benchmark evidence untouched.

```powershell
.\scripts\benchmark.ps1
```

Choose another profile or trial size explicitly when you have sufficient free disk space. A 15 GB trial needs room for the source file, destination file, and the harness's safety margin.

```powershell
.\scripts\benchmark.ps1 -Profile fast -Sizes 100MB,1GB
```

---

## ❓ Frequently Asked Questions (FAQ)

### Can I transfer files from iPhone to Windows without iTunes or cables?
The iOS Safari flow is a product target, but it has not been validated on a physical iPhone in this run. The code is designed to accept browser-selected files through the local QR-paired page; confirm picker behavior, network reachability, and large-file limits on your device before relying on it.

### Does AirFlick Drop compress my photos or videos?
No. Files are transferred as received; the receiver calculates SHA-256 and returns its digest. Physical phone compatibility is still subject to device and browser testing.

### Does it work when my internet is offline?
The receiver and browser use a local HTTP address, so no cloud service is required for the local path. Connect the phone and Windows laptop to the same Wi-Fi network or compatible hotspot, then scan the laptop's QR code once and install the page as a shortcut if desired. The installed shortcut reuses the pairing token and attempts mDNS/IP recovery after a DHCP change; reopening the already-paired shortcut avoids scanning the QR for each transfer. A physical offline transfer has not been validated on this checkout; phone hotspot implementations, client isolation, and firewall rules can prevent a direct connection.

### Is my data safe from strangers?
The receiver implements pairing-token authentication for upload/cancel operations, and exposes no intended file browsing or download route. The server listens on all IPv4 interfaces; restrict Windows Defender Firewall access to private/trusted networks. Treat the QR code as a bearer credential and do not share it.

---

## 📄 License
MIT License. Open source and free for personal and commercial use.
