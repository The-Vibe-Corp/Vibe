"""CORE-107: no internal work-package IDs in the audited core sites.

CORE-107 originally targeted ``vibe_core.py``. GH-235 deleted that module, and
the audited comment/docstring sites live on in its successor modules. Two
checks encode the ticket's acceptance criteria:

* ``ruff format --check src/vibe`` reports no finding.
* The audited successor sites carry no internal work-package ID
  (``AP<n>``, ``F<n><n>``, ``GH-<n>``).

The ID scan is deliberately limited to the audited sites. The repository still
contains many AP/F/GH identifiers that belong to other audit findings, so a
tree-wide scan would be wrong here.

Call: ``python3 -m unittest tests.unit.test_core_cleanup -v``
"""

import ast
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PKG = REPO / "src" / "vibe"

INTERNE_KENNUNG = re.compile(r"AP\d+|F\d{2}|GH-\d+")

# Audited sites and where their successors live. The old shim comments from
# audit lines 287/293 were already removed by GH-236 and are not reasserted.
AUDITIERTE_STELLEN = (
    ("vibe_cli_usage.USAGE", "vibe_cli_usage.py", "constant", "USAGE"),
    (
        "vibe_services.dashboard_health docstring",
        "vibe_services.py",
        "docstring",
        "dashboard_health",
    ),
    ("vibe_services.server_health", "vibe_services.py", "function", "server_health"),
    ("vibe_cli.print_gates_status docstring", "vibe_cli.py", "docstring", "print_gates_status"),
)


def _function(tree, name):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"audited function {name!r} is missing from its module")


def _constant(tree, name):
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == name:
                return node
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return node
    raise AssertionError(f"audited constant {name!r} is missing from its module")


def _docstring_node(node):
    if not node.body:
        raise AssertionError(f"{node.name!r} has no body")
    first = node.body[0]
    if not (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        raise AssertionError(f"{node.name!r} has no docstring")
    return first.value


def _audited_node(tree, kind, name):
    if kind == "constant":
        return _constant(tree, name).value
    if kind == "docstring":
        return _docstring_node(_function(tree, name))
    return _function(tree, name)


class CoreSitesCleanTest(unittest.TestCase):
    """Acceptance: the audited sites carry no internal work-package ID."""

    def test_audited_core_sites_contain_no_internal_ids(self):
        offenders = []
        for label, filename, kind, name in AUDITIERTE_STELLEN:
            with self.subTest(site=label):
                path = PKG / filename
                source = path.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(path))
                node = _audited_node(tree, kind, name)
                segment = ast.get_source_segment(source, node)
                self.assertIsNotNone(
                    segment, f"{label}: could not extract the audited source segment"
                )
                for match in INTERNE_KENNUNG.finditer(segment):
                    line = node.lineno + segment[: match.start()].count("\n")
                    offenders.append(
                        f"{path.relative_to(REPO)}:{line} [{label}]: {match.group(0)}"
                    )
        self.assertEqual(
            [],
            offenders,
            "internal work-package IDs remain in the audited core sites:\n"
            + "\n".join(offenders),
        )


class SourceFormattingTest(unittest.TestCase):
    """Acceptance: ``ruff format --check`` reports no finding for src/vibe."""

    def test_ruff_format_check_reports_no_finding(self):
        ruff = shutil.which("ruff")
        if ruff is None:
            raise unittest.SkipTest("ruff is not installed; format check skipped")

        run = subprocess.run(
            [ruff, "format", "--check", "src/vibe"],
            cwd=str(REPO),
            capture_output=True,
            text=True,
            timeout=120,
        )
        summary = (run.stdout.strip().splitlines() or run.stderr.strip().splitlines())[-1:]
        summary_text = summary[0] if summary else "<no output>"
        self.assertEqual(
            0,
            run.returncode,
            "ruff format --check src/vibe found unformatted files "
            f"(rc={run.returncode}): {summary_text}",
        )


if __name__ == "__main__":
    unittest.main()
