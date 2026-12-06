#!/usr/bin/env python3
"""vibe-web — thin launcher for the ``vibe.vibe_web`` package module."""

import os
import sys


def _root():
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def main():
    source = os.path.join(_root(), "src")
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = source + (os.pathsep + existing if existing else "")
    os.execvpe(
        sys.executable,
        [sys.executable, "-m", "vibe.vibe_web", *sys.argv[1:]],
        env,
    )


if __name__ == "__main__":
    main()
