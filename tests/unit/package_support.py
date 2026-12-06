"""Testhilfen für den früheren ``vibe``-Einstiegs-Namensraum.

``bin/vibe`` ist seit ARCH-001 ein dünner Starter; die Tests laden aber
weiterhin eine CLI-Oberfläche als Modul. Diese Hilfe lädt ``src/vibe/vibe_cli.py``
und bildet den früheren Reexport-Namensraum (Domänenmodule, tmux, Rechte, CLI)
nach. Die Modulidentität bleibt die echte Paketinstanz, damit
``mock.patch.object`` auf ``vibe_cli`` und ``vibe_tmux`` wirkt. Die
``vibe_core``-Fassade gibt es seit GH-235 nicht mehr; ihre verbliebenen
Komfortnamen werden direkt an das zuständige Domänenmodul gebunden.
"""

import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"


def load_cli_surface(path=None, name="vibe_cli_surface"):
    """Lädt eine CLI-Quelldatei und ergänzt den alten Reexport-Namensraum."""
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    given = Path(path) if path is not None else PKG / "vibe_cli.py"
    # ``bin/vibe`` ist nur noch ein Starter; die CLI-Oberfläche liegt im Paket.
    if given.name == "vibe" or given.suffix != ".py":
        given = PKG / "vibe_cli.py"
    loader = importlib.machinery.SourceFileLoader(name, str(given))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)

    from vibe import (
        vibe_agent_rules,
        vibe_agents,
        vibe_cli_usage,
        vibe_costs,
        vibe_git,
        vibe_github,
        vibe_harness,
        vibe_issues,
        vibe_models,
        vibe_packages,
        vibe_paths,
        vibe_permissions,
        vibe_projects,
        vibe_services,
        vibe_storage,
        vibe_teams,
        vibe_tmux,
    )

    # Die frühere Fassade re-exportierte fast alle Domänenfunktionen. Tests, die
    # diese Oberfläche laden, sprechen sie weiterhin über ``self.cli`` an.
    for source in (
        vibe_projects,
        vibe_tmux,
        vibe_permissions,
        vibe_agent_rules,
        vibe_agents,
        vibe_cli_usage,
        vibe_costs,
        vibe_git,
        vibe_github,
        vibe_issues,
        vibe_models,
        vibe_packages,
        vibe_services,
        vibe_teams,
    ):
        for attr, value in vars(source).items():
            if not attr.startswith("__") and not hasattr(module, attr):
                setattr(module, attr, value)
    # Die Fassade band diese beiden Namen an die zuständigen Module; Tests,
    # die die CLI-Oberfläche laden, erwarten sie weiterhin hier.
    module.read_env = vibe_storage.read_env_file
    module.PLATFORM_INSTRUCTIONS = vibe_harness.PLATFORM_INSTRUCTIONS
    module.vibe_paths = vibe_paths
    module.vibe_projects = vibe_projects
    module.vibe_tmux = vibe_tmux
    module.vibe_permissions = vibe_permissions
    # CORE-001: Domänenmodule, deren Zustand oder Bindings Tests gezielt
    # ansprechen (Agentenversion, Modellliste, Git-Ausführung, Kosten).
    module.vibe_agent_rules = vibe_agent_rules
    module.vibe_agents = vibe_agents
    module.vibe_costs = vibe_costs
    module.vibe_git = vibe_git
    module.vibe_models = vibe_models
    module.vibe_cli = module

    # ARCH-002: Die Pfade kommen aus dem gemeinsamen Accessor. Die früheren
    # prozessweiten Caches bleiben privat; hier wird nur der Modulladezustand
    # zurückgesetzt, damit ein neuer Test nicht den vorigen sieht.
    if hasattr(vibe_projects, "_pm"):
        vibe_projects._pm.clear()
    # CORE-001: ``_AGENT_VERSION`` lebt jetzt in vibe_agents; ein Reset über
    # die entfallene Fassade wäre nur eine wertlose Kopie.
    if hasattr(vibe_agents, "_AGENT_VERSION"):
        vibe_agents._AGENT_VERSION = None
    # ARCH-002: Die Pfade werden wie früher beim CLI-Laden festgehalten. Die
    # meisten Test-Loader stellen ihre isolierte Umgebung nach dem Laden
    # wieder her; ohne diese Bindung würde ``current()`` später die
    # Läuferumgebung sehen. Ein späterer Load ersetzt die Bindung, und eine
    # ausdrückliche ``pin_current_paths(testcase, ...)`` stapelt darüber.
    pin_current_paths(None, module)
    return module


def pin_current_paths(testcase, module=None):
    """Bindet ``vibe_paths.current()`` an die Pfade der aktuellen Umgebung.

    Viele Tests laden die CLI unter einer isolierten Umgebung und stellen die
    Umgebung danach wieder her. Produktiver Code löst ``current()`` erst beim
    Aufruf auf; diese Bindung hält die Aufrufe für die Testdauer auf den
    isolierten Pfaden. ``resolve()`` wird direkt verwendet, damit eine bereits
    aktive Bindung die neue Auflösung nicht verfälscht.

    ``testcase=None`` lässt die Bindung bewusst für den Prozess aktiv (der
    nächste Load ersetzt sie); sonst wird sie am Testende zurückgenommen.
    """
    from vibe import vibe_paths

    paths = vibe_paths.resolve(environ=dict(os.environ))
    if module is not None:
        module.test_paths = paths
    patcher = mock.patch.object(
        vibe_paths,
        "current",
        side_effect=lambda: module.test_paths if module is not None else paths,
    )
    patcher.start()
    if testcase is None:
        return paths
    if isinstance(testcase, type):
        testcase.addClassCleanup(patcher.stop)
    else:
        testcase.addCleanup(patcher.stop)
    return paths
