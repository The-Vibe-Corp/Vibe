"""opencode-Health-Check ohne curl und ohne Kennwort in der Kommandozeile (CORE-103).

``vibe_services.server_health`` fragt ``/api/info`` per HTTP-Client mit
Basic-Auth-Header ab. Der frühere Endpunkt ``/global/health`` bleibt nur ohne
Kennwort ein Rückfall. Geprüft wird das Verhalten gegen einen lokalen
Fake-Server auf Loopback: Erfolg ohne Kennwort, exakter
``Authorization``-Header, falsche/fehlende Anmeldung, Rückfall-Endpunkt,
Versions- und Healthy-Validierung, kein Subprozess und kein Kennwort in einer
Prozess-Kommandozeile.

Aufruf: python3 -m unittest tests.unit.test_server_health -v
"""

import base64
import http.server
import json
import socket
import subprocess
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


def _basic_auth(password):
    """Erwarteter Basic-Auth-Header für ``opencode:<Kennwort>``."""
    token = base64.b64encode(
        ("opencode:" + password).encode("utf-8")
    ).decode("ascii")
    return "Basic " + token


class _JSONHandler(http.server.BaseHTTPRequestHandler):
    """Antwortet pfadbasiert und protokolliert Methode, Pfad und Auth-Header."""

    def do_GET(self):
        server = self.server
        authorization = self.headers.get("Authorization", "")
        server.requests.append(
            {"method": self.command, "path": self.path,
             "authorization": authorization}
        )
        if server.delay:
            # Der langsame Server wartet, bis der Client aufgibt oder der
            # Test ihn freigibt; so bleibt der Thread sauber beendbar.
            server.release.wait(server.delay)
            if server.release.is_set():
                return
        expected = server.expected_authorization
        if expected is not None and authorization != expected:
            self._send(401, {"error": "unauthorized"})
            return
        route = server.routes.get(self.path)
        if route is None:
            self._send(404, {})
            return
        status, payload = route
        self._send(status, payload)

    def _send(self, status, payload):
        if isinstance(payload, (dict, list)):
            body = json.dumps(payload).encode("utf-8")
        elif isinstance(payload, str):
            body = payload.encode("utf-8")
        else:
            body = bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class FakeOpenCodeServer:
    """Kleiner HTTP-Server für Loopback mit ephemerem Port.

    ``required_password`` aktiviert exakt die Basic-Auth-Prüfung des lokalen
    opencode-Servers; jede Anfrage landet mit ihrem Auth-Header in
    ``requests``.
    """

    def __init__(self, routes, required_password=None, delay=0.0):
        self.httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _JSONHandler
        )
        self.httpd.daemon_threads = True
        self.httpd.routes = dict(routes)
        self.httpd.delay = delay
        self.httpd.release = threading.Event()
        self.httpd.requests = []
        self.httpd.expected_authorization = (
            _basic_auth(required_password) if required_password is not None
            else None
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    @property
    def requests(self):
        return self.httpd.requests

    def route(self, path, status, payload):
        self.httpd.routes[path] = (status, payload)

    def clear_requests(self):
        self.httpd.requests.clear()

    def stop(self):
        self.httpd.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class ServerHealthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.password_file = self.runtime / "opencode.password"

    def use_port(self, port):
        """Patcht ``vibe_paths.current`` auf ein temporäres Laufzeitprofil."""
        paths = vibe_paths.Paths(
            profile="test",
            workspace=str(self.root / "workspace"),
            source=str(self.root / "source"),
            install=str(self.root / "install"),
            runtime=str(self.runtime),
            state=str(self.root / "state"),
            data=str(self.root / "data"),
            code_bin=str(self.root / "bin"),
            config_file=str(self.root / "state" / "vibe.json"),
            agents_dir=str(self.root / "agents"),
            ui_port=_free_port(),
            opencode_port=port,
            ui_bind="127.0.0.1",
            container="",
        )
        patcher = mock.patch.object(
            vibe_paths, "current", side_effect=lambda: paths
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def start_server(self, routes, required_password=None, delay=0.0):
        server = FakeOpenCodeServer(
            routes, required_password=required_password, delay=delay
        )
        self.addCleanup(server.stop)
        self.use_port(server.port)
        return server

    def write_password(self, value):
        self.password_file.write_text(value + "\n", encoding="utf-8")

    def assert_json_text(self, result, expected):
        self.assertIsInstance(result, str)
        self.assertEqual(json.loads(result), expected)

    # --- /api/info (moderner Endpunkt) ---------------------------------

    def test_modern_endpoint_without_password_returns_json_text(self):
        payload = {"version": "1.0.4", "pid": 123}
        server = self.start_server({"/api/info": (200, payload)})

        result = vibe_services.server_health()

        self.assert_json_text(result, payload)
        self.assertEqual(
            [request["path"] for request in server.requests], ["/api/info"]
        )
        self.assertEqual(server.requests[0]["authorization"], "")

    def test_modern_endpoint_sends_exact_basic_auth_header(self):
        password = "test-pw-4711"
        self.write_password(password)
        payload = {"version": "2.1.0"}
        server = self.start_server(
            {"/api/info": (200, payload)}, required_password=password
        )

        result = vibe_services.server_health()

        self.assert_json_text(result, payload)
        self.assertEqual(len(server.requests), 1)
        self.assertEqual(server.requests[0]["path"], "/api/info")
        self.assertEqual(
            server.requests[0]["authorization"], _basic_auth(password)
        )

    def test_wrong_password_is_rejected(self):
        self.write_password("falsches-kennwort")
        server = self.start_server(
            {"/api/info": (200, {"version": "1.0"})},
            required_password="richtiges-kennwort",
        )

        self.assertIsNone(vibe_services.server_health())

    def test_missing_password_is_rejected_by_auth_required_server(self):
        server = self.start_server(
            {"/api/info": (200, {"version": "1.0"})},
            required_password="geheim",
        )

        self.assertIsNone(vibe_services.server_health())
        self.assertEqual(server.requests[0]["authorization"], "")

    # --- /global/health (Rückfall für ältere Installationen) -----------

    def test_legacy_global_health_is_used_without_password(self):
        payload = {"healthy": True, "version": "0.8.2"}
        server = self.start_server({
            "/api/info": (404, {}),
            "/global/health": (200, payload),
        })

        result = vibe_services.server_health()

        self.assert_json_text(result, payload)
        self.assertEqual(
            [request["path"] for request in server.requests],
            ["/api/info", "/global/health"],
        )

    def test_legacy_global_health_requires_healthy_true(self):
        server = self.start_server({
            "/api/info": (404, {}),
            "/global/health": (200, {}),
        })
        for healthy in (False, "true", 1, None):
            payload = {"version": "0.8.2"}
            if healthy is not None:
                payload["healthy"] = healthy
            with self.subTest(healthy=healthy):
                server.route("/global/health", 200, payload)
                self.assertIsNone(vibe_services.server_health())

    def test_legacy_global_health_is_not_queried_with_password(self):
        password = "streng-geheim"
        self.write_password(password)
        server = self.start_server(
            {
                "/api/info": (404, {}),
                "/global/health": (200, {"healthy": True,
                                          "version": "0.8.2"}),
            },
            required_password=password,
        )

        self.assertIsNone(vibe_services.server_health())

        requested = [request["path"] for request in server.requests]
        self.assertNotIn("/global/health", requested)

    # --- Antwortprüfung -------------------------------------------------

    def test_modern_endpoint_requires_nonempty_string_version(self):
        server = self.start_server({
            "/api/info": (200, {"version": "1.0"}),
            "/global/health": (404, {}),
        })
        for payload in (
            {},
            {"version": None},
            {"version": 7},
            {"version": ""},
            {"version": "   "},
        ):
            with self.subTest(payload=payload):
                server.route("/api/info", 200, payload)
                self.assertIsNone(vibe_services.server_health())

    # --- Kein Subprozess, kein Kennwort in der Kommandozeile ------------

    def test_does_not_start_subprocess(self):
        payload = {"version": "1.0.4"}
        server = self.start_server({"/api/info": (200, payload)})

        refusal = AssertionError(
            "server_health darf keinen Subprozess starten"
        )
        with mock.patch.object(
            vibe_services.subprocess, "run", side_effect=refusal
        ):
            with mock.patch.object(
                vibe_services.subprocess, "Popen", side_effect=refusal
            ):
                result = vibe_services.server_health()

        self.assert_json_text(result, payload)

    def test_password_is_not_passed_on_a_process_command_line(self):
        password = "geheim-4711"
        self.write_password(password)
        payload = {"version": "1.0.4"}
        self.start_server(
            {"/api/info": (200, payload)}, required_password=password
        )

        started = []

        def record_process(args, **kwargs):
            started.append(list(args))
            return subprocess.CompletedProcess(
                args, 0, stdout=json.dumps(payload), stderr=""
            )

        with mock.patch.object(
            vibe_services.subprocess, "run", side_effect=record_process
        ):
            result = vibe_services.server_health()

        self.assert_json_text(result, payload)
        flattened = " ".join(
            str(argument) for argv in started for argument in argv
        )
        self.assertNotIn(
            password,
            flattened,
            "Kennwort darf in keiner Prozess-Kommandozeile stehen",
        )
        self.assertEqual(
            started, [], "server_health darf keinen Prozess starten"
        )

    # --- Kein Server / Timeout -----------------------------------------

    def test_no_server_returns_none_quickly(self):
        self.use_port(_free_port())

        started = time.monotonic()
        result = vibe_services.server_health()
        elapsed = time.monotonic() - started

        self.assertIsNone(result)
        self.assertLess(elapsed, 5.0)

    def test_timeout_returns_none_quickly(self):
        server = self.start_server(
            {"/api/info": (200, {"version": "1.0"})}, delay=5.0
        )

        started = time.monotonic()
        result = vibe_services.server_health()
        elapsed = time.monotonic() - started

        self.assertIsNone(result)
        self.assertLess(elapsed, 5.0, "Health-Check muss nach ~2 s aufgeben")

    # --- HTTP-Client aus RUN-104 ---------------------------------------

    def test_http_get_json_forwards_optional_headers(self):
        password = "client-passwort"
        payload = {"version": "3.0"}
        server = self.start_server(
            {"/api/info": (200, payload)}, required_password=password
        )

        data = vibe_services.http_get_json(
            "127.0.0.1",
            server.port,
            "/api/info",
            timeout=2,
            headers={"Authorization": _basic_auth(password)},
        )

        self.assertEqual(data, payload)

    def test_http_get_json_returns_none_for_non_2xx(self):
        server = self.start_server({"/api/info": (500, {"error": "kaputt"})})

        self.assertIsNone(
            vibe_services.http_get_json(
                "127.0.0.1", server.port, "/api/info", timeout=2
            )
        )

    def test_http_get_json_returns_none_for_invalid_json(self):
        server = self.start_server({"/api/info": (200, "kein-json")})

        self.assertIsNone(
            vibe_services.http_get_json(
                "127.0.0.1", server.port, "/api/info", timeout=2
            )
        )


if __name__ == "__main__":
    unittest.main()
