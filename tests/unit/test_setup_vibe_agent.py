"""GH-339: Vibe-Agent-Schritt und seine read-only/API-Verträge.

Aufruf: python3 -m unittest tests.unit.test_setup_vibe_agent -v

Die Probe-Fälle laufen im Prozess mit temporären ``vibe_paths``; die
API-Fälle starten ein echtes, isoliertes ``vibe-web`` auf einem freien Port
mit einer ``opencode``-Attrappe im PATH. Es gibt keine echten Modell-,
Netz- oder OpenCode-Aufrufe und keine persönliche Konfiguration.
"""

import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = REPO / "bin" / "vibe-web.py"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_paths, vibe_setup  # noqa: E402

NO_TOKEN = object()
USE_TOKEN = object()

FREE_MODEL = "opencode/free-test"
FOREIGN_MODEL = "openai/foreign-test"


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _paths(root):
    """Isolierte Paths ohne ``os.environ`` oder den current()-Cache zu berühren."""
    home = root / "home"
    environ = {
        "HOME": str(home),
        "VIBE": str(root),
        "VIBE_INSTALL": str(root / "_toolchain"),
        "VIBE_RUNTIME": str(root / "_logs"),
        "VIBE_STATE": str(root / "_toolchain"),
        "VIBE_DATA": str(root / "_data"),
        "VIBE_AGENTS_DIR": str(home / ".config" / "opencode" / "agents"),
        "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
    }
    return vibe_paths.resolve(environ=environ)


def _probe(state, code=""):
    payload = {
        "state": state,
        "code": code or "probe_" + state,
        "params": {},
        "message": "",
        "hint": "",
    }

    def probe(_paths_for_probe):
        return dict(payload)

    return probe


def _other_probes():
    """Alle Schritte außer ``vibe_agent``; nur dessen Probe bleibt echt."""
    probes = {step: _probe("open") for step in
              ("systemcheck", "opencode", "security", "workspace", "finish")}
    probes["project"] = _probe("open")
    return probes


def _step(result, step_id):
    for step in result["steps"]:
        if step["id"] == step_id:
            return step
    raise AssertionError("Schritt fehlt: " + step_id + " " + repr(result))


def _agent_text(model, role_text="Test-Agent."):
    lines = [
        "---",
        "description: Vibe-Agent",
        "mode: primary",
    ]
    if model:
        lines.append("model: " + model)
    lines += ["---", "", role_text, ""]
    return "\n".join(lines)


class VibeAgentProbeTest(unittest.TestCase):
    """Der Setup-Schritt liest Rolle und Modell, ohne etwas zu schreiben."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)
        Path(self.paths.agents_dir).mkdir(parents=True, exist_ok=True)
        Path(self.paths.state).mkdir(parents=True, exist_ok=True)
        self.patcher = mock.patch.object(
            vibe_paths, "current", side_effect=lambda: self.paths)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def agent_path(self, name):
        return Path(self.paths.agents_dir) / (name + ".md")

    def profiles_path(self):
        return Path(self.paths.profiles_file)

    def write_agent(self, name, model=""):
        path = self.agent_path(name)
        path.write_text(_agent_text(model), encoding="utf-8")
        return path

    def set_vibe_role(self, name):
        self.profiles_path().write_text(
            json.dumps({"rollen": {name: "vibe"}}, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_without_a_role_holder_the_step_is_open(self):
        entry = _step(
            vibe_setup.state(paths=self.paths, probes=_other_probes()),
            "vibe_agent",
        )

        self.assertEqual("open", entry["state"])
        self.assertEqual("vibe_agent_missing", entry["code"])

    def test_role_holder_without_a_model_is_open_and_names_the_missing_model(self):
        self.write_agent("vibe-agent", model="")
        self.set_vibe_role("vibe-agent")

        entry = _step(
            vibe_setup.state(paths=self.paths, probes=_other_probes()),
            "vibe_agent",
        )

        self.assertEqual("open", entry["state"])
        self.assertEqual("vibe_agent_model_missing", entry["code"])

    def test_role_holder_with_a_model_is_done(self):
        self.write_agent("vibe-agent", model=FREE_MODEL)
        self.set_vibe_role("vibe-agent")

        entry = _step(
            vibe_setup.state(paths=self.paths, probes=_other_probes()),
            "vibe_agent",
        )

        self.assertEqual("done", entry["state"])
        self.assertEqual("vibe_agent_ready", entry["code"])

    def test_the_probe_writes_neither_agent_nor_roles(self):
        agent = self.write_agent("vibe-agent", model=FREE_MODEL)
        self.set_vibe_role("vibe-agent")
        before_agent = agent.read_bytes()
        before_roles = self.profiles_path().read_bytes()

        vibe_setup.state(paths=self.paths, probes=_other_probes())

        self.assertEqual(before_agent, agent.read_bytes())
        self.assertEqual(before_roles, self.profiles_path().read_bytes())


FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode v9.8.7\\n'
    exit 0 ;;
  auth)
    printf '[{"provider":"opencode"}]\\n'
    exit 0 ;;
  models)
    printf 'opencode/free-test\\nopenai/foreign-test\\n'
    exit 0 ;;
  run)
    if [ -n "${VIBE_FAKE_RUN_LOG:-}" ]; then
      printf 'OK\\n' > "$VIBE_FAKE_RUN_LOG"
    fi
    printf 'OK\\n'
    exit 0 ;;
esac
printf 'unerwarteter Aufruf: %s\\n' "$*" >&2
exit 2
"""


