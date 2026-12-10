"""HTTP-Client für den opencode-Server ohne Kennwort in der Kommandozeile.

``vibe.opencode_client.request`` erreicht den lokalen Server direkt per HTTP.
Das Kennwort geht ausschließlich als ``Authorization: Basic``-Header über die
Leitung; es gibt keinen Subprozess und damit keine Prozess-Kommandozeile, auf
der ein Kennwort sichtbar werden könnte. Geprüft wird gegen einen Fake-Server
auf Loopback mit ephemerem Port: Erfolg, exakter Auth-Header, falsches und
fehlendes Kennwort, Server ohne Auth-Anforderung, Transportfehler, Timeout,
Header-Durchreichung und die Abwesenheit von Subprozessen.

Aufruf: python3 -m unittest tests.unit.test_opencode_client -v
"""

import ast
import base64
import http.server
import inspect
import json
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import opencode_client  # noqa: E402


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


class _Handler(http.server.BaseHTTPRequestHandler):
    """Antwortet pfadbasiert und protokolliert Methode, Pfad und Header."""

    def _handle(self):
        server = self.server
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        server.requests.append({
            "method": self.command,
            "path": self.path,
            "headers": dict(self.headers.items()),
            "body": raw,
        })
        if server.delay:
            # Der langsame Server wartet, bis der Client aufgibt oder der
            # Test ihn freigibt; so bleibt der Thread sauber beendbar.
            server.release.wait(server.delay)
            if server.release.is_set():
                return
        expected = server.expected_authorization
        if expected is not None and \
                self.headers.get("Authorization", "") != expected:
            self._send(401, b'{"error": "unauthorized"}')
            return
        route = server.routes.get(self.path)
        if route is None:
            self._send(404, b"{}")
            return
        status, payload = route
        self._send(status, payload)

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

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
    opencode-Servers; jede Anfrage landet mit ihren Headern in ``requests``.
    """

    def __init__(self, routes, required_password=None, delay=0.0):
        self.httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _Handler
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

    def url(self, path="/api/info"):
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def stop(self):
        self.httpd.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class OpenCodeClientRequestTest(unittest.TestCase):
    def start_server(self, routes, required_password=None, delay=0.0):
        server = FakeOpenCodeServer(
            routes, required_password=required_password, delay=delay
        )
        self.addCleanup(server.stop)
        return server

    def test_correct_password_returns_status_and_body(self):
        password = "client-pw-4711"
        body = b'{"version": "2.1.0"}'
        server = self.start_server(
            {"/api/info": (200, body)}, required_password=password
        )

        status, received = opencode_client.request(
            "GET", server.url("/api/info"), password=password
        )

        self.assertEqual(200, status)
        self.assertIsInstance(received, bytes)
        self.assertEqual(body, received)
        self.assertEqual(1, len(server.requests))
        self.assertEqual("GET", server.requests[0]["method"])
        self.assertEqual("/api/info", server.requests[0]["path"])
        self.assertEqual(
            _basic_auth(password),
            server.requests[0]["headers"].get("Authorization"),
            "Kennwort muss als exakter Basic-Auth-Header ankommen",
        )

    def test_wrong_password_is_rejected_with_status_and_body(self):
        server = self.start_server(
            {"/api/info": (200, b'{"version": "1.0"}')},
            required_password="richtig-pw",
        )

        status, received = opencode_client.request(
            "GET", server.url("/api/info"), password="falsch-pw"
        )

        self.assertEqual(401, status)
        self.assertEqual(b'{"error": "unauthorized"}', received)
        self.assertEqual(
            _basic_auth("falsch-pw"),
            server.requests[0]["headers"].get("Authorization"),
        )

    def test_missing_password_is_rejected_by_auth_required_server(self):
        server = self.start_server(
            {"/api/info": (200, b'{"version": "1.0"}')},
            required_password="geheim",
        )

        status, received = opencode_client.request(
            "GET", server.url("/api/info")
        )

        self.assertEqual(401, status)
        self.assertEqual(b'{"error": "unauthorized"}', received)
        self.assertNotIn(
            "Authorization", server.requests[0]["headers"],
            "Ohne Kennwort darf kein Authorization-Header gesendet werden",
        )

    def test_server_without_auth_returns_body_without_authorization(self):
        body = b'{"version": "3.0"}'
        server = self.start_server({"/api/info": (200, body)})

        status, received = opencode_client.request(
            "GET", server.url("/api/info")
        )

        self.assertEqual(200, status)
        self.assertEqual(body, received)
        self.assertNotIn(
            "Authorization", server.requests[0]["headers"],
            "Ein Server ohne Auth-Anforderung bekommt keinen Auth-Header",
        )

    def test_post_body_arrives_exactly_with_matching_content_length(self):
        """Vorbedingung: Loopback-Fake-Server mit POST-Route.

        Aktion: POST mit ``bytes``-Rumpf und mit ``str``-Rumpf (UTF-8).
        Erwartung: der Rumpf kommt bytegenau an und ``Content-Length`` ist
        die Byte-Länge, nicht die Zeichenzahl. Fehlerfall: gesendeter Rumpf
        weicht ab oder die Länge ist falsch.
        """
        server = self.start_server(
            {"/api/credential": (200, b'{"ok":true}')}
        )
        cases = (
            (b'{"a": 1}', b'{"a": 1}'),
            ('{"name": "Grüße"}', '{"name": "Grüße"}'.encode("utf-8")),
        )
        for body, expected in cases:
            with self.subTest(body=body):
                before = len(server.requests)

                status, received = opencode_client.request(
                    "POST", server.url("/api/credential"), body=body
                )

                self.assertEqual((200, b'{"ok":true}'), (status, received))
                self.assertEqual(before + 1, len(server.requests))
                seen = server.requests[-1]
                self.assertEqual("POST", seen["method"])
                self.assertEqual(expected, seen["body"])
                self.assertEqual(
                    str(len(expected)), seen["headers"].get("Content-Length")
                )

    def test_no_server_returns_transport_failure_quickly(self):
        url = "http://127.0.0.1:%d/api/info" % _free_port()

        started = time.monotonic()
        result = opencode_client.request("GET", url, password="geheim")
        elapsed = time.monotonic() - started

        self.assertEqual((0, b""), result)
        self.assertLess(elapsed, 5.0)

    def test_timeout_returns_transport_failure_quickly(self):
        server = self.start_server(
            {"/api/info": (200, b'{"version": "1.0"}')}, delay=5.0
        )

        started = time.monotonic()
        result = opencode_client.request(
            "GET", server.url("/api/info"), timeout=0.3
        )
        elapsed = time.monotonic() - started

        self.assertEqual((0, b""), result)
        self.assertLess(elapsed, 3.0, "Der Client muss nach dem Timeout aufgeben")

    def test_optional_headers_are_forwarded(self):
        password = "header-passwort"
        body = b'{"version": "4.0"}'
        server = self.start_server(
            {"/api/info": (200, body)}, required_password=password
        )
        headers = {
            "Authorization": _basic_auth(password),
            "X-Test": "durchgereicht",
        }

        status, received = opencode_client.request(
            "GET", server.url("/api/info"), headers=headers
        )

        self.assertEqual((200, body), (status, received))
        seen = server.requests[0]["headers"]
        self.assertEqual(_basic_auth(password), seen.get("Authorization"))
        self.assertEqual("durchgereicht", seen.get("X-Test"))


class OpenCodeClientProcessSafetyTest(unittest.TestCase):
    """Der Client startet keinen Prozess; kein argv enthält ``opencode:``."""

    def test_request_starts_no_subprocess_and_keeps_password_off_argv(self):
        password = "argv-pw-0815"
        body = b'{"version": "2.1.0"}'
        server = FakeOpenCodeServer(
            {"/api/info": (200, body)}, required_password=password
        )
        self.addCleanup(server.stop)
        started = []

        def refuse(*args, **kwargs):
            argv = args[0] if args else kwargs.get("args", [])
            if isinstance(argv, (str, bytes)):
                argv = [argv]
            started.append([str(argument) for argument in argv])
            raise AssertionError(
                "opencode_client darf keinen Subprozess starten"
            )

        patchers = [
            mock.patch.object(subprocess, "run", refuse),
            mock.patch.object(subprocess, "Popen", refuse),
        ]
        module_subprocess = getattr(opencode_client, "subprocess", None)
        if module_subprocess is not None and module_subprocess is not subprocess:
            patchers.extend([
                mock.patch.object(module_subprocess, "run", refuse),
                mock.patch.object(module_subprocess, "Popen", refuse),
            ])
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        status, received = opencode_client.request(
            "GET", server.url("/api/info"), password=password
        )

        self.assertEqual((200, body), (status, received))
        self.assertEqual([], started, "Es darf kein Prozess gestartet werden")
        flattened = " ".join(
            argument for argv in started for argument in argv
        )
        self.assertNotIn(
            "opencode:",
            flattened,
            "Kein argv darf eine opencode:<Kennwort>-Angabe enthalten",
        )

    def test_module_does_not_import_subprocess(self):
        tree = ast.parse(inspect.getsource(opencode_client))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {alias.name.split(".")[0] for alias in node.names}
                self.assertNotIn("subprocess", names)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotEqual("subprocess", node.module)


if __name__ == "__main__":
    unittest.main()
