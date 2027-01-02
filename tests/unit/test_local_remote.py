"""Lokaler Git-Remote (GH-161): Datenwurzel, Bare-Repo und Adaptor.

Aufruf: python3 -m unittest tests.unit.test_local_remote -v

Die Tests arbeiten mit echten temporären Git-Repositories und einer
isolierten Umgebung. Es gibt keine Netz-, Modell- oder Produktionszugriffe;
``origin`` zeigt immer auf ein lokales Bare-Repo im temporären Ordner.
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"


def remote_module():
    """Lädt ``bin/vibe_remote.py``; fehlt es, ist das der erwartete Rotstand."""
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    from vibe import vibe_remote  # noqa: PLC0415

    return vibe_remote


GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def git(cwd, *args, check=True):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_")}
    env.update(GIT_ENV)
    return subprocess.run(
        ["git", *[str(arg) for arg in args]],
        cwd=str(cwd), env=env, check=check,
        capture_output=True, text=True, timeout=60,
    )


def git_out(cwd, *args):
    return git(cwd, *args).stdout.strip()


def make_project(root, name="proj", github=False):
    """Kleines Projekt mit sauberem Integrationsstand; ``.vibe`` ist ignoriert."""
    project = Path(root) / name
    project.mkdir(parents=True)
    git(project, "init", "-q", "-b", "main")
    (project / ".gitignore").write_text(".vibe/\n", encoding="utf-8")
    (project / "README.md").write_text("Inhalt\n", encoding="utf-8")
    (project / ".vibe").mkdir()
    env = "TYPE=generic\n"
    if github:
        env = ('GITHUB_ENABLED="1"\n'
               'GITHUB_REPO="owner/name"\n'
               'GITHUB_BASE="main"\n')
    (project / ".vibe" / "project.env").write_text(env, encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "Ausgangsstand")
    return project


def local_environ(root):
    return {
        "VIBE_DATA": str(Path(root) / "data"),
        "VIBE": str(Path(root) / "vibe"),
        "HOME": str(Path(root) / "home"),
    }


class LocalRemoteCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        # Reproduzierbare Git-Identität für Modul-interne Git-Aufrufe
        # (Merge-Commits), unabhängig von der globalen Konfiguration.
        identity = mock.patch.dict(os.environ, dict(GIT_ENV))
        identity.start()
        self.addCleanup(identity.stop)
        self.root = Path(self.tmp.name)
        self.module = remote_module()
        self.env = local_environ(self.root)
        self.data = Path(self.env["VIBE_DATA"])

    def make_local_project(self, name="proj"):
        project = make_project(self.root, name)
        self.module.prepare_local_remote(project, "main", self.env)
        return project

    def bare_of(self, project):
        bare = self.module.bare_repo_path(project, root=str(self.data))
        self.assertIsNotNone(bare, "Bare-Pfad muss auflösbar sein")
        return bare

    def config_get(self, project, key):
        result = git(project, "config", "--get", key, check=False)
        return result.stdout.strip() if result.returncode == 0 else ""

    def config_get_all(self, project, key):
        result = git(project, "config", "--get-all", key, check=False)
        if result.returncode != 0:
            return []
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def symbolic_ref(self, project, ref):
        result = git(project, "symbolic-ref", ref, check=False)
        return result.stdout.strip() if result.returncode == 0 else ""

    def current_branch(self, project):
        return self.symbolic_ref(project, "HEAD").rsplit("/", 1)[-1]

    def assert_clone_tracking(self, project, base="main"):
        """Klon-äquivalente Verfolgung: Refspec, Fern-Ref, Upstream, origin/HEAD."""
        self.assertEqual(
            "origin", self.config_get(project, "branch." + base + ".remote"))
        self.assertEqual(
            "refs/heads/" + base,
            self.config_get(project, "branch." + base + ".merge"))
        self.assertIn(
            "+refs/heads/*:refs/remotes/origin/*",
            self.config_get_all(project, "remote.origin.fetch"))
        self.assertEqual(
            "refs/remotes/origin/" + base,
            self.symbolic_ref(project, "refs/remotes/origin/HEAD"))
        remote_ref = git(
            project, "rev-parse", "--verify", "--quiet",
            "refs/remotes/origin/" + base, check=False)
        self.assertEqual(
            0, remote_ref.returncode, "refs/remotes/origin/" + base + " fehlt")
        self.assertEqual(
            git_out(project, "rev-parse", base), remote_ref.stdout.strip())

    def remote_commit(self, project, bare, filename, content, message="fern"):
        """Legt einen Commit auf dem Fern-Integrationsstand ab."""
        seed = self.root / "seed"
        if not seed.exists():
            git(self.root, "clone", "-q", str(bare), str(seed))
        git(seed, "fetch", "-q", "origin")
        git(seed, "checkout", "-q", "-B", "main", "origin/main")
        (seed / filename).write_text(content, encoding="utf-8")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", message)
        git(seed, "push", "-q", "origin", "main")
        return git_out(bare, "rev-parse", "main")


class DataRootTest(LocalRemoteCase):
    def test_data_root_prefers_vibe_data(self):
        self.assertEqual(
            self.module.data_root({"VIBE_DATA": "/daten", "VIBE": "/ws"}),
            "/daten",
        )

    def test_data_root_falls_back_to_the_workspace(self):
        self.assertEqual(
            self.module.data_root({"VIBE": "/ws"}), os.path.join("/ws", "_data")
        )

    def test_data_root_is_none_without_a_resolvable_source(self):
        self.assertIsNone(self.module.data_root({}))


class ProjectKeyTest(LocalRemoteCase):
    def test_key_is_stable_and_filesystem_safe(self):
        project = make_project(self.root, "mein projekt")

        first = self.module.project_key(project)
        second = self.module.project_key(project)

        self.assertEqual(first, second)
        self.assertNotIn("/", first)
        self.assertNotIn(" ", first)
        self.assertTrue(first.startswith("mein-projekt-"), first)
        suffix = first.rsplit("-", 1)[-1]
        self.assertGreaterEqual(len(suffix), 8)
        int(suffix, 16)  # hex

    def test_same_basename_in_different_folders_differs(self):
        one = make_project(self.root / "a", "proj")
        two = make_project(self.root / "b", "proj")

        self.assertNotEqual(self.module.project_key(one),
                            self.module.project_key(two))


class BareRepoPathTest(LocalRemoteCase):
    def test_bare_path_is_namespaced_by_project_key(self):
        project = make_project(self.root)
        key = self.module.project_key(project)

        expected = os.path.join(str(self.data), "git", key, key + ".git")
        self.assertEqual(
            self.module.bare_repo_path(project, root=str(self.data)), expected
        )

    def test_bare_path_uses_the_data_root_from_the_environment(self):
        project = make_project(self.root)
        key = self.module.project_key(project)

        with mock.patch.dict(os.environ, {"VIBE_DATA": str(self.data)}, clear=True):
            self.assertEqual(
                self.module.bare_repo_path(project),
                os.path.join(str(self.data), "git", key, key + ".git"),
            )

    def test_bare_path_is_none_without_a_data_root(self):
        project = make_project(self.root)
        with mock.patch.dict(os.environ, {"VIBE_DATA": "", "VIBE": ""}):
            self.assertIsNone(self.module.bare_repo_path(project))


class RemoteModeTest(LocalRemoteCase):
    def test_project_without_origin_is_local(self):
        project = make_project(self.root)

        self.assertEqual(self.module.remote_mode(project, self.env), "local")

    def test_managed_origin_is_local(self):
        project = self.make_local_project()

        self.assertEqual(self.module.remote_mode(project, self.env), "local")

    def test_foreign_origin_stays_foreign(self):
        project = make_project(self.root)
        git(project, "remote", "add", "origin",
            "https://example.invalid/owner/name.git")

        self.assertEqual(self.module.remote_mode(project, self.env), "foreign")

    def test_github_enabled_is_github(self):
        project = make_project(self.root, github=True)

        self.assertEqual(self.module.remote_mode(project, self.env), "github")

    def test_no_data_root_is_skip(self):
        project = make_project(self.root)

        with mock.patch.dict(os.environ, {"VIBE_DATA": "", "VIBE": ""}):
            self.assertEqual(self.module.remote_mode(project, {}), "skip")


class PrepareLocalRemoteTest(LocalRemoteCase):
    def test_bootstrap_creates_and_seeds_a_bare_origin(self):
        project = make_project(self.root)
        head = git_out(project, "rev-parse", "HEAD")

        result = self.module.prepare_local_remote(project, "main", self.env)

        self.assertEqual(result["mode"], "local")
        bare = self.bare_of(project)
        self.assertEqual(result["bare"], bare)
        self.assertTrue(Path(bare).is_dir())
        self.assertEqual(git_out(bare, "rev-parse", "--is-bare-repository"), "true")
        self.assertEqual(git_out(bare, "rev-parse", "main"), head)
        origin = git_out(project, "remote", "get-url", "origin")
        self.assertIn(bare, origin.replace("file://", ""))
        self.assertTrue(str(result.get("message") or "").strip())

    def test_bootstrap_establishes_clone_tracking_for_the_base(self):
        project = make_project(self.root)

        self.module.prepare_local_remote(project, "main", self.env)

        self.assert_clone_tracking(project, "main")

    def test_rerun_restores_missing_clone_tracking(self):
        """Ein vor GH-201 vorbereitetes Projekt gewinnt die Verfolgung beim
        nächsten Lauf: fehlende Refspec, Upstream und origin/HEAD werden
        ergänzt."""
        project = make_project(self.root)
        self.module.prepare_local_remote(project, "main", self.env)
        # Zustand eines vor GH-201 vorbereiteten Projekts nachstellen.
        for key in (
            "branch.main.remote",
            "branch.main.merge",
            "remote.origin.fetch",
        ):
            git(project, "config", "--unset-all", key, check=False)
        git(project, "symbolic-ref", "--delete",
            "refs/remotes/origin/HEAD", check=False)
        self.assertEqual("", self.config_get(project, "branch.main.remote"))
        self.assertEqual([], self.config_get_all(project, "remote.origin.fetch"))
        self.assertEqual(
            "", self.symbolic_ref(project, "refs/remotes/origin/HEAD"))

        self.module.prepare_local_remote(project, "main", self.env)

        self.assert_clone_tracking(project, "main")

    def test_bootstrap_is_idempotent(self):
        project = make_project(self.root)

        self.module.prepare_local_remote(project, "main", self.env)
        second = self.module.prepare_local_remote(project, "main", self.env)

        self.assertEqual(second["mode"], "local")
        self.assertEqual(
            [line for line in git_out(project, "remote").splitlines() if line],
            ["origin"],
        )
        self.assertEqual(self.bare_of(project), second["bare"])
        self.assert_clone_tracking(project, "main")

    def test_missing_bare_is_recreated_and_reseeded(self):
        project = self.make_local_project()
        bare = self.bare_of(project)
        head = git_out(project, "rev-parse", "HEAD")
        shutil.rmtree(bare)

        result = self.module.prepare_local_remote(project, "main", self.env)

        self.assertEqual(result["mode"], "local")
        self.assertTrue(Path(bare).is_dir())
        self.assertEqual(git_out(bare, "rev-parse", "main"), head)

    def test_existing_bare_gets_a_missing_base_branch(self):
        project = self.make_local_project()
        git(project, "branch", "dev", "HEAD")

        self.module.prepare_local_remote(project, "dev", self.env)

        self.assertEqual(
            git_out(self.bare_of(project), "rev-parse", "dev"),
            git_out(project, "rev-parse", "dev"),
        )
        # Die Verfolgung gilt dem angegebenen Basisbranch, nicht dem HEAD.
        self.assert_clone_tracking(project, "dev")

    def test_foreign_origin_is_not_touched(self):
        project = make_project(self.root)
        foreign = "https://example.invalid/owner/name.git"
        git(project, "remote", "add", "origin", foreign)
        fetch_before = self.config_get_all(project, "remote.origin.fetch")

        result = self.module.prepare_local_remote(project, "main", self.env)

        self.assertEqual(result["mode"], "foreign")
        self.assertIsNone(result.get("bare"))
        self.assertEqual(git_out(project, "remote", "get-url", "origin"), foreign)
        message = str(result.get("message") or "")
        self.assertTrue(message.strip())
        self.assertNotIn("fatal", message.lower())
        # Ein fremdes origin bekommt keine Klon-Verfolgung untergeschoben
        # und seine vorhandene Refspec bleibt unverändert.
        self.assertEqual("", self.config_get(project, "branch.main.remote"))
        self.assertEqual(
            fetch_before, self.config_get_all(project, "remote.origin.fetch"))
        self.assertEqual(
            "", self.symbolic_ref(project, "refs/remotes/origin/HEAD"))

    def test_github_project_gets_no_local_bare_repo(self):
        project = make_project(self.root, github=True)
        key = self.module.project_key(project)

        result = self.module.prepare_local_remote(project, "main", self.env)

        self.assertEqual(result["mode"], "github")
        self.assertFalse((self.data / "git" / key).exists())


class LocalCloneTest(LocalRemoteCase):
    """``make_local_clone`` macht aus einem frischen Projekt einen echten
    Klon des verwalteten Bare-Repos; Arbeitsbaum und .vibe bleiben erhalten."""

    def test_make_local_clone_creates_a_real_clone_and_keeps_the_worktree(self):
        project = make_project(self.root)
        head = git_out(project, "rev-parse", "HEAD")

        self.module.make_local_clone(project, "main", self.env)

        bare = self.bare_of(project)
        self.assertTrue(Path(bare).is_dir())
        origin = git_out(project, "remote", "get-url", "origin")
        self.assertEqual(
            os.path.realpath(origin.replace("file://", "")),
            os.path.realpath(bare),
            "origin muss auf das verwaltete Bare-Repo zeigen",
        )
        self.assertEqual(git_out(project, "rev-parse", "HEAD"), head)
        self.assertEqual(self.current_branch(project), "main")
        upstream = git(
            project, "rev-parse", "--abbrev-ref", "--symbolic-full-name",
            "@{upstream}", check=False)
        self.assertEqual(0, upstream.returncode,
                         "Upstream von main fehlt: " + upstream.stderr)
        self.assertEqual("origin/main", upstream.stdout.strip())
        self.assert_clone_tracking(project, "main")
        self.assertEqual(git_out(bare, "rev-parse", "main"), head)
        self.assertEqual(
            (project / "README.md").read_text(encoding="utf-8"), "Inhalt\n")
        self.assertEqual(
            (project / ".vibe" / "project.env").read_text(encoding="utf-8"),
            "TYPE=generic\n",
            "Die unversionierte .vibe-Laufzeitdatei muss den Klon überleben",
        )
        self.assertEqual("", git_out(project, "status", "--porcelain"),
                         "Der Klon darf keine Arbeitsbaumänderung erzeugen")

    def test_make_local_clone_is_safe_to_repeat_and_keeps_later_work(self):
        project = make_project(self.root)
        head = git_out(project, "rev-parse", "HEAD")
        self.module.make_local_clone(project, "main", self.env)
        (project / "notiz.txt").write_text("bleibt\n", encoding="utf-8")
        (project / ".vibe" / "state.json").write_text("{}\n", encoding="utf-8")

        self.module.make_local_clone(project, "main", self.env)

        self.assertEqual(git_out(project, "rev-parse", "HEAD"), head)
        self.assertEqual(
            (project / "notiz.txt").read_text(encoding="utf-8"), "bleibt\n")
        self.assertTrue((project / ".vibe" / "state.json").is_file())
        self.assert_clone_tracking(project, "main")


class ConfigureCloneTrackingTest(LocalRemoteCase):
    """``configure_clone_tracking`` ist der manuelle Weg für bestehende
    Projekte: Klon-Verfolgung ohne .git-Ersatz."""

    def test_configure_tracking_bootstraps_a_project_without_origin(self):
        project = make_project(self.root)
        head = git_out(project, "rev-parse", "HEAD")

        self.module.configure_clone_tracking(project, "main", self.env)

        self.assertTrue(Path(self.bare_of(project)).is_dir())
        self.assert_clone_tracking(project, "main")
        self.assertEqual(git_out(project, "rev-parse", "HEAD"), head)
        self.assertEqual(
            (project / ".vibe" / "project.env").read_text(encoding="utf-8"),
            "TYPE=generic\n",
        )

    def test_configure_tracking_keeps_local_branches_hooks_and_config(self):
        project = self.make_local_project()
        git(project, "branch", "lokal", "HEAD")
        git(project, "config", "--local", "vibe.testwert", "bleibt")
        hook = project / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\n", encoding="utf-8")
        (project / "notiz.txt").write_text("bleibt\n", encoding="utf-8")
        for key in (
            "branch.main.remote",
            "branch.main.merge",
            "remote.origin.fetch",
        ):
            git(project, "config", "--unset-all", key, check=False)
        git(project, "symbolic-ref", "--delete",
            "refs/remotes/origin/HEAD", check=False)

        self.module.configure_clone_tracking(project, "main", self.env)

        self.assert_clone_tracking(project, "main")
        # Kein .git-Ersatz: lokale Branches, Hooks, Konfiguration und
        # unversionierte Arbeit bleiben bestehen.
        self.assertEqual(
            git_out(project, "rev-parse", "lokal"),
            git_out(project, "rev-parse", "main"),
        )
        self.assertTrue(hook.is_file())
        self.assertEqual(self.config_get(project, "vibe.testwert"), "bleibt")
        self.assertEqual(
            (project / "notiz.txt").read_text(encoding="utf-8"), "bleibt\n")

    def test_configure_tracking_refuses_a_foreign_origin(self):
        project = make_project(self.root)
        foreign = "https://example.invalid/owner/name.git"
        git(project, "remote", "add", "origin", foreign)

        with self.assertRaises(ValueError) as refused:
            self.module.configure_clone_tracking(project, "main", self.env)

        message = str(refused.exception)
        self.assertTrue(message.strip())
        self.assertNotIn("fatal", message.lower())
        self.assertTrue("origin" in message.lower() or "fremd" in message.lower(),
                        message)
        self.assertEqual(git_out(project, "remote", "get-url", "origin"), foreign)
        self.assertEqual("", self.config_get(project, "branch.main.remote"))

    def test_configure_tracking_refuses_github_mode(self):
        project = make_project(self.root, github=True)

        with self.assertRaises(ValueError) as refused:
            self.module.configure_clone_tracking(project, "main", self.env)

        self.assertIn("github", str(refused.exception).lower())

    def test_configure_tracking_refuses_without_a_data_root(self):
        project = make_project(self.root)

        with self.assertRaises(ValueError):
            self.module.configure_clone_tracking(project, "main", {})

    def test_configure_tracking_refuses_a_non_repository(self):
        project = self.root / "kein-repo"
        project.mkdir()

        with self.assertRaises(ValueError):
            self.module.configure_clone_tracking(project, "main", self.env)


class CreateBaselineTest(LocalRemoteCase):
    def _project_with_ignored_files(self):
        project = Path(self.root) / "proj"
        project.mkdir()
        git(project, "init", "-q", "-b", "main")
        (project / ".gitignore").write_text(
            ".vibe/\nsecret.txt\n", encoding="utf-8")
        (project / "README.md").write_text("committed\n", encoding="utf-8")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "Ausgangsstand")
        # Laufzeitdateien, die nie in die Baseline gehören:
        (project / ".vibe").mkdir()
        (project / ".vibe" / "project.env").write_text("TYPE=generic\n",
                                                       encoding="utf-8")
        (project / ".vibe" / "_secrets.env").write_text("TOKEN=geheim\n",
                                                        encoding="utf-8")
        (project / "secret.txt").write_text("geheim\n", encoding="utf-8")
        (project / "unversioniert.txt").write_text("neu\n", encoding="utf-8")
        # Arbeitsbaum-Änderung darf die Baseline nicht beeinflussen:
        (project / "README.md").write_text("working tree\n", encoding="utf-8")
        return project

    def test_baseline_is_built_from_the_committed_tree_and_is_writable(self):
        project = self._project_with_ignored_files()
        target = Path(self.root) / "proj-baseline"

        returned = self.module.create_baseline(project, "main", str(target))

        self.assertEqual(returned, str(target))
        self.assertTrue(target.is_dir())
        self.assertEqual((target / "README.md").read_text(encoding="utf-8"),
                         "committed\n")
        self.assertFalse((target / ".git").exists())
        self.assertFalse((target / ".vibe").exists())
        self.assertFalse((target / "secret.txt").exists())
        self.assertFalse((target / "unversioniert.txt").exists())
        # Die Baseline ist ausdrücklich beschreibbar (ephemere Scratch-Kopie).
        probe = target / "baseline-probe.txt"
        probe.write_text("ok\n", encoding="utf-8")
        self.assertEqual(probe.read_text(encoding="utf-8"), "ok\n")

    def test_baseline_refuses_a_target_inside_the_project(self):
        project = self._project_with_ignored_files()
        inside = project / "baseline-inside"

        with self.assertRaises(ValueError):
            self.module.create_baseline(project, "main", str(inside))

        self.assertFalse(inside.exists())

    def test_baseline_excludes_a_tracked_vibe_directory(self):
        project = Path(self.root) / "tracked-vibe"
        project.mkdir()
        git(project, "init", "-q", "-b", "main")
        (project / "README.md").write_text("committed\n", encoding="utf-8")
        (project / ".vibe").mkdir()
        (project / ".vibe" / "secret.txt").write_text("geheim\n",
                                                      encoding="utf-8")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "Ausgangsstand mit .vibe")
        target = Path(self.root) / "tracked-vibe-baseline"

        self.module.create_baseline(project, "main", str(target))

        self.assertTrue(target.is_dir())
        self.assertTrue((target / "README.md").is_file())
        self.assertFalse((target / ".vibe").exists())

    def test_baseline_refuses_an_existing_target_without_deleting_it(self):
        project = self._project_with_ignored_files()
        target = Path(self.root) / "existing-baseline"
        target.mkdir()
        marker = target / "marker.txt"
        marker.write_text("bleibt\n", encoding="utf-8")

        with self.assertRaises(ValueError):
            self.module.create_baseline(project, "main", str(target))

        self.assertTrue(target.is_dir())
        self.assertTrue(marker.is_file())
        self.assertEqual(marker.read_text(encoding="utf-8"), "bleibt\n")

    def test_baseline_refuses_a_symlink_target(self):
        project = self._project_with_ignored_files()
        payload = Path(self.root) / "payload"
        payload.mkdir()
        marker = payload / "marker.txt"
        marker.write_text("bleibt\n", encoding="utf-8")
        target = Path(self.root) / "link-baseline"
        target.symlink_to(payload, target_is_directory=True)

        with self.assertRaises(ValueError):
            self.module.create_baseline(project, "main", str(target))

        self.assertTrue(target.is_symlink())
        self.assertTrue(marker.is_file())
        self.assertEqual(marker.read_text(encoding="utf-8"), "bleibt\n")

    def test_baseline_target_must_end_with_baseline(self):
        project = self._project_with_ignored_files()
        # Bewusst kein "baseline"-Suffix, damit die Regel tatsächlich prüfbar ist.
        target = Path(self.root) / "not-a-baseline-dir"

        with self.assertRaises(ValueError):
            self.module.create_baseline(project, "main", str(target))

        self.assertFalse(target.exists())


class LocalAdaptorCase(LocalRemoteCase):
    def setUp(self):
        super().setUp()
        self.project = self.make_local_project()
        self.bare = self.bare_of(self.project)
        self.adaptor = self.module.adaptor(
            self.project, base="main", environ=self.env)
        self.assertIsInstance(self.adaptor, self.module.LocalAdaptor)
        self.wt = Path(self.root) / "wt"
        git(self.project, "worktree", "add", "-q", "-b", "feature/test/f1",
            str(self.wt), "main")

    def commit(self, path, content, message):
        (self.wt / path).write_text(content, encoding="utf-8")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", message)


class AdaptorFactoryTest(LocalRemoteCase):
    def test_local_project_gets_the_local_adaptor(self):
        project = self.make_local_project()

        result = self.module.adaptor(project, base="main", environ=self.env)

        self.assertIsInstance(result, self.module.LocalAdaptor)
        self.assertIsInstance(result, self.module.RemoteAdaptor)

    def test_github_project_gets_the_github_adaptor(self):
        project = make_project(self.root, github=True)

        result = self.module.adaptor(project, base="main", environ=self.env)

        self.assertIsInstance(result, self.module.GitHubAdaptor)
        self.assertIsInstance(result, self.module.RemoteAdaptor)


class LocalAdaptorMergeTest(LocalAdaptorCase):
    def test_ancestor_base_is_ok_without_a_new_commit(self):
        before = git_out(self.wt, "rev-parse", "HEAD")

        ok, _message, result = self.adaptor.ensure_mergeable(str(self.wt), "main")

        self.assertTrue(ok)
        self.assertFalse(result.get("conflict"))
        self.assertEqual(git_out(self.wt, "rev-parse", "HEAD"), before)

    def test_advanced_base_is_merged_with_a_merge_commit_and_not_pushed(self):
        self.commit("feature.txt", "feature\n", "F1: feature")
        self.remote_commit(self.project, self.bare, "remote.txt", "remote\n")

        ok, _message, result = self.adaptor.ensure_mergeable(str(self.wt), "main")

        self.assertTrue(ok)
        self.assertFalse(result.get("conflict"))
        parents = git_out(self.wt, "rev-list", "--parents", "-n", "1", "HEAD")
        self.assertEqual(len(parents.split()), 3, "Merge-Commit mit zwei Eltern")
        # Der Adaptor pusht nie; der Paketbranch bleibt ausschließlich lokal.
        self.assertNotEqual(
            0,
            git(self.bare, "rev-parse", "--verify", "--quiet",
                "refs/heads/feature/test/f1", check=False).returncode,
        )

    def test_conflict_paths_are_reported(self):
        (self.project / "conflict.txt").write_text("base\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "-m", "base")
        git(self.project, "push", "-q", "origin", "main")
        self.commit("conflict.txt", "branch\n", "F1: branch")
        self.remote_commit(self.project, self.bare, "conflict.txt", "remote\n")

        ok, _message, result = self.adaptor.ensure_mergeable(str(self.wt), "main")

        self.assertFalse(ok)
        self.assertTrue(result.get("conflict"))
        self.assertIn("conflict.txt", result.get("paths") or [])
        git(self.wt, "merge", "--abort", check=False)


class LocalAdaptorDeliveryTest(LocalAdaptorCase):
    def _install_foreign_rewrite(self, key):
        """Leitet den Bare-Pfad über eine ``url.*.<key>``-Umschreibung um.

        Die Umschreibung passt auf ``bare`` ohne den ``.git``-Suffix. Git
        hängt den Rest ``.git`` an das Ersatzziel an; das Ersatzziel ist
        deshalb ``foreign`` ohne ``.git``, sodass der Push tatsächlich im
        fremden Bare-Repo landet.
        """
        foreign = Path(self.root) / "foreign.git"
        git(self.root, "init", "--bare", "-q", "-b", "main", str(foreign))
        prefix = str(self.bare)[:-len(".git")]
        replacement = str(foreign)[:-len(".git")]
        git(self.project, "config", "--local",
            "url." + replacement + "." + key, prefix)
        configured = git_out(
            self.project, "config", "--get-regexp",
            r"^url\..*\.(insteadof|pushinsteadof)$")
        self.assertIn(prefix, configured,
                      "Die Umschreibung wurde nicht wirksam: " + configured)
        self.commit("feature.txt", "feature\n", "F1: feature")
        return foreign

    def _assert_delivery_failed_closed(self, foreign, ok, message):
        self.assertIs(ok, False)
        self.assertNotIn("fatal:", message)
        for target in (self.bare, str(foreign)):
            self.assertNotEqual(
                0,
                git(target, "rev-parse", "--verify", "--quiet",
                    "refs/heads/feature/test/f1", check=False).returncode,
                "Der Paketbranch darf nicht in " + target + " landen",
            )

    def test_url_rewrite_prefix_before_git_suffix_fails_closed(self):
        foreign = self._install_foreign_rewrite("insteadOf")

        ok, message = self.adaptor.push("feature/test/f1")

        self._assert_delivery_failed_closed(foreign, ok, message)

    def test_push_url_rewrite_prefix_before_git_suffix_fails_closed(self):
        foreign = self._install_foreign_rewrite("pushInsteadOf")

        ok, message = self.adaptor.push("feature/test/f1")

        self._assert_delivery_failed_closed(foreign, ok, message)

    def test_push_uploads_the_branch_to_origin(self):
        self.commit("feature.txt", "feature\n", "F1: feature")

        ok, _message = self.adaptor.push("feature/test/f1")

        self.assertTrue(ok)
        self.assertEqual(
            git_out(self.bare, "rev-parse", "feature/test/f1"),
            git_out(self.wt, "rev-parse", "HEAD"),
        )

    def test_push_uses_the_managed_bare_path_not_a_foreign_pushurl(self):
        foreign = Path(self.root) / "foreign.git"
        git(self.root, "init", "--bare", "-q", "-b", "main", str(foreign))
        git(self.project, "remote", "set-url", "--push", "origin", str(foreign))
        self.commit("feature.txt", "feature\n", "F1: feature")

        ok, _message = self.adaptor.push("feature/test/f1")

        self.assertTrue(ok)
        managed = git(self.bare, "rev-parse", "--verify", "--quiet",
                      "refs/heads/feature/test/f1", check=False)
        self.assertEqual(
            0, managed.returncode,
            "Der verwaltete Bare-Remote muss den Paketbranch enthalten",
        )
        self.assertEqual(managed.stdout.strip(),
                         git_out(self.wt, "rev-parse", "HEAD"))
        self.assertNotEqual(
            0,
            git(foreign, "rev-parse", "--verify", "--quiet",
                "refs/heads/feature/test/f1", check=False).returncode,
        )

    def test_local_push_failure_has_no_raw_git_diagnostic(self):
        hook = Path(self.bare) / "hooks" / "pre-receive"
        hook.write_text(
            "#!/bin/sh\n"
            'echo "fatal: rejected by test hook" >&2\n'
            "exit 1\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)
        self.commit("feature.txt", "feature\n", "F1: feature")

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            ok, message = self.adaptor.push("feature/test/f1")

        self.assertFalse(ok)
        self.assertNotIn("fatal:", message)
        self.assertNotIn("remote:", message)
        self.assertIn("Detail", stderr.getvalue())

    def test_open_merge_request_fast_forwards_the_bare_base(self):
        self.commit("feature.txt", "feature\n", "F1: feature")
        tip = git_out(self.wt, "rev-parse", "HEAD")

        ok, _message, _result = self.adaptor.open_merge_request(
            "feature/test/f1", base="main", package_id="F1")

        self.assertTrue(ok)
        self.assertEqual(git_out(self.bare, "rev-parse", "main"), tip)

    def test_open_merge_request_uses_the_managed_bare_path_not_a_foreign_pushurl(
            self):
        foreign = Path(self.root) / "foreign.git"
        git(self.root, "init", "--bare", "-q", "-b", "main", str(foreign))
        git(self.project, "remote", "set-url", "--push", "origin", str(foreign))
        self.commit("feature.txt", "feature\n", "F1: feature")
        tip = git_out(self.wt, "rev-parse", "HEAD")

        ok, _message, _result = self.adaptor.open_merge_request(
            "feature/test/f1", base="main", package_id="F1")

        self.assertTrue(ok)
        self.assertEqual(git_out(self.bare, "rev-parse", "main"), tip)
        self.assertNotEqual(
            0,
            git(foreign, "rev-parse", "--verify", "--quiet",
                "refs/heads/main", check=False).returncode,
        )

    def test_open_merge_request_refuses_a_non_ancestor(self):
        self.commit("feature.txt", "feature\n", "F1: feature")
        remote_tip = self.remote_commit(
            self.project, self.bare, "remote.txt", "remote\n")

        ok, _message, _result = self.adaptor.open_merge_request(
            "feature/test/f1", base="main", package_id="F1")

        self.assertFalse(ok)
        self.assertEqual(git_out(self.bare, "rev-parse", "main"), remote_tip)

    def test_wait_is_a_no_op(self):
        self.assertEqual(self.adaptor.wait(), {"waiting": False})


class LocalAdaptorPullTest(LocalAdaptorCase):
    def _tracked_file(self, name="datei.txt", content="basis\n"):
        path = self.project / name
        path.write_text(content, encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "-m", "Basis " + name)
        git(self.project, "push", "-q", self.bare, "main")
        return path

    def _incoming_change_on_dirty_file(self):
        path = self._tracked_file()
        path.write_text("lokal\n", encoding="utf-8")
        self.remote_commit(self.project, self.bare, "datei.txt", "fern\n")
        return path

    def test_ff_pull_refuses_unstaged_changes_to_an_incoming_file(self):
        path = self._incoming_change_on_dirty_file()
        local_head = git_out(self.project, "rev-parse", "HEAD")

        ok, message = self.adaptor.ff_pull("main")

        self.assertFalse(ok)
        self.assertEqual(path.read_text(encoding="utf-8"), "lokal\n",
                         "Unstaged Änderung darf nicht verworfen werden")
        self.assertEqual(git_out(self.project, "rev-parse", "HEAD"), local_head)
        self.assertIn("datei.txt", message)
        self.assertNotIn("verworfen", message.lower())
        self.assertNotIn("fatal:", message)
        self.assertIn(
            "datei.txt", git_out(self.project, "diff", "--name-only"))

    def test_ff_pull_refuses_staged_changes_to_an_incoming_file(self):
        path = self._tracked_file()
        path.write_text("lokal\n", encoding="utf-8")
        git(self.project, "add", "datei.txt")
        local_head = git_out(self.project, "rev-parse", "HEAD")
        self.remote_commit(self.project, self.bare, "datei.txt", "fern\n")

        ok, message = self.adaptor.ff_pull("main")

        self.assertFalse(ok)
        self.assertEqual(path.read_text(encoding="utf-8"), "lokal\n")
        self.assertEqual(git_out(self.project, "rev-parse", "HEAD"), local_head)
        self.assertIn(
            "datei.txt", git_out(self.project, "diff", "--cached", "--name-only"),
            "Auch die Staging-Änderung muss unangetastet bleiben")
        self.assertIn("datei.txt", message)
        self.assertNotIn("verworfen", message.lower())
        self.assertNotIn("fatal:", message)

    def test_ff_pull_keeps_changes_to_files_outside_the_incoming_base(self):
        path = self._tracked_file()
        path.write_text("lokal\n", encoding="utf-8")
        tip = self.remote_commit(self.project, self.bare, "andere.txt", "fern\n")

        ok, _message = self.adaptor.ff_pull("main")

        self.assertTrue(ok)
        self.assertEqual(git_out(self.project, "rev-parse", "HEAD"), tip)
        self.assertEqual(path.read_text(encoding="utf-8"), "lokal\n",
                         "Unbeteiligte Änderung muss der Fast-Forward behalten")
        self.assertTrue((self.project / "andere.txt").is_file())

    def test_divergent_ff_pull_keeps_dirty_incoming_files(self):
        path = self._tracked_file()
        path.write_text("lokal\n", encoding="utf-8")
        (self.project / "lokal.txt").write_text("lokal\n", encoding="utf-8")
        git(self.project, "add", "lokal.txt")
        git(self.project, "commit", "-q", "-m", "lokal")
        local_head = git_out(self.project, "rev-parse", "HEAD")
        self.remote_commit(self.project, self.bare, "datei.txt", "fern\n")

        ok, message = self.adaptor.ff_pull("main")

        self.assertFalse(ok)
        self.assertEqual(git_out(self.project, "rev-parse", "HEAD"), local_head)
        self.assertEqual(path.read_text(encoding="utf-8"), "lokal\n",
                         "Auch bei gescheitertem Fast-Forward kein Verwerfen")
        self.assertNotIn("verworfen", message.lower())
        self.assertNotIn("fatal:", message)

    def test_ff_pull_updates_the_integration_checkout(self):
        tip = self.remote_commit(
            self.project, self.bare, "remote.txt", "remote\n")

        ok, _message = self.adaptor.ff_pull("main")

        self.assertTrue(ok)
        self.assertEqual(git_out(self.project, "rev-parse", "HEAD"), tip)

    def test_ff_pull_refuses_divergence_without_a_merge_commit(self):
        (self.project / "lokal.txt").write_text("lokal\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "-m", "lokal")
        local_head = git_out(self.project, "rev-parse", "HEAD")
        self.remote_commit(self.project, self.bare, "remote.txt", "remote\n")

        ok, _message = self.adaptor.ff_pull("main")

        self.assertFalse(ok)
        self.assertEqual(git_out(self.project, "rev-parse", "HEAD"), local_head)
        parents = git_out(self.project, "rev-list", "--parents", "-n", "1", "HEAD")
        self.assertEqual(len(parents.split()), 2, "kein Merge-Commit bei Divergenz")

    def test_local_fetch_failure_has_no_raw_git_diagnostic(self):
        shutil.rmtree(self.bare)

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            ok, message = self.adaptor.ff_pull("main")

        self.assertFalse(ok)
        self.assertNotIn("fatal:", message)
        self.assertIn("Detail", stderr.getvalue())


class LocalAdaptorCleanupTest(LocalAdaptorCase):
    def test_cleanup_removes_worktree_branch_and_baseline(self):
        baseline = Path(str(self.wt) + "-baseline")
        baseline.mkdir()
        (baseline / "README.md").write_text("baseline\n", encoding="utf-8")

        warnings = self.adaptor.cleanup(
            str(self.wt), "feature/test/f1", baseline=str(baseline))

        self.assertIsInstance(warnings, list)
        self.assertFalse(self.wt.exists())
        self.assertNotEqual(
            0, git(self.project, "rev-parse", "--verify", "--quiet",
                   "refs/heads/feature/test/f1", check=False).returncode)
        self.assertFalse(baseline.exists())

    def test_cleanup_keeps_a_branch_held_by_another_worktree(self):
        holder = Path(self.root) / "holder"
        git(self.project, "worktree", "add", "-q", "-b", "held", str(holder),
            "main")

        warnings = self.adaptor.cleanup(str(holder), "feature/test/f1")

        self.assertFalse(holder.exists())
        self.assertEqual(
            0, git(self.project, "rev-parse", "--verify", "--quiet",
                  "refs/heads/feature/test/f1", check=False).returncode,
            "Branch in einer anderen Arbeitskopie darf nicht gelöscht werden",
        )
        self.assertTrue(warnings)

    def test_cleanup_keeps_an_unmerged_branch_without_verified_squash(self):
        self.commit("feature.txt", "feature\n", "F1: feature")

        self.adaptor.cleanup(str(self.wt), "feature/test/f1")

        self.assertEqual(
            0, git(self.project, "rev-parse", "--verify", "--quiet",
                  "refs/heads/feature/test/f1", check=False).returncode,
            "-d darf einen nicht gemergten Branch nicht löschen",
        )

    def test_cleanup_force_deletes_after_a_verified_squash(self):
        self.commit("feature.txt", "feature\n", "F1: feature")

        self.adaptor.cleanup(
            str(self.wt), "feature/test/f1", verified_squash=True)

        self.assertNotEqual(
            0, git(self.project, "rev-parse", "--verify", "--quiet",
                   "refs/heads/feature/test/f1", check=False).returncode,
            "Nach verifiziertem Squash-Merge ist -D erlaubt",
        )


class SandboxStateCleanupCase(LocalAdaptorCase):
    """Abschluss mit Sandbox-Zustand: isolierte Zustandswurzel je Test."""

    def setUp(self):
        super().setUp()
        root = Path("/dev/shm") / (
            "vsbt-" + str(os.getpid()) + "-" + str(time.time_ns()))
        root.mkdir()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        self.sandbox_root = root
        old = os.environ.get("VIBE_SANDBOX_ROOT")
        os.environ["VIBE_SANDBOX_ROOT"] = str(root)

        def restore():
            if old is None:
                os.environ.pop("VIBE_SANDBOX_ROOT", None)
            else:
                os.environ["VIBE_SANDBOX_ROOT"] = old

        self.addCleanup(restore)

    def state_dir(self, path):
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        from vibe import vibe_sandbox  # noqa: PLC0415

        return Path(vibe_sandbox.state_dir(path))

    def make_state(self, path, payload="probe"):
        state = self.state_dir(path)
        state.mkdir(parents=True, exist_ok=True)
        (state / "probe.bin").write_text(payload, encoding="utf-8")
        return state


class RemoteAdaptorSandboxStateTest(SandboxStateCleanupCase):
    """A1: Der Paketabschluss entfernt den Sandbox-Zustand von Projekt und
    Arbeitskopie; auf Wunsch bleibt er für eine fortgesetzte Sitzung stehen."""

    def test_cleanup_removes_project_and_worktree_sandbox_state(self):
        project_state = self.make_state(self.project)
        worktree_state = self.make_state(self.wt)
        unrelated = self.make_state(self.root / "unbeteiligt")

        warnings = self.adaptor.cleanup(str(self.wt), "feature/test/f1")

        self.assertIsInstance(warnings, list)
        self.assertFalse(project_state.exists(),
                         "Sandbox-Zustand des Integrationsprojekts blieb stehen")
        self.assertFalse(worktree_state.exists(),
                         "Sandbox-Zustand der Arbeitskopie blieb stehen")
        self.assertTrue(unrelated.is_dir(),
                        "Ein unbeteiligter Zustandsordner wurde entfernt")

    def test_cleanup_keeps_sandbox_state_when_requested(self):
        project_state = self.make_state(self.project)
        worktree_state = self.make_state(self.wt)

        self.adaptor.cleanup(
            str(self.wt), "feature/test/f1", remove_sandbox_state=False)

        self.assertTrue(project_state.is_dir(),
                        "Projektzustand wurde trotz remove_sandbox_state=False entfernt")
        self.assertTrue(worktree_state.is_dir(),
                        "Worktree-Zustand wurde trotz remove_sandbox_state=False entfernt")


class GitHubAdaptorDelegationTest(LocalRemoteCase):
    def test_github_adaptor_delegates_to_the_existing_helpers(self):
        project = make_project(self.root, github=True)
        adaptor_module = self.module
        adaptor = adaptor_module.adaptor(project, base="main", environ=self.env)
        self.assertIsInstance(adaptor, adaptor_module.GitHubAdaptor)

        from vibe import vibe_github  # noqa: PLC0415

        applied = {"conflict": False, "paths": []}
        with mock.patch.object(
                vibe_github, "ensure_mergeable",
                return_value=(True, "mergebar", applied)) as merged, \
                mock.patch.object(
                    vibe_github, "push",
                    return_value=(True, "gepusht")) as pushed, \
                mock.patch.object(
                    vibe_github, "complete_package",
                    return_value=(True, True, "Merge-Request gestellt",
                                  {"branch": "feature/x", "pr_url": "u"})) as completed, \
                mock.patch.object(
                    vibe_github, "pull_integration",
                    return_value=(True, True, "aufgeholt")) as pulled:
            ok, _message, result = adaptor.ensure_mergeable(
                str(project), "main")
            self.assertTrue(ok)
            self.assertFalse(result["conflict"])
            merged.assert_called_once()

            ok, _message = adaptor.push("feature/x")
            self.assertTrue(ok)
            pushed.assert_called_once()

            ok, _message, result = adaptor.open_merge_request(
                "feature/x", base="main", package_id="F1")
            self.assertTrue(ok)
            self.assertEqual(result.get("pr_url"), "u")
            completed.assert_called_once()
            args, kwargs = completed.call_args
            self.assertEqual(os.path.realpath(args[0]),
                             os.path.realpath(str(project)))
            self.assertIn("feature/x", args)
            self.assertEqual(kwargs.get("package_id"), "F1")

            self.assertTrue(adaptor.wait().get("waiting"))

            ok, _message = adaptor.ff_pull("main")
            self.assertTrue(ok)
            pulled.assert_called_once()


class RemoteSubcommandTest(LocalRemoteCase):
    """Öffentliche CLI der neuen Remote-Unterbefehle (GH-161)."""

    PACKAGES = PKG / "vibe_packages.py"

    def run_cli(self, *args, extra_env=None):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("VIBE") and not key.startswith("GIT_")}
        env.update(GIT_ENV)
        env.update(self.env)
        env["PYTHONPATH"] = str(SRC)
        env.update(extra_env or {})
        return subprocess.run(
            [sys.executable, str(self.PACKAGES), *[str(arg) for arg in args]],
            env=env, capture_output=True, text=True, timeout=60, check=False,
        )

    def test_remote_prepare_reports_local_and_seeds_the_bare_repo(self):
        project = make_project(self.root)

        result = self.run_cli("remote-prepare", "--project", project,
                              "--base", "main")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("REMOTE: local", result.stdout)
        self.assertTrue(Path(self.bare_of(project)).is_dir())

    def test_remote_prepare_reports_a_foreign_origin(self):
        project = make_project(self.root)
        git(project, "remote", "add", "origin",
            "https://example.invalid/owner/name.git")

        result = self.run_cli("remote-prepare", "--project", project,
                              "--base", "main")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("REMOTE: foreign", result.stdout)

    def test_remote_prepare_fails_friendly_outside_a_repository(self):
        project = self.root / "kein-repo"
        project.mkdir()

        result = self.run_cli("remote-prepare", "--project", project,
                              "--base", "main")

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_remote_prepare_failure_has_no_raw_git_diagnostic(self):
        project = make_project(self.root)
        bare = Path(self.bare_of(project))
        bare.parent.mkdir(parents=True)
        bare.write_text("kein Bare-Repo\n", encoding="utf-8")

        result = self.run_cli("remote-prepare", "--project", project,
                              "--base", "main")

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("fatal:", result.stdout)
        self.assertNotIn("Traceback", result.stdout)
        self.assertIn("Detail", result.stderr)

    def test_baseline_builds_the_target_and_fails_inside_the_project(self):
        project = make_project(self.root)
        target = self.root / "cli-baseline"

        good = self.run_cli("baseline", "--project", project,
                            "--base", "main", "--target", target)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertTrue((target / "README.md").is_file())

        inside = project / "cli-baseline-inside"
        bad = self.run_cli("baseline", "--project", project,
                           "--base", "main", "--target", inside)
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertFalse(inside.exists())

    def test_remote_ff_pull_updates_and_reports_divergence(self):
        project = self.make_local_project()
        bare = self.bare_of(project)
        tip = self.remote_commit(project, bare, "remote.txt", "remote\n")

        good = self.run_cli("remote-ff-pull", "--project", project,
                            "--base", "main")
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(git_out(project, "rev-parse", "HEAD"), tip)

        (project / "lokal.txt").write_text("lokal\n", encoding="utf-8")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "lokal")
        local_head = git_out(project, "rev-parse", "HEAD")
        self.remote_commit(project, bare, "remote2.txt", "remote2\n")

        bad = self.run_cli("remote-ff-pull", "--project", project,
                           "--base", "main")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertEqual(git_out(project, "rev-parse", "HEAD"), local_head)

    def test_remote_cleanup_removes_worktree_branch_and_baseline(self):
        project = self.make_local_project()
        worktree = self.root / "cli-wt"
        git(project, "worktree", "add", "-q", "-b", "feature/test/f1",
            worktree, "main")
        baseline = Path(str(worktree) + "-baseline")
        baseline.mkdir()

        result = self.run_cli(
            "remote-cleanup", "--project", project, "--worktree", worktree,
            "--branch", "feature/test/f1", "--baseline", baseline)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(worktree.exists())
        self.assertFalse(baseline.exists())
        self.assertNotEqual(
            0, git(project, "rev-parse", "--verify", "--quiet",
                   "refs/heads/feature/test/f1", check=False).returncode)

    def test_remote_cleanup_keeps_a_held_branch_and_exits_zero(self):
        project = self.make_local_project()
        worktree = self.root / "held-wt"
        git(project, "worktree", "add", "-q", "-b", "feature/test/f1",
            worktree, "main")
        holder = self.root / "holder-wt"
        git(project, "worktree", "add", "-q", "-b", "held", holder, "main")

        result = self.run_cli(
            "remote-cleanup", "--project", project, "--worktree", holder,
            "--branch", "feature/test/f1")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(holder.exists())
        self.assertEqual(
            0, git(project, "rev-parse", "--verify", "--quiet",
                  "refs/heads/feature/test/f1", check=False).returncode,
            "Ein gehaltener Branch darf nicht gelöscht werden")

    def sandbox_root(self, label):
        root = Path("/dev/shm") / (
            "vsbt-cli-" + label + "-" + str(os.getpid()) + "-"
            + str(time.time_ns()))
        root.mkdir()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return root

    def make_state(self, root, path, payload="probe"):
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        from vibe import vibe_sandbox  # noqa: PLC0415

        with mock.patch.dict(os.environ, {"VIBE_SANDBOX_ROOT": str(root)}):
            state = Path(vibe_sandbox.state_dir(path))
        state.mkdir(parents=True, exist_ok=True)
        (state / "probe.bin").write_text(payload, encoding="utf-8")
        return state

    def test_remote_cleanup_removes_sandbox_state_by_default(self):
        project = self.make_local_project()
        worktree = self.root / "state-wt"
        git(project, "worktree", "add", "-q", "-b", "feature/test/f1",
            worktree, "main")
        root = self.sandbox_root("default")
        project_state = self.make_state(root, project)
        worktree_state = self.make_state(root, worktree)

        result = self.run_cli(
            "remote-cleanup", "--project", project, "--worktree", worktree,
            "--branch", "feature/test/f1",
            extra_env={"VIBE_SANDBOX_ROOT": str(root)})

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(project_state.exists(),
                         "Sandbox-Zustand des Projekts wurde nicht entfernt")
        self.assertFalse(worktree_state.exists(),
                         "Sandbox-Zustand der Arbeitskopie wurde nicht entfernt")

    def test_remote_cleanup_keep_sandbox_state_flag_keeps_the_state(self):
        project = self.make_local_project()
        worktree = self.root / "keep-wt"
        git(project, "worktree", "add", "-q", "-b", "feature/test/f1",
            worktree, "main")
        root = self.sandbox_root("keep")
        project_state = self.make_state(root, project)
        worktree_state = self.make_state(root, worktree)

        result = self.run_cli(
            "remote-cleanup", "--project", project, "--worktree", worktree,
            "--branch", "feature/test/f1", "--keep-sandbox-state",
            extra_env={"VIBE_SANDBOX_ROOT": str(root)})

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(project_state.is_dir(),
                        "Projektzustand wurde trotz --keep-sandbox-state entfernt")
        self.assertTrue(worktree_state.is_dir(),
                        "Worktree-Zustand wurde trotz --keep-sandbox-state entfernt")

    def test_local_github_complete_pushes_and_merges_into_the_bare_repo(self):
        project = self.make_local_project()
        bare = self.bare_of(project)
        worktree = self.root / "complete-wt"
        git(project, "worktree", "add", "-q", "-b", "feature/test/f1",
            worktree, "main")
        (worktree / "impl-F1.txt").write_text("F1\n", encoding="utf-8")
        git(worktree, "add", "-A")
        git(worktree, "commit", "-q", "-m", "F1: Umsetzung")
        tip = git_out(worktree, "rev-parse", "HEAD")

        result = self.run_cli("github-complete", "--project", project,
                              "--branch", "feature/test/f1", "--id", "F1")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("REMOTE: local", result.stdout)
        self.assertIn("ABGABE: Branch feature/test/f1, Merge-Request keine",
                      result.stdout)
        self.assertEqual(git_out(bare, "rev-parse", "main"), tip)

    def test_local_github_pull_fast_forwards_the_integration_branch(self):
        project = self.make_local_project()
        bare = self.bare_of(project)
        tip = self.remote_commit(project, bare, "remote.txt", "remote\n")

        result = self.run_cli("github-pull", "--project", project)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(git_out(project, "rev-parse", "HEAD"), tip)


class VibeCliRemoteCloneTest(LocalRemoteCase):
    """Öffentlicher Befehl ``vibe remote-clone`` (manueller Klon-Zustand)."""

    VIBE = REPO / "bin" / "vibe"

    def run_vibe(self, *args):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("VIBE") and not key.startswith("GIT_")}
        env.update(GIT_ENV)
        env.update(self.env)
        env.update({
            "VIBE_NO_CONTAINER": "1",
            "VIBE_CONFIG_FILE": str(
                Path(self.env["HOME"]) / ".config" / "vibe" / "config.json"),
            "VIBE_RUNTIME": str(Path(self.env["VIBE"]) / "_logs"),
            "VIBE_STATE": str(Path(self.env["VIBE"]) / "_toolchain"),
            "PYTHONPATH": str(SRC),
        })
        return subprocess.run(
            [sys.executable, str(self.VIBE), *[str(arg) for arg in args]],
            env=env, capture_output=True, text=True, timeout=120, check=False,
        )

    def test_remote_clone_configures_an_existing_local_project(self):
        project = make_project(self.root)

        result = self.run_vibe("remote-clone", project, "--base", "main")

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertTrue(Path(self.bare_of(project)).is_dir())
        self.assert_clone_tracking(project, "main")

    def test_remote_clone_is_idempotent(self):
        project = make_project(self.root)
        first = self.run_vibe("remote-clone", project, "--base", "main")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        head = git_out(project, "rev-parse", "HEAD")

        second = self.run_vibe("remote-clone", project, "--base", "main")

        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        self.assertEqual(git_out(project, "rev-parse", "HEAD"), head)
        self.assert_clone_tracking(project, "main")

    def test_remote_clone_refuses_a_foreign_origin_without_modifying_it(self):
        project = make_project(self.root)
        foreign = "https://example.invalid/owner/name.git"
        git(project, "remote", "add", "origin", foreign)

        result = self.run_vibe("remote-clone", project, "--base", "main")

        combined = result.stdout + result.stderr
        self.assertEqual(1, result.returncode, combined)
        self.assertNotIn("Traceback", combined)
        self.assertNotIn("fatal:", combined)
        self.assertEqual(git_out(project, "remote", "get-url", "origin"), foreign)
        self.assertEqual("", self.config_get(project, "branch.main.remote"))

    def test_remote_clone_fails_friendly_outside_a_repository(self):
        project = self.root / "kein-repo"
        project.mkdir()

        result = self.run_vibe("remote-clone", project, "--base", "main")

        combined = result.stdout + result.stderr
        self.assertEqual(1, result.returncode, combined)
        self.assertNotIn("Traceback", combined)
        self.assertNotIn("fatal:", combined)
        self.assertTrue(combined.strip(), "Es muss eine verständliche Meldung geben")


if __name__ == "__main__":
    unittest.main()
