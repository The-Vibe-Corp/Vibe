"""Architecture contract for the GH-171 refactor.

GH-152 split ``bin/vibe`` into four modules that were bound to the
entrypoint's globals at runtime by ``_bind_runtime``. GH-171 replaces that
mechanism with a real importable core (``bin/vibe_core.py``). These tests pin
the resulting architecture:

* no ``_bind_runtime`` helper and no ``types.FunctionType`` cloning,
* no module imports or loads the ``vibe`` entrypoint,
* the import graph between the core and the four modules is acyclic,
* the ``tmux_has`` alias is the same object as ``tmux_has_session``,
* all dispatch commands and the documented ``vibe.<name>`` surface stay
  reachable,
* importing the core performs no process or filesystem work.

The tests are structural: they read the sources as text/AST and load the
entrypoint only to inspect its public surface. They do not change production
code.
"""

import ast
import contextlib
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
CLI = BIN / "vibe"
CORE = BIN / "vibe_core.py"
CLI_DISPATCH = BIN / "vibe_cli.py"

DOMAIN_MODULES = {
    "vibe_projects": BIN / "vibe_projects.py",
    "vibe_tmux": BIN / "vibe_tmux.py",
    "vibe_permissions": BIN / "vibe_permissions.py",
    "vibe_cli": BIN / "vibe_cli.py",
}
CORE_MODULES = {"vibe_core": CORE, **DOMAIN_MODULES}
# The entrypoint and every module that used to be bound into it.
REFACTORED_FILES = [CLI, CORE, *DOMAIN_MODULES.values()]

# Same table parsing as tests/unit/test_baseline_inventory.py: the dispatch
# table lives in bin/vibe_cli.py between ``table = {`` and ``table[c]()``.
COMMAND_RE = re.compile(r'"([a-z]+)":\s*lambda:')
TARGET_RE = re.compile(r"\b(cmd_[A-Za-z0-9_]+|github_cli)\s*\(")


def parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def load_module(path, name):
    """Loads a ``bin`` file under ``name`` without touching ``sys.modules``."""
    if str(BIN) not in sys.path:
        sys.path.insert(0, str(BIN))
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@contextlib.contextmanager
def loaded_entrypoint():
    """Loads ``bin/vibe`` in an isolated environment and temp workspace."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        workspace = root / "vibe"
        workspace.mkdir()
        home = root / "home"
        with env_support.isolated_process_environment(
            VIBE=str(workspace),
            HOME=str(home),
            VIBE_NO_CONTAINER="1",
        ):
            yield load_module(CLI, "vibe_architecture_entry")


def cli_dispatch_targets():
    """Maps every dispatch command to the callable it invokes.

    Reuses the parsing approach of ``test_baseline_inventory``: the table is
    read from ``bin/vibe_cli.py``. The target is the first ``cmd_*`` (or
    ``github_cli``) call in the entry body, which also covers multi-line
    entries such as ``clone`` and ``run``.
    """
    text = CLI_DISPATCH.read_text(encoding="utf-8")
    if "table = {" not in text or "table[c]()" not in text:
        raise AssertionError("CLI table in bin/vibe_cli.py not found")
    block = text.split("table = {", 1)[1].split("table[c]()", 1)[0]
    starts = list(COMMAND_RE.finditer(block))
    targets = {}
    for index, match in enumerate(starts):
        name = match.group(1)
        end = starts[index + 1].start() if index + 1 < len(starts) else len(block)
        body = block[match.end() : end]
        target = TARGET_RE.search(body)
        if target is None:
            raise AssertionError(f"No callable target found for command {name!r}")
        targets[name] = target.group(1)
    return targets


class RuntimeRebindingRemovedTest(unittest.TestCase):
    """R1/R8: the runtime rebinding antipattern is gone."""

    def test_no_bind_runtime_helper_or_function_cloning(self):
        for path in REFACTORED_FILES:
            self.assertTrue(path.is_file(), f"{path} fehlt")
        offenders = []
        for path in REFACTORED_FILES:
            for node in ast.walk(parse(path)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name == "_bind_runtime":
                        offenders.append(f"{path.name}:{node.lineno} defines _bind_runtime")
                elif isinstance(node, ast.Name) and node.id == "_bind_runtime":
                    offenders.append(f"{path.name}:{node.lineno} uses _bind_runtime")
                elif isinstance(node, ast.Attribute) and node.attr == "_bind_runtime":
                    offenders.append(f"{path.name}:{node.lineno} uses _bind_runtime")
                elif isinstance(node, ast.Call):
                    func = node.func
                    if (isinstance(func, ast.Name) and func.id == "FunctionType") or (
                        isinstance(func, ast.Attribute) and func.attr == "FunctionType"
                    ):
                        offenders.append(f"{path.name}:{node.lineno} clones with FunctionType")
        self.assertEqual(offenders, [])


class NoEntrypointImportTest(unittest.TestCase):
    """R1: no module imports or loads the ``vibe`` entrypoint."""

    def test_no_bin_module_imports_the_entrypoint(self):
        offenders = []
        for path in sorted(BIN.glob("*.py")) + [CLI]:
            for node in ast.walk(parse(path)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "vibe" or alias.name.startswith("vibe."):
                            offenders.append(f"{path.name}:{node.lineno} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if module == "vibe" or module.startswith("vibe."):
                        offenders.append(f"{path.name}:{node.lineno} imports from {module}")
        self.assertEqual(offenders, [])

    def test_no_bin_module_loads_the_entrypoint_by_path(self):
        offenders = []
        patterns = (
            'SourceFileLoader("vibe"',
            "SourceFileLoader('vibe'",
            'spec_from_loader("vibe"',
            "spec_from_loader('vibe'",
        )
        for path in sorted(BIN.glob("*.py")) + [CLI]:
            text = path.read_text(encoding="utf-8")
            for pattern in patterns:
                if pattern in text:
                    offenders.append(f"{path.name} loads the entrypoint via {pattern}")
        self.assertEqual(offenders, [])


class ImportGraphTest(unittest.TestCase):
    """R1: the core and the four modules form an acyclic import graph."""

    def test_import_graph_is_acyclic_and_does_not_import_the_entrypoint(self):
        for name, path in CORE_MODULES.items():
            self.assertTrue(path.is_file(), f"{path} fehlt")
        graph = {name: set() for name in CORE_MODULES}
        for name, path in CORE_MODULES.items():
            for node in ast.walk(parse(path)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name in CORE_MODULES:
                            graph[name].add(alias.name)
                        if alias.name == "vibe":
                            self.fail(f"{path.name} imports the entrypoint")
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if module in CORE_MODULES:
                        graph[name].add(module)
                    if module == "vibe":
                        self.fail(f"{path.name} imports the entrypoint")

        visiting = set()
        visited = set()

        def visit(node, stack):
            if node in visiting:
                cycle = " -> ".join(stack + [node])
                self.fail(f"Import cycle: {cycle}")
            if node in visited:
                return
            visiting.add(node)
            for child in sorted(graph[node]):
                visit(child, stack + [node])
            visiting.remove(node)
            visited.add(node)

        for node in sorted(graph):
            visit(node, [])


class TmuxAliasTest(unittest.TestCase):
    """R8: the alias is not cloned into a second function object."""

    def test_tmux_has_is_the_same_object_as_tmux_has_session(self):
        with loaded_entrypoint() as module:
            self.assertIs(module.tmux_has, module.tmux_has_session)


class CliSurfaceTest(unittest.TestCase):
    """R1: all commands and the documented ``vibe.<name>`` surface survive."""

    def test_all_dispatch_commands_are_reachable(self):
        targets = cli_dispatch_targets()
        self.assertEqual(len(targets), 41, f"expected 41 commands, got {sorted(targets)}")
        with loaded_entrypoint() as module:
            missing = []
            for command, target in sorted(targets.items()):
                if not callable(getattr(module, target, None)):
                    missing.append(f"{command} -> {target}")
            self.assertEqual(missing, [])

    def test_documented_surface_names_are_reachable(self):
        with loaded_entrypoint() as module:
            for name in (
                "run",
                "ppath",
                "project_map",
                "write_dirs",
                "cmd_run",
                "main",
            ):
                self.assertTrue(callable(getattr(module, name, None)), name)
            self.assertTrue(hasattr(module, "PATHS"), "PATHS")


class CoreImportSideEffectTest(unittest.TestCase):
    """GH-153/GH-171: importing the core stays free of side effects."""

    def test_importing_the_core_starts_no_process_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "vibe"
            workspace.mkdir()
            home = root / "home"
            with (
                env_support.isolated_process_environment(
                    VIBE=str(workspace),
                    HOME=str(home),
                    VIBE_NO_CONTAINER="1",
                ),
                mock.patch("subprocess.Popen") as popen,
                mock.patch("subprocess.run") as run,
                mock.patch("os.execvp") as execvp,
            ):
                module = load_module(CORE, "vibe_core_import_side_effect")

            self.assertTrue(callable(getattr(module, "get_paths", None)))
            popen.assert_not_called()
            run.assert_not_called()
            execvp.assert_not_called()
            self.assertFalse((workspace / "_logs").exists())
            self.assertFalse((workspace / "_toolchain").exists())
            self.assertFalse(home.exists())


class EntrypointLaunchContractTest(unittest.TestCase):
    """``bin/vibe`` is launched through the kernel, not a shell.

    Without a Python shebang the kernel refuses the file and the calling
    shell falls back to interpreting its Python source as shell code. This
    pins the executable launcher contract that the GH-171 split of
    ``bin/vibe`` dropped: shebang, execute bit, git mode, and a real launch.
    """

    def test_entrypoint_starts_with_python_shebang(self):
        first_line = CLI.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(
            first_line,
            "#!/usr/bin/env python3",
            "bin/vibe must begin with a Python shebang so the kernel does not "
            f"fall back to a shell interpreter; got {first_line!r}",
        )

    def test_entrypoint_is_executable_in_the_working_tree(self):
        self.assertTrue(CLI.is_file(), f"{CLI} fehlt")
        self.assertTrue(
            os.access(CLI, os.X_OK),
            "bin/vibe is not executable in the working tree; direct execution "
            "fails with EACCES instead of using the Python shebang",
        )

    def test_entrypoint_is_recorded_as_executable_in_the_git_index(self):
        git = shutil.which("git")
        if git is None:
            self.skipTest("git is not available")
        result = subprocess.run(
            [git, "-C", str(REPO), "ls-files", "-s", "--", "bin/vibe"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not result.stdout.strip():
            self.skipTest("git metadata for bin/vibe is not available")
        mode = result.stdout.split(None, 1)[0]
        self.assertEqual(
            mode,
            "100755",
            f"bin/vibe must be committed as executable (100755), got {mode}",
        )

    def test_entrypoint_runs_a_standard_command_without_shell_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = root / "vibe"
            xdg = root / "xdg"
            env = env_support.isolated_environ(
                HOME=str(home),
                VIBE=str(workspace),
                VIBE_PROFILE="prod",
                VIBE_NO_CONTAINER="1",
                XDG_CONFIG_HOME=str(xdg),
                XDG_DATA_HOME=str(root / "data"),
                XDG_STATE_HOME=str(root / "state"),
                XDG_CACHE_HOME=str(root / "cache"),
                PYTHONDONTWRITEBYTECODE="1",
            )
            result = subprocess.run(
                [str(CLI), "paths", "--json"],
                capture_output=True,
                text=True,
                cwd=str(root),
                env=env,
                timeout=60,
            )
        self.assertEqual(
            result.returncode,
            0,
            "bin/vibe did not start; a shell fallback reports a syntax error "
            f"and a missing execute bit reports EACCES.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertNotIn("syntax error", result.stderr.lower())
        paths = json.loads(result.stdout)
        self.assertEqual(paths["workspace"], str(workspace))
        self.assertEqual(paths["source"], str(REPO))


if __name__ == "__main__":
    unittest.main()
