"""Web-Dispatch: Routentabelle, duenne Dispatcher und Zugriffsreihenfolge (WEB-001).

Der Vertrag: ``GET_ROUTES`` und ``POST_ROUTES`` bilden exakte Pfade auf
Handlermethoden ab; ``do_GET``/``do_POST`` pruefen Allowlist, Host/Origin und
Token zentral und delegieren nur noch. Diese Tests sind teils strukturell
(AST der Quelle), teils verhaltensbasiert gegen ein echtes Dashboard.

Aufruf: python3 -m unittest tests.unit.test_web_dispatch -v
"""

import ast
import importlib
import json
import re
import socket
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

from tests.unit import test_web_routes

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = SRC / "vibe" / "vibe_web.py"
BASELINE = REPO / "docs" / "baseline.md"

# Zugriffspruefungen gehoeren in den Dispatcher, nicht in die Handler.
ACCESS_HELPERS = ("_client_allowed", "_guard", "_authorized")

# Obergrenze je Dispatcher-Rumpf. Der Startzustand liegt bei ~280 (GET) und
# ~1550 (POST) Zeilen; der Vertrag verlangt duenne Weiterleitungen.
MAX_DISPATCH_LINES = 120


def load_web_module():
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    return importlib.import_module("vibe.vibe_web")


def parse_web():
    return ast.parse(WEB.read_text(encoding="utf-8"), filename=str(WEB))


def class_methods(tree, name="H"):
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return {
                child.name: child
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
    raise AssertionError(f"Klasse {name} in src/vibe/vibe_web.py nicht gefunden")


def self_calls(node):
    """Alle ``self.<name>(...)``-Aufrufe mit ihrer Zeilennummer."""
    calls = []
    for child in ast.walk(node):
        if (
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Attribute)
            and isinstance(child.func.value, ast.Name)
            and child.func.value.id == "self"
        ):
            calls.append((child.func.attr, child.lineno))
    return calls


def first_line(node, predicate):
    lines = [child.lineno for child in ast.walk(node) if predicate(child)]
    return min(lines) if lines else None


def route_tables(test):
    """Laedt die Routentabellen mit sprechenden Fehlern."""
    module = load_web_module()
    tables = {}
    for name in ("GET_ROUTES", "POST_ROUTES"):
        table = getattr(module, name, None)
        test.assertIsInstance(
            table, dict, f"{name} fehlt in src/vibe/vibe_web.py oder ist kein dict"
        )
        test.assertTrue(table, f"{name} ist leer")
        tables[name] = table
    return tables


