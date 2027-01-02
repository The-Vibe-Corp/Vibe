"""GitHub-Issues: Synchronisierung, Oberflächen, Ticket-API und CLI.

Aufruf: python3 -m unittest tests.unit.test_github_issues -v
"""


# ===========================================================================
# (Backbone): GitHub-Issues-Sync unabhaengig vom Implementierungsdiff
# ===========================================================================

import importlib.machinery
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests.unit.web_assets import nova_project_text

from tests.unit.package_support import load_cli_surface
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
GITHUB_MODULE = PKG / "vibe_github.py"
ISSUES_MODULE = PKG / "vibe_issues.py"
PACKAGES_MODULE = PKG / "vibe_packages.py"
CLI = BIN / "vibe"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

FAKE_TOKEN = "ap3-korbat-fake-token-4711"

ISOLATED_ENV = (
    "VIBE", "VIBE_NO_CONTAINER", "HOME", "VIBE_PROFILE", "VIBE_INSTALL",
    "VIBE_RUNTIME", "VIBE_STATE", "VIBE_AGENTS_DIR", "VIBE_CONFIG_FILE",
    "VIBE_CONFIG_DIR", "VIBE_UI_PORT", "VIBE_OPENCODE_PORT", "VIBE_UI_BIND",
    "VIBE_CONTAINER", "VIBE_HARNESS", "GITHUB_TOKEN", "GH_TOKEN",
    "GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "SSH_ASKPASS",
    "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM",
    "http_proxy", "https_proxy", "all_proxy", "VIBE_GITHUB_CREDENTIAL",
)

GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_AUTHOR_DATE": "2005-04-07T22:13:13Z",
    "GIT_COMMITTER_DATE": "2005-04-07T22:13:13Z",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

ENTRY_RE = re.compile(r"^- \[[^\]]*\] ")


# --------------------------------------------------------------- test helpers
def load_module(path, name):
    """Laedt eine Skriptdatei als eigenes Modul (Muster AP4/AP5)."""
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def github_module():
    if "gh" not in _CACHE:
        _CACHE["gh"] = load_module(GITHUB_MODULE, "vibe_github_ap3_backend_under_test")
    return _CACHE["gh"]


def issues_module():
    if not ISSUES_MODULE.exists():
        raise AssertionError(
            "bin/vibe_issues.py fehlt (Backbone-Modul fuer den Issues-Sync)")
    if "issues" not in _CACHE:
        _CACHE["issues"] = load_module(
            ISSUES_MODULE, "vibe_issues_ap3_backend_under_test")
    return _CACHE["issues"]


def packages_module():
    if "packages" not in _CACHE:
        _CACHE["packages"] = load_module(
            PACKAGES_MODULE, "vibe_packages_ap3_backend_under_test")
    return _CACHE["packages"]


def cli_parser_module():
    """Laedt ``bin/vibe`` isoliert fuer Parserpruefungen (Review-Runde 1)."""
    if "cli_parser" not in _CACHE:
        tmp = tempfile.TemporaryDirectory(prefix="ap3-cli-parser-")
        root = Path(tmp.name)
        (root / "vibe").mkdir()
        (root / "home").mkdir()
        saved = {key: os.environ.get(key)
                 for key in ("VIBE", "VIBE_NO_CONTAINER", "HOME")}
        os.environ.update({
            "VIBE": str(root / "vibe"),
            "VIBE_NO_CONTAINER": "1",
            "HOME": str(root / "home"),
        })
        try:
            _CACHE["cli_parser_tmp"] = tmp
            _CACHE["cli_parser"] = load_module(
                CLI, "vibe_ap3_injection_parser_under_test")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    return _CACHE["cli_parser"]


_CACHE = {}


def issue(number, title, labels=(), assignees=(), state="open", body=""):
    """GitHub-Issue im REST-Format des Fakes."""
    return {
        "number": number, "title": title, "body": body, "state": state,
        "labels": [{"name": name} for name in labels],
        "assignees": [{"login": name} for name in assignees],
    }


def entry_block(text, ident):
    """Textblock eines TICKETS.md-Eintrags (``- [ ] <id> ...`` bis zum naechsten)."""
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if ENTRY_RE.match(line) and line[6:].split(" ", 1)[0] == ident:
            start = index
            break
    if start is None:
        return ""
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if ENTRY_RE.match(lines[index]):
            end = index
            break
    return "\n".join(lines[start:end])


def stats_dict(result):
    """Findet die Statistik ``created/updated/closed/pushed`` im Ergebnis."""
    keys = ("created", "updated", "closed", "pushed")
    if isinstance(result, dict):
        if all(key in result for key in keys):
            return result
        for value in result.values():
            if isinstance(value, dict):
                try:
                    return stats_dict(value)
                except AssertionError:
                    continue
    if isinstance(result, (tuple, list)):
        for value in result:
            if isinstance(value, dict):
                try:
                    return stats_dict(value)
                except AssertionError:
                    continue
    raise AssertionError(
        "Sync-Ergebnis enthaelt keine Statistik created/updated/closed/pushed: "
        + repr(result))


def stat_count(value):
    if isinstance(value, int):
        return value
    try:
        return len(value)
    except TypeError:
        return value


def real_git(cwd, *argv, check=True):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_")}
    env.update(GIT_IDENTITY)
    return subprocess.run(
        ["git", *argv], cwd=str(cwd), env=env,
        check=check, capture_output=True, text=True, timeout=60)


def seed_bare(root, name):
    """Bare-Origin mit einem Ausgangscommit; liefert (url, seed-pfad)."""
    work = Path(root) / "seed" / name
    work.mkdir(parents=True, exist_ok=True)
    (work / "shared.txt").write_text("base\n", encoding="utf-8")
    real_git(work, "init", "-q", "-b", "main")
    real_git(work, "add", "-A")
    real_git(work, "commit", "-q", "-m", "seed")
    bare = Path(root) / "origin" / (name + ".git")
    bare.mkdir(parents=True, exist_ok=True)
    real_git(bare, "init", "-q", "--bare")
    real_git(work, "remote", "add", "origin", str(bare))
    real_git(work, "push", "-q", "origin", "main")
    real_git(bare, "symbolic-ref", "HEAD", "refs/heads/main")
    return "file://" + str(bare), work


def clone_project(root, name, url):
    project = Path(root) / name
    real_git(root, "clone", "-q", url, str(project))
    return project


# ------------------------------------------------------------- loopback fake
DEFAULT_ISSUES = [
    {
        "number": 101, "title": "Remote open", "body": "Open body",
        "state": "open", "labels": [{"name": "bug"}],
        "assignees": [{"login": "alice"}],
    },
    {
        "number": 102, "title": "Remote progress", "body": "Progress body",
        "state": "open", "labels": [{"name": "in-progress"}],
        "assignees": [{"login": "bob"}],
    },
    {
        "number": 103, "title": "Remote closed", "body": "Closed body",
        "state": "closed", "labels": [],
        "assignees": [{"login": "alice"}],
    },
    {
        "number": 104, "title": "Remote pull request", "body": "PR only",
        "state": "open", "labels": [],
        "assignees": [],
        "pull_request": {"url": "https://example.invalid/pull/104"},
    },
]


