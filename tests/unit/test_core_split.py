"""Architecture contract: no ``vibe_core`` facade remains.

CORE-001 split the former god module ``vibe_core`` into focused domain
modules and kept ``vibe_core`` as a thin re-exporting facade so the existing
``from vibe.vibe_core import ...`` surface kept working. GH-235 removes that
facade: every caller imports from the owning domain module, the ``__all__``
list and the private re-exports disappear, and ``src/vibe/vibe_core.py`` is
gone.

GH-236 removes the remaining pre-package-layout compatibility shims:
``vibe_gates`` and ``vibe_ui_config`` ship with the package and are imported
normally (no ``try/except ImportError`` and no ``None``/truthiness guard),
``vibe_gates.read_env`` is gone in favour of ``vibe_storage.read_env_file``,
and ``V1_PERMS`` stays because the v1→v2 agent permission migration still
supports those presets.

The checks are structural: module sources are read as text/AST, and the domain
modules are imported only to compare object identity and reachability.
Importing the package must stay side-effect free (pinned by
``test_architecture_refactor``); the import graph acyclic check also lives
there and is not duplicated here.
"""

import ast
import importlib
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

CORE = PKG / "vibe_core.py"

# Modules that were guarded as optional before the package layout and are now
# always installed. The tuple holds module names only; the removed
# ``vibe_gates.read_env`` alias is covered by a separate test.
ALWAYS_INSTALLED = ("vibe_gates", "vibe_ui_config")

# Each domain module must define (not merely import) its representative entry
# points. The list is a sample of the documented surface, not an exhaustive
# inventory.
DOMAIN_ENTRY_POINTS = {
    "vibe_git": (
        "run",
        "git_run",
        "git_info",
        "checkout_from_github",
        "pending_changes",
        "changed_file",
    ),
    "vibe_projects": (
        "project_map",
        "ppath",
        "write_dirs",
        "types",
        "set_env_values",
        "copy_tree",
        "safe",
    ),
    "vibe_github": (
        "github_env_path",
        "github_status",
        "github_branches",
        "github_link",
        "github_unlink",
        "github_pr",
    ),
    "vibe_agent_rules": (
        "agent_fields",
        "agent_task_policy",
        "permission_block",
        "agent_validate",
    ),
    "vibe_agents": (
        "agent_write",
        "agent_read",
        "agents_all",
        "profiles_load",
        "profile_apply",
        "default_agent",
    ),
    "vibe_models": (
        "models_list",
        "models_refresh",
        "models_refresh_if_due",
        "models_start_refresh_scheduler",
        "models_info",
    ),
    "vibe_costs": (
        "costs_project",
        "costs_overview",
        "package_catalog",
        "costs_set_prices",
    ),
}

# Former facade names -> the domain module that owns the object. This is the
# spot check that callers can still reach the documented surface directly.
DOCUMENTED_DOMAIN_SURFACE = {
    "vibe_git": ("run",),
    "vibe_projects": ("ppath", "project_map", "write_dirs"),
    "vibe_agents": ("agent_write",),
    "vibe_models": ("models_list",),
    "vibe_costs": ("costs_project",),
    "vibe_github": ("github_status",),
}


def module_functions(path):
    """Names of functions defined directly at module scope."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def module_classes(path):
    """Names of classes defined directly at module scope."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name for node in tree.body if isinstance(node, ast.ClassDef)
    }


