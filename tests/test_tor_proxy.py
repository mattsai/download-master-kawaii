import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src import tor_proxy


class TorProxyTests(unittest.TestCase):
    def test_http_tor_starts_and_returns_the_proxy_when_port_is_closed(self) -> None:
        process = SimpleNamespace(stdout=iter(["Bootstrapped 100% (done): Done\n"]))
        with patch("src.tor_proxy._process", None), \
                patch("src.tor_proxy._port_open", return_value=False), \
                patch("src.tor_proxy._exit_nodes", return_value=[]), \
                patch("src.tor_proxy.subprocess.Popen", return_value=process) as popen:
            self.assertEqual(tor_proxy.ensure_tor(), "http://127.0.0.1:9080")
        self.assertIn("--HTTPTunnelPort", popen.call_args.args[0])

    def test_a_tor_already_listening_is_reused_not_started_again(self) -> None:
        with patch("src.tor_proxy._port_open", return_value=True), patch("src.tor_proxy.subprocess.Popen") as popen:
            self.assertEqual(tor_proxy.ensure_tor(), "http://127.0.0.1:9080")
        popen.assert_not_called()

    def test_missing_tor_says_how_to_install_it(self) -> None:
        with patch("src.tor_proxy._port_open", return_value=False), \
                patch("src.tor_proxy._exit_nodes", return_value=[]), \
                patch("src.tor_proxy.subprocess.Popen", side_effect=FileNotFoundError), \
                self.assertRaisesRegex(RuntimeError, "winget install TorProject.TorBrowser"):
            tor_proxy.ensure_tor()


if __name__ == "__main__":
    unittest.main()
