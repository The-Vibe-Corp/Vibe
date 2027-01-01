"""Unit tests for the read-only demo project (GH-295, ON-7).

Interested visitors can try Vibe without model access: a self-contained demo
project is seeded from language data packages under ``data/demo``, appears in
project discovery while it exists, and can be removed without touching any
foreign project or development folder. All writes to the demo are refused.

The tests use temporary HOME/VIBE/runtime/state paths and a dedicated port for
the optional web-server cases. No model call and no production path is used.
The import of ``vibe.vibe_demo`` is deliberately lazy so a missing module is
reported per test, not during collection.
"""

import http.client
import importlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.package_support import load_cli_surface, pin_current_paths

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
CLI = PKG / "vibe_cli.py"
WEB = REPO / "bin" / "vibe-web.py"
DATA = REPO / "data" / "demo"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import (  # noqa: E402
    vibe_projects,
    vibe_services,
    vibe_tickets,
    vibe_tmux,
)

DEMO_NAME = "demo-vibe"
DEMO_FILE = ".vibe/demo.json"
RUN_FILE = ".vibe/demo-run.json"
RUN_LOG = ".vibe/demo-run.log"
RESULTS_DIR = ".vibe/results"
AGENT_MESSAGE = "In der Demo startet kein echter Lauf."
READ_ONLY_MESSAGE = "Das Demo-Projekt ist schreibgeschützt."
STAMP = "2026-01-01T00:00:00+00:00"
STATES = ("draft", "open", "in-progress", "blocked", "done")


def demo_module():
    """Loaded lazily so a missing feature is reported per test, not at import."""
    return importlib.import_module("vibe.vibe_demo")


def data_package(language):
    return json.loads((DATA / (language + ".json")).read_text(encoding="utf-8"))


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def strings(value):
    """Yield every string nested in a JSON-like value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from strings(item)


class DemoFixture(unittest.TestCase):
    """Isolated VIBE runtime with an empty workspace and a loadable CLI surface."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.runtime = self.root / "_logs"
        self.runtime.mkdir()
        self.state = self.root / "_state"
        self.state.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.install = self.root / "_toolchain"
        self.install.mkdir()
        env = env_support.isolated_environ(
            VIBE=str(self.workspace),
            VIBE_NO_CONTAINER="1",
            VIBE_RUNTIME=str(self.runtime),
            VIBE_STATE=str(self.state),
            VIBE_INSTALL=str(self.install),
            HOME=str(self.home),
            VIBE_CONFIG_FILE=str(self.home / ".config" / "vibe" / "config.json"),
        )
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        vibe_projects._pm.clear()
        self.addCleanup(vibe_projects._pm.clear)
        self.cli = load_cli_surface(CLI, "vibe_demo_cli_under_test")
        pin_current_paths(self, self.cli)

    @property
    def demo(self):
        return self.runtime / DEMO_NAME

    def set_ui_language(self, language):
        (self.state / "ui.json").write_text(
            json.dumps({"language": language}), encoding="utf-8")

    def refresh_projects(self):
        vibe_projects._pm.clear()
        return vibe_projects.projects()

    def create(self, **kwargs):
        return demo_module().create(**kwargs)

    def remove(self):
        return demo_module().remove()

    def read_marker(self):
        return json.loads((self.demo / DEMO_FILE).read_text(encoding="utf-8"))

    def read_store(self):
        return json.loads(
            (self.demo / ".vibe" / "tickets.json").read_text(encoding="utf-8"))

    def read_run(self):
        return json.loads((self.demo / RUN_FILE).read_text(encoding="utf-8"))

    def done_ticket(self):
        return next(row for row in self.read_store()["tickets"]
                    if row["state"] == "done")


