# AirFlick Drop Troubleshooting Guide

## Getting a reliable home-screen shortcut

Use the **.local** QR first. If the address fails to open, try **Use IP QR** on the PC. A saved numeric address will need updating after a DHCP change. If the page opens but asks to pair again, check the hostname, port, browser profile and site storage. A bookmark in the browser used for pairing can avoid a standalone app’s separate storage. A page that cannot load cannot run reconnect logic.

If two receivers are installed, quit the unwanted copy from its own tray menu before launching the intended one. Disable that copy’s sign-in option if appropriate. The new checkbox only controls the current checkout. The receiver prefers port 5050 when it is free.

## 1. White Screen in Mobile Browser
- **Cause**: Using old LAN IP bookmark after router DHCP renewal or switching networks (e.g. from Wi-Fi to phone hotspot).
- **Solution**: Scan the QR once and install the page as an AirFlick shortcut. The shortcut retains the pairing token and tries the stable mDNS name when the laptop receives a new IP. If the network itself changes, reopen the shortcut after connecting both devices to the same hotspot/Wi-Fi; scan the current QR again if the address or port has changed.

## 2. Port 5050 In-Use Error (`WinError 10048`)
- **Cause**: Background server instance already running.
- The companion can reuse a compatible receiver from the same checkout. If another checkout or application owns the port, the companion leaves that process running and selects an available port. Scan the QR in the newly opened window. A different port creates a different browser origin and may require pairing again.

## 3. Router AP Isolation
- **Cause**: Public networks (college, hotel, corporate) block direct peer-to-peer LAN packets between devices.
- **Solution**: Use a trusted network without client isolation, or use the optional internet-dependent Cloudflare tunnel. The local mode does not bypass router or hotspot client isolation.

## 4. Windows Defender Firewall
- Allow AirFlick Drop through Windows Defender Firewall only on trusted/private networks. Do not disable the firewall globally. If the phone cannot open the QR URL, check that the displayed IPv4 address belongs to the adapter shared with the phone and that the displayed TCP port is allowed on the Private profile.

## 5. Phone hotspot limitations
- Hotspots may isolate clients, block laptop-to-phone or phone-to-laptop traffic, or assign changing addresses. AirFlick advertises the laptop's detected local IPv4 addresses; hotspot compatibility depends on the specific phone and Windows adapter configuration.

## 6. Offline phone-to-laptop transfer
- Install dependencies before disconnecting from the internet, start `Start_AirFlick.bat`, and connect the phone and laptop to the same hotspot or router.
- Allow AirFlick/Python on the Windows Defender Firewall Private profile only. Keep public-network firewall rules enabled.
- Pair once by scanning the QR shown in the app, then add the page to the phone home screen and reopen that AirFlick shortcut for later transfers. Scan again after changing the address or port, clearing browser site data, changing browser/profile, or resetting the laptop token. The laptop's own IPv4 address is the receiver address; the phone hotspot gateway is not necessarily the receiver address.
- Router access-point isolation and hotspot client isolation prevent direct connections. Try a trusted router that permits client-to-client traffic or another hotspot. Platform compatibility is device-specific and has not been physically validated here.
- Cloudflare is only for optional remote transfers. Its failure, DNS failure, or no internet should not affect a phone opened directly at the current local URL.
- If an upload is interrupted, the sender first tries the remembered mDNS/IP endpoints and resumes the current chunk. The UI reports a reconnect error after bounded retries instead of leaving the flicked card suspended. A server process can restore a valid staged manifest after restart when the browser still has the transfer ID and next chunk; a browser refresh/device restart still requires selecting the file again for an interrupted transfer.

## 7. Transfer mode and restart recovery
- The launcher and server default to fast mode with 8 MiB chunks. For unreliable hotspots, set `AIRFLICK_TRANSFER_PROFILE=conservative` before starting `python main_window.py` to use 2 MiB chunks. Both modes are sequential; larger chunks do not guarantee faster throughput and should be evaluated on the actual network.
- `AIRFLICK_FAST_CHUNK_SIZE` accepts whole MiB values from 2 to 16. `AIRFLICK_CHECKPOINT_CHUNKS` is clamped to 1–8 and defaults to four chunks. The first and final chunks always checkpoint immediately. A process crash can require retransmitting up to three acknowledged chunks (6 MiB conservative or 24 MiB fast with defaults); final publication occurs only after durable flush and complete integrity verification.
- After server restart, the browser may receive a safe expected-chunk index and rewind to the last validated checkpoint. If the browser itself refreshed or closed, its transfer cursor and file handle are gone; select the file again. Old clients that omit the negotiated field continue using the 2 MiB request contract.
