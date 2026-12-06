"""Architecture contract for the ``src/vibe`` package (ARCH-001).

GH-152 split ``bin/vibe`` into four modules that were bound to the
entrypoint's globals at runtime by ``_bind_runtime``. GH-171 replaced that
mechanism with a real importable core. ARCH-001 moves those modules into the
importable ``src/vibe`` package while keeping the established behavior:

* no ``_bind_runtime`` helper and no ``types.FunctionType`` cloning,
* package modules do not load the ``bin`` launcher themselves,
* the import graph between the package modules is acyclic,
* the ``tmux_has`` alias is the same object as ``tmux_has_session``,
* all dispatch commands and the documented ``vibe.<name>`` surface stay
  reachable through the package,
* importing the core performs no process or filesystem work,
* ``bin/vibe`` still launches through the kernel and reports the repository as
  its source.

The tests are structural: they read the sources as text/AST and load the
package modules only to inspect their public surface. They do not change
production code.
"""

import ast
import contextlib
import importlib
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
SRC = REPO / "src"
PACKAGE = SRC / "vibe"
CLI = BIN / "vibe"
CLI_DISPATCH = PACKAGE / "vibe_cli.py"

# Same table parsing as tests/unit/test_baseline_inventory.py: the dispatch
# table lives in src/vibe/vibe_cli.py between ``table = {`` and ``table[c]()``.
COMMAND_RE = re.compile(r'"([a-z]+)":\s*lambda:')
TARGET_RE = re.compile(r"\b(cmd_[A-Za-z0-9_]+|github_cli)\s*\(")


def parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def load_package_module(name, fresh=False):
    """Imports ``vibe.<name>`` from the working tree.

    ``src`` is added to ``sys.path`` so the package resolves to the checkout
    under test, never to an installed copy. ``fresh`` re-executes the module
    top level, which lets the side-effect test observe a real import.
    """
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    full_name = f"vibe.{name}"
    if fresh:
        if full_name in sys.modules:
            return importlib.reload(sys.modules[full_name])
        # Importing reloads nothing yet; fall through to a regular import.
    return importlib.import_module(full_name)


@contextlib.contextmanager
def isolated_package_import(*names, fresh=False):
    """Loads package modules inside a temporary workspace and HOME."""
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
            yield tuple(load_package_module(name, fresh=fresh) for name in names)


def cli_dispatch_targets():
    """Maps every dispatch command to the callable it invokes.

    Reuses the parsing approach of ``test_baseline_inventory``: the table is
    read from ``src/vibe/vibe_cli.py``. The target is the first ``cmd_*`` (or
    ``github_cli``) call in the entry body, which also covers multi-line
    entries such as ``clone`` and ``run``.
    """
    text = CLI_DISPATCH.read_text(encoding="utf-8")
    if "table = {" not in text or "table[c]()" not in text:
        raise AssertionError("CLI table in src/vibe/vibe_cli.py not found")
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
        files = sorted(PACKAGE.glob("*.py"))
        self.assertTrue(files, f"{PACKAGE} enthält keine Module")
        offenders = []
        for path in files:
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


class LauncherIsolationTest(unittest.TestCase):
    """R1: no package module imports or loads the ``bin`` launcher."""

    def test_no_package_module_loads_the_launcher_by_path(self):
        files = sorted(PACKAGE.glob("*.py"))
        self.assertTrue(files, f"{PACKAGE} enthält keine Module")
        offenders = []
        patterns = (
            'SourceFileLoader("vibe"',
            "SourceFileLoader('vibe'",
            'spec_from_loader("vibe"',
            "spec_from_loader('vibe'",
        )
        for path in files:
            text = path.read_text(encoding="utf-8")
            for pattern in patterns:
                if pattern in text:
                    offenders.append(f"{path.name} loads the launcher via {pattern}")
        self.assertEqual(offenders, [])


def package_dependencies(path, module_names):
    """Returns the package modules imported by ``path``.

    Accepts package-qualified imports (``import vibe.x``,
    ``from vibe import x``, ``from vibe.x import y``) and relative imports
    (``from . import x``, ``from .x import y``). Bare sibling imports are
    included so the graph also reflects code that still needs adapting.
    """
    dependencies = set()
    for node in ast.walk(parse(path)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "vibe" and len(parts) > 1:
                    dependencies.add(parts[1])
                elif alias.name in module_names:
                    dependencies.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.module:
                    dependencies.add(node.module.split(".")[0])
                else:
                    for alias in node.names:
                        dependencies.add(alias.name.split(".")[0])
            elif node.module == "vibe":
                for alias in node.names:
                    dependencies.add(alias.name.split(".")[0])
            elif node.module and node.module.startswith("vibe."):
                dependencies.add(node.module.split(".")[1])
            elif node.module in module_names:
                dependencies.add(node.module)
    return dependencies & module_names


class ImportGraphTest(unittest.TestCase):
    """R1: the package modules form an acyclic import graph."""

    def test_import_graph_is_acyclic_and_does_not_import_the_launcher(self):
        paths = {
            path.stem: path for path in sorted(PACKAGE.glob("*.py")) if path.name != "__init__.py"
        }
        self.assertTrue(paths, f"{PACKAGE} enthält keine Module")
        module_names = set(paths)
        graph = {name: package_dependencies(path, module_names) for name, path in paths.items()}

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
        module = load_package_module("vibe_tmux")
        self.assertIs(module.tmux_has, module.tmux_has_session)


class CliSurfaceTest(unittest.TestCase):
    """R1: all commands and the documented ``vibe.<name>`` surface survive."""

    def test_all_dispatch_commands_are_reachable(self):
        targets = cli_dispatch_targets()
        self.assertEqual(len(targets), 42, f"expected 42 commands, got {sorted(targets)}")
        with isolated_package_import("vibe_cli") as (module,):
            missing = []
            for command, target in sorted(targets.items()):
                if not callable(getattr(module, target, None)):
                    missing.append(f"{command} -> {target}")
            self.assertEqual(missing, [])

    def test_documented_surface_names_are_reachable(self):
        with isolated_package_import("vibe_core", "vibe_cli", fresh=True) as (core, cli):
            for name in ("run", "ppath", "project_map", "write_dirs"):
                self.assertTrue(callable(getattr(core, name, None)), name)
            for name in ("cmd_run", "main"):
                self.assertTrue(callable(getattr(cli, name, None)), name)
            self.assertTrue(hasattr(core, "PATHS"), "PATHS")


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
                module = load_package_module("vibe_core", fresh=True)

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
