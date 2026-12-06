"""Architecture contract: no ``vibe_core`` facade remains.

CORE-001 split the former god module ``vibe_core`` into focused domain
modules and kept ``vibe_core`` as a thin re-exporting facade so the existing
``from vibe.vibe_core import ...`` surface kept working. GH-235 removes that
facade: every caller imports from the owning domain module, the ``__all__``
list and the private re-exports disappear, and ``src/vibe/vibe_core.py`` is
gone.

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


if __name__ == "__main__":
    unittest.main()