class DemoDataPackageTest(unittest.TestCase):
    """Both language packages are complete, parallel and entirely fictional."""

    def test_each_language_has_five_tickets_covering_all_five_states(self):
        for language in ("de", "en"):
            with self.subTest(language=language):
                package = data_package(language)
                self.assertEqual(1, package["version"])
                self.assertEqual(language, package["language"])
                tickets = package["tickets"]
                self.assertEqual(5, len(tickets))
                self.assertEqual(set(STATES), {row["state"] for row in tickets})
                self.assertEqual(5, len({row["id"] for row in tickets}))
                for row in tickets:
                    for key in ("id", "title", "type", "state", "description",
                                "created", "updated"):
                        self.assertIn(key, row)

    def test_both_languages_use_identical_ids_and_structure(self):
        german, english = data_package("de"), data_package("en")
        de_rows = {row["id"]: row for row in german["tickets"]}
        en_rows = {row["id"]: row for row in english["tickets"]}
        self.assertEqual(set(de_rows), set(en_rows))
        for tid in de_rows:
            self.assertEqual(set(de_rows[tid]), set(en_rows[tid]), tid)
            self.assertEqual(de_rows[tid]["state"], en_rows[tid]["state"], tid)
        self.assertEqual(set(german["results"]), set(english["results"]))

    def test_done_ticket_has_evidence_criteria_and_a_result_summary(self):
        for language in ("de", "en"):
            with self.subTest(language=language):
                package = data_package(language)
                done = next(row for row in package["tickets"]
                            if row["state"] == "done")
                self.assertRegex(str(done["commit"]), r"^[0-9a-f]{7,40}$")
                self.assertTrue(str(done.get("test")).strip())
                self.assertIsInstance(done.get("commits"), int)
                self.assertIsInstance(done.get("files"), list)
                self.assertTrue(done["files"])
                self.assertRegex(
                    done["description"],
                    r"(?im)^##\s+(Akzeptanzkriterien|Acceptance criteria)\s*$")
                self.assertRegex(done["description"], r"(?m)^- \[x\]\s+\S")
                summary = package["results"][done["id"]]
                self.assertTrue(str(summary).strip())
                self.assertIn(done["id"], package["results"])

    def test_result_summaries_and_run_log_are_non_empty_in_both_languages(self):
        for language in ("de", "en"):
            with self.subTest(language=language):
                package = data_package(language)
                self.assertTrue(package["results"])
                self.assertTrue(all(str(text).strip()
                                    for text in package["results"].values()))
                run = package["run"]
                for key in ("id", "state", "started", "ended", "exit_code",
                            "note", "log"):
                    self.assertIn(key, run)
                self.assertEqual("finished", run["state"])
                self.assertEqual(0, run["exit_code"])
                self.assertTrue(str(run["note"]).strip())
                self.assertIsInstance(run["log"], list)
                self.assertTrue(run["log"])
                self.assertTrue(all(str(line).strip() for line in run["log"]))

    def test_texts_differ_between_languages_and_have_no_placeholders(self):
        german, english = data_package("de"), data_package("en")
        de_titles = [row["title"] for row in german["tickets"]]
        en_titles = [row["title"] for row in english["tickets"]]
        self.assertNotEqual(de_titles, en_titles)
        self.assertNotEqual(german["run"]["log"], english["run"]["log"])
        for package in (german, english):
            for text in strings(package):
                self.assertNotIn("{{", text)
                self.assertNotIn("}}", text)


