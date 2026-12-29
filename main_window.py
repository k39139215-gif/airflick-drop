import socket
import time
import os
import sys
import threading
import subprocess
import io
import json
import urllib.request
import qrcode
from PIL import Image

try:
    import psutil
except ImportError:
    psutil = None

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

def open_desktop_folder(path):
    try:
        if sys.platform == 'win32':
            os.startfile(path)
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', path])
        else:
            subprocess.Popen(['xdg-open', path])
    except Exception:
        pass

from PyQt6.QtCore import Qt, pyqtSignal, QObject, QTimer
from PyQt6.QtGui import QPixmap, QImage, QColor, QFont, QIcon, QAction
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QPushButton, QListWidget, QListWidgetItem, QFrame, QApplication,
    QSystemTrayIcon, QMenu, QCheckBox
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from server import (run_server, get_lan_hostname, get_lan_ips, start_mdns_broadcast,
                    stop_mdns_broadcast, DESKTOP_DIR, DEVICE_TOKEN, DEFAULT_PORT)
from autostart import enable_autostart, disable_autostart, is_autostart_enabled

LOCAL_SERVER_NAME = "airflick_drop_single_instance_lock_v2"


def get_configured_server_port():
    """Use the existing port by default and allow an explicit local override."""
    try:
        port = int(os.environ.get("AIRFLICK_PORT", str(DEFAULT_PORT)).strip())
    except (AttributeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


def available_alternate_port(preferred):
    """Try nearby ports, then ask Windows for an available port."""
    for candidate in [*range(preferred + 1, min(preferred + 11, 65536)), 0]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("0.0.0.0", candidate))
            except OSError:
                if candidate == 0:
                    raise
                continue
            return probe.getsockname()[1]


def receiver_info_is_current(info, port):
    return (
        isinstance(info, dict)
        and info.get("port") == port
        and isinstance(info.get("preferred_chunk_size"), int)
        and info.get("transfer_profile") in {"fast", "conservative"}
    )


def is_airflick_process(process, project_dir):
    """Require both the AirFlick entrypoint and checkout cwd before stopping a listener."""
    try:
        executable = (process.exe() or "").lower()
        arguments = [str(argument).lower() for argument in process.cmdline()]
        process_dir = os.path.normcase(os.path.abspath(process.cwd()))
        expected_dir = os.path.normcase(os.path.abspath(project_dir))
    except (OSError, AttributeError):
        return False
    if not executable.endswith(("\\python.exe", "\\pythonw.exe")) or process_dir != expected_dir:
        return False
    return any(os.path.basename(argument) in {"main_window.py", "server.py"} for argument in arguments)

class ServerBridge(QObject):
    file_received = pyqtSignal(str, str, int, bool)
    tunnel_url_updated = pyqtSignal(str)

class AirFlickMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AirFlick Drop • Mobile to Desktop")
        self.setFixedSize(500, 750)
        
        icon_path = os.path.join(os.path.dirname(__file__), "web", "icon.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.lan_ips = get_lan_ips()
        self.lan_ip = self.lan_ips[0] if self.lan_ips else ""
        self.last_address = self.lan_ip
        self.prefer_ip = False
        self.next_mdns_retry = 0
        self.port = get_configured_server_port()
        self._select_receiver()
        self.lan_url = f"http://{self.lan_ip}:{self.port}" if self.lan_ip else ""
        self.mdns_url = f"http://{get_lan_hostname()}:{self.port}"
        self.mdns_available = False
        self.tunnel_url = None
        self.current_mode = "lan"  # 100% Offline Local & Mobile Hotspot mode
        self.server_url = self.lan_url
        self.local_tunnel = None

        self.bridge = ServerBridge()
        self.bridge.file_received.connect(self.on_file_received)
        self.bridge.tunnel_url_updated.connect(self.on_tunnel_url_updated)

        self.is_quitting = False

        self._init_single_instance_server()
        # Advertise the stable local hostname before the first QR is rendered.
        # When the network later assigns a new IP, the installed shortcut keeps
        # using this hostname and mDNS resolves it to the new address.
        self._advertise()
        self._init_ui()
        self._init_tray()
        if not self.attached:
            self._start_server_and_tunnel()

    def _init_single_instance_server(self):
        self.local_server = QLocalServer(self)
        self.local_server.removeServer(LOCAL_SERVER_NAME)
        self.local_server.listen(LOCAL_SERVER_NAME)
        self.local_server.newConnection.connect(self._on_single_instance_activated)

    def _on_single_instance_activated(self):
        client = self.local_server.nextPendingConnection()
        if client:
            client.close()
        self.show_and_activate()

    def _init_ui(self):
        self.setStyleSheet("""
            QMainWindow {
                background: #090d16;
            }
            QWidget {
                color: #e2e8f0;
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
            }
            QFrame#card {
                background: #131b2e;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 18px;
            }
            QPushButton.mode-pill {
                background: #1e293b;
                color: #94a3b8;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 10px;
                padding: 8px 14px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton.mode-pill:hover {
                background: #334155;
                color: #ffffff;
            }
            QPushButton.mode-pill-active {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6366f1, stop:1 #4f46e5);
                color: #ffffff;
                border: 1px solid #818cf8;
                border-radius: 10px;
                padding: 8px 14px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton.primary-btn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6366f1, stop:1 #4f46e5);
                color: white;
                font-weight: 600;
                font-size: 13px;
                border: none;
                border-radius: 12px;
                padding: 12px 20px;
            }
            QPushButton.primary-btn:hover {
                background: #4f46e5;
            }
            QPushButton.secondary-btn {
                background: #1e293b;
                color: #cbd5e1;
                font-weight: 600;
                font-size: 13px;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 12px;
                padding: 12px 16px;
            }
            QPushButton.secondary-btn:hover {
                background: #334155;
                color: #ffffff;
            }
            QListWidget {
                background: transparent;
                border: none;
                outline: none;
            }
            QListWidget::item {
                background: #1a2236;
                border-radius: 10px;
                padding: 10px 14px;
                margin-bottom: 6px;
                color: #cbd5e1;
                font-size: 13px;
            }
        """)

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header_title = QLabel("AirFlick Drop ⚡", self)
        header_title.setStyleSheet("font-size: 22px; font-weight: 700; color: #ffffff;")
        
        self.status_badge = QLabel("● Active", self)
        self.status_badge.setStyleSheet("color: #10b981; font-weight: 600; font-size: 12px; background: rgba(16, 185, 129, 0.12); padding: 4px 10px; border-radius: 20px;")
        
        header.addWidget(header_title)
        header.addStretch()
        header.addWidget(self.status_badge)
        layout.addLayout(header)

        # Mode / Status Banner Row
        mode_box = QHBoxLayout()
        mode_box.setSpacing(8)

        self.mode_info_badge = QLabel("⚡ Direct Hotspot & Local Wi-Fi • 0% Mobile Data", self)
        self.mode_info_badge.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: 600; background: rgba(56, 189, 248, 0.12); padding: 7px 14px; border-radius: 12px; border: 1px solid rgba(56, 189, 248, 0.25);")
        mode_box.addWidget(self.mode_info_badge, alignment=Qt.AlignmentFlag.AlignCenter)

        layout.addLayout(mode_box)

        # Instructions / QR Card
        qr_card = QFrame(self)
        qr_card.setObjectName("card")
        qr_layout = QVBoxLayout(qr_card)
        qr_layout.setContentsMargins(18, 16, 18, 16)
        qr_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_layout.setSpacing(10)

        instr = QLabel("Scan once, then add AirFlick to your home screen", self)
        instr.setStyleSheet("color: #94a3b8; font-size: 13px; font-weight: 500;")
        qr_layout.addWidget(instr, alignment=Qt.AlignmentFlag.AlignCenter)

        # QR Code Display
        self.qr_label = QLabel(self)
        self.qr_label.setFixedSize(175, 175)
        self.qr_label.setStyleSheet("background: white; border-radius: 12px; padding: 6px;")
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_layout.addWidget(self.qr_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # Primary Live IP URL Row
        url_box = QHBoxLayout()
        url_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        url_box.setSpacing(6)

        self.url_label = QLabel(self.lan_url, self)
        self.url_label.setStyleSheet("color: #818cf8; font-size: 14px; font-weight: 600; background: rgba(99, 102, 241, 0.12); padding: 6px 12px; border-radius: 8px;")
        self.url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_box.addWidget(self.url_label)

        copy_btn = QPushButton("📋", self)
        copy_btn.setToolTip("Copy URL to Clipboard")
        copy_btn.setStyleSheet("background: rgba(255, 255, 255, 0.08); color: #ffffff; border-radius: 8px; padding: 6px 10px; font-size: 13px;")
        copy_btn.clicked.connect(self.copy_url_to_clipboard)
        url_box.addWidget(copy_btn)

        refresh_btn = QPushButton("🔄", self)
        refresh_btn.setToolTip("Refresh connection and auto-detect IP")
        refresh_btn.setStyleSheet("background: rgba(255, 255, 255, 0.08); color: #ffffff; border-radius: 8px; padding: 6px 10px; font-size: 13px;")
        refresh_btn.clicked.connect(self.refresh_all_connections)
        url_box.addWidget(refresh_btn)

        qr_layout.addLayout(url_box)

        # Permanent mDNS Hostname Row
        mdns_box = QHBoxLayout()
        mdns_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mdns_box.setSpacing(6)

        self.mdns_label = QLabel(f"Permanent Hostname: {self.mdns_url}", self)
        self.mdns_label.setStyleSheet("color: #a78bfa; font-size: 12px; font-weight: 500; background: rgba(167, 139, 250, 0.10); padding: 4px 10px; border-radius: 6px;")
        self.mdns_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mdns_box.addWidget(self.mdns_label)

        self.qr_switch = QPushButton("Use IP QR", self)
        self.qr_switch.setToolTip("Switch the QR between the stable name and the Wi-Fi IP")
        self.qr_switch.setStyleSheet("background: rgba(255, 255, 255, 0.06); color: #a78bfa; border-radius: 6px; padding: 4px 8px; font-size: 11px;")
        self.qr_switch.clicked.connect(self._switch_qr)
        mdns_box.addWidget(self.qr_switch)

        qr_layout.addLayout(mdns_box)

        self.hint_label = QLabel("Connect Phone & Laptop to the same hotspot or Wi-Fi network", self)
        self.hint_label.setStyleSheet("color: #64748b; font-size: 11px;")
        qr_layout.addWidget(self.hint_label, alignment=Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(qr_card)

        # Buttons Row
        btn_row = QHBoxLayout()
        test_btn = QPushButton("✨ Test Flick Animation", self)
        test_btn.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6366f1, stop:1 #4f46e5);
            color: white; font-weight: 600; font-size: 13px; border: none; border-radius: 12px; padding: 11px 18px;
        """)
        test_btn.clicked.connect(self.trigger_demo_flick)
        btn_row.addWidget(test_btn)

        open_folder_btn = QPushButton("📂 Open Desktop", self)
        open_folder_btn.setStyleSheet("""
            background: #1e293b; color: #cbd5e1; font-weight: 600; font-size: 13px; border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; padding: 11px 16px;
        """)
        open_folder_btn.clicked.connect(lambda: open_desktop_folder(DESKTOP_DIR))
        btn_row.addWidget(open_folder_btn)

        layout.addLayout(btn_row)

        # Activity List
        activity_title = QLabel("Recent AirFlick Drops", self)
        activity_title.setStyleSheet("font-size: 13px; font-weight: 600; color: #94a3b8; margin-top: 2px;")
        layout.addWidget(activity_title)

        self.history_list = QListWidget(self)
        self.history_list.setFixedHeight(110)
        layout.addWidget(self.history_list)

        init_item = QListWidgetItem("Ready for files. Flick from iPhone or Android anytime!")
        self.history_list.addItem(init_item)

        # Automatic Startup Toggle
        self.autostart_checkbox = QCheckBox("Start AirFlick in the tray when I sign in", self)
        self.autostart_checkbox.setStyleSheet("""
            QCheckBox {
                color: #94a3b8;
                font-size: 12px;
                font-weight: 500;
                spacing: 8px;
                margin-top: 4px;
            }
            QCheckBox:hover {
                color: #e2e8f0;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1px solid rgba(255, 255, 255, 0.2);
                background: #1e293b;
            }
            QCheckBox::indicator:checked {
                background: #6366f1;
                border: 1px solid #818cf8;
            }
        """)
        self.autostart_checkbox.setChecked(is_autostart_enabled())
        self.autostart_checkbox.toggled.connect(self._on_autostart_toggled)
        layout.addWidget(self.autostart_checkbox)

        # Initial render of QR in Local/Hotspot mode
        self.switch_mode("lan")

        # Background polling timer
        self.sync_timer = QTimer(self)
        self.sync_timer.setInterval(3000)
        self.sync_timer.timeout.connect(self.periodic_sync)
        self.sync_timer.start()

    def _on_autostart_toggled(self, checked):
        ok = enable_autostart() if checked else disable_autostart()
        enabled = is_autostart_enabled()
        self.autostart_checkbox.blockSignals(True)
        self.autostart_checkbox.setChecked(enabled)
        self.autostart_checkbox.blockSignals(False)
        message = "Tray startup enabled" if enabled else "Tray startup disabled"
        if not ok or enabled != checked:
            message = "Could not update startup. Check your Startup folder permissions."
            self.hint_label.setText(message)
        if self.tray_icon:
            self.tray_icon.showMessage("AirFlick Drop", message, QSystemTrayIcon.MessageIcon.Information, 2500)

    def _switch_qr(self):
        self.prefer_ip = not self.prefer_ip
        self.update_active_view()

    def switch_mode(self, mode="lan"):
        self.current_mode = "lan"
        self.update_active_view()

    def update_active_view(self):
        use_name = self.mdns_available and not self.prefer_ip
        self.server_url = self.mdns_url if use_name else self.lan_url
        self.url_label.setText(self.server_url or "Connect to Wi-Fi or a hotspot")
        self.mdns_label.setText(self.lan_url if use_name else (
            self.mdns_url if self.mdns_available else "Local name unavailable"))
        self.qr_switch.setVisible(self.mdns_available)
        self.qr_switch.setText("Use IP QR" if use_name else "Use name QR")
        self.hint_label.setText("Save the name QR to reconnect after IP changes" if use_name else
                                "IP shortcuts can stop working when your Wi-Fi address changes")
        self.hint_label.setToolTip("Wi-Fi addresses: " + ", ".join(self.lan_ips))
        self.status_badge.setText("● Active" if self.server_url else "Offline")
        if not self.lan_ip:
            self.mode_info_badge.setText("Waiting for a Wi-Fi connection")
            self.hint_label.setText("Connect both devices to the same Wi-Fi")
        # The pairing key stays in the URL fragment: browsers never send it to
        # the server in an HTTP request or Referer header.
        if self.server_url:
            self._generate_qr_code(f"{self.server_url}/#token={DEVICE_TOKEN}")
        else:
            self.qr_label.clear()

        if hasattr(self, 'tray_icon') and self.tray_icon:
            self.tray_icon.setToolTip(f"AirFlick Drop • Ready\n{self.server_url}")

    def _generate_qr_code(self, target_url):
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=1,
            border=4,
        )
        qr.add_data(target_url)
        qr.make(fit=True)
        # Keep whole modules and the quiet zone inside the label's padding.
        qr.box_size = max(1, (self.qr_label.width() - 12) // (qr.modules_count + 2 * qr.border))
        img = qr.make_image(fill_color="black", back_color="white")
        
        buffer = io.BytesIO()
        img.save(buffer, "PNG")
        buffer.seek(0)
        pix = QPixmap()
        pix.loadFromData(buffer.getvalue())
        self.qr_label.setPixmap(pix)

    def on_tunnel_url_updated(self, url):
        self.tunnel_url = url

    def _advertise(self):
        self.next_mdns_retry = time.monotonic() + 30
        if not self.lan_ip:
            stop_mdns_broadcast()
            self.mdns_available = False
        elif self.attached:
            self.mdns_available = self.attached_mdns
        else:
            self.mdns_available = bool(start_mdns_broadcast(self.port)[0])

    def periodic_sync(self, force=False):
        addresses = get_lan_ips()
        retry = addresses and not self.mdns_available and time.monotonic() >= self.next_mdns_retry
        if not force and addresses == self.lan_ips and not retry:
            return
        self.lan_ips = addresses
        self.lan_ip = addresses[0] if addresses else ""
        self.lan_url = f"http://{self.lan_ip}:{self.port}" if self.lan_ip else ""
        self._advertise()
        if not self.lan_ip:
            self.mode_info_badge.setText("Waiting for a Wi-Fi connection")
        elif self.last_address and self.last_address != self.lan_ip:
            message = f"Wi-Fi IP changed: {self.last_address} → {self.lan_ip}"
            self.mode_info_badge.setText(message)
            if self.tray_icon:
                self.tray_icon.showMessage("AirFlick", message, QSystemTrayIcon.MessageIcon.Information, 4000)
        elif self.mode_info_badge.text().startswith("Waiting"):
            self.mode_info_badge.setText("Wi-Fi connected")
        if self.lan_ip:
            self.last_address = self.lan_ip
        self.update_active_view()

    def _select_receiver(self):
        self.attached = False
        # Reuse only a receiver that advertises the current additive protocol.
        # Older builds also used port 5050 and otherwise silently bypass the
        # fast chunk negotiation and reconnect behavior.
        server_alive = False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(('127.0.0.1', self.port)) == 0:
                server_alive = True

        if server_alive:
            compatible = False
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{self.port}/api/tunnel_info", timeout=1.5) as response:
                    info = json.loads(response.read().decode("utf-8"))
                compatible = receiver_info_is_current(info, self.port)
            except (OSError, ValueError, json.JSONDecodeError):
                pass

            # Replace only a verifiable AirFlick Python listener. Never kill an
            # unrelated application that happens to own port 5050.
            stopped = False
            if psutil is not None:
                try:
                    for connection in psutil.net_connections(kind="tcp"):
                        if connection.status != psutil.CONN_LISTEN or not connection.laddr:
                            continue
                        if connection.laddr.port != self.port or not connection.pid:
                            continue
                        process = psutil.Process(connection.pid)
                        if is_airflick_process(process, os.path.dirname(os.path.abspath(__file__))):
                            if compatible:
                                self.attached_mdns = bool(info.get("mdns_available"))
                                self.attached = True
                                return
                            process.terminate()
                            try:
                                process.wait(timeout=3)
                            except psutil.TimeoutExpired:
                                process.kill()
                                process.wait(timeout=3)
                            stopped = True
                        break
                except (OSError, psutil.Error):
                    stopped = False

            if stopped:
                print(f"[AirFlick GUI] Replaced legacy receiver on port {self.port} with the current build.")
            else:
                self.port = available_alternate_port(self.port)
                print(f"[AirFlick GUI] Existing listener left running. Using port {self.port}.")

    def _start_server_and_tunnel(self):
        def server_callback(path, name, count=1, existed=False):
            self.bridge.file_received.emit(path, name, count, existed)

        # Start purely offline local server (enable_tunnel=False).
        t = threading.Thread(
            target=run_server,
            args=(server_callback, self.port, False),
            kwargs={"advertise": False},
            daemon=True
        )
        t.start()

    def refresh_all_connections(self):
        self.periodic_sync(force=True)

    def on_file_received(self, file_path, file_name, file_count=1, already_existed=False):
        prefix = "⚡ [BUMPED TO TOP]" if already_existed else "📁"
        item = QListWidgetItem(f"{prefix} {file_name} → Desktop")
        self.history_list.insertItem(0, item)

        if hasattr(self, 'tray_icon') and self.tray_icon:
            self.tray_icon.showMessage(
                "AirFlick Drop",
                f"Received {file_name} on Desktop",
                QSystemTrayIcon.MessageIcon.Information,
                1500
            )

    def trigger_demo_flick(self):
        demo_path = os.path.join(os.path.dirname(__file__), "web", "demo_sample.jpg")
        if not os.path.exists(demo_path):
            img = Image.new("RGB", (600, 800), color=(99, 102, 241))
            img.save(demo_path)

        self.on_file_received(demo_path, "Demo_AirFlick_Photo.jpg", 1, True)

    def _init_tray(self):
        icon_path = os.path.join(os.path.dirname(__file__), "web", "icon.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()
        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip(f"AirFlick Drop • Ready\n{self.server_url}")

        tray_menu = QMenu()
        show_action = QAction("Open AirFlick (Pair once)", self)
        show_action.triggered.connect(self.show_and_activate)
        tray_menu.addAction(show_action)

        copy_cf_action = QAction("Copy Cloudflare URL (HTTPS)", self)
        copy_cf_action.triggered.connect(lambda: self.copy_specific_url(self.tunnel_url or self.server_url))
        tray_menu.addAction(copy_cf_action)

        copy_lan_action = QAction("Copy Local Wi-Fi URL (IP)", self)
        copy_lan_action.triggered.connect(lambda: self.copy_specific_url(self.lan_url))
        tray_menu.addAction(copy_lan_action)

        copy_mdns_action = QAction("Copy Permanent Local mDNS URL", self)
        copy_mdns_action.triggered.connect(lambda: self.copy_specific_url(self.mdns_url))
        tray_menu.addAction(copy_mdns_action)

        open_folder_action = QAction("Open Desktop Folder", self)
        open_folder_action.triggered.connect(lambda: open_desktop_folder(DESKTOP_DIR))
        tray_menu.addAction(open_folder_action)

        tray_menu.addSeparator()

        quit_action = QAction("Quit AirFlick", self)
        quit_action.triggered.connect(self.force_quit)
        tray_menu.addAction(quit_action)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def show_and_activate(self):
        self.show()
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            else:
                self.show_and_activate()

    def copy_url_to_clipboard(self):
        QApplication.clipboard().setText(self.server_url)
        if hasattr(self, 'tray_icon') and self.tray_icon:
            self.tray_icon.showMessage("AirFlick", "Mobile URL copied to clipboard!", QSystemTrayIcon.MessageIcon.Information, 1500)

    def copy_specific_url(self, url):
        if url:
            QApplication.clipboard().setText(url)
            if hasattr(self, 'tray_icon') and self.tray_icon:
                self.tray_icon.showMessage("AirFlick", f"Copied: {url}", QSystemTrayIcon.MessageIcon.Information, 1500)

    def closeEvent(self, event):
        if self.is_quitting:
            event.accept()
        else:
            event.ignore()
            self.hide()
            if hasattr(self, 'tray_icon') and self.tray_icon:
                self.tray_icon.showMessage(
                    "AirFlick Drop",
                    "Running silently in the background. Ready to receive files anytime!",
                    QSystemTrayIcon.MessageIcon.Information,
                    2000
                )

    def force_quit(self):
        self.is_quitting = True
        stop_mdns_broadcast()
        if self.local_tunnel:
            self.local_tunnel.stop()
        QApplication.quit()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # Check single instance
    check_socket = QLocalSocket()
    check_socket.connectToServer(LOCAL_SERVER_NAME)
    if check_socket.waitForConnected(400):
        # Already running: the active instance is now brought to front
        sys.exit(0)

    window = AirFlickMainWindow()
    if "--minimized" in sys.argv or "--startup" in sys.argv:
        pass
    else:
        window.show()
    sys.exit(app.exec())
