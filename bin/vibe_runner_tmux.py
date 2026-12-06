#!/usr/bin/env python3
"""Small tmux/run-context helpers for the package runner (GH-150).

The runner itself never invokes tmux: ``bin/vibe`` owns tmux sessions.  This
module only provides the pure helpers the runner needs to derive the session
label that is recorded in the run registry, plus a small amount of tmux
detection used when a run is started directly from a shell.
"""

import os
import re

_SESSION_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def default_session_name(name):
    """Return the conventional run session name for a project key."""
    return "vibe-" + str(name)


def sanitize_session_key(value):
    """Reduce a free-form label to the character class used for sessions."""
    return _SESSION_SAFE.sub("_", str(value or ""))


def current_tmux_session(env=None):
    """Return the surrounding tmux session label when one is exported.

    ``bin/vibe`` starts package runs inside a tmux session and exports the
    session name as ``VIBE_SESSION``.  A direct run outside tmux has no
    surrounding session and therefore no label to reuse.
    """
    values = os.environ if env is None else env
    if not values.get("TMUX"):
        return ""
    return str(values.get("VIBE_SESSION", "") or "")


def in_tmux(env=None):
    """Whether the current process was started inside a tmux client."""
    values = os.environ if env is None else env
    return bool(values.get("TMUX"))


def run_session(name, explicit=None, env=None):
    """Session label for a run: explicit hint, surrounding tmux, else default."""
    values = os.environ if env is None else env
    value = str(explicit or values.get("VIBE_SESSION", "") or "")
    if value:
        return value
    value = current_tmux_session(values)
    if value:
        return value
    return default_session_name(name)