class DemoCreateTest(DemoFixture):
    """create() seeds a self-contained project from the chosen language."""

    def test_create_reads_language_from_ui_json_and_seeds_every_artifact(self):
        self.set_ui_language("de")

        result = self.create()

        self.assertTrue(result["ok"], result)
        self.assertEqual("created", result["code"])
        self.assertEqual(
            {"exists", "name", "path", "language"}, set(result["demo"]))
        self.assertTrue(result["demo"]["exists"])
        self.assertEqual(DEMO_NAME, result["demo"]["name"])
        self.assertEqual("de", result["demo"]["language"])
        self.assertEqual(str(self.demo), str(result["demo"]["path"]))

        marker = self.read_marker()
        self.assertTrue(marker["demo"])
        self.assertEqual(1, marker["version"])
        self.assertEqual("de", marker["language"])
        self.assertRegex(marker["created"], r"^\d{4}-\d{2}-\d{2}T")

        store = self.read_store()
        self.assertEqual(1, store["version"])
        self.assertEqual(5, len(store["tickets"]))
        package = data_package("de")
        self.assertEqual(
            {row["id"] for row in package["tickets"]},
            {row["id"] for row in store["tickets"]})
        self.assertEqual(set(STATES), {row["state"] for row in store["tickets"]})

        done = self.done_ticket()
        self.assertIn(
            package["results"][done["id"]].strip(),
            (self.demo / RESULTS_DIR / (done["id"] + ".md")).read_text(
                encoding="utf-8"))
        self.assertTrue((self.demo / RUN_LOG).is_file())
        self.assertTrue((self.demo / RUN_LOG).read_text(encoding="utf-8").strip())
        run = self.read_run()
        self.assertEqual(DEMO_NAME, run["name"])
        self.assertEqual("finished", run["state"])
        self.assertEqual(0, run["exit_code"])
        self.assertIn("log", run)
        self.assertIn("TYPE=generic",
                      (self.demo / ".vibe" / "project.env").read_text(
                          encoding="utf-8"))

    def test_create_with_explicit_language_overrides_the_ui_language(self):
        self.set_ui_language("de")

        result = self.create(language="en")

        self.assertTrue(result["ok"], result)
        self.assertEqual("en", self.read_marker()["language"])
        english = {row["id"]: row["title"]
                   for row in data_package("en")["tickets"]}
        self.assertEqual(
            english,
            {row["id"]: row["title"] for row in self.read_store()["tickets"]})

    def test_create_defaults_to_english_without_a_language_setting(self):
        result = self.create()

        self.assertTrue(result["ok"], result)
        self.assertEqual("en", self.read_marker()["language"])

    def test_create_is_idempotent_and_never_overwrites_the_demo(self):
        self.set_ui_language("de")
        first = self.create()
        self.assertEqual("created", first["code"])
        before = (self.demo / ".vibe" / "tickets.json").read_text(encoding="utf-8")
        marker_before = (self.demo / DEMO_FILE).read_text(encoding="utf-8")

        second = self.create(language="en")

        self.assertTrue(second["ok"], second)
        self.assertEqual("exists", second["code"])
        self.assertEqual("de", self.read_marker()["language"])
        self.assertEqual(before,
                         (self.demo / ".vibe" / "tickets.json").read_text(
                             encoding="utf-8"))
        self.assertEqual(marker_before,
                         (self.demo / DEMO_FILE).read_text(encoding="utf-8"))

    def test_create_rejects_an_unsupported_language_without_writing(self):
        result = self.create(language="fr")

        self.assertFalse(result["ok"], result)
        self.assertEqual("invalid_language", result["code"])
        self.assertFalse(self.demo.exists())

    def test_create_refuses_a_real_project_with_the_same_name(self):
        conflict = self.workspace / DEMO_NAME
        (conflict / ".vibe").mkdir(parents=True)
        (conflict / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        sentinel = conflict / "keep.txt"
        sentinel.write_text("niemand löscht mich", encoding="utf-8")

        result = self.create()

        self.assertFalse(result["ok"], result)
        self.assertEqual("demo_conflict", result["code"])
        self.assertFalse(self.demo.exists())
        self.assertTrue(sentinel.is_file())

    def test_status_and_path_helpers_track_the_demo_lifecycle(self):
        module = demo_module()
        self.assertEqual(str(self.demo / ""), str(module.demo_path()))
        self.assertFalse(module.is_demo_project(DEMO_NAME))
        self.assertFalse(module.is_demo_path(str(self.demo)))
        before = module.status()
        self.assertFalse(before["exists"])
        self.assertEqual(DEMO_NAME, before["name"])

        self.create()

        self.assertTrue(module.is_demo_project(DEMO_NAME))
        self.assertFalse(module.is_demo_project("irgendwas"))
        self.assertTrue(module.is_demo_path(str(self.demo)))
        self.assertFalse(module.is_demo_path(str(self.runtime / "fremd")))
        after = module.status()
        self.assertTrue(after["exists"])
        self.assertEqual(DEMO_NAME, after["name"])
        self.assertEqual(str(self.demo), str(after["path"]))

        self.refresh_projects()
        self.remove()

        self.assertFalse(module.status()["exists"])


class DemoDiscoveryTest(DemoFixture):
    """The demo is discoverable like a project, but never persisted as a root."""

    def test_project_appears_and_disappears_without_a_persisted_root(self):
        self.assertNotIn(DEMO_NAME, self.refresh_projects())
        with self.assertRaises(SystemExit):
            vibe_projects.ppath(DEMO_NAME)

        self.create()

        self.assertIn(DEMO_NAME, self.refresh_projects())
        self.assertEqual(str(self.demo), str(vibe_projects.ppath(DEMO_NAME)))
        conf = Path(os.environ["VIBE_CONFIG_FILE"])
        if conf.exists():
            self.assertNotIn(DEMO_NAME, conf.read_text(encoding="utf-8"))

        self.remove()

        self.assertNotIn(DEMO_NAME, self.refresh_projects())
        with self.assertRaises(SystemExit):
            vibe_projects.ppath(DEMO_NAME)


class DemoServiceTest(DemoFixture):
    """Existing services read the seeded run and result without an agent."""

    def setUp(self):
        super().setUp()
        self.create()
        # project_map() cached a pre-demo view during the conflict check.
        self.refresh_projects()

    def test_result_info_shows_finished_run_parsed_criteria_and_summary(self):
        done = self.done_ticket()

        data = vibe_services.result_info(self.cli, DEMO_NAME, done["id"])

        self.assertTrue(data["ok"])
        self.assertEqual("finished", data["run"]["state"])
        self.assertEqual(0, data["run"]["exit_code"])
        self.assertEqual("ticket", data["changes"]["source"])
        self.assertTrue(data["criteria"])
        self.assertTrue(any(item["checked"] is True for item in data["criteria"]))
        expected = (self.demo / RESULTS_DIR / (done["id"] + ".md")).read_text(
            encoding="utf-8")
        self.assertIn(expected.strip(), data["summary"]["applied"])

    def test_run_state_is_finished_with_a_log_inside_the_demo_project(self):
        state = vibe_tmux.run_state(DEMO_NAME)

        self.assertEqual("finished", state["state"])
        self.assertFalse(state["running"])
        self.assertEqual(0, state["exit_code"])
        log_path = Path(str(state["log"]))
        if not log_path.is_absolute():
            log_path = self.demo / log_path
        self.assertTrue(
            log_path.resolve().is_relative_to(self.demo.resolve()),
            "Log liegt außerhalb des Demo-Projekts: " + str(log_path))
        self.assertTrue(log_path.is_file())


class DemoRemoveTest(DemoFixture):
    """remove() deletes only the demo directory and only a real demo."""

    def test_remove_preserves_foreign_project_and_runtime_directories(self):
        self.create()
        foreign = self.workspace / "fremdes-projekt"
        (foreign / ".vibe").mkdir(parents=True)
        (foreign / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        foreign_file = foreign / "relevant.txt"
        foreign_file.write_text("bleibt", encoding="utf-8")
        other = self.runtime / "anderer-ordner"
        other.mkdir()
        other_file = other / "bleibt.txt"
        other_file.write_text("auch bleibt", encoding="utf-8")

        result = self.remove()

        self.assertTrue(result["ok"], result)
        self.assertEqual("removed", result["code"])
        self.assertFalse(self.demo.exists())
        self.assertTrue(foreign_file.is_file())
        self.assertEqual("bleibt", foreign_file.read_text(encoding="utf-8"))
        self.assertTrue(other_file.is_file())
        self.assertEqual("auch bleibt", other_file.read_text(encoding="utf-8"))
        self.assertIn("fremdes-projekt", self.refresh_projects())

    def test_repeated_remove_reports_absent(self):
        self.create()
        self.remove()

        result = self.remove()

        self.assertEqual("absent", result["code"])
        self.assertFalse(demo_module().status()["exists"])

    def test_remove_refuses_a_markerless_directory_without_deleting_it(self):
        fake = self.runtime / DEMO_NAME
        (fake / ".vibe").mkdir(parents=True)
        sentinel = fake / ".vibe" / "tickets.json"
        sentinel.write_text('{"version": 1, "tickets": []}\n', encoding="utf-8")

        result = self.remove()

        self.assertFalse(result["ok"], result)
        self.assertEqual("demo_unsafe", result["code"])
        self.assertTrue(sentinel.is_file())

    def test_remove_refuses_a_symlink_without_deleting_the_target(self):
        self.create()
        target = self.runtime / "echtes-ziel"
        target.mkdir()
        sentinel = target / "nicht-loeschen.txt"
        sentinel.write_text("ziel", encoding="utf-8")
        link = self.runtime / DEMO_NAME
        try:
            link.unlink()
            link.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest("Symlinks sind hier nicht verfügbar: " + str(error))

        result = self.remove()

        self.assertFalse(result["ok"], result)
        self.assertEqual("demo_unsafe", result["code"])
        self.assertTrue(link.is_symlink())
        self.assertTrue(sentinel.is_file())

    def test_remove_refuses_a_plain_file_at_the_demo_path(self):
        path = self.runtime / DEMO_NAME
        path.write_text("kein verzeichnis", encoding="utf-8")

        result = self.remove()

        self.assertFalse(result["ok"], result)
        self.assertEqual("demo_unsafe", result["code"])
        self.assertEqual("kein verzeichnis", path.read_text(encoding="utf-8"))


class DemoReadOnlyTest(DemoFixture):
    """The demo ticket store is read-only, including through add/update/delete."""

    def setUp(self):
        super().setUp()
        self.create()
        self.module = demo_module()
        self.store = self.demo / ".vibe" / "tickets.json"
        self.before = self.store.read_text(encoding="utf-8")

    def assert_read_only(self, call):
        with self.assertRaises(self.module.DemoReadOnlyError) as caught:
            call()
        self.assertEqual(READ_ONLY_MESSAGE, str(caught.exception))

    def test_save_on_the_demo_path_raises_demo_read_only_error(self):
        self.assert_read_only(
            lambda: vibe_tickets.save(str(self.demo), self.read_store()["tickets"]))

    def test_add_update_and_delete_raise_demo_read_only_error(self):
        rows = self.read_store()["tickets"]
        editable = next(row["id"] for row in rows if row["state"] != "done")

        self.assert_read_only(
            lambda: vibe_tickets.add(str(self.demo), "Neues Ticket", tid="NEU"))
        self.assert_read_only(
            lambda: vibe_tickets.update(str(self.demo), editable, priority="hoch"))
        self.assert_read_only(
            lambda: vibe_tickets.delete(str(self.demo), editable))

    def test_failed_writes_leave_the_store_unchanged(self):
        rows = self.read_store()["tickets"]
        editable = next(row["id"] for row in rows if row["state"] != "done")
        with self.assertRaises(self.module.DemoReadOnlyError):
            vibe_tickets.save(str(self.demo), rows)
        with self.assertRaises(self.module.DemoReadOnlyError):
            vibe_tickets.update(str(self.demo), editable, priority="hoch")

        self.assertEqual(self.before, self.store.read_text(encoding="utf-8"))


class DemoApiFixture(unittest.TestCase):
    """Real vibe-web process on a dedicated port with isolated data."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.workspace = cls.root / "workspace"
        cls.workspace.mkdir()
        cls.runtime = cls.root / "_runtime"
        cls.runtime.mkdir()
        cls.port = free_port()
        env = env_support.isolated_environ(
            VIBE=str(cls.workspace),
            VIBE_NO_CONTAINER="1",
            VIBE_UI_PORT=cls.port,
            VIBE_STATE=str(cls.root / "_state"),
            VIBE_RUNTIME=str(cls.runtime),
            VIBE_INSTALL=str(cls.root / "_toolchain"),
            HOME=str(cls.root / "home"),
            VIBE_CONFIG_FILE=str(cls.root / "home" / ".config" / "vibe" / "config.json"),
        )
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        token_file = cls.runtime / "web.token"
        deadline = time.time() + 20
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                output = cls.proc.stdout.read() if cls.proc.stdout else ""
                raise AssertionError("vibe-web wurde vorzeitig beendet: " + output)
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web ist nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        if cls.proc.stdout:
            cls.proc.stdout.close()
        # Nachzügler im OpenCode-Cache können nach dem Serverende noch kurz
        # Dateien anlegen; das temporäre Verzeichnis wird deshalb begrenzt
        # wiederholt aufgeräumt, statt an einer vorübergehenden ENOTEMPTY-Race
        # zu scheitern.
        deadline = time.time() + 3
        while True:
            try:
                cls.tmp.cleanup()
                break
            except OSError:
                if time.time() >= deadline:
                    raise
                time.sleep(0.05)

    def request(self, path, payload=None, token=True):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method="POST" if data else "GET",
        )
        req.add_header("Host", f"127.0.0.1:{self.port}")
        if token:
            req.add_header("X-Token", self.token)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8")
            code = error.code
            error.close()
            return code, body

    def post(self, path, payload, token=True):
        status, body = self.request(path, payload, token=token)
        return status, json.loads(body) if body else {}

    def setup_demo(self, language="de"):
        status, data = self.post("/api/demo", {"action": "create", "language": language})
        self.assertTrue(data.get("ok"), (status, data))
        self.assertEqual("created", data["code"])
        self.addCleanup(self.post, "/api/demo", {"action": "remove"})


class DemoApiTest(DemoApiFixture):
    """GET/POST /api/demo and the read-only guard on mutating project routes."""

    def test_get_reports_status_and_read_only(self):
        status, body = self.request("/api/demo")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertTrue(data["read_only"])
        self.assertFalse(data["exists"])
        self.assertEqual(DEMO_NAME, data["name"])

    def test_post_create_and_remove_round_trip(self):
        status, data = self.post("/api/demo", {"action": "create", "language": "en"})
        self.assertEqual("created", data["code"], (status, data))
        self.assertTrue(data["demo"]["exists"])
        self.assertEqual("en", data["demo"]["language"])

        status, data = self.post("/api/demo", {"action": "remove"})
        self.assertEqual("removed", data["code"], (status, data))
        self.assertFalse(data["demo"]["exists"])

    def test_post_unknown_action_has_a_stable_code(self):
        status, data = self.post("/api/demo", {"action": "nonsense"})

        self.assertFalse(data["ok"], (status, data))
        self.assertEqual("unknown_action", data["code"])

    def test_post_create_requires_a_valid_token(self):
        status, data = self.post("/api/demo", {"action": "create"}, token=False)

        self.assertEqual(403, status, data)

    def test_mutating_project_routes_are_blocked_for_the_demo(self):
        self.setup_demo("de")
        cases = (
            ("/api/run", {}, AGENT_MESSAGE),
            ("/api/verify", {"mode": "quick"}, AGENT_MESSAGE),
            ("/api/result", {"action": "agent"}, AGENT_MESSAGE),
            ("/api/guide", {"action": "agent"}, AGENT_MESSAGE),
            ("/api/package", {"action": "add"}, READ_ONLY_MESSAGE),
            ("/api/ticket", {"action": "add"}, READ_ONLY_MESSAGE),
        )
        for path, extra, message in cases:
            with self.subTest(path=path):
                payload = {"name": DEMO_NAME, **extra}
                status, data = self.post(path, payload)
                self.assertFalse(data["ok"], (status, data))
                self.assertEqual("demo_read_only", data["code"], data)
                self.assertEqual(message, data["message"], data)


if __name__ == "__main__":
    unittest.main()