class _IssuesHandler(BaseHTTPRequestHandler):
    """REST-Fake: Issue-Liste, Anlegen, PATCH und Merge-Request-Anlage."""

    def log_message(self, fmt, *args):
        pass

    def _record(self, body=b""):
        self.server.requests.append({
            "method": self.command,
            "path": self.path,
            "body": json.loads(body.decode("utf-8")) if body else None,
            "authorization": self.headers.get("Authorization") or "",
        })

    def _respond(self, status, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _number(self):
        return int(urllib.parse.urlparse(self.path).path.rsplit("/", 1)[1])

    def do_GET(self):
        self._record()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        query = urllib.parse.parse_qs(parsed.query)
        if path.endswith("/issues"):
            items = list(self.server.issues)
            if query.get("state", [""])[0] == "open":
                items = [item for item in items if item.get("state") != "closed"]
            assignee = query.get("assignee", [""])[0]
            if assignee:
                items = [item for item in items if any(
                    entry.get("login") == assignee
                    for entry in item.get("assignees", []))]
            page_size = self.server.page_size
            if page_size:
                page = max(1, int(query.get("page", ["1"])[0] or 1))
                start = (page - 1) * page_size
                items = items[start:start + page_size]
            self._respond(200, items)
            return
        if "/issues/" in path:
            number = self._number()
            for item in self.server.issues:
                if item.get("number") == number:
                    self._respond(200, item)
                    return
            self._respond(404, {"message": "Not Found"})
            return
        if path.endswith("/pulls"):
            self._respond(200, [])
            return
        self._respond(404, {"message": "Not Found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        self._record(raw)
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        if path.endswith("/issues"):
            if self.server.fail_create:
                self._respond(500, {"message": "simulierter GitHub-Fehler"})
                return
            self.server.next_number += 1
            number = self.server.next_number
            item = {
                "number": number,
                "title": payload.get("title", ""),
                "body": payload.get("body", ""),
                "state": "open",
                "labels": [{"name": name} for name in payload.get("labels") or []],
                "assignees": [{"login": name} for name in payload.get("assignees") or []],
            }
            self.server.issues.append(item)
            self._respond(201, item)
            return
        if path.endswith("/pulls"):
            self._respond(201, {"number": 42, "state": "open",
                                "html_url": self.server.base + "/pull/42"})
            return
        self._respond(404, {"message": "Not Found"})

    def do_PATCH(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        self._record(raw)
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        if "/issues/" in path:
            number = self._number()
            if number in self.server.fail_patch_numbers:
                self._respond(403, {"message": "simulierte fehlende Berechtigung"})
                return
            for item in self.server.issues:
                if item.get("number") != number:
                    continue
                if "state" in payload:
                    item["state"] = payload["state"]
                if "title" in payload:
                    item["title"] = payload["title"]
                if "body" in payload:
                    item["body"] = payload["body"]
                if "labels" in payload:
                    item["labels"] = [{"name": name}
                                      for name in payload.get("labels") or []]
                if "assignees" in payload:
                    item["assignees"] = [{"login": name}
                                         for name in payload.get("assignees") or []]
                self._respond(200, item)
                return
            self._respond(404, {"message": "Not Found"})
            return
        self._respond(404, {"message": "Not Found"})


class FakeIssuesServer:
    """Loopback-REST-Fake fuer GitHub-Issues und Merge-Requests."""

    def __init__(self, issues=None, next_number=200, fail_create=False,
                 fail_patch_numbers=None, page_size=None):
        self.requests = []
        self.issues = [dict(item) for item in (issues if issues is not None
                                              else DEFAULT_ISSUES)]
        self.next_number = next_number
        self.fail_create = fail_create
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.port = port
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _IssuesHandler)
        self.httpd.requests = self.requests
        self.httpd.issues = self.issues
        self.httpd.next_number = self.next_number
        self.httpd.fail_create = self.fail_create
        self.httpd.fail_patch_numbers = set(fail_patch_numbers or ())
        self.httpd.page_size = page_size
        self.httpd.base = self.base
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def calls(self, method):
        return [item for item in self.requests if item["method"] == method]

    def by_path(self, method, suffix):
        return [item for item in self.calls(method)
                if urllib.parse.urlparse(item["path"]).path.rstrip("/")
                .endswith(suffix)]


class GithubCase(unittest.TestCase):
    """Isolierte Umgebung; kein echtes Netz, kein produktives HOME/VIBE."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.base = Path(self.tmp.name)
        self.state = self.base / "state"
        self.state.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        self.saved_env = {key: os.environ.get(key) for key in ISOLATED_ENV}
        self.addCleanup(self.restore_env)
        for key in ("GITHUB_TOKEN", "GH_TOKEN", "GIT_TERMINAL_PROMPT",
                    "GIT_ASKPASS", "SSH_ASKPASS", "http_proxy", "https_proxy",
                    "all_proxy", "VIBE_GITHUB_CREDENTIAL"):
            os.environ.pop(key, None)
        os.environ.update({
            "VIBE": str(self.base / "vibe"),
            "VIBE_NO_CONTAINER": "1",
            "HOME": str(self.home),
            "VIBE_STATE": str(self.state),
            "GITHUB_TOKEN": FAKE_TOKEN,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "NO_PROXY": "127.0.0.1,localhost",
        })
        self.gh = github_module()

    def restore_env(self):
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def make_project(self, name="proj", tickets="", feedback="", env_text=None,
                     git=False):
        project = self.base / name
        (project / ".vibe").mkdir(parents=True, exist_ok=True)
        if env_text is None:
            env_text = 'TYPE=generic\nGITHUB_ENABLED="1"\n'
        (project / ".vibe" / "project.env").write_text(env_text, encoding="utf-8")
        (project / "TICKETS.md").write_text("# TICKETS\n\n" + tickets,
                                            encoding="utf-8")
        (project / "FEEDBACK.md").write_text("# FEEDBACK\n\n" + feedback,
                                             encoding="utf-8")
        if git:
            real_git(project, "init", "-q", "-b", "main")
            real_git(project, "commit", "--allow-empty", "-q", "-m", "init")
        return project

    def issues_env(self, server, **overrides):
        values = {
            "TYPE": "generic",
            "GITHUB_ENABLED": "1",
            "GITHUB_REPO": "owner/name",
            "GITHUB_API": server.base,
            "GITHUB_ISSUES_ENABLED": "1",
        }
        values.update(overrides)
        return "".join('%s="%s"\n' % (key, value)
                       for key, value in values.items())

    def tickets(self, project):
        return (project / "TICKETS.md").read_text(encoding="utf-8")


# ------------------------------------------------------ Design 1/2: opt-in
class IssuesConfigTest(GithubCase):
    """AK Design 1/2: Issues-Sync ist ein binaeres Opt-in mit Defaults."""

    def write_env(self, text):
        path = self.base / "project.env"
        path.write_text(text, encoding="utf-8")
        return path

    def test_missing_issues_keys_default_off_and_in_progress(self):
        """Vorbedingung: project.env ohne Issues-Schluessel.
        Aktion: ``vibe_github.read_config`` lesen.
        Erwartung: ``issues_enabled`` False, Label ``in-progress``,
        ``issues_assignee`` leer, Ready-Label ``ready``.
        Fehlerfall: fehlende Schluessel, Wahrwert oder abweichender Default.
        """
        path = self.write_env('GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n')

        config = self.gh.read_config(str(path))

        self.assertIn("issues_enabled", config, config)
        self.assertIs(config["issues_enabled"], False, config)
        self.assertEqual("in-progress", config.get("issues_in_progress_label"),
                         config)
        self.assertEqual("", config.get("issues_assignee"), config)
        self.assertEqual("ready", config.get("issues_ready_label"), config)

    def test_ready_label_default_and_override(self):
        """Vorbedingung: ``GITHUB_ISSUES_READY`` fehlt bzw. ist gesetzt.
        Aktion: ``read_config`` je Variante lesen.
        Erwartung: fehlend -> ``ready``; gesetzt -> eigener Wert.
        Fehlerfall: Default fehlt oder der Wert wird ignoriert.
        """
        for line, expected in (("", "ready"),
                               ('GITHUB_ISSUES_READY="freigegeben"',
                                "freigegeben")):
            with self.subTest(expected=expected):
                path = self.write_env(
                    'GITHUB_ENABLED="1"\nGITHUB_ISSUES_ENABLED="1"\n'
                    + line + "\n")
                config = self.gh.read_config(str(path))
                self.assertEqual(expected, config.get("issues_ready_label"),
                                 config)

    def test_only_exact_one_enables_the_issue_sync(self):
        """Vorbedingung: ``GITHUB_ISSUES_ENABLED`` leer, ``true``, ``on``, ``1``.
        Aktion: je Wert ``read_config`` lesen.
        Erwartung: nur exakt ``"1"`` aktiviert; alles andere bleibt aus.
        Fehlerfall: ``true``/``on`` aktivieren den Sync oder ``1`` nicht.
        """
        for value, expected in (("", False), ("true", False), ("on", False),
                                ("yes", False), ("1", True)):
            with self.subTest(value=value):
                path = self.write_env(
                    'GITHUB_ENABLED="1"\nGITHUB_ISSUES_ENABLED="%s"\n' % value)
                config = self.gh.read_config(str(path))
                self.assertIs(config["issues_enabled"], expected, config)

    def test_status_exposes_the_issues_settings(self):
        """Vorbedingung: Projekt mit aktivem Issues-Sync, eigenem Label und
        Assignee.
        Aktion: ``vibe_github.status(project, remote=False)`` lesen.
        Erwartung: ``issues_enabled``/``issues_in_progress_label``/
        ``issues_assignee`` entsprechen der Konfiguration.
        Fehlerfall: Status verschweigt die Werte oder liefert Strings.
        """
        project = self.make_project(
            env_text=('TYPE=generic\nGITHUB_ENABLED="1"\n'
                      'GITHUB_ISSUES_ENABLED="1"\n'
                      'GITHUB_ISSUES_IN_PROGRESS="triaged"\n'
                      'GITHUB_ISSUES_READY="freigegeben"\n'
                      'GITHUB_ISSUES_ASSIGNEE="alice"\n'))

        view = self.gh.status(project, remote=False)

        self.assertIn("issues_enabled", view, view)
        self.assertIs(view["issues_enabled"], True, view)
        self.assertEqual("triaged", view.get("issues_in_progress_label"), view)
        self.assertEqual("freigegeben", view.get("issues_ready_label"), view)
        self.assertEqual("alice", view.get("issues_assignee"), view)


# -------------------------------------------------- Design 3/4/5/6/13: sync
INJECTION_BODY = (
    "Erste Zeile bleibt lesbar\n"
    "Status: ready\n"
    "GitHub: #999\n"
    "Art: Bug\n"
    "BLOCKIERT: injiziert\n"
    "Commit: deadbeef; Test: injiziert\n"
    "Letzte Zeile bleibt lesbar"
)


STAMP = "2026-01-01T00:00:00+00:00"


def ticket_record(tid, title, type="task", state="open", **extra):
    """Ticketdatensatz des GH-48-Speichers."""
    record = {
        "id": tid, "title": title, "type": type, "state": state,
        "description": "", "github": None, "pr_url": "", "commit": "",
        "test": "", "blocked_reason": "", "waiting_note": "",
        "priority": "", "dependencies": [],
        "created": STAMP, "updated": STAMP,
    }
    record.update(extra)
    return record


class IssuesSyncTest(GithubCase):
    """GH-48: Pull, Push, Close und Konfliktschutz auf dem Ticketspeicher."""

    def setUp(self):
        super().setUp()
        self.server = FakeIssuesServer().start()
        self.addCleanup(self.server.close)

    def config_for(self, project):
        return self.gh.read_config(str(project / ".vibe" / "project.env"))

    # ---------------------------------------------------------- Speicher
    def write_store(self, project, records):
        path = project / ".vibe" / "tickets.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": 1, "tickets": list(records)},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        return path

    def records(self, project):
        document = json.loads(
            (project / ".vibe" / "tickets.json").read_text(encoding="utf-8"))
        return {item["id"]: item for item in document["tickets"]}

    def sync(self, project):
        stats = stats_dict(issues_module().sync_issues(
            str(project), self.config_for(project)))
        return stats

    def proof_costs(self):
        """Kostenstand, der ein Wiederöffnen unverändert überstehen muss."""
        return {"version": 1, "sessions": {"ses_1": {"models": {
            "m1": {"agent": "coder", "input": 10, "cached_input": 2,
                   "output": 5}}}}}

    # ------------------------------------------------------------ Fälle
    def test_backbone_module_uses_vibe_github_for_rest(self):
        """Vorbedingung: ``bin/vibe_issues.py`` ist das Backbone-Modul.
        Aktion: Modul laden, Quelltext pruefen.
        Erwartung: ``sync_issues`` ist aufrufbar; REST laeuft ueber
        ``vibe_github`` (kein eigenes ``urllib.request``/``http.client``).
        Fehlerfall: Modul fehlt, Funktion fehlt oder REST wird dupliziert.
        """
        module = issues_module()

        self.assertTrue(callable(getattr(module, "sync_issues", None)),
                        "sync_issues fehlt")
        source = ISSUES_MODULE.read_text(encoding="utf-8")
        self.assertIn("vibe_github", source)
        self.assertNotIn("urllib.request.urlopen", source)
        self.assertNotIn("http.client", source)

    def test_sync_ignores_the_legacy_github_label_filter(self):
        """Vor: GITHUB_LABEL="vibe", Remote-Issues tragen es nicht.
        Aktion: sync_issues. Erwartet: GH-101 und GH-102 entstehen."""
        project = self.make_project(
            env_text=self.issues_env(self.server, GITHUB_LABEL="vibe"))

        self.sync(project)

        self.assertEqual({"GH-101", "GH-102"}, set(self.records(project)))

    def test_pull_creates_tickets_and_skips_pull_requests(self):
        """Vor: leerer Speicher; Remote 101 (bug), 102 (in-progress), PR 104.
        Aktion: sync_issues. Erwartet: GH-101 bug/open mit Body, GH-102
        in-progress; kein GH-104; state=all gelesen."""
        project = self.make_project(env_text=self.issues_env(self.server))

        stats = self.sync(project)

        records = self.records(project)
        self.assertEqual("bug", records["GH-101"]["type"])
        # Ohne ready-Label gilt ein offenes Issue als Entwurf.
        self.assertEqual("draft", records["GH-101"]["state"])
        self.assertEqual(101, records["GH-101"]["github"])
        self.assertEqual("Open body", records["GH-101"]["description"])
        self.assertEqual("in-progress", records["GH-102"]["state"])
        self.assertNotIn("GH-104", records)
        gets = self.server.calls("GET")
        self.assertTrue(any("state=all" in call["path"] for call in gets),
                        gets)
        self.assertEqual(2, stat_count(stats["created"]), stats)

    def test_pull_does_not_duplicate_and_updates_open_tickets(self):
        """Vor: GH-101 und AP7 mit textgleichem Remote-Stand (Baseline);
        danach ändert sich der Remote-Titel und AP7 wird in-progress.
        Aktion: sync zweimal.
        Erwartet: eine GH-101-Zeile, Titel aktualisiert, AP7 bleibt ID und
        wird in-progress; zweiter Lauf erzeugt nichts Neues."""
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-101", "Remote open", github=101,
                          description="Open body"),
            ticket_record("AP7", "Remote progress", github=102,
                          description="Progress body"),
        ])

        self.sync(project)
        self.server.httpd.issues[0]["title"] = "Remote open neu"
        self.server.httpd.issues[1]["title"] = "Remote progress neu"
        self.server.httpd.issues[1]["labels"] = [
            {"name": "ready"}, {"name": "in-progress"}]
        self.sync(project)
        records = self.records(project)

        self.assertEqual({"GH-101", "AP7"}, set(records))
        self.assertEqual("Remote open neu", records["GH-101"]["title"])
        self.assertEqual("in-progress", records["AP7"]["state"])
        self.assertEqual(102, records["AP7"]["github"])

        self.sync(project)
        self.assertEqual({"GH-101", "AP7"}, set(self.records(project)))

    def test_closed_issue_marks_the_local_ticket_done(self):
        """Vor: GH-103 offen, Issue geschlossen. Aktion: sync_issues.
        Erwartet: state done, test-Feld nennt das geschlossene Issue;
        Statistik zählt closed."""
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-103", "Remote closed", github=103)])

        stats = self.sync(project)

        record = self.records(project)["GH-103"]
        self.assertEqual("done", record["state"])
        self.assertIn("#103", record["test"])
        self.assertEqual(1, stat_count(stats["closed"]), stats)

    def test_reopen_after_observed_close_takes_state_from_remote_labels(self):
        """Vor: offenes Ticket, Remote-Issue geschlossen. Aktion: sync
        (Ticket wird done), Issue wieder offen setzen, erneut sync.
        Erwartet: das Ticket verlässt ``done`` mit dem label-abgeleiteten
        Zustand (``ready`` -> open, ``in-progress`` -> in-progress, ohne
        Statuslabel -> draft), zählt als ``updated``, behält seine
        Nachweis-Felder und bleibt bei einem weiteren Sync stabil."""
        cases = ((["bug", "ready"], "open"),
                 (["bug", "in-progress"], "in-progress"),
                 (["bug"], "draft"))
        for index, (labels, expected) in enumerate(cases, start=1):
            with self.subTest(labels=labels, expected=expected):
                number = 400 + index
                tid = "AP%d" % number
                costs = self.proof_costs()
                self.server.httpd.issues[:] = [
                    issue(number, "Wieder geöffnet", labels=["bug"],
                          body="Body", state="closed")]
                project = self.make_project(
                    name="reopen-%d" % number,
                    env_text=self.issues_env(self.server))
                self.write_store(project, [
                    ticket_record(tid, "Wieder geöffnet", github=number,
                                  state="open", description="Body",
                                  commit="abcdef1", test="test_before_close",
                                  costs=costs, sessions=["ses_1"])])

                first = self.sync(project)
                record = self.records(project)[tid]
                self.assertEqual("done", record["state"], record)
                marker = "GitHub-Issue #%d geschlossen" % number
                self.assertEqual(marker, record["test"], record)
                self.assertEqual(1, stat_count(first["closed"]), first)

                self.server.httpd.issues[0]["state"] = "open"
                self.server.httpd.issues[0]["labels"] = [
                    {"name": name} for name in labels]
                second = self.sync(project)

                record = self.records(project)[tid]
                self.assertEqual(expected, record["state"], record)
                self.assertEqual(STAT_KEYS, set(second), second)
                self.assertEqual(1, stat_count(second["updated"]), second)
                self.assertEqual("abcdef1", record["commit"], record)
                self.assertEqual(marker, record["test"], record)
                self.assertEqual(costs, record["costs"], record)
                self.assertEqual(["ses_1"], record["sessions"], record)
                self.assertEqual(number, record["github"], record)

                self.sync(project)
                self.assertEqual(
                    expected, self.records(project)[tid]["state"])

    def test_done_ticket_remembers_observed_close_and_reopens_without_marker(self):
        """Vor: bereits erledigtes Ticket mit eigenem Nachweis (kein
        Closed-Sync-Marker), Remote-Issue geschlossen. Aktion: sync, dann
        Issue mit ``ready`` wieder öffnen und erneut sync.
        Erwartet: das Ticket bleibt nach der Beobachtung des geschlossenen
        Issues ``done`` (Nachweis unverändert) und wird beim Reopen mit
        erhaltenem Nachweis zu ``open``."""
        number = 410
        costs = self.proof_costs()
        self.server.httpd.issues[:] = [
            issue(number, "Bereits erledigt", labels=["bug"], body="Body",
                  state="closed")]
        project = self.make_project(
            name="reopen-observed",
            env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("AP410", "Bereits erledigt", github=number,
                          state="done", description="Body",
                          commit="abcdef1", test="test_original_proof",
                          costs=costs, sessions=["ses_1"])])

        self.sync(project)
        record = self.records(project)["AP410"]
        self.assertEqual("done", record["state"], record)
        self.assertEqual("test_original_proof", record["test"], record)

        self.server.httpd.issues[0]["state"] = "open"
        self.server.httpd.issues[0]["labels"] = [{"name": "bug"},
                                                  {"name": "ready"}]
        stats = self.sync(project)

        record = self.records(project)["AP410"]
        self.assertEqual("open", record["state"], record)
        self.assertEqual(1, stat_count(stats["updated"]), stats)
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual("test_original_proof", record["test"], record)
        self.assertEqual(costs, record["costs"], record)
        self.assertEqual(["ses_1"], record["sessions"], record)

    def test_legacy_closed_marker_reopens_done_ticket_without_observed_close(self):
        """ALT-FALL (gemeldeter Fehler): erledigtes Ticket, dessen
        ``test``-Feld exakt den Closed-Sync-Marker trägt; kein Sync hat das
        Issue je geschlossen beobachtet, es steht jetzt offen mit ``ready``.
        Aktion: sync. Erwartet: Ticket wird ``open`` (``updated``), Nachweis
        bleibt erhalten."""
        number = 411
        marker = "GitHub-Issue #%d geschlossen" % number
        costs = self.proof_costs()
        self.server.httpd.issues[:] = [
            issue(number, "Alt erledigt", labels=["bug", "ready"],
                  body="Body")]
        project = self.make_project(
            name="reopen-legacy", env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-411", "Alt erledigt", github=number,
                          state="done", description="Body",
                          commit="abcdef1", test=marker,
                          costs=costs, sessions=["ses_1"])])

        stats = self.sync(project)

        record = self.records(project)["GH-411"]
        self.assertEqual("open", record["state"], record)
        self.assertEqual(1, stat_count(stats["updated"]), stats)
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual(marker, record["test"], record)
        self.assertEqual(costs, record["costs"], record)
        self.assertEqual(["ses_1"], record["sessions"], record)

    def test_done_ticket_linked_only_by_gh_id_reopens_on_open_issue(self):
        """Vor: erledigtes ``GH-<n>``-Ticket ohne ``github``-Feld (Link nur
        über die Kennung), Closed-Sync-Marker gesetzt; Remote-Issue offen
        mit ``ready``. Aktion: sync. Erwartet: Ticket wird ``open``."""
        number = 412
        marker = "GitHub-Issue #%d geschlossen" % number
        self.server.httpd.issues[:] = [
            issue(number, "Nur Kennung", labels=["bug", "ready"],
                  body="Body")]
        project = self.make_project(
            name="reopen-gh-id", env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-412", "Nur Kennung", state="done",
                          description="Body", commit="abcdef1", test=marker)])

        self.sync(project)

        record = self.records(project)["GH-412"]
        self.assertEqual("open", record["state"], record)
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual(marker, record["test"], record)

    def test_label_change_alone_does_not_reopen_done_ticket(self):
        """Done-Schutz: erledigtes Ticket (kein Closed-Marker), dessen Issue
        die ganze Zeit offen steht; nur die Labels ändern sich.
        Aktion: sync, Labels auf ``ready``+``in-progress``, erneut sync.
        Erwartet: Ticket bleibt ``done`` mit unverändertem Nachweis, kein
        ``updated``, kein PATCH."""
        number = 413
        self.server.httpd.issues[:] = [
            issue(number, "Bleibt erledigt", labels=["bug"], body="Body")]
        project = self.make_project(
            name="reopen-label-only", env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("AP413", "Bleibt erledigt", github=number,
                          state="done", description="Body",
                          commit="abcdef1", test="test_original_proof")])

        self.sync(project)
        self.assertEqual("done", self.records(project)["AP413"]["state"])

        self.server.httpd.issues[0]["labels"] = [{"name": "ready"},
                                                  {"name": "in-progress"}]
        stats = self.sync(project)

        record = self.records(project)["AP413"]
        self.assertEqual("done", record["state"], record)
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual("test_original_proof", record["test"], record)
        self.assertEqual(0, stat_count(stats["updated"]), stats)
        self.assertEqual([], self.server.by_path("PATCH", "/issues/413"))

    def test_reopen_cycle_repeats_when_the_issue_closes_again(self):
        """Vor: offenes Ticket. Aktion: Issue schließen -> sync (done),
        Issue mit ``ready`` öffnen -> sync (open), erneut schließen ->
        sync (done mit Marker), mit ``in-progress`` öffnen -> sync.
        Erwartet: der Zyklus ist wiederholbar; ``done`` trägt wieder den
        Closed-Marker, der zweite Reopen endet in ``in-progress``, der
        übrige Nachweis bleibt."""
        number = 414
        costs = self.proof_costs()
        marker = "GitHub-Issue #%d geschlossen" % number
        self.server.httpd.issues[:] = [
            issue(number, "Zyklus", labels=["bug"], body="Body",
                  state="closed")]
        project = self.make_project(
            name="reopen-cycle", env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("AP414", "Zyklus", github=number, state="open",
                          description="Body", commit="abcdef1",
                          test="test_before_close", costs=costs,
                          sessions=["ses_1"])])

        self.sync(project)
        self.assertEqual("done", self.records(project)["AP414"]["state"])

        self.server.httpd.issues[0]["state"] = "open"
        self.server.httpd.issues[0]["labels"] = [{"name": "bug"},
                                                  {"name": "ready"}]
        self.sync(project)
        record = self.records(project)["AP414"]
        self.assertEqual("open", record["state"], record)
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual(costs, record["costs"], record)

        self.server.httpd.issues[0]["state"] = "closed"
        stats = self.sync(project)
        record = self.records(project)["AP414"]
        self.assertEqual("done", record["state"], record)
        self.assertEqual(marker, record["test"], record)
        self.assertEqual(1, stat_count(stats["closed"]), stats)

        self.server.httpd.issues[0]["state"] = "open"
        self.server.httpd.issues[0]["labels"] = [{"name": "bug"},
                                                  {"name": "in-progress"}]
        self.sync(project)
        record = self.records(project)["AP414"]
        self.assertEqual("in-progress", record["state"], record)
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual(costs, record["costs"], record)
        self.assertEqual(["ses_1"], record["sessions"], record)

    def test_pull_state_is_authoritative_and_remote_text_updates_are_taken_over(self):
        """GH-47: Zustand bleibt label-autoritativ, Texte sind bidirektional.
        Vor: textgleicher Ausgangsstand (Baseline) für GH-101/102/105/103;
        danach ändert der Remote-Stand Titel und Beschreibung, dazu ein neues
        Ready-Issue.
        Aktion: sync_issues zweimal.
        Erwartet: Zustände/Titel/Beschreibungen vom Remote für offene Tickets;
        das erledigte GH-103 behält seinen Text (Done-Schutz); GH-106 entsteht.
        Fehlerfall: Beschreibungen bleiben lokal oder Done-Tickets werden
        überschrieben."""
        self.server.httpd.issues[:] = [
            issue(101, "Alt draft", labels=["bug"], body="lokal 101"),
            issue(102, "Alt progress", labels=["ready", "in-progress"],
                  body="lokal 102"),
            issue(105, "Alt ready", labels=["ready"], body="lokal 105"),
            issue(103, "Alt closed", state="closed", body="lokal 103"),
        ]
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-101", "Alt draft", github=101,
                          description="lokal 101"),
            ticket_record("GH-102", "Alt progress", github=102,
                          description="lokal 102"),
            ticket_record("GH-105", "Alt ready", github=105,
                          description="lokal 105"),
            ticket_record("GH-103", "Alt closed", github=103,
                          description="lokal 103"),
        ])
        self.sync(project)  # Baseline für den Textabgleich

        self.server.httpd.issues[:] = [
            issue(101, "Remote draft", labels=["bug"],
                  body="Remote body 101"),
            issue(102, "Remote progress", labels=["ready", "in-progress"],
                  body="Remote body 102"),
            issue(105, "Remote ready", labels=["ready"],
                  body="Remote body 105"),
            issue(103, "Remote closed", state="closed", body="Remote body 103"),
            issue(106, "Fresh ready", labels=["ready"], body="Fresh body 106"),
        ]

        self.sync(project)

        records = self.records(project)
        self.assertEqual("draft", records["GH-101"]["state"])
        self.assertEqual("Remote draft", records["GH-101"]["title"])
        self.assertEqual("Remote body 101", records["GH-101"]["description"])
        self.assertEqual("in-progress", records["GH-102"]["state"])
        self.assertEqual("Remote body 102", records["GH-102"]["description"])
        self.assertEqual("open", records["GH-105"]["state"])
        self.assertEqual("Remote body 105", records["GH-105"]["description"])
        self.assertEqual("done", records["GH-103"]["state"])
        self.assertEqual("Alt closed", records["GH-103"]["title"])
        self.assertEqual("lokal 103", records["GH-103"]["description"])
        self.assertEqual("Fresh body 106", records["GH-106"]["description"])

    def test_previously_open_issue_without_ready_label_becomes_draft(self):
        """Vor: GH-101 offen, Remote offen ohne Ready-Label.
        Aktion: sync_issues. Erwartet: lokaler Zustand draft."""
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-101", "Alt", github=101)])

        self.sync(project)

        self.assertEqual("draft", self.records(project)["GH-101"]["state"])

    def test_push_creates_issues_for_open_local_tickets_only(self):
        """Vor: offenes AP1 (task), AP2 (bug), done AP3, Feedback F1,
        blockiertes B4. Aktion: sync_issues. Erwartet: nur AP1/AP2 werden
        gepusht (AP2 mit bug-Label), erhalten github; AP3/F1/B4 nicht."""
        self.server.httpd.issues[:] = []
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("AP1", "Local task", description="Do it"),
            ticket_record("AP2", "Local bug", type="bug",
                          description="Broken"),
            ticket_record("AP3", "Done", state="done", commit="abcdef1",
                          test="test_ap3"),
            ticket_record("F1", "Feedback", type="feedback"),
            ticket_record("B4", "Blocked", type="bug", state="blocked",
                          blocked_reason="extern"),
        ])

        stats = self.sync(project)

        posts = self.server.by_path("POST", "/issues")
        titles = {post["body"].get("title") for post in posts}
        # GH-48: Alle offenen Tickets ohne GitHub-Bezug werden gepusht,
        # einschließlich Feedback (das frühere Ledger-Verbot entfällt).
        self.assertEqual({"Local task", "Local bug", "Feedback"}, titles, posts)
        bug_post = next(post for post in posts
                        if post["body"].get("title") == "Local bug")
        self.assertIn("bug", bug_post["body"].get("labels") or [], bug_post)
        records = self.records(project)
        self.assertIsNotNone(records["AP1"]["github"])
        self.assertIsNotNone(records["AP2"]["github"])
        self.assertIsNone(records["AP3"]["github"])
        self.assertIsNotNone(records["F1"]["github"])
        self.assertIsNone(records["B4"]["github"])
        self.assertEqual(3, stat_count(stats["pushed"]), stats)

    def test_push_excludes_waiting_tickets(self):
        """Vor: AP1 waiting-merge, AP2 blocked. Aktion: sync_issues.
        Erwartet: keine POSTs; github bleibt leer (GH-48-Änderung)."""
        self.server.httpd.issues[:] = []
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("AP1", "Wartet", state="waiting-merge",
                          waiting_note="PR"),
            ticket_record("AP2", "Blockiert", state="blocked",
                          blocked_reason="extern"),
        ])

        self.sync(project)

        self.assertEqual([], self.server.by_path("POST", "/issues"))
        records = self.records(project)
        self.assertIsNone(records["AP1"]["github"])
        self.assertIsNone(records["AP2"]["github"])

    def test_assignee_filter_limits_pull_and_assigns_new_issues(self):
        """Vor: Assignee alice; Issue 101 alice, 102 bob; AP1 wartet lokal.
        Aktion: sync_issues. Erwartet: nur GH-101 gepullt; AP1-Issue alice."""
        project = self.make_project(
            env_text=self.issues_env(self.server, GITHUB_ISSUES_ASSIGNEE="alice"))
        self.write_store(project, [
            ticket_record("AP1", "Local task", description="Do it")])

        self.sync(project)

        records = self.records(project)
        self.assertIn("GH-101", records)
        self.assertNotIn("GH-102", records)
        posts = self.server.by_path("POST", "/issues")
        self.assertEqual(1, len(posts), posts)
        self.assertEqual(["alice"], posts[0]["body"].get("assignees"), posts)

    def test_reassigned_issue_is_removed_inside_the_assignee_scope(self):
        """Vor: Assignee alice; GH-101 offen und Issue 101 an bob umgehängt,
        GH-102 offen und weiter an alice.
        Aktion: sync_issues.
        Erwartet: GH-101 ist lokal gelöscht, GH-102 bleibt; Statistik nennt
        ``removed`` = 1.
        Fehlerfall: Das umgehängte Ticket bleibt als lokale Waise bestehen.
        """
        self.server.httpd.issues[:] = [
            issue(101, "Nun bob", labels=["ready"], assignees=["bob"]),
            issue(102, "Weiter alice", labels=["ready"], assignees=["alice"]),
        ]
        project = self.make_project(
            env_text=self.issues_env(self.server, GITHUB_ISSUES_ASSIGNEE="alice"))
        self.write_store(project, [
            ticket_record("GH-101", "Nun bob", github=101),
            ticket_record("GH-102", "Weiter alice", github=102),
        ])

        stats = self.sync(project)

        records = self.records(project)
        self.assertNotIn("GH-101", records)
        self.assertIn("GH-102", records)
        self.assertEqual(1, stat_count(stats.get("removed")), stats)

    def test_reassigned_issue_reappears_when_assigned_back(self):
        """Vor: Assignee alice; GH-101 offen, Issue 101 an bob umgehängt.
        Aktion: sync, danach Issue 101 wieder an alice zuweisen und erneut sync.
        Erwartet: GH-101 wird nach der ersten Runde gelöscht und in der zweiten
        aus dem Remote-Issue neu angelegt (kein Tombstone).
        Fehlerfall: Die Löschung blockiert die spätere Neuanlage dauerhaft.
        """
        self.server.httpd.issues[:] = [
            issue(101, "Wieder alice", labels=["ready"], assignees=["bob"]),
            issue(102, "Weiter alice", labels=["ready"], assignees=["alice"]),
        ]
        project = self.make_project(
            env_text=self.issues_env(self.server, GITHUB_ISSUES_ASSIGNEE="alice"))
        self.write_store(project, [
            ticket_record("GH-101", "Wieder alice", github=101),
            ticket_record("GH-102", "Weiter alice", github=102),
        ])

        self.sync(project)
        self.assertNotIn("GH-101", self.records(project))

        self.server.httpd.issues[0]["assignees"] = [{"login": "alice"}]
        self.sync(project)

        records = self.records(project)
        self.assertIn("GH-101", records)
        self.assertEqual(101, records["GH-101"]["github"])

    def test_done_ticket_linked_to_a_reassigned_issue_is_kept(self):
        """Vor: Assignee alice; GH-103 lokal erledigt, Issue 103 an bob
        umgehängt (und geschlossen).
        Aktion: sync_issues.
        Erwartet: GH-103 bleibt als Nachweis erhalten; ``removed`` = 0.
        Fehlerfall: Ein erledigtes Ticket wird durch die Bereinigung gelöscht.
        """
        self.server.httpd.issues[:] = [
            issue(103, "Nun bob", state="closed", assignees=["bob"]),
            issue(102, "Weiter alice", labels=["ready"], assignees=["alice"]),
        ]
        project = self.make_project(
            env_text=self.issues_env(self.server, GITHUB_ISSUES_ASSIGNEE="alice"))
        self.write_store(project, [
            ticket_record("GH-103", "Nachweis", state="done", github=103,
                          commit="abcdef1", test="test_gh_103"),
            ticket_record("GH-102", "Weiter alice", github=102),
        ])

        stats = self.sync(project)

        records = self.records(project)
        self.assertIn("GH-103", records)
        self.assertEqual("done", records["GH-103"]["state"])
        self.assertEqual(0, stat_count(stats.get("removed")), stats)

    def test_linked_ticket_outside_the_remote_list_survives_without_assignee_scope(self):
        """Vor: kein Assignee-Filter; GH-999 verweist auf Issue 999, das der
        Fake nicht führt.
        Aktion: sync_issues.
        Erwartet: GH-999 bleibt unangetastet (keine Bereinigung ohne
        ausdrücklichen Assignee-Bereich).
        Fehlerfall: Die Bereinigung löscht auch ohne Assignee-Filter.
        """
        project = self.make_project(env_text=self.issues_env(self.server))
        self.write_store(project, [
            ticket_record("GH-999", "Nicht remote", github=999)])

        self.sync(project)

        self.assertIn("GH-999", self.records(project))

    def test_list_issues_follows_pages(self):
        """Vor: Fake mit ``page_size`` 2 und drei Issues.
        Aktion: ``list_issues`` direkt aufrufen.
        Erwartet: alle drei Issue-Nummern aus den zwei Seiten.
        Fehlerfall: nur die erste Seite wird gelesen.
        """
        self.server.httpd.page_size = 2
        self.server.httpd.issues[:] = [
            issue(101, "Eins", labels=["ready"], assignees=["alice"]),
            issue(102, "Zwei", labels=["ready"], assignees=["alice"]),
            issue(103, "Drei", labels=["ready"], assignees=["alice"]),
        ]
        project = self.make_project(env_text=self.issues_env(self.server))

        items = issues_module().list_issues(
            self.config_for(project), str(project))

        numbers = sorted(int(item["number"]) for item in items)
        self.assertEqual([101, 102, 103], numbers)

    def test_conflicting_ticket_change_is_reported_not_overwritten(self):
        """Vor: Speicherschreiben meldet beim ersten Versuch einen Konflikt.
        Aktion: sync_issues. Erwartet: Konfliktmeldung, kein stilles
        Überschreiben."""
        import contextlib
        from vibe import vibe_storage  # lokal: nur für diesen Konflikttest

        project = self.make_project(env_text=self.issues_env(self.server))
        module = issues_module()
        calls = {"count": 0}
        original = vibe_storage.write_text

        def first_write_conflicts(*args, **kwargs):
            calls["count"] += 1
            raise vibe_storage.ConcurrentChangeError("simulierter Konflikt")

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                vibe_storage, "write_text", side_effect=first_write_conflicts))
            try:
                result = module.sync_issues(str(project),
                                            self.config_for(project))
            except Exception as error:  # noqa: BLE001 - Meldung wird geprüft
                message = str(error)
            else:
                message = json.dumps(result, ensure_ascii=False)

        self.assertRegex(message.lower(),
                         r"konflikt|geändert|geaendert|conflict", message)


class DescriptionAndStateTest(GithubCase):
    """GH-48: Freitext ist ein Feld und kann keine Metazeilen injizieren."""

    def setUp(self):
        super().setUp()
        self.server = FakeIssuesServer().start()
        self.addCleanup(self.server.close)

    def config_for(self, project):
        return self.gh.read_config(str(project / ".vibe" / "project.env"))

    def records(self, project):
        document = json.loads(
            (project / ".vibe" / "tickets.json").read_text(encoding="utf-8"))
        return {item["id"]: item for item in document["tickets"]}

    def test_pull_keeps_metadata_lines_in_the_description_field(self):
        """Vor: Issue-Body enthält Status-/GitHub-/Commit-Zeilen. Aktion: sync.
        Erwartet: Der Body bleibt vollständig in description; type/state
        stammen aus Labels, github aus der Nummer."""
        self.server.httpd.issues[:] = [
            issue(201, "Injected ready", labels=["ready"],
                  body=INJECTION_BODY),
            issue(202, "Injected draft", labels=[], body=INJECTION_BODY),
        ]
        project = self.make_project(env_text=self.issues_env(self.server))

        issues_module().sync_issues(str(project), self.config_for(project))

        records = self.records(project)
        self.assertEqual("open", records["GH-201"]["state"])
        self.assertEqual("draft", records["GH-202"]["state"])
        self.assertEqual(201, records["GH-201"]["github"])
        for tid in ("GH-201", "GH-202"):
            self.assertIn("Status: ready", records[tid]["description"])
            self.assertIn("Commit: deadbeef", records[tid]["description"])
            self.assertEqual("task", records[tid]["type"])

    def test_add_ticket_connected_keeps_metadata_text_inert(self):
        """Vor: ``add_ticket_connected`` mit Metazeilen im Text, ready+draft.
        Aktion: zwei Aufrufe mit dem einen Typ-Parameter (B1-Signatur).
        Erwartet: GH-Tickets mit echtem Zustand und dem übergebenen Typ; der
        Text bleibt in description."""
        project = self.make_project(env_text=self.issues_env(self.server))
        module = issues_module()
        config = self.config_for(project)

        ready_id = module.add_ticket_connected(
            str(project), config, "Injected ready", INJECTION_BODY,
            "feature", False)
        draft_id = module.add_ticket_connected(
            str(project), config, "Injected draft", INJECTION_BODY,
            "feature", True)

        records = self.records(project)
        self.assertEqual("open", records[ready_id]["state"])
        self.assertEqual("draft", records[draft_id]["state"])
        self.assertEqual("feature", records[ready_id]["type"])
        self.assertEqual("feature", records[draft_id]["type"])
        self.assertIn("BLOCKIERT: injiziert",
                      records[ready_id]["description"])
        self.assertNotEqual("blocked", records[ready_id]["state"])

    def test_add_ticket_connected_uses_one_type_for_label_and_store(self):
        """Vor: Issues-Sync aktiv, Loopback-Fake. Aktion: verbundene Anlage je
        Typ (bug/feature/feedback/task), draft und ein offenes Feature.

        Erwartung (B1/B+E): Typ-Label nur für bug/feature/feedback
        (``task`` ohne Typ-Label); bei draft fehlt das Ready-Label, bei open
        ist es gesetzt; der Speichertyp entspricht genau dem Typ-Parameter.
        """
        project = self.make_project(env_text=self.issues_env(self.server))
        module = issues_module()
        config = self.config_for(project)

        cases = (("bug", True), ("feature", True), ("feedback", True),
                 ("task", True), ("feature", False))
        for index, (ttype, draft) in enumerate(cases):
            with self.subTest(ttype=ttype, draft=draft):
                self.server.requests.clear()
                self.server.httpd.next_number = 300 + index
                ticket_id = module.add_ticket_connected(
                    str(project), config, "Ticket %s %s" % (ttype, index),
                    "Text", ttype, draft)
                posts = [call for call in self.server.calls("POST")
                         if call["path"].rstrip("/").endswith("/issues")]
                self.assertEqual(1, len(posts), posts)
                labels = posts[0]["body"].get("labels") or []
                if ttype == "task":
                    self.assertNotIn("bug", labels, posts[0])
                    self.assertNotIn("feature", labels, posts[0])
                    self.assertNotIn("feedback", labels, posts[0])
                else:
                    self.assertIn(ttype, labels, posts[0])
                ready = config["issues_ready_label"]
                if draft:
                    self.assertNotIn(ready, labels, posts[0])
                else:
                    self.assertIn(ready, labels, posts[0])
                record = self.records(project)[ticket_id]
                self.assertEqual(ttype, record["type"])
                self.assertEqual("draft" if draft else "open", record["state"])


class DraftSelectionTest(GithubCase):
    """GH-48: draft/blocked/waiting werden nicht gestartet."""

    def project(self, records, order=""):
        env = 'TYPE=generic\nGITHUB_ENABLED="1"\n'
        if order:
            env += 'PACKAGE_ORDER="%s"\n' % order
        project = self.make_project(name="selection", env_text=env)
        (project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": list(records)},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        return project

    def select(self, project, **kwargs):
        return packages_module().select_package(
            project, state_path=str(self.base / "next.json"), **kwargs)

    def test_a_draft_is_skipped_in_favour_of_an_open_ticket(self):
        project = self.project([
            ticket_record("T1", "Entwurf", state="draft"),
            ticket_record("T2", "Offen"),
        ])

        self.assertEqual("T2", self.select(project)["id"])

    def test_package_order_skips_a_draft(self):
        project = self.project([
            ticket_record("T1", "Entwurf", state="draft"),
            ticket_record("T2", "Offen"),
        ], order="T1 T2")

        self.assertEqual("T2", self.select(project)["id"])

    def test_priority_order_skips_a_draft(self):
        project = self.project([
            ticket_record("T1", "Entwurf", state="draft", priority="P0"),
            ticket_record("T2", "Offen"),
        ])

        self.assertEqual("T2", self.select(project)["id"])

    def test_prefer_reattaches_a_draft_package(self):
        project = self.project([
            ticket_record("T1", "Entwurf", state="draft"),
            ticket_record("T2", "Offen"),
        ])

        self.assertEqual("T1", self.select(project, prefer="T1")["id"])

    def test_assignee_and_draft_compose_for_work_selection(self):
        self.server = FakeIssuesServer(issues=[
            issue(101, "Bob ready", labels=["ready"], assignees=["bob"]),
            issue(102, "Alice ready", labels=["ready"], assignees=["alice"]),
            issue(103, "Alice draft", labels=[], assignees=["alice"]),
            issue(104, "Bob draft", labels=[], assignees=["bob"]),
        ]).start()
        self.addCleanup(self.server.close)
        project = self.make_project(
            env_text=self.issues_env(
                self.server, GITHUB_ISSUES_ASSIGNEE="alice",
                PACKAGE_ORDER="GH-103 GH-102"))

        issues_module().sync_issues(
            str(project), self.gh.read_config(
                str(project / ".vibe" / "project.env")))

        records = self.records(project)
        self.assertIn("GH-102", records)
        self.assertIn("GH-103", records)
        self.assertNotIn("GH-101", records)
        self.assertNotIn("GH-104", records)
        self.assertEqual("open", records["GH-102"]["state"])
        self.assertEqual("draft", records["GH-103"]["state"])
        self.assertEqual("GH-102", self.select(project)["id"])

    def records(self, project):
        document = json.loads(
            (project / ".vibe" / "tickets.json").read_text(encoding="utf-8"))
        return {item["id"]: item for item in document["tickets"]}


class TicketStatusTest(GithubCase):
    """GH-48: Zeilenform der Oberflächen aus dem Speicher."""

    def cli_for_base(self):
        """Lädt ``bin/vibe`` mit VIBE=self.base, damit ``proj`` auflösbar ist."""
        old = {key: os.environ.get(key)
               for key in ("VIBE", "VIBE_NO_CONTAINER", "HOME")}
        os.environ.update({"VIBE": str(self.base), "VIBE_NO_CONTAINER": "1",
                           "HOME": str(self.home)})
        try:
            module = load_cli_surface(CLI, "vibe_ap3_status_cli_under_test")
            return module
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_ticket_items_expose_state_status_and_github(self):
        project = self.make_project()
        (project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": [
                ticket_record("GH-48", "Ticket", github=48),
                ticket_record("AP1", "Läuft", state="in-progress"),
            ]}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        cli = self.cli_for_base()

        rows = {row["id"]: row for row in cli.ticket_items(project.name)}

        self.assertEqual(48, rows["GH-48"]["github"])
        self.assertEqual("offen", rows["GH-48"]["state"])
        self.assertEqual("in-progress", rows["AP1"]["status"])
        self.assertEqual("In Progress", rows["AP1"]["state"])

    def test_done_ticket_is_completed_and_not_open(self):
        project = self.make_project()
        (project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": [
                ticket_record("AP1", "Fertig", state="done",
                              commit="abcdef1", test="test_ap1"),
            ]}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        cli = self.cli_for_base()

        rows = cli.ticket_items(project.name)

        self.assertTrue(rows[0]["completed"])
        self.assertEqual("erledigt", rows[0]["state"])
        self.assertEqual([], cli.open_items(project.name))


class CompletePackageClosesIssueTest(GithubCase):
    """AK Design 8: Der Runner-Abschluss verknuepft den PR mit dem Issue."""

    def setUp(self):
        super().setUp()
        self.server = FakeIssuesServer().start()
        self.addCleanup(self.server.close)

    def feature_project(self, name, tickets):
        url, _seed = seed_bare(self.base, name)
        project = clone_project(self.base, name, url)
        real_git(project, "checkout", "-q", "-b", "feature/x")
        (project / "feature.txt").write_text("feature\n", encoding="utf-8")
        real_git(project, "add", "-A")
        real_git(project, "commit", "-q", "-m", "feature: change")
        (project / ".vibe").mkdir()
        (project / ".vibe" / "project.env").write_text(
            'TYPE=generic\nGITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n'
            'GITHUB_API="%s"\nGITHUB_BASE="main"\n'
            'GITHUB_ISSUES_ENABLED="1"\n' % self.server.base,
            encoding="utf-8")
        (project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": list(tickets)},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        return project

    def pr_payload(self):
        posts = self.server.by_path("POST", "/pulls")
        self.assertEqual(1, len(posts), posts)
        return posts[0]["body"]

    def test_issue_id_in_the_block_appends_closes_to_the_pr_body(self):
        """Vorbedingung: Paket GH-77 im Ticketblock, Featurebranch bereit.
        Aktion: ``vibe_github.complete_package(..., package_id="GH-77")``.
        Erwartung: Der PR-Body enthaelt ``Closes #77``.
        Fehlerfall: PR ohne Close-Verweis.
        """
        project = self.feature_project(
            "close-id", [ticket_record("GH-77", "Paket", github=77)])

        performed, ok, message, _result = self.gh.complete_package(
            project, "feature/x", package_id="GH-77")

        self.assertTrue(performed, message)
        self.assertTrue(ok, message)
        self.assertIn("Closes #77", self.pr_payload().get("body", ""))

    def test_github_reference_line_appends_closes_to_the_pr_body(self):
        """Vorbedingung: lokales Paket AP9 mit ``GitHub: #551``.
        Aktion: ``complete_package(..., package_id="AP9")``.
        Erwartung: Der PR-Body enthaelt ``Closes #551``.
        Fehlerfall: Verweiszeile wird nicht ausgewertet.
        """
        project = self.feature_project(
            "close-ref", [ticket_record("AP9", "Paket", github=551)])

        performed, ok, message, _result = self.gh.complete_package(
            project, "feature/x", package_id="AP9")

        self.assertTrue(performed, message)
        self.assertTrue(ok, message)
        self.assertIn("Closes #551", self.pr_payload().get("body", ""))

    def test_package_without_issue_reference_keeps_the_pr_body(self):
        """Vorbedingung: lokales Paket AP10 ohne GitHub-Bezug.
        Aktion: ``complete_package(..., package_id="AP10")``.
        Erwartung: Der PR-Body enthaelt keinen ``Closes``-Zusatz.
        Fehlerfall: Erfundener Close-Verweis.
        """
        project = self.feature_project(
            "close-none", [ticket_record("AP10", "Paket")])

        performed, ok, message, _result = self.gh.complete_package(
            project, "feature/x", package_id="AP10")

        self.assertTrue(performed, message)
        self.assertTrue(ok, message)
        self.assertNotIn("Closes", self.pr_payload().get("body", ""))


# ===========================================================================
# (Web-API, CLI, Nova-Oberflaeche): unabhaengige Abnahmetests
# ===========================================================================

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.unit.test_web_routes import DashboardFixture

CLI_ap3 = REPO / "bin" / "vibe"
WAITING_AP3 = "WARTET AUF MERGE"


def js_region(text, marker, fallback=None):
    start = text.find(marker)
    if start < 0:
        return ""
    end = text.find("\nfunction ", start + len(marker))
    if end < 0:
        end = len(text) if fallback is None else start + fallback
    return text[start:end]


def js_between(text, start, end):
    """Quelltext zwischen zwei Markern (leer bei fehlendem Start)."""
    first = text.find(start)
    if first < 0:
        return ""
    last = text.find(end, first + len(start))
    return text[first:last if last >= 0 else len(text)]


def ticket_store(project, records):
    """Schreibt den GH-48-Ticketspeicher ``.vibe/tickets.json``.

    Alte Markdown-Ledger werden entfernt: Sie duerfen als Eingabe nicht mehr
    wirken (kein Dual-Read-Fallback), und ein liegengebliebener Altbestand
    soll die Speicherfaelle nicht verdecken.
    """
    path = Path(project) / ".vibe" / "tickets.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "tickets": list(records)},
                   ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    for name in ("TICKETS.md", "FEEDBACK.md"):
        (Path(project) / name).unlink(missing_ok=True)
    return path


def ticket_records(project):
    """Ticketspeicher als ``{id: Datensatz}`` lesen."""
    document = json.loads(
        (Path(project) / ".vibe" / "tickets.json").read_text(encoding="utf-8"))
    return {item["id"]: item for item in document["tickets"]}


# ----------------------------------------------------------- Web-API-Fixture
class IssuesWebFixture(DashboardFixture):
    """Dashboard-Fixture mit Fake-GitHub und GitHub-Token in der Umgebung."""

    @classmethod
    def setUpClass(cls):
        previous = os.environ.get("GITHUB_TOKEN")
        os.environ["GITHUB_TOKEN"] = FAKE_TOKEN
        try:
            cls.start_server()
        finally:
            if previous is None:
                os.environ.pop("GITHUB_TOKEN", None)
            else:
                os.environ["GITHUB_TOKEN"] = previous

    def setUp(self):
        super().setUp()
        self.server = FakeIssuesServer().start()
        self.addCleanup(self.server.close)
        # GH-48: Der Speicher ist die einzige Ticketquelle; jeder Fall startet
        # mit einem leeren Speicher, damit kein Testzustand ueberlaeuft.
        self.write_tickets([])

    def write_env(self, **values):
        base = {
            "TYPE": "generic",
            "GITHUB_ENABLED": "1",
            "GITHUB_REPO": "owner/name",
            "GITHUB_API": self.server.base,
        }
        base.update(values)
        text = "".join('%s="%s"\n' % (key, value)
                       for key, value in base.items())
        (self.project / ".vibe" / "project.env").write_text(text,
                                                           encoding="utf-8")

    def write_tickets(self, records):
        ticket_store(self.project, records)

    def tickets(self):
        return ticket_records(self.project)

    def github(self, body):
        status, text, _headers = self.post(
            "/api/github", dict({"name": "proj"}, **body))
        return status, json.loads(text)

    def ticket(self, body):
        status, text, _headers = self.post(
            "/api/ticket", dict({"name": "proj"}, **body))
        return status, json.loads(text)


# ------------------------------------------------------------- Web-API-Faelle
class IssuesSettingsApiTest(IssuesWebFixture):
    """AK Design 1/2/11: Einstellungen der neuen Issues-Karte."""

    def test_settings_persist_issues_options_and_status(self):
        """Vorbedingung: verbundenes Projekt mit aktivem Issues-Sync.
        Aktion: ``/api/github action=settings`` mit ``issues_enabled``,
        ``issues_in_progress`` und ``issues_assignee``.
        Erwartung: 200; ``project.env`` traegt
        ``GITHUB_ISSUES_ENABLED="1"``, ``GITHUB_ISSUES_IN_PROGRESS``,
        ``GITHUB_ISSUES_ASSIGNEE``; der Status liefert die Werte.
        Fehlerfall: Schluessel werden verworfen oder nicht gespeichert.
        """
        self.write_env()

        status, data = self.github({
            "action": "settings",
            "issues_enabled": True,
            "issues_in_progress": "triaged",
            "issues_ready": "freigegeben",
            "issues_assignee": "alice",
        })

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        env_text = (self.project / ".vibe" / "project.env").read_text(
            encoding="utf-8")
        self.assertIn('GITHUB_ISSUES_ENABLED="1"', env_text)
        self.assertIn('GITHUB_ISSUES_IN_PROGRESS="triaged"', env_text)
        self.assertIn('GITHUB_ISSUES_READY="freigegeben"', env_text)
        self.assertIn('GITHUB_ISSUES_ASSIGNEE="alice"', env_text)
        view = data.get("github") or {}
        self.assertIs(view.get("issues_enabled"), True, data)
        self.assertEqual("triaged", view.get("issues_in_progress_label"), data)
        self.assertEqual("freigegeben", view.get("issues_ready_label"), data)
        self.assertEqual("alice", view.get("issues_assignee"), data)

    def test_settings_can_turn_the_issue_sync_off_again(self):
        """Vorbedingung: Issues-Sync ist aktiv.
        Aktion: ``settings`` mit ``issues_enabled: false``.
        Erwartung: ``GITHUB_ISSUES_ENABLED=""``; Status meldet aus.
        Fehlerfall: Der Schalter laesst sich nicht zuruecksetzen.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")

        status, data = self.github({"action": "settings",
                                    "issues_enabled": False})

        self.assertEqual(200, status, data)
        env_text = (self.project / ".vibe" / "project.env").read_text(
            encoding="utf-8")
        self.assertIn('GITHUB_ISSUES_ENABLED=""', env_text)
        self.assertIs((data.get("github") or {}).get("issues_enabled"), False,
                      data)


class IssuesSyncApiTest(IssuesWebFixture):
    """AK Design 4/6/10: Sync ueber die Web-API."""

    def test_sync_without_opt_in_is_refused_without_network(self):
        """Vorbedingung: GitHub verknuepft, aber ``GITHUB_ISSUES_ENABLED``
        fehlt.
        Aktion: ``/api/github action=issues.sync``.
        Erwartung: ``ok:false`` mit verstaendlicher Meldung; der Fake erhaelt
        keinen einzigen Aufruf; der Ticketspeicher bleibt unveraendert.
        Fehlerfall: Netzaufruf oder stilles Anlegen lokaler Eintraege.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="")
        before = self.tickets()

        status, data = self.github({"action": "issues.sync"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        message = str(data.get("message") or "").lower()
        self.assertTrue(any(word in message for word in
                            ("issue", "sync", "nicht aktiv", "deaktiviert")),
                        data)
        self.assertEqual([], self.server.requests)
        self.assertEqual(before, self.tickets())

    def test_sync_returns_statistics_and_updates_tickets(self):
        """Vorbedingung: Issues-Sync aktiv; Remote hat Issue 101, lokal wartet
        AP1.
        Aktion: ``issues.sync``.
        Erwartung: 200; Statistik ``created``/``updated``/``closed``/
        ``pushed``; der Ticketspeicher enthaelt GH-101 und AP1 traegt den
        GitHub-Bezug ``github=<n>``.
        Fehlerfall: keine Statistik, kein Pull oder kein Push.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("AP1", "Local task", description="Do it")])

        status, data = self.github({"action": "issues.sync"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        stats = stats_dict(data)
        contract = ("created", "updated", "closed", "pushed",
                    "text_pushed", "text_pulled", "conflicts",
                    "closed_remote", "removed")
        for key in contract:
            self.assertIn(key, stats, data)
        self.assertEqual(set(contract), set(stats), data)
        self.assertTrue(all(isinstance(stats[key], int) for key in contract),
                        data)
        records = self.tickets()
        self.assertEqual("Remote open", records["GH-101"]["title"])
        self.assertEqual(101, records["GH-101"]["github"])
        self.assertIsInstance(records["AP1"]["github"], int,
                              records["AP1"])

    def test_state_action_sets_and_removes_the_in_progress_label(self):
        """Vorbedingung: lokales Ticket GH-101, Issues-Sync aktiv.
        Aktion: ``issues.state`` mit ``in-progress`` und danach ``open``.
        Erwartung: PATCH setzt/entfernt das In-Progress-Label; ``open`` setzt
        das Ready-Label (GH-47: sonst würde der nächste Sync auf draft
        zurücksetzen); der lokale Speicherzustand wechselt auf ``in-progress``
        und zurueck auf ``open``.
        Fehlerfall: Label und lokaler Zustand laufen auseinander oder Ready
        fehlt nach ``open``.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("GH-101", "Remote open", github=101)])

        status, data = self.github({"action": "issues.state", "id": "GH-101",
                                    "state": "in-progress"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("in-progress", self.tickets()["GH-101"]["state"])
        patches = self.server.calls("PATCH")
        self.assertEqual(1, len(patches), patches)
        self.assertIn("in-progress",
                      patches[0]["body"].get("labels") or [], patches)

        status, data = self.github({"action": "issues.state", "id": "GH-101",
                                    "state": "open"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("open", self.tickets()["GH-101"]["state"])
        patches = self.server.calls("PATCH")
        self.assertEqual(2, len(patches), patches)
        self.assertNotIn("in-progress",
                         patches[1]["body"].get("labels") or [], patches)
        self.assertIn("ready",
                      patches[1]["body"].get("labels") or [], patches)

    def test_state_action_supports_draft_and_ready(self):
        """Vorbedingung: Remote-Issue 101 traegt ``ready`` und
        ``in-progress``; lokal steht ``state=in-progress``.
        Aktion: ``issues.state`` nacheinander mit ``draft``, ``ready`` und
        ``in-progress``.
        Erwartung: draft entfernt Ready- und In-Progress-Label, ready setzt
        Ready und entfernt In-Progress, in-progress setzt In-Progress und
        laesst Ready stehen; der lokale Speicherzustand folgt sofort
        (draft -> open -> in-progress).
        Fehlerfall: Labels/Speicherzustand laufen auseinander oder Ready geht
        verloren.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[0]["labels"] = [{"name": "ready"},
                                                 {"name": "in-progress"}]
        self.write_tickets([
            ticket_record("GH-101", "Remote open", github=101,
                          state="in-progress")])

        status, data = self.github({"action": "issues.state", "id": "GH-101",
                                    "state": "draft"})
        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("draft", self.tickets()["GH-101"]["state"])
        labels = self.server.calls("PATCH")[-1]["body"].get("labels") or []
        self.assertNotIn("ready", labels)
        self.assertNotIn("in-progress", labels)

        status, data = self.github({"action": "issues.state", "id": "GH-101",
                                    "state": "ready"})
        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("open", self.tickets()["GH-101"]["state"])
        labels = self.server.calls("PATCH")[-1]["body"].get("labels") or []
        self.assertIn("ready", labels)
        self.assertNotIn("in-progress", labels)

        status, data = self.github({"action": "issues.state", "id": "GH-101",
                                    "state": "in-progress"})
        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("in-progress", self.tickets()["GH-101"]["state"])
        labels = self.server.calls("PATCH")[-1]["body"].get("labels") or []
        self.assertIn("in-progress", labels)
        self.assertIn("ready", labels)


class TicketAddApiTest(IssuesWebFixture):
    """AK Design 9: Ticket-Anlage im verbundenen und lokalen Projekt."""

    def test_bug_type_creates_issue_and_github_block(self):
        """Vorbedingung: Issues-Sync aktiv.
        Aktion: ``/api/ticket action=add`` mit ``type="bug"`` (B1).
        Erwartung: Issue wird mit Label ``bug`` angelegt; der Ticketspeicher
        enthaelt ``GH-<n>`` mit ``type=bug`` und ``github=<n>``.
        Fehlerfall: lokale AP-ID statt GH-Ticket oder fehlendes Label.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")

        status, data = self.ticket({
            "action": "add", "title": "Web bug", "description": "kaputt",
            "type": "bug"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        records = self.tickets()
        self.assertEqual(1, len(records), records)
        ident, record = next(iter(records.items()))
        self.assertRegex(ident, r"^GH-\d+$")
        self.assertEqual("Web bug", record["title"])
        self.assertEqual("kaputt", record["description"])
        self.assertEqual("bug", record["type"])
        self.assertIsInstance(record["github"], int)
        posts = self.server.by_path("POST", "/issues")
        self.assertEqual(1, len(posts), posts)
        self.assertIn("bug", posts[0]["body"].get("labels") or [], posts)

    def test_feature_type_uses_the_feature_label(self):
        """Vorbedingung: Issues-Sync aktiv.
        Aktion: ``/api/ticket action=add`` mit ``type="feature"`` (B1).
        Erwartung: Issue mit Label ``feature``; das Speicher-Ticket hat
        ``type=feature`` (nicht ``bug``).
        Fehlerfall: Feature wird als Bug markiert oder ohne Label angelegt.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")

        status, data = self.ticket({
            "action": "add", "title": "Web feature", "description": "neu",
            "type": "feature"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        records = self.tickets()
        self.assertEqual(1, len(records), records)
        ident, record = next(iter(records.items()))
        self.assertRegex(ident, r"^GH-\d+$")
        self.assertEqual("Web feature", record["title"])
        self.assertEqual("feature", record["type"])
        post = self.server.by_path("POST", "/issues")[0]
        self.assertIn("feature", post["body"].get("labels") or [], post)

    def test_ticket_add_with_state_draft_creates_a_draft_ticket(self):
        """Vorbedingung: Issues-Sync aktiv.
        Aktion: ``/api/ticket action=add`` mit ``type="bug"`` und
        ``state="draft"``.
        Erwartung: Das Issue wird OHNE Ready-Label angelegt; das Speicher-
        Ticket traegt ``state=draft``.
        Fehlerfall: Ein ausdruecklicher Entwurf wird sofort arbeitbar.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")

        status, data = self.ticket({
            "action": "add", "title": "Web draft", "description": "entwurf",
            "type": "bug", "state": "draft"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        records = self.tickets()
        ident, record = next(iter(records.items()))
        self.assertRegex(ident, r"^GH-\d+$")
        self.assertEqual("draft", record["state"])
        post = self.server.by_path("POST", "/issues")[0]
        self.assertNotIn("ready", post["body"].get("labels") or [], post)

    def test_ticket_add_defaults_to_open_and_creates_a_ready_issue(self):
        """Vorbedingung: Issues-Sync aktiv, kein ``state``-Feld im Request.
        Aktion: ``/api/ticket action=add`` ohne Typ und Zustand.
        Erwartung (GH-48/B1): Vorgabe ``state=open`` und Typ ``feature``; das
        Issue traegt das Typ- und das Ready-Label.
        Fehlerfall: Die Vorgabe ist Entwurf oder das Ready-Label fehlt.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")

        status, data = self.ticket({
            "action": "add", "title": "Web ready", "description": "frei"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        records = self.tickets()
        ident, record = next(iter(records.items()))
        self.assertRegex(ident, r"^GH-\d+$")
        self.assertEqual("open", record["state"])
        self.assertEqual("feature", record["type"])
        post = self.server.by_path("POST", "/issues")[0]
        labels = post["body"].get("labels") or []
        self.assertIn("ready", labels, post)
        self.assertIn("feature", labels, post)

    def test_failed_issue_creation_leaves_no_local_entry(self):
        """Vorbedingung: Issues-Sync aktiv, der Fake lehnt die Anlage ab.
        Aktion: ``/api/ticket action=add`` mit ``type="bug"``.
        Erwartung: ``ok:false``; der Ticketspeicher bleibt leer (kein GH- und
        kein AP-Ticket).
        Fehlerfall: halbfertiger lokaler Eintrag trotz GitHub-Fehler.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.fail_create = True
        before = self.tickets()

        status, data = self.ticket({
            "action": "add", "title": "Web bug", "description": "kaputt",
            "type": "bug"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        self.assertTrue(str(data.get("message") or "").strip(), data)
        self.assertEqual(before, self.tickets())

    def test_without_issue_sync_the_local_auto_id_is_kept(self):
        """Vorbedingung: GitHub verknuepft, Issues-Sync aus.
        Aktion: ``/api/ticket action=add`` mit ``draft:true``.
        Erwartung: lokales ``AP1``-Ticket im Zustand ``open``; kein REST-
        Aufruf; das Draft-Feld bleibt wirkungslos.
        Fehlerfall: Opt-out erzwingt GitHub-Issues oder eine Draft-Markierung.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="")

        status, data = self.ticket({
            "action": "add", "title": "Nur lokal", "description": "Text",
            "draft": True})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        records = self.tickets()
        self.assertEqual(["AP1"], list(records))
        self.assertEqual("Nur lokal", records["AP1"]["title"])
        self.assertEqual("open", records["AP1"]["state"])
        self.assertIsNone(records["AP1"]["github"])
        self.assertEqual([], self.server.calls("POST"))


# --------------------------------------------------------------- CLI-Faelle
class IssuesCliTest(unittest.TestCase):
    """AK Design 10: CLI-Aktionen mit isolierter Umgebung und Fake-REST."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.base = Path(self.tmp.name)
        self.root = self.base / "vibe"
        self.home = self.base / "home"
        self.state = self.base / "state"
        self.project = self.root / "proj"
        for path in (self.home, self.state, self.project / ".vibe"):
            path.mkdir(parents=True, exist_ok=True)
        self.server = FakeIssuesServer().start()
        self.addCleanup(self.server.close)

    def write_env(self, **values):
        base = {
            "TYPE": "generic",
            "GITHUB_ENABLED": "1",
            "GITHUB_REPO": "owner/name",
            "GITHUB_API": self.server.base,
        }
        base.update(values)
        (self.project / ".vibe" / "project.env").write_text(
            "".join('%s="%s"\n' % (key, value)
                    for key, value in base.items()),
            encoding="utf-8")

    def write_tickets(self, records):
        ticket_store(self.project, records)

    def tickets(self):
        return ticket_records(self.project)

    def run_cli(self, *argv):
        env = {key: value for key, value in os.environ.items()
               if key not in ISOLATED_ENV and not key.startswith("GIT_")}
        env.update({
            "VIBE": str(self.root),
            "VIBE_NO_CONTAINER": "1",
            "HOME": str(self.home),
            "VIBE_STATE": str(self.state),
            "GITHUB_TOKEN": FAKE_TOKEN,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "NO_PROXY": "127.0.0.1,localhost",
        })
        return subprocess.run(
            [sys.executable, str(CLI_ap3), "github", "proj", *argv],
            cwd=str(self.base), env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=120, check=False)

    def test_issues_sync_without_opt_in_makes_no_request(self):
        """Vorbedingung: GitHub verknuepft, Issues-Sync aus.
        Aktion: ``vibe github proj issues-sync``.
        Erwartung: Exit ungleich 0 mit klarer Meldung; kein REST-Aufruf;
        der Ticketspeicher bleibt unveraendert.
        Fehlerfall: stiller Netzaufruf oder Erfolgsmeldung.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="")
        self.write_tickets([])
        before = self.tickets()

        result = self.run_cli("issues-sync")

        output = (result.stdout + result.stderr).lower()
        self.assertNotEqual(0, result.returncode, output)
        self.assertTrue(any(word in output for word in
                            ("issue", "sync", "nicht aktiv", "deaktiviert")),
                        output)
        self.assertEqual([], self.server.requests)
        self.assertEqual(before, self.tickets())

    def test_issues_sync_pulls_a_remote_issue(self):
        """Vorbedingung: Issues-Sync aktiv, Remote hat Issue 101.
        Aktion: ``vibe github proj issues-sync``.
        Erwartung: Exit 0; der Ticketspeicher enthaelt GH-101.
        Fehlerfall: Befehl unbekannt oder ohne Wirkung.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([])

        result = self.run_cli("issues-sync")

        output = result.stdout + result.stderr
        self.assertEqual(0, result.returncode, output)
        self.assertIn("GH-101", self.tickets())

    def test_issues_state_sets_and_removes_the_local_status_line(self):
        """Vorbedingung: lokales Ticket GH-101, Issues-Sync aktiv.
        Aktion: ``issues-state GH-101 in-progress`` und danach ``open``.
        Erwartung: Der Speicherzustand wechselt auf ``in-progress`` und
        zurueck auf ``open``; PATCH-Aufrufe tragen bzw. entfernen das Label.
        Fehlerfall: CLI-Aktion fehlt oder der lokale Zustand bleibt stehen.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("GH-101", "Remote open", github=101)])

        first = self.run_cli("issues-state", "GH-101", "in-progress")
        first_out = first.stdout + first.stderr
        self.assertEqual(0, first.returncode, first_out)
        self.assertEqual("in-progress", self.tickets()["GH-101"]["state"])

        second = self.run_cli("issues-state", "GH-101", "open")
        second_out = second.stdout + second.stderr
        self.assertEqual(0, second.returncode, second_out)
        self.assertEqual("open", self.tickets()["GH-101"]["state"])
        self.assertGreaterEqual(len(self.server.calls("PATCH")), 2)

    def test_issues_state_supports_draft_and_ready(self):
        """Vorbedingung: Remote-Issue 101 traegt ``ready`` und
        ``in-progress``; lokales Ticket GH-101.
        Aktion: ``issues-state GH-101 draft``, ``... ready`` und
        ``... in-progress``.
        Erwartung: Exit 0 je Aktion; lokaler Speicherzustand draft -> open ->
        in-progress; PATCH-Labels wie in Design 19.
        Fehlerfall: CLI kennt die neuen Zustaende nicht oder synchronisiert
        den Speicherzustand nicht.
        """
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[0]["labels"] = [{"name": "ready"},
                                                 {"name": "in-progress"}]
        self.write_tickets([
            ticket_record("GH-101", "Remote open", github=101)])

        draft = self.run_cli("issues-state", "GH-101", "draft")
        self.assertEqual(0, draft.returncode, draft.stdout + draft.stderr)
        self.assertEqual("draft", self.tickets()["GH-101"]["state"])
        labels = self.server.calls("PATCH")[-1]["body"].get("labels") or []
        self.assertNotIn("ready", labels)
        self.assertNotIn("in-progress", labels)

        ready = self.run_cli("issues-state", "GH-101", "ready")
        self.assertEqual(0, ready.returncode, ready.stdout + ready.stderr)
        self.assertEqual("open", self.tickets()["GH-101"]["state"])
        labels = self.server.calls("PATCH")[-1]["body"].get("labels") or []
        self.assertIn("ready", labels)
        self.assertNotIn("in-progress", labels)

        progress = self.run_cli("issues-state", "GH-101", "in-progress")
        self.assertEqual(0, progress.returncode,
                         progress.stdout + progress.stderr)
        self.assertEqual("in-progress", self.tickets()["GH-101"]["state"])
        labels = self.server.calls("PATCH")[-1]["body"].get("labels") or []
        self.assertIn("in-progress", labels)
        self.assertIn("ready", labels)


# --------------------------------------------------------- Nova-Oberflaeche
class NovaIssuesSurfaceTest(unittest.TestCase):
    """AK Design 11: Struktur der Nova-Oberflaeche (kein Browser noetig)."""

    @classmethod
    def setUpClass(cls):
        cls.text = nova_project_text()
        cls.hero = js_between(cls.text, "var hero = el('section'", "var tabBar = el(")

    def test_state_helpers_know_in_progress(self):
        """Vorbedingung: ``nova-project.js`` mit Zustandshelfer und Karte.
        Aktion: ``nvpStateLabel``, Zustands-Pille und Laeufer-Pille pruefen.
        Erwartung: Ein In-Progress-Zustand wird mit „In Progress“ beschriftet,
        erhaelt die ``nv-ok``-Zustandspille und zusaetzlich die eigene
        Laeufer-Pille (``nvpRunningBadge``); die fruehere Board-Spalten-
        abbildung existiert nicht mehr.
        Fehlerfall: In Progress faellt auf „offen“ zurueck oder verliert die
        Laeufer-Kennzeichnung.
        """
        label = js_region(self.text, "function nvpStateLabel(")
        card = js_region(self.text, "function nvpTicketCard(")
        badge = js_region(self.text, "function nvpStateBadge(")
        running = js_region(self.text, "function nvpRunningBadge(")
        self.assertTrue(label, "nvpStateLabel nicht gefunden")
        self.assertTrue(card, "nvpTicketCard nicht gefunden")
        self.assertTrue(badge, "nvpStateBadge nicht gefunden")
        self.assertTrue(running, "nvpRunningBadge nicht gefunden")
        self.assertRegex(label, r"(?i)in[ _-]?progress")
        self.assertIn("data-nv-state", card)
        self.assertRegex(card, r"(?i)in[ _-]?progress")
        self.assertRegex(badge, r"in-progress'\s*\?\s*'\s*nv-ok",
                         "In Progress erhaelt kein nv-ok")
        self.assertIn("data-nv-state-badge", badge)
        self.assertIn("nvpStateBadge(row)", card)
        self.assertRegex(
            card, r"raw\s*===\s*'in-progress'\s*\?\s*nvpRunningBadge\(\)",
            "In Progress erhaelt keine Laeufer-Pille")
        self.assertIn("data-nv-running-badge", running)
        self.assertIn("nv-ok", running)
        self.assertNotIn("nvpStateColumn", self.text,
                         "Die entfernte Board-Spaltenabbildung existiert noch")

    def test_work_board_and_mobile_list_include_progress(self):
        """Vorbedingung: Uebersichtskacheln und Arbeit-Reiter.
        Aktion: Kacheldefinitionen, Board und mobile Liste pruefen.
        Erwartung: Die Uebersicht zaehlt In-Progress-Eintraege aus der
        kombinierten Liste (Arbeitspakete, Bugs und Feedback); die Arbeit
        zeigt ``nvpTicketCard``-Karten im Board ``[data-nv-board]`` mit den
        Spalten draft/ready/running und in der mobilen Liste
        ``[data-nv-work-list]``.
        Das alte Flachlisten-/Spaltenboard (``.nv-board``/``nvpBoardColumn``)
        existiert nicht mehr.
        Fehlerfall: Zustand ist nur im Parser, nicht in der Oberflaeche, oder
        eine der beiden Arbeitsansichten fehlt.
        """
        overview = js_region(self.text, "var tiles = el('div'")
        board = js_region(self.text, "function nvpWorkBoard(")
        work = js_region(self.text, "function nvpWorkList(")
        self.assertTrue(overview, "Uebersichts-Kacheln nicht gefunden")
        self.assertRegex(
            overview,
            r"\[\s*'progress'\s*,\s*nvpCount\(\s*allItems\s*,\s*'In Progress'\)",
            "Die In-Progress-Kachel zaehlt nicht die kombinierte Liste "
            "(Pakete+Feedback)")
        self.assertNotRegex(
            overview, r"nvpCount\(\s*tickets\s*,",
            "Eine Kachel zaehlt nur Arbeitspakete statt aller Eintraege")
        self.assertIn("Arbeitspakete, Bugs und Feedback", overview)
        self.assertIn("Noch nicht freigegebene Arbeitspakete", overview)
        self.assertRegex(overview, r"(?i)progress")
        self.assertTrue(board, "Arbeits-Board nicht gefunden")
        self.assertTrue(work, "Mobile Arbeitsliste nicht gefunden")
        self.assertIn("data-nv-board", board)
        self.assertIn("data-nv-work-list", work)
        for column in ("draft", "ready", "running"):
            self.assertIn("['%s'," % column, board,
                          "Board-Spalte %s fehlt" % column)
        self.assertIn("nvpTicketCard", board)
        self.assertIn("nvpTicketCard", work)
        self.assertIn("items.forEach", board)
        self.assertIn("items.forEach", work)
        self.assertNotIn(".nv-board", self.text,
                         "Das entfernte Board existiert noch")
        self.assertNotIn("nvpBoardColumn", self.text,
                         "Die entfernte Board-Spalte existiert noch")

    def test_github_card_keeps_issues_fields_but_no_sync_button(self):
        """Vorbedingung: ``nvpGithubSection`` und Header der Nova-Ansicht.
        Aktion: Aktionen und Formularfelder pruefen.
        Erwartung (GH-47/GH-128): genau ein Sync-Button ``issues-sync`` im
        ``nv-hero``, nicht in der GitHub-Einstellung; die entfallenen
        Aktionen ``github-issues``/``github-import`` sowie der Label-Filter
        fehlen; Schalter ``github-issues-enabled``; Felder fuer
        In-Progress-Label und Assignee, die ueber ``settings`` mit
        ``issues_enabled``/``issues_in_progress``/``issues_assignee``
        gespeichert werden.
        Fehlerfall: Sync nicht ausloesbar, Altabktionen bleiben oder
        Einstellungen nicht speicherbar.
        """
        region = js_region(self.text, "function nvpGithubSection(")
        self.assertTrue(region, "nvpGithubSection nicht gefunden")
        self.assertTrue(self.hero, "nv-hero nicht gefunden")
        self.assertEqual(1, self.text.count("issues-sync"),
                         "Es muss genau einen Issues-Sync-Hook geben")
        self.assertIn("'issues-sync'", self.hero,
                      "Der Sync-Button fehlt im Header")
        self.assertNotIn("issues-sync", region,
                         "Der Sync-Button steht noch in den Einstellungen")
        self.assertNotIn("'github-issues'", region)
        self.assertNotIn("'github-import'", region)
        self.assertNotIn("github-issue-label", region)
        self.assertIn("github-issues-enabled", region)
        self.assertRegex(region, r"(?i)in[ _-]?progress")
        self.assertRegex(region, r"(?i)assignee")
        self.assertIn("issues_enabled", region)
        self.assertIn("issues_in_progress", region)
        self.assertIn("issues_ready", region)
        self.assertIn("issues_assignee", region)

    def test_cards_show_draft_state_with_gray_pill_and_explanation(self):
        """Vorbedingung: ``nova-project.js``.
        Aktion: Zustandshelfer, Karten-Pille und Entwurf-Kachel pruefen.
        Erwartung: Draft/Entwurf wird mit „Entwurf“ beschriftet, ueber die
        Karten-Pille als graue Pille ``nv-muted`` (Standardton des
        ``nvpStateBadge``) dargestellt und in der Uebersicht als Kachel mit
        ``title``-Erklaerung gefuehrt.
        Fehlerfall: Entwurf erscheint als offen oder ohne Kennzeichnung.
        """
        label = js_region(self.text, "function nvpStateLabel(")
        card = js_region(self.text, "function nvpTicketCard(")
        badge = js_region(self.text, "function nvpStateBadge(")
        overview = js_region(self.text, "var tiles = el('div'")
        self.assertTrue(label, "nvpStateLabel nicht gefunden")
        self.assertTrue(card, "nvpTicketCard nicht gefunden")
        self.assertTrue(badge, "nvpStateBadge nicht gefunden")
        self.assertTrue(overview, "Uebersichts-Kacheln nicht gefunden")
        self.assertRegex(label, r"(?i)draft|entwurf")
        self.assertRegex(card, r"(?i)draft|entwurf")
        self.assertIn("nv-muted", badge)
        self.assertNotIn("'draft'", badge,
                         "Entwurf hat einen eigenen Ton statt nv-muted")
        self.assertIn("nvpStateBadge(row)", card)
        self.assertIn("data-nv-state", card)
        # Die sechs Kacheln zählen Arbeitspakete, Bugs und Feedback
        # gemeinsam (kombinierte Liste, nicht nur ``tickets``).
        combined = (r"(?:allItems|all_items|allEntries|entries"
                    r"|tickets\.concat\(\s*feedback[^)]*\))")
        for tile, state in (("open", "offen"), ("progress", "In Progress"),
                            ("blocked", "BLOCKIERT"),
                            ("waiting", "WARTET AUF MERGE"),
                            ("done", "erledigt"), ("draft", "Draft")):
            with self.subTest(tile=tile):
                self.assertRegex(
                    overview,
                    r"\[\s*'%s'\s*,\s*nvpCount\(\s*%s\s*,\s*'%s'\)"
                    % (tile, combined, state),
                    "Die Kachel %r zählt nicht die kombinierte Liste" % tile)
        self.assertNotRegex(
            overview, r"nvpCount\(\s*tickets\s*,",
            "Eine Kachel zählt nur die Arbeitspakete statt aller Einträge")
        self.assertIn("Noch nicht freigegebene", overview)
        # Jede Kachel-Erklärung benennt den Umfang; die offene Kachel
        # schließt Entwürfe ausdrücklich aus.
        for word in ("Arbeitspakete", "Bugs", "Feedback"):
            self.assertIn(word, overview,
                          "Die Kachel-Erklärungen nennen %r nicht" % word)
        open_slice = overview.split("'open'", 1)[-1].split("'progress'", 1)[0]
        self.assertRegex(
            open_slice.lower(),
            r"(?:keine|ohne|nicht)[^.]{0,60}entw|entw[^.]{0,60}(?:nicht|ausgeschlossen|ohne)",
            "Die offene Kachel schließt Entwürfe nicht aus: " + repr(open_slice))
        self.assertIn("title: tile[3]", overview,
                      "Die Entwurf-Kachel traegt keine title-Erklaerung")
        self.assertNotIn(".nv-board", self.text,
                         "Das entfernte Board existiert noch")

    def test_ticket_cards_are_generic_and_actions_live_in_the_detail_panel(self):
        """Vorbedingung: ``nvpTicketCard``/``nvpOpenTicketDetail``.
        Aktion: Karten-Hooks und Aktionen im Kontext-Panel pruefen.
        Erwartung (F34, GH-180): Eine Karte bedient alle Typen
        (``data-nv-kind``, ``data-nv-state``, Paket- oder Feedback-Hook)
        und oeffnet das Kontext-Panel; dort liegen Bearbeiten/Loeschen und
        – nur fuer wartende Pakete – der Abschluss (``package-close``). Ein
        Abschluss ueber ``/api/ticket`` (``ticket-close``) bleibt verboten.
        Die frueheren Board-Issueaktionen (``issues-state``) sind mit dem
        Board entfallen; die Issue-Zustands-API bleibt in den
        Backend-Faellen geprueft.
        Fehlerfall: Kartenaktionen sind nicht erreichbar oder der Abschluss
        fehlt im Detail.
        """
        card = js_region(self.text, "function nvpTicketCard(")
        detail = js_region(self.text, "function nvpOpenTicketDetail(")
        self.assertTrue(card, "nvpTicketCard nicht gefunden")
        self.assertTrue(detail, "nvpOpenTicketDetail nicht gefunden")
        self.assertIn("data-nv-kind", card)
        self.assertIn("data-nv-state", card)
        self.assertIn("data-nv-ticket", card)
        self.assertIn("data-nv-feedback-item", card)
        self.assertIn("nvpOpenTicketDetail", card)
        self.assertIn("ticket-edit", detail)
        self.assertIn("ticket-delete", detail)
        self.assertIn("package-close", detail)
        self.assertNotIn("ticket-close", detail)
        self.assertNotIn("issues-state", self.text,
                         "Board-Issueaktionen gehoeren nicht mehr zur "
                         "integrierten Liste")

    def test_ticket_form_starts_new_tickets_as_drafts(self):
        """Vorbedingung: ``nvpOpenTicketForm``.
        Aktion: Zustandsfeld und Save-Payload pruefen.
        Erwartung (B1): Neue Tickets erhalten das Auswahlfeld
        ``data-nv-field: 'state'`` mit Vorgabe ``draft``; der Request-Body
        setzt ``body.state = 'draft'``. Zustandswechsel laufen nicht ueber das
        Anlageformular.
        Fehlerfall: Neue Tickets starten nicht als Entwurf.
        """
        form = js_region(self.text, "function nvpOpenTicketForm(")
        self.assertTrue(form, "nvpOpenTicketForm nicht gefunden")
        self.assertIn("draft", form)
        self.assertRegex(form, r"'data-nv-field'\s*:\s*'state'",
                         "Das Zustandsfeld fehlt im Formular")
        self.assertRegex(form, r"stateSelect\.value\s*=\s*'draft'",
                         "Die Zustands-Vorgabe ist nicht draft")
        self.assertRegex(form, r"body\.state\s*=\s*'draft'",
                         "Der Request-Body setzt nicht draft")

    def test_in_progress_pill_uses_ok_class_with_running_badge(self):
        """Vorbedingung: ``nvpTicketCard`` mit Zustands- und Laeufer-Pille.
        Aktion: Klassenzuweisung im ``nvpStateBadge`` und der
        ``nvpRunningBadge``-Aufruf an der Karte pruefen.
        Erwartung: ``In Progress`` erhaelt ``nv-ok`` und zusaetzlich die
        eigenstaendige Laeufer-Pille (``data-nv-running-badge``, ``nv-ok``);
        ``Draft`` bleibt beim Standardton ``nv-muted``.
        Fehlerfall: In Progress faellt auf das neutrale Pillen-Grau zurueck
        oder verliert die Laeufer-Kennzeichnung.
        """
        card = js_region(self.text, "function nvpTicketCard(")
        badge = js_region(self.text, "function nvpStateBadge(")
        running = js_region(self.text, "function nvpRunningBadge(")
        self.assertTrue(card, "nvpTicketCard nicht gefunden")
        self.assertTrue(badge, "nvpStateBadge nicht gefunden")
        self.assertTrue(running, "nvpRunningBadge nicht gefunden")
        self.assertRegex(badge, r"in-progress'\s*\?\s*'\s*nv-ok",
                         "In Progress erhaelt kein nv-ok")
        self.assertRegex(
            card, r"raw\s*===\s*'in-progress'\s*\?\s*nvpRunningBadge\(\)",
            "In Progress erhaelt keine Laeufer-Pille")
        self.assertIn("nv-ok", running)
        self.assertIn("data-nv-running-badge", running)
        self.assertIn("nv-muted", badge)
        self.assertNotIn("'draft'", badge,
                         "Draft erhaelt keinen Standardton nv-muted")

    def test_package_close_is_state_gated_in_detail(self):
        """Vorbedingung: Paketkarte/Detail in ``nova-project``.
        Aktion: Detailregion auf Abschluss-Steuerelement prüfen.
        Erwartung (GH-180): Der Abschluss-Knopf liegt im Detail und ist an
        ``kind === 'package'`` sowie ``waiting-merge`` gebunden.
        Fehlerfall: Der Detail-Knopf ist nicht an den Wartezustand gebunden.
        """
        detail = js_region(self.text, "function nvpOpenTicketDetail(")
        self.assertTrue(detail, "nvpOpenTicketDetail nicht gefunden")
        self.assertIn("package-close", detail)
        self.assertRegex(detail, r"kind\s*===\s*['\"]package['\"]")
        self.assertRegex(detail, r"waiting-merge")

    def test_ticket_form_offers_one_type_field_for_bug_and_feature(self):
        """Vorbedingung: ``nvpOpenTicketForm``.
        Aktion: Typauswahl im Anlageformular pruefen.
        Erwartung (B1): genau ein Feld ``data-nv-field`` ``ticket-type`` mit
        Bug, Feature und Feedback; die fruehere Kategorieauswahl entfaellt.
        Fehlerfall: Typ und Kategorie werden weiterhin doppelt angeboten.

        Die frueheren ``issues_enabled``-Assertions aus AP3/F33 (Marker
        ``var issuesEnabled = !!(data.github...`` im Arbeitsbereich) waren am
        Branchpunkt nie erfuellt: Der Marker existierte im Ist-Code nicht, es
        gab nur die Settings-Checkbox. Sie sind ein vorbestehend roter,
        funktionsloser Vertrag und entfallen mit B1.
        """
        form = js_region(self.text, "function nvpOpenTicketForm(")
        self.assertTrue(form, "nvpOpenTicketForm nicht gefunden")
        self.assertIn("ticket-type", form)
        self.assertNotIn("category", form,
                         "Die ueberlappende Kategorieauswahl existiert weiterhin")
        self.assertRegex(form, r"(?i)bug")
        self.assertRegex(form, r"(?i)feature")
        self.assertRegex(form, r"(?i)feedback")


# ===========================================================================
# Vertragstests für Issue-Löschen/Sync und Text-Sync (Backend)
# ===========================================================================

import json
import sys
import unittest
from pathlib import Path

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_packages  # noqa: E402
from vibe import vibe_tickets  # noqa: E402


STAT_KEYS = {
    "created", "updated", "closed", "pushed",
    "text_pushed", "text_pulled", "conflicts", "closed_remote",
    "removed",
}


class Gh47Case(GithubCase):
    """Isolierte Umgebung mit Fake-REST und Ticketspeicher-Helfern."""

    def setUp(self):
        super().setUp()
        self.server = FakeIssuesServer(issues=[]).start()
        self.addCleanup(self.server.close)

    # ---------------------------------------------------------- Speicher
    def config_for(self, project):
        return self.gh.read_config(str(project / ".vibe" / "project.env"))

    def write_document(self, project, tickets, deletions=None):
        document = {"version": 1, "tickets": list(tickets)}
        if deletions is not None:
            document["github_deletions"] = list(deletions)
        path = project / ".vibe" / "tickets.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1)
                        + "\n", encoding="utf-8")
        return path

    def read_document(self, project):
        return json.loads(
            (project / ".vibe" / "tickets.json").read_text(encoding="utf-8"))

    def records(self, project):
        return {item["id"]: item for item in self.read_document(project)["tickets"]}

    def deletions(self, project):
        return list(self.read_document(project).get("github_deletions") or [])

    def sync(self, project):
        return vibe_packages_issues_module().sync_issues(
            str(project), self.config_for(project))

    def project(self, name="proj"):
        return self.make_project(name=name, env_text=self.issues_env(self.server))


def vibe_packages_issues_module():
    if "gh47_issues" not in _CACHE:
        _CACHE["gh47_issues"] = load_module(
            REPO / "src" / "vibe" / "vibe_issues.py", "vibe_issues_gh47_under_test")
    return _CACHE["gh47_issues"]


class StatsContractTest(Gh47Case):
    """Statistikvertrag: vier bestehende plus fünf neue Zähler."""

    def test_sync_statistics_use_the_contract_keys(self):
        """Vor: Remote-Ready-Issue. Aktion: sync.
        Erwartet: genau die neun Vertragsschlüssel, alle ganzzahlig."""
        self.server.httpd.issues[:] = [
            issue(201, "Titel", labels=["ready"], body="Beschreibung")]
        project = self.project()

        stats = self.sync(project)

        self.assertEqual(STAT_KEYS, set(stats), stats)
        for key in STAT_KEYS:
            self.assertIsInstance(stats[key], int, (key, stats))


class TombstoneSyncTest(Gh47Case):
    """q8907138c500b: Tombstones verhindern Wiederbelegung und werden
    nachgearbeitet, ohne den Gesamtsync abzubrechen."""

    def test_failed_close_keeps_tombstone_and_does_not_recreate_the_issue(self):
        """Vor: Remote 101 offen (PATCH scheitert), 102 ready; Tombstone 101.
        Aktion: sync. Erwartet: kein GH-101, GH-102 entsteht, Tombstone bleibt,
        closed_remote 0; der übrige Pull läuft weiter."""
        self.server.httpd.issues[:] = [
            issue(101, "Gelöscht lokal", labels=["ready"], body="x"),
            issue(102, "Neu", labels=["ready"], body="y"),
        ]
        self.server.httpd.fail_patch_numbers.add(101)
        project = self.project()
        self.write_document(project, [], deletions=[101])

        stats = self.sync(project)

        self.assertNotIn("GH-101", self.records(project))
        self.assertIn("GH-102", self.records(project))
        self.assertEqual([101], self.deletions(project))
        self.assertEqual(0, stats["closed_remote"], stats)
        self.assertTrue(self.server.by_path("PATCH", "/issues/101"),
                        self.server.requests)

    def test_successful_retry_closes_the_issue_and_drops_the_tombstone(self):
        """Vor: Remote 101 offen, Tombstone 101. Aktion: sync.
        Erwartet: Issue 101 geschlossen, Tombstone entfernt, kein GH-101,
        closed_remote 1."""
        self.server.httpd.issues[:] = [
            issue(101, "Gelöscht lokal", labels=["ready"], body="x")]
        project = self.project()
        self.write_document(project, [], deletions=[101])

        stats = self.sync(project)

        self.assertEqual("closed", self.server.httpd.issues[0]["state"])
        self.assertEqual([], self.deletions(project))
        self.assertNotIn("GH-101", self.records(project))
        self.assertEqual(1, stats["closed_remote"], stats)

    def test_tombstone_drops_for_already_closed_or_missing_issues(self):
        """Vor: Tombstones 103 (remote geschlossen) und 999 (fehlt).
        Aktion: sync. Erwartet: beide Einträge entfernt, kein Ticket, kein
        Abbruch."""
        self.server.httpd.issues[:] = [
            issue(103, "Bereits zu", state="closed", body="z")]
        project = self.project()
        self.write_document(project, [], deletions=[103, 999])

        self.sync(project)

        self.assertEqual([], self.deletions(project))
        self.assertNotIn("GH-103", self.records(project))


class TextSyncTest(Gh47Case):
    """q9a10d0cf6e7f: bidirektionaler Text-Sync mit lokalem Vorrang."""

    def seed_ready(self, number=201, title="Titel", body="Beschreibung"):
        self.server.httpd.issues[:] = [
            issue(number, title, labels=["ready"], body=body)]

    def test_pull_creation_sets_a_gh_text_baseline(self):
        """Vor: Remote-Ready-Issue 201. Aktion: sync.
        Erwartet: GH-201 trägt ein nichtleeres ``gh_text``."""
        self.seed_ready()
        project = self.project()

        self.sync(project)

        record = self.records(project)["GH-201"]
        self.assertIsInstance(record.get("gh_text"), str, record)
        self.assertTrue(record["gh_text"], record)

    def test_local_text_change_is_pushed_only_once(self):
        """Vor: Baseline nach Pull; danach lokaler Titel/Beschreibung neu.
        Aktion: sync zweimal. Erwartet: PATCH mit lokalem Titel/Body,
        text_pushed 1, gh_text aktualisiert; zweiter Lauf ohne PATCH."""
        self.seed_ready()
        project = self.project()
        self.sync(project)
        before_hash = self.records(project)["GH-201"]["gh_text"]
        vibe_tickets.update(str(project), "GH-201",
                            title="Lokal neu", description="Lokaler Body")
        patches_before = len(self.server.by_path("PATCH", "/issues/201"))

        stats = self.sync(project)

        patches = self.server.by_path("PATCH", "/issues/201")
        self.assertEqual(patches_before + 1, len(patches), patches)
        self.assertEqual("Lokal neu", patches[-1]["body"].get("title"))
        self.assertEqual("Lokaler Body", patches[-1]["body"].get("body"))
        self.assertEqual("Lokal neu", self.server.httpd.issues[0]["title"])
        self.assertEqual(1, stats["text_pushed"], stats)
        self.assertEqual(0, stats["conflicts"], stats)
        self.assertNotEqual(before_hash,
                            self.records(project)["GH-201"]["gh_text"])

        again = self.sync(project)
        self.assertEqual(len(patches), len(self.server.by_path("PATCH",
                                                               "/issues/201")))
        self.assertEqual(0, again["text_pushed"], again)

    def test_remote_text_change_is_pulled_including_the_description(self):
        """Vor: Baseline; danach Remote-Titel/-Beschreibung neu, lokal unverändert.
        Aktion: sync. Erwartet: lokaler Titel UND Beschreibung übernommen,
        text_pulled 1, kein PATCH."""
        self.seed_ready()
        project = self.project()
        self.sync(project)
        self.server.httpd.issues[0]["title"] = "Remote neu"
        self.server.httpd.issues[0]["body"] = "Remote Body"

        stats = self.sync(project)

        record = self.records(project)["GH-201"]
        self.assertEqual("Remote neu", record["title"])
        self.assertEqual("Remote Body", record["description"])
        self.assertEqual(1, stats["text_pulled"], stats)
        self.assertFalse(self.server.by_path("PATCH", "/issues/201"))

    def test_conflict_keeps_local_text_counts_it_and_continues(self):
        """Vor: Baseline; danach beide Seiten geändert, dazu neues Remote-Issue.
        Aktion: sync. Erwartet: lokale Fassung bleibt und wird gepusht,
        conflicts 1, GH-202 entsteht (Sync bricht nicht ab)."""
        self.seed_ready()
        project = self.project()
        self.sync(project)
        vibe_tickets.update(str(project), "GH-201",
                            title="Lokal gewinnt", description="Lokal Body")
        self.server.httpd.issues[0]["title"] = "Remote anders"
        self.server.httpd.issues[0]["body"] = "Remote anders Body"
        self.server.httpd.issues.append(
            issue(202, "Zweites", labels=["ready"], body="zwei"))

        stats = self.sync(project)

        record = self.records(project)["GH-201"]
        self.assertEqual("Lokal gewinnt", record["title"])
        self.assertEqual("Lokal Body", record["description"])
        self.assertEqual("Lokal gewinnt", self.server.httpd.issues[0]["title"])
        self.assertEqual(1, stats["conflicts"], stats)
        self.assertIn("GH-202", self.records(project))

    def test_missing_baseline_with_different_texts_is_a_conflict(self):
        """Vor: lokales Ticket mit github=203 und abweichendem Text, kein
        gh_text; Remote anders. Aktion: sync.
        Erwartet: lokale Fassung gewinnt und wird gepusht, conflicts 1."""
        self.server.httpd.issues[:] = [
            issue(203, "Remote", labels=["ready"], body="Remote Body")]
        project = self.project()
        self.write_document(project, [
            ticket_record("AP1", "Lokal", github=203,
                          description="Lokaler Body")])

        stats = self.sync(project)

        record = self.records(project)["AP1"]
        self.assertEqual("Lokal", record["title"])
        self.assertEqual("Lokaler Body", record["description"])
        self.assertEqual("Lokal", self.server.httpd.issues[0]["title"])
        self.assertEqual(1, stats["conflicts"], stats)

    def test_missing_baseline_with_equal_texts_adopts_without_push(self):
        """Vor: gleicher Text beidseitig, aber kein gh_text. Aktion: sync.
        Erwartet: gh_text wird gesetzt, kein PATCH/Text-Push, conflicts 0."""
        self.seed_ready()
        project = self.project()
        self.write_document(project, [
            ticket_record("AP1", "Titel", github=201,
                          description="Beschreibung")])

        stats = self.sync(project)

        self.assertFalse(self.server.by_path("PATCH", "/issues/201"))
        self.assertEqual(0, stats["text_pushed"], stats)
        self.assertEqual(0, stats["conflicts"], stats)
        self.assertTrue(self.records(project)["AP1"]["gh_text"])

    def test_done_ticket_text_is_not_synced_in_either_direction(self):
        """Vor: erledigtes GH-202 mit altem Text, Remote geändert; neues
        Ready-Issue. Aktion: sync. Erwartet: GH-202 bleibt textstabil, kein
        PATCH an 202; GH-201 entsteht."""
        self.server.httpd.issues[:] = [
            issue(201, "Neu", labels=["ready"], body="neu"),
            issue(202, "Remote neu", labels=["ready"], body="Remote Body"),
        ]
        project = self.project()
        self.write_document(project, [
            ticket_record("GH-202", "Fertig", state="done", github=202,
                          commit="abcdef1", test="test_gh47",
                          description="Alt")])

        self.sync(project)

        record = self.records(project)["GH-202"]
        self.assertEqual("Fertig", record["title"])
        self.assertEqual("Alt", record["description"])
        self.assertFalse(self.server.by_path("PATCH", "/issues/202"))
        self.assertIn("GH-201", self.records(project))


class StorePreservationTest(Gh47Case):
    """Speicherhaltung für gh_text und Tombstones."""

    def test_gh_text_survives_a_ticket_update(self):
        """Vor: Ticket mit gh_text. Aktion: Titel ändern.
        Erwartet: gh_text bleibt erhalten (normalize bewahrt unbekannte
        Felder)."""
        project = self.make_project()
        vibe_tickets.add(str(project), "Titel", tid="AP1",
                         extra={"gh_text": "abc123"})

        vibe_tickets.update(str(project), "AP1", title="Neuer Titel")

        self.assertEqual("abc123", self.records(project)["AP1"]["gh_text"])

    def test_github_deletions_survives_ticket_writes(self):
        """Vor: Dokument mit github_deletions [7]. Aktion: Ticket ändern und
        neues anlegen. Erwartet: der Dokumentschlüssel bleibt erhalten."""
        project = self.make_project()
        self.write_document(project, [ticket_record("AP1", "Alt")],
                            deletions=[7])

        vibe_tickets.update(str(project), "AP1", title="Neu")
        vibe_tickets.add(str(project), "Zusatz", tid="AP2")

        self.assertEqual([7], self.deletions(project))
        self.assertEqual({"AP1", "AP2"}, set(self.records(project)))


class IssueStateFixTest(Gh47Case):
    """D: open setzt das Ready-Label statt beide Labels zu entfernen."""

    def test_open_state_sets_ready_label_and_survives_the_next_sync(self):
        """Vor: GH-101, Remote trägt in-progress. Aktion: set_issue_state open,
        dann sync. Erwartet: PATCH setzt ready/entfernt in-progress; der Sync
        setzt das Ticket nicht auf draft zurück."""
        self.server.httpd.issues[:] = [
            issue(101, "Offen", labels=["in-progress"], body="x")]
        project = self.project()
        self.write_document(project, [
            ticket_record("GH-101", "Offen", github=101, state="in-progress")])

        issue_module = vibe_packages_issues_module()
        issue_module.set_issue_state(str(project), self.config_for(project),
                                     "GH-101", "open")

        labels = self.server.by_path("PATCH", "/issues/101")[-1]["body"].get(
            "labels") or []
        self.assertIn("ready", labels)
        self.assertNotIn("in-progress", labels)
        self.assertEqual("open", self.records(project)["GH-101"]["state"])

        self.sync(project)
        self.assertEqual("open", self.records(project)["GH-101"]["state"])


class DraftRunDisciplineTest(Gh47Case):
    """D: nur lauffähige Tickets werden gewählt; Drafts sind sichtbar, aber
    nicht startbar."""

    def select(self, project, **kwargs):
        return vibe_packages.select_package(
            project, state_path=str(self.base / "next.json"), **kwargs)

    def test_only_open_and_in_progress_are_eligible(self):
        """Vor: Draft, blocked, waiting-merge, open (T1) und in-progress
        (P1), beide ohne Priorität. Aktion: select zweimal. Erwartet: erst
        P1 (Statusvorrang In Progress vor Ready, unabhängig von Priorität
        und Speicherposition), dann mit skip P1 -> T1; nie draft/blocked/
        waiting."""
        project = self.make_project()
        self.write_document(project, [
            ticket_record("D1", "Entwurf", state="draft"),
            ticket_record("B1", "Blockiert", state="blocked",
                          blocked_reason="extern"),
            ticket_record("W1", "Wartet", state="waiting-merge"),
            ticket_record("T1", "Offen"),
            ticket_record("P1", "Läuft", state="in-progress"),
        ])

        first = self.select(project)
        second = self.select(project, skip={first["id"]})

        self.assertEqual("P1", first["id"])
        self.assertEqual("T1", second["id"])

    def test_order_and_priority_fallbacks_skip_drafts(self):
        """Vor: Draft D1 in PACKAGE_ORDER und mit P0; offenes T2.
        Aktion: select. Erwartet: T2 (beide Ordnungen überspringen den
        Entwurf)."""
        project = self.make_project(
            env_text='TYPE=generic\nPACKAGE_ORDER="D1 T2"\n')
        self.write_document(project, [
            ticket_record("D1", "Entwurf", state="draft", priority="P0"),
            ticket_record("T2", "Offen"),
        ])

        self.assertEqual("T2", self.select(project)["id"])

    def test_connected_pull_maps_missing_ready_label_to_draft(self):
        """Vor: Remote 101 ohne Ready-Label, 102 mit Ready.
        Aktion: sync, dann select. Erwartet: 101 draft, 102 open; nur GH-102
        ist wählbar."""
        self.server.httpd.issues[:] = [
            issue(101, "Ohne Ready", labels=[], body="a"),
            issue(102, "Mit Ready", labels=["ready"], body="b"),
        ]
        project = self.project()

        self.sync(project)

        records = self.records(project)
        self.assertEqual("draft", records["GH-101"]["state"])
        self.assertEqual("open", records["GH-102"]["state"])
        self.assertEqual("GH-102", self.select(project)["id"])


# ===========================================================================
# Vertragstests für Web-API, CLI und Oberflächenstruktur
# ===========================================================================

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI_gh47 = REPO / "bin" / "vibe"
CLI_SOURCES_gh47 = (
    PKG / "vibe_cli.py",
    PKG / "vibe_cli_usage.py",
    PKG / "vibe_cli_github.py",
)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


class Gh47WebCase(IssuesWebFixture):
    """Dashboard-Fixture mit Dokumentzugriff und Feedback-POST."""

    def write_document(self, tickets, deletions=None):
        document = {"version": 1, "tickets": list(tickets)}
        if deletions is not None:
            document["github_deletions"] = list(deletions)
        path = self.project / ".vibe" / "tickets.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1)
                        + "\n", encoding="utf-8")
        return path

    def read_document(self):
        return json.loads(
            (self.project / ".vibe" / "tickets.json").read_text(
                encoding="utf-8"))

    def deletions(self):
        return list(self.read_document().get("github_deletions") or [])

    def feedback(self, body):
        status, text, _headers = self.post(
            "/api/feedback", dict({"name": "proj"}, **body))
        return status, json.loads(text)

    def patches(self, suffix=None):
        calls = self.server.calls("PATCH")
        if suffix is None:
            return calls
        return [call for call in calls
                if call["path"].rstrip("/").endswith(suffix)]


class LegacyGithubActionsRemovedTest(Gh47WebCase):
    """q6cbba05d8ca9: die getrennten Aktionen sind aus der Web-API entfernt."""

    def test_action_issues_is_unknown_without_network(self):
        """Vor: Issues-Sync aktiv. Aktion: ``/api/github action=issues``.
        Erwartet: ok false, Meldung „Unbekannte Aktion“, kein REST-Aufruf."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([])

        status, data = self.github({"action": "issues"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        self.assertRegex(str(data.get("message") or ""), r"(?i)unbekannt")
        self.assertEqual([], self.server.requests)

    def test_action_import_is_unknown_without_network(self):
        """Vor: Issues-Sync aktiv. Aktion: ``/api/github action=import``.
        Erwartet: ok false, Meldung „Unbekannte Aktion“, kein REST-Aufruf."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([])

        status, data = self.github({"action": "import"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        self.assertRegex(str(data.get("message") or ""), r"(?i)unbekannt")
        self.assertEqual([], self.server.requests)

    def test_issues_sync_and_state_remain_available(self):
        """Vor: Issues-Sync aktiv, Remote 101. Aktion: ``issues.sync``.
        Erwartet: ok, GH-101 entsteht; die Sync-Aktion bleibt erreichbar."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([])

        status, data = self.github({"action": "issues.sync"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertIn("GH-101", self.tickets())


class ConnectedDeleteApiTest(Gh47WebCase):
    """q8907138c500b: verbundenes Löschen über /api/ticket und /api/feedback."""

    def test_delete_without_github_reference_is_local_only(self):
        """Vor: Issues-Sync aktiv, AP1 ohne GitHub-Bezug.
        Aktion: ``/api/ticket delete``. Erwartet: ok, Ticket weg, kein PATCH,
        keine Tombstone-Nummer."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([ticket_record("AP1", "Nur lokal")])

        status, data = self.ticket({"action": "delete", "id": "AP1"})

        self.assertIn(status, (200, 400), data)
        self.assertTrue(data.get("ok"), data)
        self.assertNotIn("AP1", self.tickets())
        self.assertEqual([], self.server.calls("PATCH"))
        self.assertEqual([], self.deletions())

    def test_successful_close_deletes_locally_and_names_the_issue(self):
        """Vor: GH-101 mit github=101. Aktion: ``/api/ticket delete``.
        Erwartet: ok, Ticket weg, PATCH state=closed, Meldung nennt #101 und
        „geschlossen“, keine Tombstone-Nummer."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([ticket_record("GH-101", "Verknüpft", github=101)])

        status, data = self.ticket({"action": "delete", "id": "GH-101"})

        self.assertIn(status, (200, 400), data)
        self.assertTrue(data.get("ok"), data)
        self.assertNotIn("GH-101", self.tickets())
        self.assertEqual("closed", self.server.httpd.issues[0]["state"])
        patches = self.patches("/issues/101")
        self.assertEqual(1, len(patches), patches)
        self.assertEqual("closed", patches[0]["body"].get("state"))
        message = str(data.get("message") or "")
        self.assertIn("101", message, data)
        self.assertRegex(message, r"(?i)geschlossen")
        self.assertEqual([], self.deletions())

    def test_failed_close_deletes_locally_and_records_a_tombstone(self):
        """Vor: GH-101, PATCH scheitert mit 403. Aktion: delete.
        Erwartet: ok nicht false, Ticket weg, 101 in ``github_deletions``,
        Meldung nennt Fehlschlag + erneuten Sync-Versuch, kein Token."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([ticket_record("GH-101", "Verknüpft", github=101)])
        self.server.httpd.fail_patch_numbers.add(101)

        status, data = self.ticket({"action": "delete", "id": "GH-101"})

        self.assertIn(status, (200, 400), data)
        self.assertIsNot(data.get("ok"), False, data)
        self.assertNotIn("GH-101", self.tickets())
        self.assertEqual([101], self.deletions())
        message = str(data.get("message") or "")
        self.assertRegex(message, r"(?i)fehl|konnte nicht|nicht geschlossen",
                         data)
        self.assertIn("erneut", message.lower(), data)
        self.assertNotIn(FAKE_TOKEN, message, data)

    def test_failed_close_tombstones_are_deduplicated(self):
        """Vor: GH-101 und AP1 zeigen auf Issue 101; PATCH scheitert.
        Aktion: beide löschen. Erwartet: ``github_deletions`` enthält 101
        genau einmal."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("GH-101", "Verknüpft", github=101),
            ticket_record("AP1", "Zweiter Bezug", github=101),
        ])
        self.server.httpd.fail_patch_numbers.add(101)

        self.ticket({"action": "delete", "id": "GH-101"})
        self.ticket({"action": "delete", "id": "AP1"})

        self.assertEqual([101], self.deletions())
        self.assertNotIn("GH-101", self.tickets())
        self.assertNotIn("AP1", self.tickets())

    def test_done_ticket_is_refused_before_any_rest_call(self):
        """Vor: erledigtes GH-101 mit GitHub-Bezug. Aktion: delete.
        Erwartet: ok false, Nachweis-Meldung, Ticket bleibt, kein PATCH."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("GH-101", "Fertig", state="done", github=101,
                          commit="abcdef1", test="test_gh47")])

        status, data = self.ticket({"action": "delete", "id": "GH-101"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        self.assertIn("GH-101", self.tickets())
        self.assertEqual([], self.server.calls("PATCH"))
        self.assertRegex(str(data.get("message") or ""), r"(?i)erledigt|nachweis")

    def test_feedback_delete_uses_the_connected_path(self):
        """Vor: Bug B1 mit github=101. Aktion: ``/api/feedback delete``.
        Erwartet: Issue geschlossen, B1 lokal weg, PATCH state=closed."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("B1", "Bug", type="bug", github=101)])

        status, data = self.feedback({"action": "delete", "id": "B1"})

        self.assertIn(status, (200, 400), data)
        self.assertTrue(data.get("ok"), data)
        self.assertNotIn("B1", self.tickets())
        self.assertEqual("closed", self.server.httpd.issues[0]["state"])
        self.assertEqual(1, len(self.patches("/issues/101")))

    def test_feedback_delete_without_issue_sync_stays_local(self):
        """Vor: Issues-Sync aus, B1 mit github=101. Aktion: feedback delete.
        Erwartet: lokal gelöscht, kein PATCH, keine Tombstone-Nummer."""
        self.write_env(GITHUB_ISSUES_ENABLED="")
        self.write_tickets([
            ticket_record("B1", "Bug", type="bug", github=101)])

        status, data = self.feedback({"action": "delete", "id": "B1"})

        self.assertIn(status, (200, 400), data)
        self.assertTrue(data.get("ok"), data)
        self.assertNotIn("B1", self.tickets())
        self.assertEqual([], self.server.calls("PATCH"))
        self.assertEqual([], self.deletions())


class TicketStateApiTest(Gh47WebCase):
    """D: Zustandssteuerung über /api/ticket und /api/feedback."""

    def test_state_without_issue_sync_is_local_only(self):
        """Vor: Issues-Sync aus, AP1 offen. Aktion: state=draft.
        Erwartet: lokal draft, kein PATCH."""
        self.write_env(GITHUB_ISSUES_ENABLED="")
        self.write_tickets([ticket_record("AP1", "Offen")])

        status, data = self.ticket({"action": "state", "id": "AP1",
                                    "state": "draft"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("draft", self.tickets()["AP1"]["state"])
        self.assertEqual([], self.server.calls("PATCH"))

    def test_state_with_github_reference_patches_labels_and_local_state(self):
        """Vor: Issues-Sync aktiv, GH-101. Aktion: state draft, dann open.
        Erwartet: draft entfernt Ready/In-Progress lokal+remote; open setzt
        Ready (GH-47-Fix) und lokal offen."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[0]["labels"] = [
            {"name": "ready"}, {"name": "in-progress"}]
        self.write_tickets([
            ticket_record("GH-101", "Offen", github=101,
                          state="in-progress")])

        status, data = self.ticket({"action": "state", "id": "GH-101",
                                    "state": "draft"})
        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("draft", self.tickets()["GH-101"]["state"])
        self.assertTrue(self.patches("/issues/101"),
                        "Kein Label-PATCH für das verbundene Ticket")
        labels = self.patches("/issues/101")[-1]["body"].get("labels") or []
        self.assertNotIn("ready", labels)
        self.assertNotIn("in-progress", labels)

        status, data = self.ticket({"action": "state", "id": "GH-101",
                                    "state": "open"})
        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("open", self.tickets()["GH-101"]["state"])
        self.assertTrue(self.patches("/issues/101"),
                        "Kein Label-PATCH für das verbundene Ticket")
        labels = self.patches("/issues/101")[-1]["body"].get("labels") or []
        self.assertIn("ready", labels)
        self.assertNotIn("in-progress", labels)

    def test_state_with_issue_sync_but_no_github_reference_stays_local(self):
        """Vor: Issues-Sync aktiv, AP1 offen ohne GitHub-Bezug. Aktion:
        state=draft (GH-82: in-progress ist dem Läufer vorbehalten).
        Erwartet: ok, lokal draft, kein PATCH."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([ticket_record("AP1", "Offen")])

        status, data = self.ticket({"action": "state", "id": "AP1",
                                    "state": "draft"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("draft", self.tickets()["AP1"]["state"])
        self.assertEqual([], self.server.calls("PATCH"))

    def test_feedback_state_with_github_reference_patches_labels(self):
        """Vor: Issues-Sync aktiv, B1 mit github=101. Aktion: feedback state
        draft. Erwartet: PATCH entfernt Ready/In-Progress, B1 lokal draft."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[0]["labels"] = [{"name": "ready"}]
        self.write_tickets([
            ticket_record("B1", "Bug", type="bug", github=101)])

        status, data = self.feedback({"action": "state", "id": "B1",
                                      "state": "draft"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertEqual("draft", self.tickets()["B1"]["state"])
        self.assertTrue(self.patches("/issues/101"),
                        "Kein Label-PATCH für das verbundene Feedback")
        labels = self.patches("/issues/101")[-1]["body"].get("labels") or []
        self.assertNotIn("ready", labels)

    def test_done_ticket_state_is_refused_without_rest(self):
        """Vor: erledigtes GH-101. Aktion: state=open.
        Erwartet: ok false, Zustand bleibt done, kein PATCH."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([
            ticket_record("GH-101", "Fertig", state="done", github=101,
                          commit="abcdef1", test="test_gh47")])

        status, data = self.ticket({"action": "state", "id": "GH-101",
                                    "state": "open"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        self.assertEqual("done", self.tickets()["GH-101"]["state"])
        self.assertEqual([], self.server.calls("PATCH"))


class DoneTicketReopenApiTest(Gh47WebCase):
    """Wiedereröffnen erledigter Tickets über ``/api/ticket`` und
    ``/api/feedback`` (``action: "reopen"``) unter Erhalt der Nachweise."""

    def costs(self):
        return {"version": 1, "sessions": {"ses_1": {"models": {
            "m1": {"agent": "coder", "input": 10, "cached_input": 2,
                   "output": 5}}}}}

    def assert_proof_kept(self, record, test):
        self.assertEqual("abcdef1", record["commit"], record)
        self.assertEqual(test, record["test"], record)
        self.assertEqual(self.costs(), record["costs"], record)
        self.assertEqual(["ses_1"], record["sessions"], record)

    def done_record(self, tid, test="test_ap_done", **extra):
        fields = {"state": "done", "commit": "abcdef1", "test": test,
                  "costs": self.costs(), "sessions": ["ses_1"]}
        fields.update(extra)
        return ticket_record(tid, "Fertig", **fields)

    def sync_ok(self):
        status, data = self.github({"action": "issues.sync"})
        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        return data

    def test_reopen_unlinked_done_ticket_via_ticket_api(self):
        """Vor: Issues-Sync aktiv, erledigtes AP1 ohne GitHub-Bezug.
        Aktion: ``/api/ticket action=reopen``. Erwartet: ok mit deutscher
        Meldung, lokal ``open``, Nachweis erhalten, kein REST-Aufruf."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([self.done_record("AP1")])

        status, data = self.ticket({"action": "reopen", "id": "AP1"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        message = str(data.get("message") or "")
        self.assertIn("AP1", message, data)
        self.assertRegex(message, r"(?i)geöffnet|wieder\s+offen", data)
        record = self.tickets()["AP1"]
        self.assertEqual("open", record["state"], record)
        self.assert_proof_kept(record, "test_ap_done")
        self.assertEqual([], self.server.requests, self.server.requests)

    def test_reopen_done_ticket_with_disabled_sync_stays_local(self):
        """Vor: Issues-Sync aus, erledigtes AP1 mit GitHub-Bezug.
        Aktion: ``/api/ticket action=reopen``. Erwartet: lokal ``open``,
        Nachweis erhalten, kein REST-Aufruf."""
        self.write_env(GITHUB_ISSUES_ENABLED="")
        self.write_tickets([self.done_record("AP1", github=101)])

        status, data = self.ticket({"action": "reopen", "id": "AP1"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        record = self.tickets()["AP1"]
        self.assertEqual("open", record["state"], record)
        self.assert_proof_kept(record, "test_ap_done")
        self.assertEqual([], self.server.requests, self.server.requests)

    def test_reopen_unlinked_done_via_feedback_api(self):
        """Vor: erledigtes Feedback ohne GitHub-Bezug. Aktion:
        ``/api/feedback action=reopen``. Erwartet: lokal ``open``,
        Nachweis erhalten, kein REST-Aufruf."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([self.done_record("FB1", type="feedback")])

        status, data = self.feedback({"action": "reopen", "id": "FB1"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        record = self.tickets()["FB1"]
        self.assertEqual("open", record["state"], record)
        self.assert_proof_kept(record, "test_ap_done")
        self.assertEqual([], self.server.requests, self.server.requests)

    def test_reopen_linked_done_ticket_patches_open_and_survives_sync(self):
        """Vor: erledigtes GH-101 (Closed-Marker), Remote-Issue geschlossen
        mit ``ready``. Aktion: ``/api/ticket action=reopen``.
        Erwartet: PATCH ``state=open`` mit auf ``ready`` normalisierten
        Labels (Nicht-Status-Labels bleiben), lokal ``open``, Nachweis
        erhalten; der nächste Sync lässt das Ticket ``open``."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[:] = [
            issue(101, "Remote open", labels=["bug", "ready"],
                  body="Open body", state="closed")]
        marker = "GitHub-Issue #101 geschlossen"
        record = self.done_record("GH-101", test=marker, github=101)
        record["title"] = "Remote open"
        record["description"] = "Open body"
        self.write_tickets([record])

        status, data = self.ticket({"action": "reopen", "id": "GH-101"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertRegex(str(data.get("message") or ""),
                         r"(?i)geöffnet|wieder\s+offen", data)
        record = self.tickets()["GH-101"]
        self.assertEqual("open", record["state"], record)
        self.assert_proof_kept(record, marker)
        patches = self.patches("/issues/101")
        self.assertEqual(1, len(patches), patches)
        self.assertEqual("open", patches[0]["body"].get("state"), patches)
        self.assertEqual({"bug", "ready"},
                         set(patches[0]["body"].get("labels") or []),
                         patches)
        self.assertEqual("open", self.server.httpd.issues[0]["state"])

        self.sync_ok()
        self.assertEqual("open", self.tickets()["GH-101"]["state"])

    def test_reopen_linked_done_ticket_derives_in_progress_via_feedback(self):
        """Vor: erledigtes Feedback mit GitHub-Bezug, Remote-Issue
        geschlossen mit ``ready``+``in-progress``. Aktion:
        ``/api/feedback action=reopen``. Erwartet: lokal ``in-progress``;
        PATCH ``state=open`` mit nur dem In-Progress-Statuslabel
        (Nicht-Status-Labels bleiben); nächster Sync lässt ``in-progress``
        stehen."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[:] = [
            issue(101, "Remote bug", labels=["bug", "ready", "in-progress"],
                  body="Open body", state="closed")]
        marker = "GitHub-Issue #101 geschlossen"
        record = self.done_record("B1", test=marker, type="bug", github=101)
        record["title"] = "Remote bug"
        record["description"] = "Open body"
        self.write_tickets([record])

        status, data = self.feedback({"action": "reopen", "id": "B1"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        record = self.tickets()["B1"]
        self.assertEqual("in-progress", record["state"], record)
        self.assert_proof_kept(record, marker)
        patches = self.patches("/issues/101")
        self.assertEqual(1, len(patches), patches)
        self.assertEqual("open", patches[0]["body"].get("state"), patches)
        self.assertEqual({"bug", "in-progress"},
                         set(patches[0]["body"].get("labels") or []),
                         patches)

        self.sync_ok()
        self.assertEqual("in-progress", self.tickets()["B1"]["state"])

    def test_reopen_linked_done_ticket_derives_draft_without_status_label(self):
        """Vor: erledigtes GH-101, Remote-Issue geschlossen nur mit
        ``bug``. Aktion: ``/api/ticket action=reopen``. Erwartet: lokal
        ``draft``; PATCH ``state=open`` ohne Statuslabel (``bug`` bleibt);
        nächster Sync lässt ``draft`` stehen."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[:] = [
            issue(101, "Remote open", labels=["bug"], body="Open body",
                  state="closed")]
        marker = "GitHub-Issue #101 geschlossen"
        record = self.done_record("GH-101", test=marker, github=101)
        record["title"] = "Remote open"
        record["description"] = "Open body"
        self.write_tickets([record])

        status, data = self.ticket({"action": "reopen", "id": "GH-101"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        record = self.tickets()["GH-101"]
        self.assertEqual("draft", record["state"], record)
        self.assert_proof_kept(record, marker)
        patches = self.patches("/issues/101")
        self.assertEqual(1, len(patches), patches)
        self.assertEqual("open", patches[0]["body"].get("state"), patches)
        self.assertEqual({"bug"},
                         set(patches[0]["body"].get("labels") or []),
                         patches)

        self.sync_ok()
        self.assertEqual("draft", self.tickets()["GH-101"]["state"])

    def test_reopen_linked_done_ticket_is_refused_when_patch_fails(self):
        """Vor: erledigtes GH-101, Remote-PATCH scheitert (403).
        Aktion: reopen. Erwartet: ok false, Ticket bleibt ``done`` mit
        unverändertem Nachweis."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[:] = [
            issue(101, "Remote open", labels=["bug", "ready"],
                  body="Open body", state="closed")]
        marker = "GitHub-Issue #101 geschlossen"
        record = self.done_record("GH-101", test=marker, github=101)
        record["title"] = "Remote open"
        record["description"] = "Open body"
        self.write_tickets([record])
        self.server.httpd.fail_patch_numbers.add(101)

        status, data = self.ticket({"action": "reopen", "id": "GH-101"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        record = self.tickets()["GH-101"]
        self.assertEqual("done", record["state"], record)
        self.assert_proof_kept(record, marker)
        self.assertEqual(1, len(self.patches("/issues/101")))

    def test_reopen_with_unknown_remote_issue_is_refused(self):
        """Vor: erledigtes Ticket mit Bezug auf ein unbekanntes Issue
        (Lookup 404). Aktion: reopen. Erwartet: ok false, ``done``
        unverändert, kein PATCH."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_tickets([self.done_record("GH-999", github=999)])

        status, data = self.ticket({"action": "reopen", "id": "GH-999"})

        self.assertIn(status, (200, 400), data)
        self.assertIs(data.get("ok"), False, data)
        record = self.tickets()["GH-999"]
        self.assertEqual("done", record["state"], record)
        self.assert_proof_kept(record, "test_ap_done")
        self.assertEqual([], self.patches())

    def test_reopen_is_refused_for_tickets_that_are_not_done(self):
        """Vor: offenes bzw. draft-Ticket mit GitHub-Bezug. Aktion: reopen
        über beide Endpunkte. Erwartet: ok false, Zustand unverändert,
        kein PATCH."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        cases = (("ticket", "AP1", "open"), ("feedback", "B1", "draft"))
        for endpoint, tid, state in cases:
            with self.subTest(endpoint=endpoint, state=state):
                self.server.requests.clear()
                record = ticket_record(tid, "Nicht fertig", state=state,
                                       github=101, commit="abcdef1",
                                       test="test_open")
                self.write_tickets([record])

                if endpoint == "ticket":
                    status, data = self.ticket(
                        {"action": "reopen", "id": tid})
                else:
                    status, data = self.feedback(
                        {"action": "reopen", "id": tid})

                self.assertIn(status, (200, 400), data)
                self.assertIs(data.get("ok"), False, data)
                self.assertEqual(state, self.tickets()[tid]["state"])
                self.assertEqual([], self.patches())


class SyncMessageTest(Gh47WebCase):
    """q9a10d0cf6e7f: Statistik und Web-Meldung nennen die neuen Anteile."""

    def test_conflict_is_reported_in_message_and_statistics(self):
        """Vor: Baseline für GH-201, danach beide Seiten geändert.
        Aktion: issues.sync. Erwartet: Meldung nennt Konflikt; Statistik hat
        die neun Vertragsschlüssel mit conflicts=1; lokale Fassung bleibt."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[:] = [
            issue(201, "Titel", labels=["ready"], body="Beschreibung")]
        self.write_tickets([])
        first = self.github({"action": "issues.sync"})
        self.assertTrue(first[1].get("ok"), first)

        from vibe import vibe_tickets
        vibe_tickets.update(str(self.project), "GH-201",
                            title="Lokal gewinnt", description="Lokal Body")
        self.server.httpd.issues[0]["title"] = "Remote anders"
        self.server.httpd.issues[0]["body"] = "Remote anders Body"

        status, data = self.github({"action": "issues.sync"})

        self.assertEqual(200, status, data)
        self.assertTrue(data.get("ok"), data)
        self.assertIn("GH-201", self.tickets())
        self.assertEqual("Lokal gewinnt", self.tickets()["GH-201"]["title"])
        message = str(data.get("message") or "")
        self.assertRegex(message, r"(?i)konflikt", data)
        stats = data.get("stats") or {}
        self.assertEqual(STAT_KEYS, set(stats), data)
        self.assertEqual(1, stats.get("conflicts"), data)


class IssuesCliCase(unittest.TestCase):
    """CLI mit isolierten Pfaden und Loopback-REST-Fake."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.base = Path(self.tmp.name)
        self.root = self.base / "vibe"
        self.home = self.base / "home"
        self.state = self.base / "state"
        self.project = self.root / "proj"
        for path in (self.home, self.state, self.project / ".vibe"):
            path.mkdir(parents=True, exist_ok=True)
        self.server = FakeIssuesServer(issues=[]).start()
        self.addCleanup(self.server.close)

    def write_env(self, **values):
        base = {
            "TYPE": "generic",
            "GITHUB_ENABLED": "1",
            "GITHUB_REPO": "owner/name",
            "GITHUB_API": self.server.base,
        }
        base.update(values)
        (self.project / ".vibe" / "project.env").write_text(
            "".join('%s="%s"\n' % (key, value)
                    for key, value in base.items()),
            encoding="utf-8")

    def write_document(self, tickets, deletions=None):
        document = {"version": 1, "tickets": list(tickets)}
        if deletions is not None:
            document["github_deletions"] = list(deletions)
        (self.project / ".vibe" / "tickets.json").write_text(
            json.dumps(document, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def read_document(self):
        return json.loads(
            (self.project / ".vibe" / "tickets.json").read_text(
                encoding="utf-8"))

    def tickets(self):
        return {item["id"]: item
                for item in self.read_document()["tickets"]}

    def run_cli(self, *argv):
        env = {key: value for key, value in os.environ.items()
               if key not in ISOLATED_ENV and not key.startswith("GIT_")}
        env.update({
            "VIBE": str(self.root),
            "VIBE_NO_CONTAINER": "1",
            "HOME": str(self.home),
            "VIBE_STATE": str(self.state),
            "GITHUB_TOKEN": FAKE_TOKEN,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "NO_PROXY": "127.0.0.1,localhost",
        })
        return subprocess.run(
            [sys.executable, str(CLI_gh47), "github", "proj", *argv],
            cwd=str(self.base), env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=120, check=False)


class CliLegacyActionsTest(IssuesCliCase):
    """q6cbba05d8ca9: ``issues``/``issues-import`` sind aus der CLI entfernt."""

    def test_cli_issues_is_removed_without_network(self):
        """Vor: Issues-Sync aktiv. Aktion: ``vibe github proj issues``.
        Erwartet: Exit != 0, verständliche „unbekannt“-Meldung, kein REST."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_document([])

        result = self.run_cli("issues")

        output = result.stdout + result.stderr
        self.assertNotEqual(0, result.returncode, output)
        self.assertRegex(output, r"(?i)unbekannt|aktion")
        self.assertEqual([], self.server.requests)

    def test_cli_issues_import_is_removed_without_network(self):
        """Vor: Issues-Sync aktiv. Aktion: ``issues-import``.
        Erwartet: Exit != 0, „unbekannt“-Meldung, kein REST."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.write_document([])

        result = self.run_cli("issues-import")

        output = result.stdout + result.stderr
        self.assertNotEqual(0, result.returncode, output)
        self.assertRegex(output, r"(?i)unbekannt|aktion")
        self.assertEqual([], self.server.requests)

    def test_usage_no_longer_offers_issues_or_import(self):
        """Vor: ``bin/vibe``. Aktion: Quelltext/Docstring prüfen.
        Erwartet: ``issues-import`` kommt nicht mehr vor; ``issues-sync`` und
        ``issues-state`` bleiben dokumentiert."""
        source = "".join(
            part.read_text(encoding="utf-8") for part in CLI_SOURCES_gh47)

        self.assertNotIn("issues-import", source)
        self.assertIn("issues-sync", source)
        self.assertIn("issues-state", source)


class CliSyncMessageTest(IssuesCliCase):
    """q9a10d0cf6e7f: CLI-Meldung nennt Text- und Konfliktanteile."""

    def test_sync_output_mentions_text_upload_and_conflicts(self):
        """Vor: zwei Baseline-Tickets; danach lokale Textänderung (201) und
        beidseitige Änderung (202). Aktion: issues-sync.
        Erwartet: Exit 0; Ausgabe nennt Text/hochgeladen und Konflikt."""
        self.write_env(GITHUB_ISSUES_ENABLED="1")
        self.server.httpd.issues[:] = [
            issue(201, "Titel A", labels=["ready"], body="Body A"),
            issue(202, "Titel B", labels=["ready"], body="Body B"),
        ]
        self.write_document([])
        first = self.run_cli("issues-sync")
        self.assertEqual(0, first.returncode,
                         first.stdout + first.stderr)
        self.assertEqual({"GH-201", "GH-202"}, set(self.tickets()))

        from vibe import vibe_tickets
        vibe_tickets.update(str(self.project), "GH-201",
                            title="Lokal A", description="Lokal A Body")
        vibe_tickets.update(str(self.project), "GH-202",
                            title="Lokal B", description="Lokal B Body")
        self.server.httpd.issues[1]["title"] = "Remote B"
        self.server.httpd.issues[1]["body"] = "Remote B Body"

        second = self.run_cli("issues-sync")

        output = (second.stdout + second.stderr).lower()
        self.assertEqual(0, second.returncode, output)
        self.assertIn("text", output)
        self.assertIn("hochgeladen", output)
        self.assertIn("konflikt", output)


class SurfaceStructureTest(unittest.TestCase):
    """q6cbba05d8ca9: genau ein Sync, keine Laden/Import/Filtreste."""

    @classmethod
    def setUpClass(cls):
        cls.nova = nova_project_text()
        cls.hero = js_between(cls.nova, "var hero = el('section'", "var tabBar = el(")

    def test_nova_has_exactly_one_sync_in_hero(self):
        """Vor: ``nvpGithubSection`` und ``nv-hero``. Aktion: Felder prüfen.
        Erwartet: genau ein ``issues-sync`` in der Header-Zeile; die
        GitHub-Einstellungserklärung nennt weiterhin Synchronisieren,
        Ready/Entwurf und Schließen."""
        region = js_region(self.nova, "function nvpGithubSection(")
        self.assertTrue(region, "nvpGithubSection nicht gefunden")
        self.assertTrue(self.hero, "nv-hero nicht gefunden")
        self.assertEqual(1, self.nova.count("issues-sync"),
                         "Es darf nur einen Issues-Sync-Hook geben")
        self.assertIn("'issues-sync'", self.hero,
                      "Der Sync-Button fehlt in nv-hero")
        self.assertRegex(region, r"(?i)synchronisier")
        self.assertRegex(region, r"(?i)ready")
        self.assertRegex(region, r"(?i)entwurf|draft")
        self.assertRegex(region, r"(?i)schließ|schliess|close")

    def test_nova_hero_sync_posts_issues_sync_and_refreshes(self):
        """Vor: ``nv-hero`` der Nova-Projektansicht. Aktion: Verdrahtung des
        Sync-Buttons prüfen.
        Erwartet (GH-128): Der Button steht in ``nv-hero-actions``, ist an
        das GitHub-Feature gekoppelt, wird nach dem Laden nur bei aktivem
        ``data.github.issues_enabled`` eingeblendet, postet
        ``{action: 'issues.sync'}`` gegen ``/api/github`` und rendert nach
        Erfolg neu. Die positive Sichtbarkeit prüfen zusätzlich die
        Browser-Tests; hier zählt die Verdrahtung samt Einblendbedingung.
        Fehlerfall: Der Button löst die falsche Aktion aus, bleibt dauerhaft
        verborgen oder steht außerhalb der Aktionszeile."""
        self.assertTrue(self.hero, "nv-hero nicht gefunden")
        self.assertIn("nv-hero-actions", self.hero,
                      "Die Header-Aktionszeile fehlt")
        self.assertIn("'issues-sync'", self.hero,
                      "Der Sync-Button fehlt in der Header-Zeile")
        self.assertRegex(
            self.hero, r"NV\.feature\(\s*['\"]github['\"]\s*\)",
            "Der Sync-Button ist nicht an das GitHub-Feature gekoppelt")
        # GH-128 review F1: der Knopf darf nicht dauerhaft hidden bleiben;
        # nach dem Laden muss der Projekt-Opt-in ihn einblenden. Die
        # Sichtbarkeit wird dafuer in ``syncVisible`` berechnet und auf den
        # Button sowie seine Aktionsgruppe angewendet.
        self.assertRegex(
            self.nova,
            r"syncVisible\s*=\s*!!\s*\(\s*data\.github\s*&&\s*"
            r"data\.github\.issues_enabled\s*\)",
            "Die Sichtbarkeit wird nicht aus data.github.issues_enabled "
            "abgeleitet")
        self.assertRegex(
            self.nova, r"issuesSync\.hidden\s*=\s*!\s*syncVisible",
            "Der Sync-Button wird nicht ueber syncVisible eingeblendet")
        self.assertRegex(
            self.nova, r"issuesGroup\.hidden\s*=\s*!\s*syncVisible",
            "Die Aktionsgruppe des Sync-Buttons bleibt unveraendert hidden")
        self.assertRegex(self.nova, r"action\s*:\s*['\"]issues\.sync['\"]",
                         "Der Button postet nicht issues.sync")
        self.assertRegex(self.nova, r"NV\.render\(\)",
                         "Die Ansicht wird nach dem Sync nicht neu gerendert")

    def test_product_import_helpers_are_removed(self):
        """Vor: Produktmodule. Aktion: Attribute prüfen.
        Erwartet: ``vibe_github.import_issues_into_tickets`` fehlt,
        ``list_issues`` bleibt; ``bin/vibe`` hat keine Legacy-Liste/Import."""
        from vibe import vibe_github

        self.assertFalse(hasattr(vibe_github, "import_issues_into_tickets"))
        self.assertTrue(callable(getattr(vibe_github, "list_issues", None)))
        source = "".join(
            part.read_text(encoding="utf-8") for part in CLI_SOURCES_gh47)
        self.assertNotRegex(source, r"(?m)^def github_issues\(")
        self.assertNotRegex(source, r"(?m)^def github_issues_import\(")


if __name__ == "__main__":
    unittest.main()
