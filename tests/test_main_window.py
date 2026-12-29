import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main_window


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
