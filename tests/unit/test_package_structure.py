"""Architecture contract for the ``src/vibe`` package layout (ARCH-001).

The application modules move from the flat ``bin/`` directory into an
importable ``src/vibe`` package. This contract covers what the package layout
must guarantee:

* ``src/vibe`` exists with an ``__init__.py`` and keeps the established module
  basenames (``bin/vibe-web.py`` becomes ``src/vibe/vibe_web.py``),
* modules import their siblings through the package, without ``sys.path``
  manipulation and without suppressing ``wrong-import-position``,
* ``pyproject.toml`` declares the PEP 621 project and the src-layout package,
* the ``bin`` entrypoints stay thin launchers instead of carrying the domain
  implementations.

The tests read sources as text/AST and inspect packaging metadata. They do not
import the application modules.
"""

import ast
import subprocess
import sys
import unittest
from pathlib import Path

from tests.unit import env_support

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PACKAGE = SRC / "vibe"
BIN = REPO / "bin"
PYPROJECT = REPO / "pyproject.toml"
CLI = BIN / "vibe"
WEB_CLI = BIN / "vibe-web.py"
RUNNER_SH = BIN / "vibe-run.sh"

# Basenames that move unchanged into the package. ``bin/vibe-web.py`` becomes
# the importable module ``vibe_web.py``; every other name already is a valid
# module name.
PACKAGE_MODULES = (
    "vibe_agent_rules",
    "vibe_agents",
    "vibe_assistant",
    "vibe_audit",
    "vibe_autonomous",
    "vibe_cli",
    "vibe_cli_github",
    "vibe_cli_run",
    "vibe_cli_sessions",
    "vibe_cli_usage",
    "vibe_costs",
    # GH-295: Lesbares Demo-Projekt ohne Modellzugang.
    "vibe_demo",
    "vibe_gates",
    "vibe_git",
    "vibe_github",
    "vibe_guide",
    "vibe_harness",
    "vibe_issues",
    "vibe_keys",
    "vibe_mcp",
    "vibe_models",
    "vibe_opencode",
    "vibe_packages",
    "vibe_paths",
    "vibe_permissions",
    "vibe_projects",
    "vibe_questions",
    "vibe_remote",
    "vibe_runner",
    "vibe_runner_git",
    "vibe_runner_tmux",
    "vibe_runs",
    "vibe_sandbox",
    "vibe_services",
    "vibe_settings",
    "vibe_storage",
    "vibe_tickets",
    "vibe_tmux",
    "vibe_ui_config",
    "vibe_usage",
    "vibe_web",
)

MAX_LAUNCHER_LINES = 120


def parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def package_sources():
    """All Python modules of the package, sorted by name."""
    return sorted(PACKAGE.glob("*.py"))


