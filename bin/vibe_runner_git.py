#!/usr/bin/env python3
"""Thin git subprocess wrappers for the package runner (GH-150).

Only argument lists and redirections live here; every decision about what a
result means stays in ``vibe_runner.py``.  Commands always address the target
repository explicitly with ``git -C`` and never use a shell.
"""

import os
import subprocess

# Runner git calls must not execute project hooks or load the user's global
# configuration: a prepared hook or a changed config could otherwise run
# outside the package sandbox during the runner-side merge (AP9-T2).
GIT_HARDENING_ARGS = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")


def _hardened_env():
    environment = dict(os.environ)
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = "/dev/null"
    return environment


def _git_argv(project, args):
    return [
        "git",
        "-C",
        str(project),
        *GIT_HARDENING_ARGS,
        *[str(argument) for argument in args],
    ]


def run_git(project, *args, stdout=None, stderr=None, text=True):
    """Run one git command in ``project`` and return the completed process."""
    return subprocess.run(
        _git_argv(project, args),
        stdout=stdout,
        stderr=stderr,
        text=text,
        env=_hardened_env(),
        check=False,
    )


def _capture(project, args):
    return subprocess.run(
        _git_argv(project, args),
        capture_output=True,
        text=True,
        errors="replace",
        env=_hardened_env(),
        check=False,
    )


def _log_run(project, args, log):
    if log:
        with open(log, "a", encoding="utf-8", errors="replace") as handle:
            return run_git(project, *args, stdout=handle, stderr=subprocess.STDOUT)
    return run_git(project, *args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def rev_parse(project, *args):
    """Return ``git rev-parse`` with captured output."""
    return _capture(project, ("rev-parse", *args))


def short_head(project):
    """Short commit hash of HEAD, or an empty string on failure."""
    result = rev_parse(project, "--short", "HEAD")
    if result.returncode != 0:
        return ""
    return result.stdout.rstrip("\n")


def symbolic_ref_short(project):
    """Current branch name (``symbolic-ref --short HEAD``), or empty."""
    result = _capture(project, ("symbolic-ref", "--quiet", "--short", "HEAD"))
    if result.returncode != 0:
        return ""
    return result.stdout.rstrip("\n")


def worktree_add(project, branch, path, base, log=None):
    """Create a worktree on a new branch; return success."""
    return (
        _log_run(
            project,
            ("worktree", "add", "--quiet", "-b", branch, path, base),
            log,
        ).returncode
        == 0
    )


def worktree_list_porcelain(project, log=None):
    """Porcelain worktree listing, or an empty string on failure."""
    if log:
        with open(log, "a", encoding="utf-8", errors="replace") as handle:
            result = run_git(
                project,
                "worktree",
                "list",
                "--porcelain",
                stdout=subprocess.PIPE,
                stderr=handle,
            )
    else:
        result = _capture(project, ("worktree", "list", "--porcelain"))
    if result.returncode != 0:
        return ""
    return result.stdout or ""


def worktree_prune(project, log=None):
    """Prune stale worktree metadata; failures are ignored."""
    _log_run(project, ("worktree", "prune"), log)


def worktree_remove(project, path, force=False, log=None):
    """Remove a worktree; return success."""
    arguments = ["worktree", "remove"]
    if force:
        arguments.append("--force")
    arguments.append(path)
    return _log_run(project, tuple(arguments), log).returncode == 0


def diff_name_only(project, *args, log=None):
    """``git diff --name-only`` output, or an empty string on failure."""
    if log:
        with open(log, "a", encoding="utf-8", errors="replace") as handle:
            result = run_git(
                project,
                "diff",
                "--name-only",
                *args,
                stdout=subprocess.PIPE,
                stderr=handle,
            )
    else:
        result = _capture(project, ("diff", "--name-only", *args))
    if result.returncode != 0:
        return ""
    return (result.stdout or "").rstrip("\n")


def checkout_head_file(project, path, log=None):
    """Discard a dirty tracked file to HEAD; return success."""
    return _log_run(project, ("checkout", "-q", "HEAD", "--", path), log).returncode == 0


def merge_ff_only(project, branch, log=None):
    """Fast-forward merge of ``branch``; return success."""
    return _log_run(project, ("merge", "--ff-only", branch), log).returncode == 0


def status_porcelain(project):
    """Porcelain status output, or an empty string on failure."""
    result = _capture(project, ("status", "--porcelain"))
    if result.returncode != 0:
        return ""
    return (result.stdout or "").rstrip("\n")


def branch_exists(project, branch):
    """Whether ``refs/heads/<branch>`` exists."""
    result = _capture(project, ("rev-parse", "--verify", "--quiet", "refs/heads/" + branch))
    return result.returncode == 0