def module_assignments(path):
    """Names assigned directly at module scope (not imports)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names.update(
                target.id
                for target in node.targets
                if isinstance(target, ast.Name)
            )
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def source_modules():
    """All Python modules that belong to the shipped package."""
    return sorted(SRC.rglob("*.py"))


def repo_python_sources():
    """Python sources the acceptance criterion scans: ``src``, ``bin``, ``tests``."""
    files = list(SRC.rglob("*.py")) + list((REPO / "tests").rglob("*.py"))
    # ``bin/vibe`` is a Python launcher without the ``.py`` suffix.
    files.extend(
        path
        for path in (REPO / "bin").iterdir()
        if path.suffix == ".py" or path.name == "vibe"
    )
    return sorted(set(files))


def imported_module_names(node):
    """Short module names bound by a single ``import`` statement.

    Covers package-qualified imports (``import vibe.vibe_gates``,
    ``from vibe.vibe_gates import X``), ``from vibe import vibe_gates`` and
    relative imports inside the package (``from .vibe_gates import X``,
    ``from .vibe import vibe_gates``).
    """
    names = set()
    if isinstance(node, ast.Import):
        for alias in node.names:
            parts = alias.name.split(".")
            names.add(parts[-1] if parts[0] == "vibe" else parts[0])
    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        parts = module.split(".")
        if node.level:
            # ``from . import x`` / ``from .x import y``
            if module:
                names.add(parts[0])
            else:
                names.update(alias.name.split(".")[0] for alias in node.names)
        elif module == "vibe":
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif module:
            names.add(parts[0])

        # An always-installed module can also be named as a submodule of the
        # ``vibe`` package (``from vibe.vibe_gates import X``) or as a
        # submodule re-exported by it (``from .vibe import vibe_gates``).
        # Recognise those spellings in addition to the branches above.
        if len(parts) > 1 and parts[0] == "vibe":
            names.add(parts[1])
        elif parts == ["vibe"]:
            names.update(alias.name.split(".")[0] for alias in node.names)
    names.discard("")
    return names


def import_error_handlers(node):
    """Handler types of a ``try`` that catch a missing import."""
    caught = set()
    for handler in node.handlers:
        if handler.type is None:
            caught.add("bare except")
            continue
        types = (
            handler.type.elts
            if isinstance(handler.type, ast.Tuple)
            else [handler.type]
        )
        for error_type in types:
            if isinstance(error_type, ast.Name) and error_type.id in (
                "ImportError",
                "ModuleNotFoundError",
            ):
                caught.add(error_type.id)
    return caught


def guarded_compat_imports(path):
    """``try/except ImportError`` blocks that guard an always-installed module."""
    offenders = []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or not import_error_handlers(node):
            continue
        for statement in node.body:
            for inner in ast.walk(statement):
                if not isinstance(inner, (ast.Import, ast.ImportFrom)):
                    continue
                guarded = imported_module_names(inner) & set(ALWAYS_INSTALLED)
                if guarded:
                    offenders.append(
                        f"{path.relative_to(REPO)}:{inner.lineno} guards "
                        + ", ".join(sorted(guarded))
                    )
    return offenders


def compat_truthiness_check(expression, names):
    """Module name tested bare or against ``None``; otherwise ``None``."""
    if isinstance(expression, ast.Name):
        return expression.id if expression.id in names else None
    if isinstance(expression, ast.UnaryOp) and isinstance(expression.op, ast.Not):
        return compat_truthiness_check(expression.operand, names)
    if isinstance(expression, ast.BoolOp):
        for value in expression.values:
            hit = compat_truthiness_check(value, names)
            if hit:
                return hit
        return None
    if isinstance(expression, ast.Compare):
        operands = [expression.left] + list(expression.comparators)
        for index, operator in enumerate(expression.ops):
            if not isinstance(operator, (ast.Is, ast.IsNot, ast.Eq, ast.NotEq)):
                continue
            left, right = operands[index], operands[index + 1]
            if (
                isinstance(left, ast.Name)
                and left.id in names
                and isinstance(right, ast.Constant)
                and right.value is None
            ):
                return left.id
            if (
                isinstance(right, ast.Name)
                and right.id in names
                and isinstance(left, ast.Constant)
                and left.value is None
            ):
                return right.id
    return None


def compat_none_or_truthiness_checks(path):
    """Places where an always-installed module is treated as optional."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders = []
    reported = set()

    def report(node, name):
        if node.lineno in reported:
            return
        reported.add(node.lineno)
        offenders.append(f"{path.relative_to(REPO)}:{node.lineno} checks {name}")

    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Assert)):
            hit = compat_truthiness_check(node.test, ALWAYS_INSTALLED)
            if hit:
                report(node, hit)
        elif isinstance(node, (ast.BoolOp, ast.UnaryOp)):
            # ``x = vibe_gates or {}`` / ``return not vibe_ui_config`` outside
            # an ``if`` test still treats the module as optional.
            hit = compat_truthiness_check(node, ALWAYS_INSTALLED)
            if hit:
                report(node, hit)
    return offenders