class RouteTableStructureTest(unittest.TestCase):
    """Routentabelle: Handler aufloesbar, Zugriffspruefung im Dispatcher."""

    @classmethod
    def setUpClass(cls):
        cls.tree = parse_web()
        cls.methods = class_methods(cls.tree)

    def test_route_tables_are_non_empty_dicts_with_handler_entries(self):
        tables = route_tables(self)
        for name, table in tables.items():
            for path, entry in table.items():
                with self.subTest(table=name, path=path):
                    self.assertIsInstance(path, str)
                    handler = getattr(entry, "handler", None)
                    self.assertIsInstance(
                        handler,
                        str,
                        f"{name}[{path!r}] nennt keinen Handler (.handler)",
                    )

    def test_every_handler_resolves_to_a_method_on_h(self):
        tables = route_tables(self)
        for name, table in tables.items():
            for path, entry in table.items():
                with self.subTest(table=name, path=path):
                    self.assertIn(
                        entry.handler,
                        self.methods,
                        f"{name}[{path!r}]: Handler {entry.handler!r} fehlt an H",
                    )
                    self.assertNotIn(
                        entry.handler,
                        ("do_GET", "do_POST"),
                        f"{name}[{path!r}] zeigt auf den Dispatcher selbst",
                    )

    def test_handlers_do_not_perform_the_access_check(self):
        tables = route_tables(self)
        handlers = {
            entry.handler for table in tables.values() for entry in table.values()
        }
        offenders = []
        for handler in sorted(handlers):
            for helper, lineno in self_calls(self.methods[handler]):
                if helper in ACCESS_HELPERS:
                    offenders.append(f"{handler} ruft {helper} (Zeile {lineno})")
        self.assertEqual(
            offenders,
            [],
            "Zugriffspruefung gehoert in den Dispatcher, nicht in den Handler: "
            + "; ".join(offenders),
        )

    def test_dispatchers_are_thin_and_use_the_route_tables(self):
        for dispatcher, table in (("do_GET", "GET_ROUTES"), ("do_POST", "POST_ROUTES")):
            with self.subTest(dispatcher=dispatcher):
                node = self.methods[dispatcher]
                length = node.end_lineno - node.lineno + 1
                self.assertLessEqual(
                    length,
                    MAX_DISPATCH_LINES,
                    f"{dispatcher} hat {length} Zeilen; erwartet hoechstens "
                    f"{MAX_DISPATCH_LINES}. Routing gehoert in {table}.",
                )
                names = {
                    child.id for child in ast.walk(node) if isinstance(child, ast.Name)
                }
                self.assertIn(
                    table, names, f"{dispatcher} nutzt die {table} nicht"
                )

    def test_access_checks_run_before_the_route_lookup(self):
        for dispatcher, table in (("do_GET", "GET_ROUTES"), ("do_POST", "POST_ROUTES")):
            node = self.methods[dispatcher]
            client = first_line(
                node,
                lambda child: (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr == "_client_allowed"
                ),
            )
            guard = first_line(
                node,
                lambda child: (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr == "_guard"
                ),
            )
            lookup = first_line(
                node,
                lambda child: isinstance(child, ast.Name) and child.id == table,
            )
            with self.subTest(dispatcher=dispatcher):
                self.assertIsNotNone(client, f"{dispatcher} ruft _client_allowed nicht")
                self.assertIsNotNone(guard, f"{dispatcher} ruft _guard nicht")
                self.assertIsNotNone(lookup, f"{dispatcher} nutzt {table} nicht")
                self.assertLess(
                    client,
                    lookup,
                    f"{dispatcher}: _client_allowed muss vor dem Routenzugriff laufen",
                )
                self.assertLess(
                    guard,
                    lookup,
                    f"{dispatcher}: _guard muss vor dem Routenzugriff laufen",
                )

    def test_authorization_is_performed_in_the_dispatcher(self):
        for dispatcher in ("do_GET", "do_POST"):
            with self.subTest(dispatcher=dispatcher):
                calls = [name for name, _ in self_calls(self.methods[dispatcher])]
                self.assertIn(
                    "_authorized",
                    calls,
                    f"{dispatcher} muss die Token-/Session-Pruefung selbst ausfuehren",
                )

    def test_route_keys_cover_the_documented_api_surface(self):
        tables = route_tables(self)
        routed = set()
        for table, method in (("GET_ROUTES", "GET"), ("POST_ROUTES", "POST")):
            for path in tables[table]:
                if path.startswith("/api/"):
                    routed.add((method, path))
        rows = re.findall(
            r"^\| API \| `(GET|POST) ([^`]+)` \| ([^|]+?) \|",
            BASELINE.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        documented = {
            (method, path)
            for method, path, status in rows
            if status.strip() != "fehlt" and path.startswith("/api/")
        }
        missing = documented - routed
        self.assertEqual(
            missing,
            set(),
            f"Dokumentierte API-Routen fehlen in den Routentabellen: {sorted(missing)}",
        )
        self.assertNotIn(
            "/api/limits",
            tables["GET_ROUTES"],
            "Die entfernte Route /api/limits darf nicht zurueckkehren",
        )


class DispatchBehaviourTest(test_web_routes.DashboardFixture):
    """Verhalten bleibt gleich: 404, 403, oeffentliche Routen, Login/Logout, Stream."""

    @classmethod
    def setUpClass(cls):
        cls.start_server()

    def same_origin(self):
        return {
            "origin": f"http://127.0.0.1:{self.port}",
            "extra_headers": {"Sec-Fetch-Site": "same-origin"},
        }

    def test_unknown_get_and_post_routes_stay_not_found(self):
        status, body, _ = self.request("GET", "/api/unbekannt", token=self.token)
        self.assertEqual(404, status, body)

        status, body, _ = self.request(
            "POST", "/api/unbekannt", body={}, token=self.token, **self.same_origin()
        )
        self.assertEqual(404, status, body)

    def test_unauthenticated_reads_and_writes_stay_forbidden(self):
        status, body, _ = self.request("GET", "/api/projects", token=None)
        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"], body)

        status, body, _ = self.request(
            "POST",
            "/api/pause",
            body={"name": "proj", "action": "on"},
            token=None,
            **self.same_origin(),
        )
        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"], body)

    def test_unauthenticated_post_without_body_fails_at_authorization(self):
        status, body, _ = self.request(
            "POST", "/api/pause", body=None, token=None, **self.same_origin()
        )
        self.assertEqual(
            403,
            status,
            "Die Zugriffspruefung muss vor dem Body-Parsing greifen; "
            f"erhalten: {status} {body}",
        )
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"], body)

    def test_public_get_routes_stay_reachable_without_a_token(self):
        status, body, headers = self.request("GET", "/", token=None)
        self.assertEqual(200, status, body)
        self.assertIn("text/html", headers.get("Content-Type", ""))

        status, body, _ = self.request("GET", "/api/health", token=None)
        self.assertEqual(200, status, body)
        self.assertEqual("vibe", json.loads(body)["app"], body)

    def test_login_stays_public_and_logout_needs_no_body(self):
        status, body, headers = self.request(
            "POST", "/api/login", body={"token": self.token}, token=None, **self.same_origin()
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)
        cookie = next(
            (value for key, value in headers.items() if key.lower() == "set-cookie"),
            "",
        )
        self.assertIn("vibe_session=", cookie, body)

        status, body, _ = self.request(
            "POST", "/api/logout", body=None, token=self.token, **self.same_origin()
        )
        self.assertEqual(200, status, body)
        self.assertEqual("Abgemeldet", json.loads(body)["message"], body)

    def test_stream_query_token_stays_accepted(self):
        request = (
            f"GET /api/stream?name=proj&kind=run&t={quote(self.token, safe='')} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(request.encode("ascii"))
            chunks = []
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                raw = b"".join(chunks)
        text = raw.decode("utf-8", "replace")
        status_line = text.split("\r\n", 1)[0]
        self.assertIn(
            " 200 ",
            status_line,
            "GET /api/stream muss das Query-Token weiter akzeptieren: " + text,
        )
        self.assertIn("text/event-stream", text.lower(), text)


if __name__ == "__main__":
    unittest.main()
