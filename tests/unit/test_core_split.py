"""Architecture contract: ``vibe_core`` is a facade over domain modules.

CORE-001 splits the former god module ``vibe_core`` into focused domain
modules and keeps ``vibe_core`` as a thin re-exporting facade so the existing
``from vibe.vibe_core import ...`` surface keeps working.

CORE-104 moves the remaining definitions out of the core: GitHub issues into
``vibe_issues``, health/process/session helpers into ``vibe_services``, CLI
usage text and ``_editor`` into ``vibe_cli_usage``, and the verification
contract into ``vibe_packages``. The facade only re-exports them.

The checks are structural: module sources are read as text/AST, and the facade
is imported only to compare object identity. Importing the package must stay
side-effect free (pinned by ``test_architecture_refactor``); the import graph
acyclic check also lives there and is not duplicated here.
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

# Functions that must no longer be defined in ``vibe_core``.
MOVED_FROM_CORE = (
    "agent_write",
    "costs_project",
    "git_info",
    "project_map",
    "models_list",
    "github_status",
    # CORE-104: GitHub issues, services and CLI helpers.
    "github_issues_sync",
    "github_issues_state",
    "in_container",
    "port_in_use",
    "http_get_json",
    "dashboard_health",
    "server_health",
    "opencode_password_path",
    "ensure_opencode_password",
    "profile_session",
    "ui_session",
    "server_session",
    "_editor",
)

# CORE-104: the only names ``vibe_core`` may still assign at module scope. The
# remaining surface is re-exported through imports, not defined in the core.
CORE_ALLOWED_ASSIGNMENTS = {
    "MANAGED_VAR",
    "PLATFORM_INSTRUCTIONS",
    "read_env",
    "__all__",
    "vibe_gates",
    "vibe_ui_config",
}

# GH-230: rendering moved to the CLI layer and the data helpers to their domain
# modules. ``vibe_core`` must not define these names or call ``print`` anymore.
MOVED_DISPLAY_FUNCTIONS = (
    "_model_detail",
    "_model_sources",
    "_model_value",
    "_gates_show",
    "col",
)

# ``vibe_core`` re-export -> the domain module that owns the object.
FACADE_IDENTITIES = {
    "run": "vibe_git",
    "git_run": "vibe_git",
    "git_info": "vibe_git",
    "ppath": "vibe_projects",
    "project_map": "vibe_projects",
    "write_dirs": "vibe_projects",
    "github_status": "vibe_github",
    "github_env_path": "vibe_github",
    "agent_write": "vibe_agents",
    "profiles_load": "vibe_agents",
    "agent_task_policy": "vibe_agent_rules",
    "models_list": "vibe_models",
    "models_refresh": "vibe_models",
    "costs_project": "vibe_costs",
    "costs_overview": "vibe_costs",
    # CORE-104: moved issue handlers, services, CLI helpers and the verify
    # contract. The issue handlers belong to ``vibe_issues``: it already
    # imports ``vibe_github`` (one-way ``vibe_issues -> vibe_github``), so an
    # import in the other direction would create the cycle the ticket names as
    # a risk. ``vibe_core`` re-exports the handlers from there.
    "github_issues_sync": "vibe_issues",
    "github_issues_state": "vibe_issues",
    "in_container": "vibe_services",
    "port_in_use": "vibe_services",
    "http_get_json": "vibe_services",
    "dashboard_health": "vibe_services",
    "server_health": "vibe_services",
    "opencode_password_path": "vibe_services",
    "ensure_opencode_password": "vibe_services",
    "profile_session": "vibe_services",
    "ui_session": "vibe_services",
    "server_session": "vibe_services",
    "GATES_USAGE": "vibe_cli_usage",
    "UI_PASSWORD_USAGE": "vibe_cli_usage",
    "ASK_DEFAULT_TIMEOUT": "vibe_cli_usage",
    "ASK_AUTONOMOUS_HINT": "vibe_cli_usage",
    "_editor": "vibe_cli_usage",
    "VERIFY_MODES": "vibe_packages",
    "VerifyConfigError": "vibe_packages",
}

MAX_CORE_LINES = 1200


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


class CoreFacadeSourceTest(unittest.TestCase):
    def test_core_stops_defining_moved_domain_functions(self):
        offenders = sorted(set(MOVED_FROM_CORE) & module_functions(CORE))
        self.assertEqual(
            [],
            offenders,
            "vibe_core still defines moved domain functions: "
            + ", ".join(offenders),
        )

    def test_core_defines_no_functions_or_classes(self):
        self.assertEqual(
            set(),
            module_functions(CORE),
            "vibe_core still defines functions: "
            + ", ".join(sorted(module_functions(CORE))),
        )
        self.assertEqual(
            set(),
            module_classes(CORE),
            "vibe_core still defines classes: "
            + ", ".join(sorted(module_classes(CORE))),
        )

    def test_core_module_assignments_stay_within_the_allowed_names(self):
        offenders = sorted(
            module_assignments(CORE) - CORE_ALLOWED_ASSIGNMENTS
        )
        self.assertEqual(
            [],
            offenders,
            "vibe_core assigns names outside the facade contract: "
            + ", ".join(offenders),
        )

    def test_core_stays_below_the_line_ceiling(self):
        line_count = len(CORE.read_text(encoding="utf-8").splitlines())
        self.assertLess(
            line_count,
            MAX_CORE_LINES,
            f"vibe_core.py has {line_count} lines; the facade ceiling is {MAX_CORE_LINES}",
        )

    def test_core_source_has_no_print_calls(self):
        hits = [
            f"{number}: {line.strip()}"
            for number, line in enumerate(
                CORE.read_text(encoding="utf-8").splitlines(), start=1)
            if "print(" in line
        ]
        self.assertEqual(
            [],
            hits,
            "vibe_core must not write to the console; rendering belongs to "
            "the CLI layer (GH-230)",
        )

    def test_core_no_longer_defines_moved_display_helpers(self):
        offenders = sorted(set(MOVED_DISPLAY_FUNCTIONS) & module_functions(CORE))
        self.assertEqual(
            [],
            offenders,
            "vibe_core still defines moved display helpers: "
            + ", ".join(offenders),
        )

    def test_core_no_longer_defines_the_ansi_table(self):
        self.assertNotIn(
            "C",
            module_assignments(CORE),
            "vibe_core still defines the ANSI table C; it belongs to the "
            "output module (GH-230)",
        )


class FacadeReexportTest(unittest.TestCase):
    def setUp(self):
        self.core = load("vibe_core")

    def test_documented_surface_is_callable(self):
        for name in ("run", "ppath", "project_map", "write_dirs"):
            with self.subTest(name=name):
                self.assertTrue(callable(getattr(self.core, name, None)), name)

    def test_moved_functions_are_the_same_objects_as_in_their_domain(self):
        for attribute, module_name in sorted(FACADE_IDENTITIES.items()):
            with self.subTest(attribute=attribute):
                domain = load(module_name)
                self.assertTrue(
                    hasattr(domain, attribute),
                    f"{module_name}.{attribute} missing",
                )
                self.assertTrue(
                    hasattr(self.core, attribute),
                    f"vibe_core.{attribute} missing from the facade",
                )
                self.assertIs(
                    getattr(self.core, attribute),
                    getattr(domain, attribute),
                    f"vibe_core.{attribute} is not {module_name}.{attribute}",
                )

    def test_moved_objects_are_defined_by_their_domain_module(self):
        """A re-export chain must end in the domain that defines the object."""
        for attribute, module_name in sorted(FACADE_IDENTITIES.items()):
            with self.subTest(attribute=attribute, module=module_name):
                path = PKG / f"{module_name}.py"
                self.assertTrue(
                    path.is_file(),
                    f"{module_name}.py fehlt; {attribute} muss dort definiert sein",
                )
                defined = (
                    module_functions(path)
                    | module_assignments(path)
                    | module_classes(path)
                )
                self.assertIn(
                    attribute,
                    defined,
                    f"{module_name}.py does not define {attribute} itself; "
                    "a pure pass-through is not a completed move",
                )

    def test_project_cache_is_the_same_mutable_dict(self):
        projects = load("vibe_projects")
        self.assertIs(
            self.core._pm,
            projects._pm,
            "vibe_core._pm must alias vibe_projects._pm",
        )


if __name__ == "__main__":
    unittest.main()