def core_imports(path):
    """Lines that import the deleted ``vibe_core`` module.

    Covers package-qualified imports, ``from vibe import vibe_core``, the
    legacy bare sibling import, and relative imports inside the package.
    """
    offenders = []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ("vibe_core", "vibe.vibe_core") or alias.name.startswith(
                    "vibe.vibe_core."
                ):
                    offenders.append(
                        f"{path.relative_to(REPO)}:{node.lineno} imports {alias.name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names = {alias.name for alias in node.names}
            if node.level == 0:
                target = module in ("vibe_core",) or module.startswith("vibe.vibe_core")
                from_package = module == "vibe" and "vibe_core" in names
            else:
                target = module in ("vibe_core",) or module.startswith("vibe_core.")
                from_package = not module and "vibe_core" in names
            if target or from_package:
                offenders.append(
                    f"{path.relative_to(REPO)}:{node.lineno} "
                    f"from {'.' * node.level}{module} import "
                    + ", ".join(sorted(names))
                )
    return offenders


def private_all_entries(path):
    """String entries of a module-level ``__all__`` that start with ``_``."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(
            isinstance(target, ast.Name) and target.id == "__all__"
            for target in node.targets
        ):
            continue
        if not isinstance(node.value, (ast.List, ast.Tuple)):
            return []
        return [
            element.value
            for element in node.value.elts
            if isinstance(element, ast.Constant)
            and isinstance(element.value, str)
            and element.value.startswith("_")
        ]
    return []


def load(name):
    try:
        return importlib.import_module("vibe." + name)
    except Exception as error:  # noqa: BLE001 - reported as a test failure
        raise AssertionError(f"vibe.{name} could not be imported: {error!r}") from error


class DomainModuleLayoutTest(unittest.TestCase):
    def test_domain_modules_exist_and_define_their_entry_points(self):
        missing_files = [
            name for name in DOMAIN_ENTRY_POINTS if not (PKG / f"{name}.py").is_file()
        ]
        self.assertEqual([], missing_files, f"domain modules missing: {missing_files}")

        for name, entry_points in sorted(DOMAIN_ENTRY_POINTS.items()):
            with self.subTest(module=name):
                functions = module_functions(PKG / f"{name}.py")
                missing = [entry for entry in entry_points if entry not in functions]
                self.assertEqual(
                    [],
                    missing,
                    f"{name}.py does not define {missing}",
                )


class FacadeRemovedTest(unittest.TestCase):
    def test_vibe_core_module_is_gone(self):
        self.assertFalse(
            CORE.exists(),
            "src/vibe/vibe_core.py must be deleted; the facade is gone",
        )

    def test_no_module_imports_the_former_core(self):
        offenders = []
        for path in source_modules():
            offenders.extend(core_imports(path))
        self.assertEqual(
            [],
            offenders,
            "modules still import the deleted vibe_core facade:\n"
            + "\n".join(offenders),
        )

    def test_no_module_reexports_private_names(self):
        offenders = []
        for path in source_modules():
            private = private_all_entries(path)
            if private:
                offenders.append(
                    f"{path.relative_to(REPO)}: __all__ exports {private}"
                )
        self.assertEqual(
            [],
            offenders,
            "the facade __all__ and its private re-exports must be gone:\n"
            + "\n".join(offenders),
        )


class FormerFacadeSurfaceTest(unittest.TestCase):
    def test_documented_surface_is_reachable_from_its_domain(self):
        for module_name, names in sorted(DOCUMENTED_DOMAIN_SURFACE.items()):
            domain = load(module_name)
            path = PKG / f"{module_name}.py"
            defined = (
                module_functions(path)
                | module_assignments(path)
                | module_classes(path)
            )
            for name in names:
                with self.subTest(module=module_name, name=name):
                    self.assertTrue(
                        callable(getattr(domain, name, None)),
                        f"{module_name}.{name} is missing or not callable",
                    )
                    self.assertIn(
                        name,
                        defined,
                        f"{module_name}.py does not define {name} itself; "
                        "a pure pass-through is not a completed move",
                    )


class SharedProjectCacheTest(unittest.TestCase):
    def test_project_cache_is_one_shared_mutable_dict(self):
        projects = load("vibe_projects")
        git = load("vibe_git")

        self.assertIn(
            "_pm",
            module_assignments(PKG / "vibe_projects.py"),
            "vibe_projects.py must keep owning the module-level project cache",
        )
        self.assertIsInstance(projects._pm, dict)
        self.assertIs(
            git._pm,
            projects._pm,
            "vibe_git._pm must be the same mutable dict as vibe_projects._pm",
        )


class PrePackageLayoutCompatibilityTest(unittest.TestCase):
    """GH-236: always-installed modules are imported without optional guards."""

    def test_compat_modules_are_imported_normally(self):
        offenders = []
        for path in source_modules():
            offenders.extend(guarded_compat_imports(path))
        self.assertEqual(
            [],
            offenders,
            "vibe_gates/vibe_ui_config ship with the package; imports must not "
            "be wrapped in try/except ImportError:\n" + "\n".join(offenders),
        )

    def test_import_scanner_recognises_package_and_relative_forms(self):
        detected = {
            "import vibe.vibe_gates": "vibe_gates",
            "from vibe import vibe_gates": "vibe_gates",
            "from vibe.vibe_gates import X": "vibe_gates",
            "from . import vibe_gates": "vibe_gates",
            "from .vibe_gates import X": "vibe_gates",
            "from .vibe import vibe_gates": "vibe_gates",
            "from .vibe import vibe_ui_config": "vibe_ui_config",
        }
        for statement, expected in detected.items():
            with self.subTest(statement=statement):
                node = ast.parse(statement).body[0]
                self.assertIn(
                    expected,
                    imported_module_names(node),
                    f"{statement!r} must be attributed to {expected}",
                )

        # Only a real ``vibe`` package component qualifies; a look-alike
        # top-level package must not be mistaken for the shipped module.
        node = ast.parse("from vibex.vibe_gates import X").body[0]
        self.assertNotIn("vibe_gates", imported_module_names(node))

    def test_no_compat_module_is_treated_as_optional(self):
        offenders = []
        for path in repo_python_sources():
            offenders.extend(compat_none_or_truthiness_checks(path))
        self.assertEqual(
            [],
            offenders,
            "vibe_gates/vibe_ui_config are always present; no None or "
            "truthiness guard may remain:\n" + "\n".join(offenders),
        )

    def test_gates_usage_lists_the_installed_defaults(self):
        usage = load("vibe_cli_usage")
        gates = load("vibe_gates")

        source = (PKG / "vibe_cli_usage.py").read_text(encoding="utf-8")
        self.assertNotIn(
            "fehlt in der Installation",
            source,
            "vibe_cli_usage.py still carries the pre-package-layout fallback text",
        )
        self.assertEqual(
            [],
            [key for key in gates.DEFAULTS if key not in usage.GATES_USAGE],
            "GATES_USAGE must be built from vibe_gates.DEFAULTS; missing keys "
            f"in {usage.GATES_USAGE!r}",
        )

        tree = ast.parse(source, filename="vibe_cli_usage.py")
        for node in tree.body:
            if not (
                isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "GATES_USAGE"
                    for target in node.targets
                )
            ):
                continue
            self.assertNotIsInstance(
                node.value,
                ast.IfExp,
                "GATES_USAGE must not fall back to a conditional text",
            )
            self.assertTrue(
                any(
                    isinstance(inner, ast.Attribute)
                    and inner.attr == "DEFAULTS"
                    and isinstance(inner.value, ast.Name)
                    and inner.value.id == "vibe_gates"
                    for inner in ast.walk(node.value)
                ),
                "GATES_USAGE must be composed from vibe_gates.DEFAULTS",
            )
            break
        else:
            self.fail("vibe_cli_usage.py must define GATES_USAGE at module scope")

    def test_gates_module_exposes_no_read_env_alias(self):
        gates = load("vibe_gates")
        self.assertFalse(
            hasattr(gates, "read_env"),
            "vibe_gates.read_env must be gone; callers use "
            "vibe_storage.read_env_file",
        )

    def test_web_reads_the_project_env_through_storage(self):
        tree = ast.parse(
            (PKG / "vibe_web.py").read_text(encoding="utf-8"),
            filename="vibe_web.py",
        )
        forbidden = []
        storage_reads = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            owner = node.func.value
            if not isinstance(owner, ast.Name):
                continue
            if owner.id == "vibe_gates" and node.func.attr == "read_env":
                forbidden.append(node.lineno)
            if owner.id == "vibe_storage" and node.func.attr == "read_env_file":
                storage_reads.append(node.lineno)
        self.assertEqual(
            [],
            forbidden,
            "vibe_web still calls the removed vibe_gates.read_env alias at "
            f"line(s) {forbidden}",
        )
        self.assertTrue(
            storage_reads,
            "vibe_web must read .vibe/project.env through "
            "vibe_storage.read_env_file",
        )

    def test_v1_permission_presets_remain_for_the_migration(self):
        rules = load("vibe_agent_rules")
        self.assertIsInstance(
            getattr(rules, "V1_PERMS", None),
            dict,
            "V1_PERMS must stay while the v1→v2 permission migration is supported",
        )
        self.assertTrue(rules.V1_PERMS, "V1_PERMS must not be empty")
        self.assertIn(
            "V1_PERMS",
            module_assignments(PKG / "vibe_agent_rules.py"),
            "V1_PERMS must be defined at module scope",
        )
        tree = ast.parse(
            (PKG / "vibe_agent_rules.py").read_text(encoding="utf-8"),
            filename="vibe_agent_rules.py",
        )
        consulted = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Name)
            and node.id == "V1_PERMS"
            and isinstance(node.ctx, ast.Load)
        ]
        self.assertTrue(
            consulted,
            "V1_PERMS is defined but the v1 permission migration no longer "
            "consults it",
        )


if __name__ == "__main__":
    unittest.main()
