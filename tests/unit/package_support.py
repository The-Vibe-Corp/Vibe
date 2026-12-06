"""Testhilfen für den früheren ``vibe``-Einstiegs-Namensraum.

``bin/vibe`` ist seit ARCH-001 ein dünner Starter; die Tests laden aber
weiterhin eine CLI-Oberfläche als Modul. Diese Hilfe lädt ``src/vibe/vibe_cli.py``
und bildet den früheren Reexport-Namensraum (Kern, Projekte, tmux, Rechte,
CLI) nach. Die Modulidentität bleibt die echte Paketinstanz, damit
``mock.patch.object`` auf ``vibe_core``, ``vibe_cli`` und ``vibe_tmux`` wirkt.
"""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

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

    from vibe import vibe_core, vibe_permissions, vibe_projects, vibe_tmux

    for source in (vibe_core, vibe_projects, vibe_tmux, vibe_permissions):
        for attr, value in vars(source).items():
            if not attr.startswith("__") and not hasattr(module, attr):
                setattr(module, attr, value)
    module.vibe_core = vibe_core
    module.vibe_projects = vibe_projects
    module.vibe_tmux = vibe_tmux
    module.vibe_permissions = vibe_permissions
    module.vibe_cli = module

    def _resolve(name):
        # PEP 562 in ``vibe_core``: ``PATHS`` und abgeleitete Namen entstehen
        # erst bei Bedarf. Die CLI-Oberfläche reicht sie deshalb durch, statt
        # sie beim Laden als ``None`` zu kopieren.
        return getattr(vibe_core, name)

    module.__getattr__ = _resolve
    vibe_core.reset()
    for name in vibe_core._PATH_GLOBALS:
        module.__dict__.pop(name, None)
    return module
