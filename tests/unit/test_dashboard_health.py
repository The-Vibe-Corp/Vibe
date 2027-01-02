"""Dashboard-Health-Check ohne Subprozess (CORE-101).

``vibe_services.dashboard_health`` fragt ``/api/health`` der eigenen Oberfläche ab
und akzeptiert nur eine Antwort mit ``app == "vibe"`` und passender
Instanzkennung. Geprüft wird das Verhalten gegen einen lokalen Fake-Server
auf Loopback: gültige Antwort, fremde ``app``, fremde Instanz, fehlende
Instanzdatei, kein Server, Timeout und der Nachweis, dass kein Subprozess
mehr gestartet wird. Kein Test setzt ``curl`` voraus.

Aufruf: python3 -m unittest tests.unit.test_dashboard_health -v
"""

import http.server
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_paths, vibe_services  # noqa: E402


def _free_port():
    """Liefert einen aktuell freien TCP-Port auf 127.0.0.1."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _can_bind_ipv6_loopback():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as sock:
            sock.bind(("::1", 0))
        return True
    except OSError:
        return False


IPV6_LOOPBACK = _can_bind_ipv6_loopback()


class _HealthHandler(http.server.BaseHTTPRequestHandler):
    """Antwortet auf jeden GET mit der konfigurierten JSON-Nutzlast."""

    def do_GET(self):
        server = self.server
        if server.delay:
            # Der langsame Server wartet, bis der Client aufgibt oder der
            # Test ihn freigibt; so bleibt der Thread sauber beendbar.
            server.release.wait(server.delay)
            if server.release.is_set():
                return
        if self.path != "/api/health":
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps(server.payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _ThreadingHTTPServerV6(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6


class FakeHealthServer:
    """Kleiner HTTP-Server für Loopback mit ephemerem Port."""

    def __init__(self, payload, delay=0.0, family=socket.AF_INET):
        if family == socket.AF_INET6:
            self.httpd = _ThreadingHTTPServerV6(("::1", 0), _HealthHandler)
            self.bind = "::1"
        else:
            self.httpd = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), _HealthHandler
            )
            self.bind = "127.0.0.1"
        self.httpd.payload = payload
        self.httpd.delay = delay
        self.httpd.release = threading.Event()
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True
        )
        self.thread.start()

    def stop(self):
        self.httpd.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class DashboardHealthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        root = Path(self.tmp.name)
        self.runtime = root / "runtime"
        self.runtime.mkdir()
        # ``web.instance`` zeigt ausschließlich in ein temporäres
        # Laufzeitverzeichnis; keine produktive HOME/VIBE-Konfiguration.
        self.paths = vibe_paths.Paths(
            profile="test",
            workspace=str(root / "workspace"),
            source=str(root / "source"),
            install=str(root / "install"),
            runtime=str(self.runtime),
            state=str(root / "state"),
            data=str(root / "data"),
            code_bin=str(root / "bin"),
            config_file=str(root / "state" / "vibe.json"),
            agents_dir=str(root / "agents"),
            ui_port=_free_port(),
            opencode_port=0,
            ui_bind="127.0.0.1",
            container="",
        )
        self.current = mock.patch.object(
            vibe_paths, "current", side_effect=lambda: self.paths
        )
        self.current.start()
        self.addCleanup(self.current.stop)

    def start_server(self, payload, delay=0.0, family=socket.AF_INET):
        server = FakeHealthServer(payload, delay=delay, family=family)
        self.addCleanup(server.stop)
        return server

    def write_instance(self, value):
        (self.runtime / "web.instance").write_text(value, encoding="utf-8")

    def test_valid_health_response_returns_payload(self):
        self.write_instance("inst-1")
        payload = {"ok": True, "app": "vibe", "instance": "inst-1"}
        server = self.start_server(payload)

        data = vibe_services.dashboard_health("127.0.0.1", server.port)

        self.assertEqual(data, payload)

    def test_foreign_app_is_rejected(self):
        self.write_instance("inst-1")
        server = self.start_server({"app": "other", "instance": "inst-1"})

        self.assertIsNone(vibe_services.dashboard_health("127.0.0.1", server.port))

    def test_foreign_instance_is_rejected(self):
        self.write_instance("expected")
        server = self.start_server({"app": "vibe", "instance": "other"})

        self.assertIsNone(vibe_services.dashboard_health("127.0.0.1", server.port))

    def test_missing_instance_file_accepts_valid_app(self):
        # Bestehendes Verhalten: ohne Datei ist ``expected`` leer und die
        # Instanzkennung wird nicht geprüft.
        payload = {"app": "vibe", "instance": "anything"}
        server = self.start_server(payload)

        self.assertEqual(
            vibe_services.dashboard_health("127.0.0.1", server.port), payload
        )

    def test_explicit_instance_accepts_matching_response_regardless_of_web_instance(
        self,
    ):
        self.write_instance("andere-instanz")
        payload = {"app": "vibe", "instance": "erwartete-instanz"}
        server = self.start_server(payload)

        data = vibe_services.dashboard_health(
            "127.0.0.1", server.port, instance="erwartete-instanz"
        )

        self.assertEqual(data, payload)

    def test_explicit_instance_rejects_a_response_for_another_instance(self):
        self.write_instance("laufende-instanz")
        payload = {"app": "vibe", "instance": "laufende-instanz"}
        server = self.start_server(payload)

        self.assertIsNone(
            vibe_services.dashboard_health(
                "127.0.0.1", server.port, instance="erwartete-instanz"
            )
        )

    def test_no_server_returns_none(self):
        self.write_instance("inst-1")

        started = time.monotonic()
        data = vibe_services.dashboard_health("127.0.0.1", _free_port())
        elapsed = time.monotonic() - started

        self.assertIsNone(data)
        self.assertLess(elapsed, 5.0)

    def test_timeout_returns_none(self):
        self.write_instance("inst-1")
        server = self.start_server({"app": "vibe", "instance": "inst-1"}, delay=5.0)

        started = time.monotonic()
        data = vibe_services.dashboard_health("127.0.0.1", server.port)
        elapsed = time.monotonic() - started

        self.assertIsNone(data)
        self.assertLess(elapsed, 5.0, "Health-Check muss nach ~2 s aufgeben")

    def test_does_not_start_subprocess(self):
        # Der Nachweis der Umstellung: Für den Health-Check darf kein
        # Subprozess gestartet werden. Auf dem alten curl-Stand schlägt
        # dieser Fall mit der AssertionError aus dem Mock fehl.
        self.write_instance("inst-1")
        payload = {"ok": True, "app": "vibe", "instance": "inst-1"}
        server = self.start_server(payload)

        refusal = AssertionError("dashboard_health darf keinen Subprozess starten")
        with mock.patch.object(
            vibe_services.subprocess, "run", side_effect=refusal
        ), mock.patch.object(
            vibe_services.subprocess, "Popen", side_effect=refusal
        ):
            data = vibe_services.dashboard_health("127.0.0.1", server.port)

        self.assertEqual(data, payload)

    @unittest.skipUnless(IPV6_LOOPBACK, "IPv6-Loopback ::1 ist nicht bindbar")
    def test_ipv6_bind_is_queried(self):
        self.write_instance("inst-1")
        payload = {"ok": True, "app": "vibe", "instance": "inst-1"}
        server = self.start_server(payload, family=socket.AF_INET6)

        data = vibe_services.dashboard_health("::1", server.port)

        self.assertEqual(data, payload)

    @unittest.skipUnless(IPV6_LOOPBACK, "IPv6-Loopback ::1 ist nicht bindbar")
    def test_bracketed_ipv6_bind_is_queried(self):
        # Die Klammerform ist die übliche Schreibweise aus URLs und muss
        # genauso abgefragt werden wie die nackte Adresse.
        self.write_instance("inst-1")
        payload = {"ok": True, "app": "vibe", "instance": "inst-1"}
        server = self.start_server(payload, family=socket.AF_INET6)

        data = vibe_services.dashboard_health("[::1]", server.port)

        self.assertEqual(data, payload)


if __name__ == "__main__":
    unittest.main()
