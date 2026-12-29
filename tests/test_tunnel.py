import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tunnel import CloudflareTunnel, ensure_cloudflared

def test_cloudflared_binary_availability():
    """A missing optional tunnel binary does not download during offline tests."""
    with patch("os.path.exists", return_value=False), patch("shutil.which", return_value=None), \
            patch("tunnel.urllib.request.urlretrieve") as download:
        assert ensure_cloudflared() is None
        download.assert_not_called()

def test_tunnel_instance_initialization():
    """Ensures CloudflareTunnel initializes with default port."""
    t = CloudflareTunnel(5050)
    assert t.port == 5050
    assert t.is_running is False
    assert t.public_url is None
