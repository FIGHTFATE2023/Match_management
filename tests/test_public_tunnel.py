"""公网入口回归；网络、隧道进程均使用替身，不创建外部入口。"""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
import tunnel


class PublicTunnelTests(unittest.TestCase):
    def test_legacy_entry_invokes_main_and_exposes_help(self):
        result = subprocess.run([sys.executable, str(ROOT / 'backend/public_tunnel.py'), '--help'], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0)
        self.assertIn(b'--tunnel', result.stdout)
        self.assertIn(b'--port', result.stdout)

    def test_local_probe_uses_current_event_entry_without_proxy(self):
        response = MagicMock(status=200)
        response.read.return_value = '<title>比赛管理系统</title><h1>选择你要进入的赛事</h1>'.encode()
        response.__enter__.return_value = response
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(tunnel.urllib.request, 'build_opener', return_value=opener), patch.object(tunnel.urllib.request, 'ProxyHandler') as proxy:
            self.assertTrue(tunnel.http_alive(9999))
            proxy.assert_called_once_with({})
            self.assertEqual(opener.open.call_args.args[0].full_url, 'http://127.0.0.1:9999/events/')
            response.read.return_value = b'<html>Another server</html>'
            self.assertFalse(tunnel.http_alive(9999))

    def test_reuses_existing_backend_and_does_not_spawn_second_server(self):
        with patch.object(tunnel, 'http_alive', return_value=True), patch.object(tunnel.subprocess, 'Popen') as start, patch('sys.stdout', io.StringIO()):
            self.assertIsNone(tunnel.ensure_app(8768))
            start.assert_not_called()

    def test_startup_failure_stops_only_its_new_backend(self):
        process = MagicMock()
        process.poll.return_value = 1
        with patch.object(tunnel, 'http_alive', return_value=False), patch.object(tunnel, 'port_in_use', return_value=False), patch.object(tunnel.subprocess, 'Popen', return_value=process), patch.object(tunnel, 'stop') as stop, patch('sys.stdout', io.StringIO()):
            with self.assertRaises(RuntimeError): tunnel.ensure_app(8768)
            stop.assert_called_once_with(process)

    def test_public_probe_checks_current_entry_with_tls_validation(self):
        connection = MagicMock()
        connection.recv.side_effect = [('HTTP/1.1 200 OK\r\n\r\n比赛管理系统 选择你要进入的赛事').encode(), b'']
        tls = MagicMock()
        tls.wrap_socket.return_value.__enter__.return_value = connection
        with patch.object(tunnel.urllib.request, 'build_opener') as opener, patch.object(tunnel.ssl, 'create_default_context', return_value=tls), patch.object(tunnel.socket, 'create_connection') as connect, patch.object(tunnel.socket, 'gethostbyname', return_value='203.0.113.1'):
            opener.return_value.open.side_effect = OSError('DNS blocked')
            self.assertTrue(tunnel.probe_public('https://test-name.trycloudflare.com'))
            request = connection.sendall.call_args.args[0]
            self.assertIn(b'GET /events/ HTTP/1.1', request)
            self.assertIn(b'Host: test-name.trycloudflare.com', request)
            self.assertEqual(tls.wrap_socket.call_args.kwargs['server_hostname'], 'test-name.trycloudflare.com')
            connect.assert_called_once_with(('203.0.113.1', 443), timeout=4)

    def test_public_probe_prefers_normal_https_without_rebuilding_healthy_tunnel(self):
        response = MagicMock(status=200)
        response.read.return_value = '比赛管理系统 选择你要进入的赛事'.encode()
        response.__enter__.return_value = response
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(tunnel.urllib.request, 'build_opener', return_value=opener), patch.object(tunnel.socket, 'create_connection') as fallback:
            self.assertTrue(tunnel.probe_public('https://working.trycloudflare.com'))
            self.assertEqual(opener.open.call_args.args[0].full_url, 'https://working.trycloudflare.com/events/')
            fallback.assert_not_called()

    def test_old_closed_tunnel_address_is_not_published_after_retry_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            url_file = Path(temporary) / 'public-url.txt'
            first = MagicMock(log_lines=[])
            first.start.return_value = 'https://closed.trycloudflare.com'
            second = MagicMock()
            second.start.side_effect = RuntimeError('failed')
            with patch.object(sys, 'argv', ['public_tunnel.py']), patch.object(tunnel, 'LOCAL', Path(temporary)), patch.object(tunnel, 'URL_FILE', url_file), patch.object(tunnel, 'ensure_app', return_value=None), patch.object(tunnel, 'build_tunnel', side_effect=[first, second, second]), patch.object(tunnel, 'probe_public', return_value=False), patch('sys.stdout', io.StringIO()):
                self.assertEqual(tunnel.main(), 1)
            self.assertFalse(url_file.exists())
            first.close.assert_called_once()

    def test_port_uses_environment_and_validates_range(self):
        with patch.dict(os.environ, PORT='9123'), patch.object(sys, 'argv', ['public_tunnel.py']), patch.object(tunnel, 'ensure_app', side_effect=RuntimeError('stop')) as ensure, patch.object(tunnel, 'URL_FILE', MagicMock()), patch('sys.stdout', io.StringIO()):
            self.assertEqual(tunnel.main(), 1)
            ensure.assert_called_once_with(9123)
        with patch.object(sys, 'argv', ['public_tunnel.py', '--port', '65536']), patch('sys.stderr', io.StringIO()):
            with self.assertRaises(SystemExit) as result: tunnel.main()
            self.assertEqual(result.exception.code, 2)