class VibeAgentApiTest(unittest.TestCase):
    """GET/POST ``/api/setup/vibe_agent`` gegen ein isoliertes vibe-web."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        cls.agents_dir = cls.home / ".config" / "opencode" / "agents"
        cls.agents_dir.mkdir(parents=True)
        cls.toolchain = cls.root / "_toolchain"
        cls.toolchain.mkdir()
        cls.runtime = cls.root / "_logs"
        cls.runtime.mkdir()
        cls.data = cls.root / "_data"
        cls.data.mkdir()
        cls.fakebin = cls.root / "_bin"
        cls.fakebin.mkdir()
        fake = cls.fakebin / "opencode"
        fake.write_text(FAKE_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)
        cls.run_log = cls.root / "opencode.run.log"
        cls.port = _free_port()
        env = env_support.isolated_environ(
            VIBE=str(cls.root),
            VIBE_NO_CONTAINER="1",
            VIBE_UI_PORT=str(cls.port),
            VIBE_INSTALL=str(cls.toolchain),
            VIBE_STATE=str(cls.toolchain),
            VIBE_RUNTIME=str(cls.runtime),
            VIBE_DATA=str(cls.data),
            VIBE_AGENTS_DIR=str(cls.agents_dir),
            VIBE_CONFIG_FILE=str(cls.home / ".config" / "vibe" / "config.json"),
            VIBE_STORAGE_LOCK_DIR=str(cls.root / "locks"),
            VIBE_FAKE_RUN_LOG=str(cls.run_log),
            HOME=str(cls.home),
            PATH=str(cls.fakebin) + os.pathsep + "/usr/bin:/bin",
            PYTHONDONTWRITEBYTECODE="1",
        )
        cls.log_path = cls.root / "server.log"
        cls.log_file = open(cls.log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=cls.log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.runtime / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                raise AssertionError(
                    "vibe-web vorzeitig beendet: " + cls.server_log())
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web nicht erreichbar: " + cls.server_log())
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def server_log(cls):
        try:
            return cls.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        cls.log_file.close()
        cls.tmp.cleanup()

    def setUp(self):
        for path in self.agents_dir.glob("*.md"):
            path.unlink()
        for name in ("profiles.json", "setup.json", "agents.json", "teams.json"):
            (self.toolchain / name).unlink(missing_ok=True)
        self.run_log.unlink(missing_ok=True)

    def request(self, method, path, body=None, token=USE_TOKEN):
        if token is USE_TOKEN:
            token = self.token
        data = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if body is not None else None
        )
        headers = {"Host": "127.0.0.1:" + str(self.port)}
        if token is not NO_TOKEN:
            headers["X-Token"] = token
        if data is not None:
            headers["Content-Type"] = "application/json"
            headers["Origin"] = "http://127.0.0.1:" + str(self.port)
            headers["Sec-Fetch-Site"] = "same-origin"
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def get_view(self):
        status, body = self.request("GET", "/api/setup/vibe_agent")
        self.assertEqual(200, status, body)
        return json.loads(body)

    def error(self, body):
        return json.loads(body)["error"]

    def create(self, name="vibe-one", model=FREE_MODEL, prompt="Eigener Prompt."):
        return self.request(
            "POST", "/api/setup/vibe_agent",
            {"name": name, "model": model, "prompt": prompt},
        )

    def agent_file(self, name):
        return self.agents_dir / (name + ".md")

    def roles(self):
        path = self.toolchain / "profiles.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8")).get("rollen", {})

    def setup_step(self):
        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        for step in json.loads(body)["steps"]:
            if step["id"] == "vibe_agent":
                return step
        raise AssertionError("vibe_agent fehlt in GET /api/setup: " + body)

    def test_get_requires_token(self):
        status, body = self.request(
            "GET", "/api/setup/vibe_agent", token=NO_TOKEN)

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", self.error(body)["code"])

    def test_post_requires_token(self):
        status, body = self.request(
            "POST", "/api/setup/vibe_agent",
            {"name": "vibe-one", "model": FREE_MODEL, "prompt": ""},
            token=NO_TOKEN,
        )

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", self.error(body)["code"])

    def test_get_without_an_agent_reports_missing_and_only_usable_models(self):
        data = self.get_view()

        self.assertTrue(data["ok"], data)
        status = data["vibe_agent"]
        self.assertFalse(status["configured"])
        self.assertTrue(status["missing_model"])
        self.assertEqual("", status["name"])
        model_ids = [row["id"] for row in data["models"]]
        self.assertEqual([FREE_MODEL], model_ids,
                         "Die Liste enthält keine ausschließlich nutzbaren Modelle: "
                         + repr(model_ids))
        self.assertNotIn(FOREIGN_MODEL, model_ids)

    def test_post_creates_a_primary_agent_with_full_rights_and_the_vibe_role(self):
        status, body = self.create(
            name="vibe-one", model=FREE_MODEL, prompt="Eigener Vibe-Prompt.")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertEqual("vibe-one", data.get("name"))
        self.assertTrue(data["vibe_agent"]["configured"])
        self.assertEqual("vibe-one", data["vibe_agent"]["name"])
        self.assertEqual(FREE_MODEL, data["vibe_agent"]["model"])

        path = self.agent_file("vibe-one")
        self.assertTrue(path.is_file(), "Die Agentendatei fehlt")
        text = path.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^mode: primary$")
        self.assertRegex(text, r"(?m)^model: " + re.escape(FREE_MODEL) + r"$")
        self.assertRegex(text, r"(?m)^description: \S")
        self.assertIn("Eigener Vibe-Prompt.", text)
        self.assertEqual(
            {
                "vibe-one": "vibe",
                "coder": "coder",
                "tester": "tester",
                "reviewer": "reviewer",
            },
            self.roles(),
        )

        self.assertEqual("all", agent_task_policy(text)["mode"],
                         "Subagenten-Rechte sind nicht vollständig freigegeben")
        self.assertTrue(edit_grants_write(text),
                        "Der Agent darf nicht schreiben")
        self.assertTrue(_shell_allowed(text),
                        "Der Agent darf keine Shell-Befehle ausführen")

        step = self.setup_step()
        self.assertEqual("done", step["state"])
        self.assertEqual("vibe_agent_ready", step["code"])

    def test_an_empty_prompt_is_replaced_by_a_usable_default(self):
        status, body = self.create(
            name="vibe-default", model=FREE_MODEL, prompt="   ")

        self.assertEqual(200, status, body)
        text = self.agent_file("vibe-default").read_text(encoding="utf-8")
        prompt = _prompt_body(text)
        self.assertGreater(len(prompt.strip()), 20,
                           "Der Standard-Prompt ist leer oder zu knapp: " + repr(prompt))

    def test_invalid_name_is_rejected_without_writing(self):
        status, body = self.create(name="Vibe Agent")

        self.assertGreaterEqual(status, 400, body)
        self.assertLess(status, 500, body)
        self.assertEqual("invalid_name", self.error(body)["code"])
        self.assertEqual([], list(self.agents_dir.glob("*.md")))
        self.assertEqual({}, self.roles())

    def test_missing_unknown_and_unusable_models_are_rejected_without_writing(self):
        cases = (
            ("", "model_missing"),
            ("opencode/does-not-exist", "invalid_model"),
            (FOREIGN_MODEL, "model_not_usable"),
        )
        for model, code in cases:
            with self.subTest(model=model):
                status, body = self.create(name="vibe-bad", model=model)

                self.assertGreaterEqual(status, 400, body)
                self.assertLess(status, 500, body)
                self.assertEqual(code, self.error(body)["code"])
                self.assertEqual([], list(self.agents_dir.glob("*.md")))
                self.assertEqual({}, self.roles())

    def test_an_existing_agent_name_is_rejected_without_overwriting(self):
        status, body = self.create(name="vibe-one", prompt="Erster Prompt.")
        self.assertEqual(200, status, body)
        path = self.agent_file("vibe-one")
        before = path.read_bytes()

        status, body = self.create(name="vibe-one", prompt="Zweiter Prompt.")

        self.assertGreaterEqual(status, 400, body)
        self.assertLess(status, 500, body)
        self.assertEqual("name_exists", self.error(body)["code"])
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(
            {
                "vibe-one": "vibe",
                "coder": "coder",
                "tester": "tester",
                "reviewer": "reviewer",
            },
            self.roles(),
        )

    def test_a_new_agent_takes_over_the_single_vibe_role(self):
        self.assertEqual(200, self.create(name="vibe-one")[0])
        status, body = self.create(name="vibe-two")
        self.assertEqual(200, status, body)

        self.assertEqual(
            {
                "vibe-two": "vibe",
                "coder": "coder",
                "tester": "tester",
                "reviewer": "reviewer",
            },
            self.roles(),
        )
        self.assertEqual(
            ["vibe-two"],
            [name for name, role in self.roles().items() if role == "vibe"],
            "Es darf genau einen Rolleninhaber geben",
        )
        self.assertTrue(self.agent_file("vibe-one").is_file(),
                        "Der frühere Agent wurde unerwartet gelöscht")
        view = self.get_view()
        self.assertEqual("vibe-two", view["vibe_agent"]["name"])
        self.assertEqual("vibe-two", json.loads(body)["name"])

    def test_get_is_read_only_and_never_calls_a_model(self):
        self.assertEqual(200, self.create(name="vibe-one")[0])
        agent = self.agent_file("vibe-one")
        before_agent = agent.read_bytes()
        before_roles = (self.toolchain / "profiles.json").read_bytes()

        self.get_view()
        self.setup_step()

        self.assertEqual(before_agent, agent.read_bytes())
        self.assertEqual(before_roles,
                         (self.toolchain / "profiles.json").read_bytes())
        self.assertFalse(self.run_log.exists(),
                         "Es wurde ein Modellaufruf ausgelöst")


def _prompt_body(text):
    match = re.match(r"^---\r?\n.*?\r?\n---\r?\n(.*)$", text, re.DOTALL)
    return match.group(1) if match else ""


def _vibe_agent_rules():
    from vibe import vibe_agent_rules  # noqa: PLC0415 - reine Parseraufrufe
    return vibe_agent_rules


def agent_task_policy(text):
    return _vibe_agent_rules().agent_task_policy(text)


def edit_grants_write(text):
    """Schreibrecht unabhängig von v1-``permission``- oder v2-``permissions``-Form."""
    return _vibe_agent_rules()._edit_grants_write(text)  # noqa: SLF001


def _shell_allowed(text):
    """Shell/Bash-Allow in v2-Regeln oder im v1-``permission``-Block."""
    v2 = re.search(
        r'- action: shell\n\s+resource: "\*"\n\s+effect: allow', text)
    if v2:
        return True
    return bool(re.search(r"(?m)^\s+bash:[ \t]*\[?\s*[\"']?\*?[\"']?\s*\]?\s*allow", text)
                or re.search(r"(?m)^\s+bash:[ \t]*allow\s*$", text)
                or re.search(r"(?ms)^\s+bash:\s*$\n\s+\"?\*\"?:\s*allow", text)
                or re.search(r"(?m)^\s+shell:[ \t]*allow\s*$", text))


if __name__ == "__main__":
    unittest.main()