def sys_path_manipulation(tree):
    """Yields ``(line, method)`` for ``sys.path.insert/append/extend`` calls."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr not in {"insert", "append", "extend"}:
            continue
        path_expr = func.value
        if not (isinstance(path_expr, ast.Attribute) and path_expr.attr == "path"):
            continue
        base = path_expr.value
        if isinstance(base, ast.Name) and base.id == "sys":
            yield node.lineno, func.attr


def bare_sibling_imports(tree):
    """Yields ``(line, imported_name)`` for unqualified sibling imports.

    Allowed forms are package-qualified (``from vibe import core``,
    ``from vibe.core import x``) and relative package imports
    (``from . import core``, ``from .core import x``). A bare
    ``import core`` / ``from core import x`` relies on the module directory
    being on ``sys.path`` and is exactly what the package layout removes.
    """
    siblings = set(PACKAGE_MODULES)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                head = alias.name.split(".")[0]
                if head in siblings:
                    yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            if not node.module:
                continue
            head = node.module.split(".")[0]
            if head in siblings:
                yield node.lineno, node.module


class PackageLayoutTest(unittest.TestCase):
    """The package directory, its initializer, and the module basenames exist."""

    def test_package_directory_and_initializer_exist(self):
        self.assertTrue(PACKAGE.is_dir(), f"{PACKAGE} fehlt")
        self.assertTrue((PACKAGE / "__init__.py").is_file(), "src/vibe/__init__.py fehlt")

    def test_established_module_basenames_are_preserved(self):
        missing = [name for name in PACKAGE_MODULES if not (PACKAGE / f"{name}.py").is_file()]
        self.assertEqual(missing, [], f"Module fehlen im Paket: {missing}")


class ImportHygieneTest(unittest.TestCase):
    """Package modules rely on regular package imports, not on ``sys.path``."""

    def setUp(self):
        sources = package_sources()
        self.assertTrue(sources, f"keine Python-Module in {PACKAGE}")

    def test_no_sys_path_manipulation(self):
        offenders = []
        for path in package_sources():
            for line, method in sys_path_manipulation(parse(path)):
                offenders.append(f"{path.name}:{line} sys.path.{method}")
        self.assertEqual(offenders, [])

    def test_no_wrong_import_position_suppression(self):
        offenders = []
        for path in package_sources():
            text = path.read_text(encoding="utf-8")
            if "wrong-import-position" in text:
                offenders.append(path.name)
        self.assertEqual(offenders, [])

    def test_no_bare_sibling_module_imports(self):
        offenders = []
        for path in package_sources():
            for line, name in bare_sibling_imports(parse(path)):
                offenders.append(f"{path.name}:{line} imports {name}")
        self.assertEqual(offenders, [])


class PackagingMetadataTest(unittest.TestCase):
    """``pyproject.toml`` declares the PEP 621 project and the src layout."""

    @classmethod
    def setUpClass(cls):
        try:
            import tomllib
        except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
            raise unittest.SkipTest("tomllib fehlt; pyproject-Prüfung nicht möglich")
        cls.data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))

    def test_pep621_project_section_exists(self):
        project = self.data.get("project")
        self.assertIsInstance(project, dict, "pyproject.toml enthält keine [project]-Sektion")
        self.assertTrue(project.get("name"), "[project].name fehlt")
        dynamic = project.get("dynamic") or []
        version_from_file = (
            self.data.get("tool", {})
            .get("setuptools", {})
            .get("dynamic", {})
            .get("version", {})
            .get("file")
        )
        self.assertTrue(
            project.get("version") or ("version" in dynamic and version_from_file),
            "[project].version oder dynamic = ['version'] mit "
            "[tool.setuptools.dynamic].version.file fehlt",
        )

    def test_setuptools_uses_src_layout(self):
        setuptools = self.data.get("tool", {}).get("setuptools", {})
        package_dir = setuptools.get("package-dir")
        self.assertIsNotNone(package_dir, "[tool.setuptools].package-dir fehlt")
        if isinstance(package_dir, dict):
            self.assertEqual(package_dir.get(""), "src")
        else:
            self.assertEqual(package_dir, "src")
        self.assertIn("vibe", setuptools.get("packages") or [], "[tool.setuptools].packages fehlt")

    def test_package_is_importable_from_src(self):
        env = env_support.isolated_environ(
            PYTHONPATH=str(SRC),
            PYTHONDONTWRITEBYTECODE="1",
        )
        result = subprocess.run(
            [sys.executable, "-c", "import vibe; print(vibe.__file__)"],
            capture_output=True,
            text=True,
            cwd=str(REPO),
            env=env,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        resolved = Path(result.stdout.strip()).resolve()
        self.assertEqual(resolved, (PACKAGE / "__init__.py").resolve())


class ThinLauncherTest(unittest.TestCase):
    """``bin`` keeps entrypoints, not the domain implementation."""

    def test_bin_vibe_is_a_zero_sys_path_module_launcher(self):
        self.assertTrue(CLI.is_file(), f"{CLI} fehlt")
        text = CLI.read_text(encoding="utf-8")
        self.assertIn("vibe.vibe_cli", text, "bin/vibe startet nicht das Paketmodul")
        self.assertIn("-m", text, "bin/vibe startet kein Modul mit -m")
        self.assertNotIn("sys.path", text, "bin/vibe manipuliert sys.path")
        self.assertLessEqual(len(text.splitlines()), MAX_LAUNCHER_LINES)
        tree = parse(CLI)
        command_defs = [
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("cmd_")
        ]
        self.assertEqual(command_defs, [], f"bin/vibe definiert Befehle: {command_defs}")

    def test_bin_vibe_web_is_a_zero_sys_path_module_launcher(self):
        self.assertTrue(WEB_CLI.is_file(), f"{WEB_CLI} fehlt")
        text = WEB_CLI.read_text(encoding="utf-8")
        self.assertIn("vibe.vibe_web", text, "bin/vibe-web.py startet nicht das Paketmodul")
        self.assertIn("-m", text, "bin/vibe-web.py startet kein Modul mit -m")
        self.assertNotIn("sys.path", text, "bin/vibe-web.py manipuliert sys.path")
        self.assertLessEqual(len(text.splitlines()), MAX_LAUNCHER_LINES)
        tree = parse(WEB_CLI)
        self.assertEqual(
            [node.name for node in tree.body if isinstance(node, ast.ClassDef)],
            [],
            "bin/vibe-web.py enthält die Dashboard-Implementierung statt eines Launchers",
        )

    def test_bin_vibe_run_sh_delegates_to_the_package_runner(self):
        self.assertTrue(RUNNER_SH.is_file(), f"{RUNNER_SH} fehlt")
        text = RUNNER_SH.read_text(encoding="utf-8")
        first_line = text.splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env bash")
        self.assertIn("vibe_runner", text)
        package_references = (
            "vibe.vibe_runner",
            "src/vibe/vibe_runner.py",
            "-m vibe",
        )
        self.assertTrue(
            any(marker in text for marker in package_references),
            "bin/vibe-run.sh verweist nicht auf den Paket-Runner",
        )


if __name__ == "__main__":
    unittest.main()
