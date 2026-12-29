import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main_window


def test_configured_server_port_defaults_and_accepts_valid_override(monkeypatch):
    monkeypatch.delenv("AIRFLICK_PORT", raising=False)
    assert main_window.get_configured_server_port() == 5050
    monkeypatch.setenv("AIRFLICK_PORT", "5051")
    assert main_window.get_configured_server_port() == 5051


def test_configured_server_port_falls_back_for_invalid_values(monkeypatch):
    for value in ("", "not-a-port", "0", "65536", "-1"):
        monkeypatch.setenv("AIRFLICK_PORT", value)
        assert main_window.get_configured_server_port() == 5050


def test_occupied_port_from_another_checkout_uses_a_free_port(monkeypatch):
    import socket
    from unittest.mock import Mock

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        window = SimpleNamespace(port=port)
        response = Mock()
        response.read.return_value = (
            '{"port":%d,"transfer_profile":"fast","preferred_chunk_size":8388608}' % port
        ).encode()
        from contextlib import nullcontext
        monkeypatch.setattr(main_window.urllib.request, "urlopen", lambda *a, **kw: nullcontext(response))
        other = Mock()
        other.cwd.return_value = os.path.dirname(os.path.dirname(main_window.__file__))
        other.exe.return_value = r"C:\Python\pythonw.exe"
        other.cmdline.return_value = ["pythonw.exe", "main_window.py"]
        connection = SimpleNamespace(status="LISTEN", laddr=SimpleNamespace(port=port), pid=999)
        monkeypatch.setattr(main_window.psutil, "net_connections", lambda **kw: [connection])
        monkeypatch.setattr(main_window.psutil, "Process", lambda pid: other)
        main_window.AirFlickMainWindow._select_receiver(window)
        assert not window.attached and window.port != port
        other.terminate.assert_not_called()
        other.kill.assert_not_called()
        with socket.socket() as probe:
            probe.bind(("0.0.0.0", window.port))


def test_pairing_qr_fits_inside_padded_label(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = main_window.QApplication.instance() or main_window.QApplication([])
    label = main_window.QLabel()
    label.setFixedSize(175, 175)
    window = SimpleNamespace(qr_label=label)
    for host in ("192.168.0.100:5051", "example-laptop.local:5050"):
        main_window.AirFlickMainWindow._generate_qr_code(window, f"http://{host}/#token=" + "a" * 64)
        assert 0 < label.pixmap().width() == label.pixmap().height() <= label.width() - 12
    label.close()
    app.processEvents()


def test_receiver_compatibility_requires_current_capabilities():
    assert main_window.receiver_info_is_current({
        "port": 5050,
        "preferred_chunk_size": 8 * 1024 * 1024,
        "transfer_profile": "fast",
    }, 5050)
    assert not main_window.receiver_info_is_current({"port": 5050, "tunnel_url": None}, 5050)
    assert not main_window.receiver_info_is_current({
        "port": 5050, "preferred_chunk_size": "8388608", "transfer_profile": "fast",
    }, 5050)
    assert not main_window.receiver_info_is_current({
        "port": 5051, "preferred_chunk_size": 8 * 1024 * 1024, "transfer_profile": "fast",
    }, 5050)


def test_stale_listener_must_be_airflick_python_in_current_checkout(tmp_path):
    executable = r"C:\Python\python.exe"
    project = os.path.normcase(os.path.abspath(tmp_path))

    def process(args, cwd=project, exe=executable):
        return SimpleNamespace(cmdline=lambda: args, cwd=lambda: cwd, exe=lambda: exe)

    assert main_window.is_airflick_process(
        process([executable, "main_window.py"], cwd=project), project
    )
    assert main_window.is_airflick_process(
        process([executable, "server.py"], cwd=project), project
    )
    assert not main_window.is_airflick_process(
        process([executable, "server.py"], cwd=str(tmp_path / "other")), project
    )
    assert not main_window.is_airflick_process(
        process([executable, "unrelated.py"], cwd=project), project
    )
    assert not main_window.is_airflick_process(
        process([r"C:\Other\server.exe", "server.py"], cwd=project,
                exe=r"C:\Other\server.exe"), project
    )



def test_service_worker_caches_only_local_app_navigation_shell():
    node = shutil.which("node")
    if not node:
        return
    script = os.path.join(os.path.dirname(__file__), "test_service_worker.js")
    result = subprocess.run([node, script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_startup_is_opt_in_removable_and_preserves_other_checkout(tmp_path, monkeypatch):
    import autostart
    from pathlib import Path
    folder = tmp_path / r"Microsoft\Windows\Start Menu\Programs\Startup"
    folder.mkdir(parents=True)
    foreign = folder / "StartAirFlick.vbs"
    foreign.write_text("different installation")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    assert not autostart.is_autostart_enabled()
    assert not autostart.disable_autostart()
    assert autostart.enable_autostart()
    assert autostart.is_autostart_enabled()
    assert autostart.enable_autostart()
    owned = Path(autostart.get_windows_startup_file())
    text = owned.read_text(encoding="utf-16")
    assert "--startup" in text and autostart.MAIN_WINDOW_PY in text and autostart.get_pythonw_path() in text
    assert autostart.disable_autostart()
    assert not owned.exists()
    assert not autostart.is_autostart_enabled()
    assert foreign.read_text() == "different installation"


def test_network_change_refreshes_qr_and_preserves_name_on_alternate_port(monkeypatch):
    from unittest.mock import Mock
    window = SimpleNamespace(lan_ips=["192.168.1.10"], lan_ip="192.168.1.10", last_address="192.168.1.10",
                             port=5051, mdns_url="http://home.local:5051", mdns_available=True, prefer_ip=False,
                             mode_info_badge=Mock(), status_badge=Mock(), url_label=Mock(), mdns_label=Mock(),
                             qr_switch=Mock(), hint_label=Mock(), tray_icon=None, _generate_qr_code=Mock(),
                             _advertise=Mock())
    companion = main_window.AirFlickMainWindow
    window.update_active_view = lambda: companion.update_active_view(window)
    monkeypatch.setattr(main_window, "get_lan_ips", lambda: ["192.168.1.11"])
    companion.periodic_sync(window)
    assert window.server_url == window.mdns_url
    assert window.lan_url == "http://192.168.1.11:5051"
    assert "192.168.1.10 → 192.168.1.11" in window.mode_info_badge.setText.call_args.args[0]
    companion._switch_qr(window)
    assert window.server_url == window.lan_url
    companion.periodic_sync(window)
    window._advertise.assert_called_once()
