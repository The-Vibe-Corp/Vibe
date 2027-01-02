"""Forge hosts (Codeberg / self-hosted Forgejo) in the existing GitHub integration.

Contract: platform and host are derived from the git origin remote using only
the existing GITHUB_* keys. Forgejo REST mapping, token host boundary, issues
sync and merge requests are exercised against a local fake Forgejo server and
real local git repositories; no external service is contacted.

Run: python3 -m unittest tests.unit.test_forge_hosts -v
"""

import contextlib
import dataclasses
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests.unit.package_support import load_cli_surface, pin_current_paths
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = REPO / "bin" / "web"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_github as gh  # noqa: E402
from vibe import vibe_issues  # noqa: E402

OFFICIAL_API = "https://api.github.com"
STORED_TOKEN = "forge-stored-99"
LEGACY_TOKEN = "forge-legacy-99"
ENV_TOKEN = "forge-env-99"
FAKE_TOKEN = "forge-tok-99"

ISOLATED_ENV = (
    "VIBE", "VIBE_NO_CONTAINER", "HOME", "VIBE_PROFILE", "VIBE_INSTALL",
    "VIBE_RUNTIME", "VIBE_STATE", "VIBE_AGENTS_DIR", "VIBE_CONFIG_FILE",
    "VIBE_CONFIG_DIR", "VIBE_UI_PORT", "VIBE_OPENCODE_PORT", "VIBE_UI_BIND",
    "VIBE_CONTAINER", "VIBE_HARNESS", "GITHUB_TOKEN", "GH_TOKEN",
    "GITHUB_AUTO_MERGE", "GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "SSH_ASKPASS",
    "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM",
    "http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY",
    "VIBE_GITHUB_CREDENTIAL",
)

GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_AUTHOR_DATE": "2005-04-07T22:13:13Z",
    "GIT_COMMITTER_DATE": "2005-04-07T22:13:13Z",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

STAMP = "2026-01-01T00:00:00+00:00"


def real_git(cwd, *argv, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_IDENTITY)
    return subprocess.run(
        ["git", *argv], cwd=str(cwd), env=env, check=check,
        capture_output=True, text=True, timeout=60,
    )


def real_git_out(cwd, *argv):
    return real_git(cwd, *argv).stdout.strip()


def git_verb(argv):
    """First substantive git subcommand in a recorded argv."""
    argv = [str(a) for a in argv]
    idx = 1 if argv and argv[0] == "git" else 0
    while idx < len(argv):
        tok = argv[idx]
        if tok == "-c":
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return tok
    return ""


def credential_keys(argv):
    return set(re.findall(r"credential\.[^\s=]+", " ".join(str(a) for a in argv)))


def ticket_record(tid, title, type="task", state="open", **extra):
    record = {
        "id": tid, "title": title, "type": type, "state": state,
        "description": "", "github": None, "pr_url": "", "commit": "",
        "test": "", "blocked_reason": "", "waiting_note": "",
        "priority": "", "dependencies": [],
        "created": STAMP, "updated": STAMP,
    }
    record.update(extra)
    return record


# ------------------------------------------------------------- fake Forgejo
def forge_label(label_id, name, color="ededed"):
    return {"id": label_id, "name": name, "color": color}


def forge_issue(number, title, body="", state="open", labels=(), assignees=(),
                pull_request=False):
    item = {
        "number": number, "title": title, "body": body, "state": state,
        "labels": [dict(l) for l in labels],
        "assignees": [dict(a) for a in assignees],
    }
    if pull_request:
        item["pull_request"] = {"url": "https://example.invalid/pull/%d" % number}
    return item


def forge_pr(number, branch, state="open", merged=False, merged_at=None):
    return {
        "number": number, "title": "PR %d" % number, "body": "",
        "state": state, "merged": merged, "merged_at": merged_at,
        "mergeable": True,
        "head": {"ref": branch, "label": branch,
                 "repo": {"full_name": "owner/name"}},
        "base": {"ref": "main"},
    }


class _ForgeHandler(BaseHTTPRequestHandler):
    """Local Forgejo v1 stand-in; records every request for assertions."""

    def log_message(self, fmt, *args):
        pass

    # -- plumbing -------------------------------------------------------
    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _record(self, method, raw=b""):
        parsed = urllib.parse.urlparse(self.path)
        self.server.requests.append({
            "method": method,
            "path": self.path,
            "path_only": parsed.path,
            "query": urllib.parse.parse_qs(parsed.query),
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": json.loads(raw.decode("utf-8")) if raw else None,
        })

    def _respond(self, status, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _parts(self):
        return [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]

    def _query(self):
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _page(self, items, kind):
        query = self._query()
        raw_limit = (query.get("limit") or query.get("per_page") or ["50"])[0]
        try:
            limit = int(raw_limit or 50)
        except ValueError:
            limit = 50
        cap = getattr(self.server, "page_cap_" + kind, None)
        size = min(limit, cap) if cap else limit
        size = max(1, size)
        try:
            page = max(1, int((query.get("page") or ["1"])[0] or 1))
        except ValueError:
            page = 1
        start = (page - 1) * size
        return items[start:start + size]

    def _state_filter(self, items):
        state = (self._query().get("state") or [""])[0]
        if state == "open":
            return [i for i in items if i.get("state") != "closed"]
        if state == "closed":
            return [i for i in items if i.get("state") == "closed"]
        return list(items)

    def _expand_labels(self, payload_labels):
        out = []
        for entry in payload_labels or []:
            if isinstance(entry, bool):
                continue
            if isinstance(entry, int):
                found = next((l for l in self.server.labels if l["id"] == entry), None)
                out.append(dict(found) if found else
                           {"id": entry, "name": str(entry), "color": "ededed"})
            elif isinstance(entry, dict):
                if entry.get("id") is not None:
                    found = next((l for l in self.server.labels
                                  if l["id"] == entry.get("id")), None)
                    out.append(dict(found) if found else dict(entry))
                else:
                    out.append({"id": 0, "name": str(entry.get("name") or ""),
                                "color": "ededed"})
            else:
                found = next((l for l in self.server.labels
                              if l["name"] == str(entry)), None)
                out.append(dict(found) if found else
                           {"id": 0, "name": str(entry), "color": "ededed"})
        return out

    @staticmethod
    def _expand_assignees(payload_assignees):
        out = []
        for index, entry in enumerate(payload_assignees or []):
            if isinstance(entry, dict):
                out.append(dict(entry))
            else:
                name = str(entry)
                out.append({"login": name, "user_name": name, "username": name,
                            "id": 900 + index})
        return out

    def _pr_out(self, pr):
        item = dict(pr)
        # Deliberately wrong host: a Forgejo client must build the web URL
        # from the configured origin host, not trust this API value.
        item["html_url"] = self.server.base + "/wrong-host/pull/" + str(pr.get("number"))
        return item

    # -- verbs ----------------------------------------------------------
    def do_GET(self):
        self._record("GET")
        parts = self._parts()
        srv = self.server
        if len(parts) < 3 or parts[0] != "repos":
            self._respond(404, {"message": "Not Found"})
            return
        tail = parts[3:]
        if tail == ["issues"]:
            if getattr(srv, "issues_get_status", 200) != 200:
                self._respond(srv.issues_get_status,
                                {"message": srv.issues_get_message or "Bad credentials"})
                return
            # NOTE: an `assignee` query parameter is deliberately ignored:
            # Forgejo filtering by assignee is the client's job.
            items = self._state_filter(srv.issues)
            self._respond(200, [dict(i) for i in self._page(items, "issues")])
            return
        if len(tail) == 2 and tail[0] == "issues":
            number = int(tail[1])
            for item in srv.issues:
                if item.get("number") == number:
                    self._respond(200, dict(item))
                    return
            self._respond(404, {"message": "Not Found"})
            return
        if tail == ["labels"]:
            self._respond(200, [dict(l) for l in self._page(srv.labels, "labels")])
            return
        if tail == ["pulls"]:
            items = self._state_filter(srv.pulls)
            self._respond(200, [self._pr_out(p) for p in self._page(items, "pulls")])
            return
        if len(tail) == 2 and tail[0] == "pulls":
            number = int(tail[1])
            for pr in srv.pulls:
                if pr.get("number") == number:
                    item = self._pr_out(pr)
                    if getattr(srv, "pull_detail_override", None):
                        item.update(srv.pull_detail_override)
                        item["html_url"] = (srv.base + "/wrong-host/pull/"
                                            + str(number))
                    self._respond(200, item)
                    return
            self._respond(404, {"message": "Not Found"})
            return
        self._respond(404, {"message": "Not Found"})

    def _handle_post(self, method):
        raw = self._body()
        self._record(method, raw)
        parts = self._parts()
        srv = self.server
        payload = {}
        if raw:
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:
                payload = {}
        if len(parts) < 3 or parts[0] != "repos":
            self._respond(404, {"message": "Not Found"})
            return
        tail = parts[3:]
        if tail == ["issues"]:
            if getattr(srv, "issue_create_status", 201) != 201:
                self._respond(srv.issue_create_status,
                                {"message": srv.issue_create_message or "Unprocessable"})
                return
            number = srv.next_issue_number
            srv.next_issue_number += 1
            item = {
                "number": number,
                "title": payload.get("title", ""),
                "body": payload.get("body", ""),
                "state": "open",
                "labels": self._expand_labels(payload.get("labels")),
                "assignees": self._expand_assignees(payload.get("assignees")),
            }
            srv.issues.append(item)
            self._respond(201, dict(item))
            return
        if tail == ["labels"]:
            label_id = srv.next_label_id
            srv.next_label_id += 1
            item = {"id": label_id, "name": str(payload.get("name") or ""),
                    "color": str(payload.get("color") or "ededed")}
            srv.labels.append(item)
            self._respond(201, dict(item))
            return
        if tail == ["pulls"]:
            if getattr(srv, "pr_create_status", 201) != 201:
                self._respond(srv.pr_create_status,
                                {"message": srv.pr_create_message or "Validation Failed"})
                return
            number = srv.next_pr_number
            srv.next_pr_number += 1
            item = {
                "number": number, "title": payload.get("title", ""),
                "body": payload.get("body", ""), "state": "open",
                "merged": False, "merged_at": None, "mergeable": True,
                "head": {"ref": payload.get("head", ""),
                         "label": payload.get("head", ""),
                         "repo": {"full_name": "owner/name"}},
                "base": {"ref": payload.get("base", "")},
            }
            srv.pulls.append(item)
            self._respond(201, self._pr_out(item))
            return
        if len(tail) == 3 and tail[0] == "pulls" and tail[2] == "merge":
            number = int(tail[1])
            if srv.merge_status != 200:
                self._respond(srv.merge_status,
                                {"message": srv.merge_message or "Conflict"})
                return
            for pr in srv.pulls:
                if pr.get("number") == number and srv.merge_payload.get("merged"):
                    pr["merged"] = True
                    pr["state"] = "closed"
            self._respond(200, dict(srv.merge_payload))
            return
        self._respond(404, {"message": "Not Found"})

    def do_POST(self):
        self._handle_post("POST")

    def do_PUT(self):
        self._handle_post("PUT")

    def do_PATCH(self):
        raw = self._body()
        self._record("PATCH", raw)
        parts = self._parts()
        srv = self.server
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        tail = parts[3:] if len(parts) >= 3 and parts[0] == "repos" else []
        if len(tail) == 2 and tail[0] == "issues":
            number = int(tail[1])
            for item in srv.issues:
                if item.get("number") != number:
                    continue
                if "state" in payload:
                    item["state"] = payload["state"]
                if "title" in payload:
                    item["title"] = payload["title"]
                if "body" in payload:
                    item["body"] = payload["body"]
                if "labels" in payload:
                    item["labels"] = self._expand_labels(payload.get("labels"))
                if "assignees" in payload:
                    item["assignees"] = self._expand_assignees(payload.get("assignees"))
                self._respond(200, dict(item))
                return
            self._respond(404, {"message": "Not Found"})
            return
        self._respond(404, {"message": "Not Found"})


class ForgeFakeServer:
    """Fake Forgejo API on 127.0.0.1 only."""

    def __init__(self, issues=None, labels=None, pulls=None, page_caps=None,
                 next_issue_number=201, next_label_id=99, next_pr_number=42):
        self.requests = []
        self.issues = [dict(i) for i in (issues or [])]
        self.labels = [dict(l) for l in (labels or [])]
        self.pulls = [dict(p) for p in (pulls or [])]
        caps = page_caps or {}
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.port = port
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _ForgeHandler)
        httpd = self.httpd
        httpd.requests = self.requests
        httpd.issues = self.issues
        httpd.labels = self.labels
        httpd.pulls = self.pulls
        httpd.page_cap_issues = caps.get("issues")
        httpd.page_cap_labels = caps.get("labels")
        httpd.page_cap_pulls = caps.get("pulls")
        httpd.next_issue_number = next_issue_number
        httpd.next_label_id = next_label_id
        httpd.next_pr_number = next_pr_number
        httpd.issues_get_status = 200
        httpd.issues_get_message = ""
        httpd.issue_create_status = 201
        httpd.issue_create_message = ""
        httpd.pr_create_status = 201
        httpd.pr_create_message = ""
        httpd.merge_status = 200
        httpd.merge_message = ""
        httpd.merge_payload = {"merged": True, "sha": "feedfeed",
                               "message": "Successfully merged"}
        httpd.pull_detail_override = None
        httpd.base = self.base
        self.thread = threading.Thread(target=httpd.serve_forever, daemon=True)

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def calls(self, method, suffix=None):
        out = [r for r in self.requests if r["method"] == method]
        if suffix is not None:
            out = [r for r in out if r["path_only"].rstrip("/").endswith(suffix)]
        return out

# ------------------------------------------------------------------ base case
class ForgeCase(unittest.TestCase):
    """Isolated environment: temp VIBE_STATE/HOME, no tokens, no network."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.base = Path(self.tmp.name)
        self.state = self.base / "state"
        self.state.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        self.saved_env = {k: os.environ.get(k) for k in ISOLATED_ENV}
        self.addCleanup(self.restore_env)
        for key in ISOLATED_ENV:
            os.environ.pop(key, None)
        os.environ.update({
            "VIBE_STATE": str(self.state),
            "HOME": str(self.home),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "NO_PROXY": "127.0.0.1,localhost",
        })
        self.gh = gh
        self.issues_mod = vibe_issues

    def restore_env(self):
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # ------------------------------------------------------------- projects
    def env_text(self, extra=""):
        return (
            "TYPE=generic\nTESTER=test-agent\n"
            'GIT_AUTHOR_NAME="Test"\nGIT_AUTHOR_EMAIL="test@example.invalid"\n'
            'GIT_COMMITTER_NAME="Test"\nGIT_COMMITTER_EMAIL="test@example.invalid"\n'
            + extra
        )

    def make_project(self, name="proj", origin=None, env_extra=""):
        project = self.base / name
        project.mkdir(parents=True, exist_ok=True)
        real_git(project, "init", "-q", "-b", "main")
        real_git(project, "commit", "--allow-empty", "-q", "-m", "init")
        (project / ".vibe").mkdir(exist_ok=True)
        (project / ".vibe" / "project.env").write_text(
            self.env_text(env_extra), encoding="utf-8")
        if origin:
            real_git(project, "remote", "add", "origin", origin)
        return project

    def env_path(self, project):
        return Path(project) / ".vibe" / "project.env"

    def config_for(self, project):
        return self.gh.read_config(str(self.env_path(project)))

    def write_store(self, project, records):
        path = Path(project) / ".vibe" / "tickets.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": 1, "tickets": list(records)},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        return path

    def records(self, project):
        doc = json.loads((Path(project) / ".vibe" / "tickets.json")
                         .read_text(encoding="utf-8"))
        return {item["id"]: item for item in doc["tickets"]}

    def start_fake(self, **kwargs):
        server = ForgeFakeServer(**kwargs).start()
        self.addCleanup(server.close)
        return server


# ===================================================================== A config
class ReadConfigForgeDetectionTest(ForgeCase):
    """Origin-derived forge/host/scheme/api; existing keys unchanged."""

    def check(self, origin, forge, host, scheme, api, extra=""):
        project = self.make_project("proj-" + re.sub(r"[^A-Za-z0-9]+", "-",
                                                      origin or "none"),
                                    origin=origin, env_extra=extra)
        config = self.config_for(project)
        self.assertEqual(forge, config.get("forge"), config)
        self.assertEqual(host, config.get("host"), config)
        self.assertEqual(scheme, config.get("scheme"), config)
        self.assertEqual(api, config.get("api"), config)
        return config

    def test_github_origin_defaults_to_github_api(self):
        self.check("https://github.com/owner/name.git",
                   "github", "github.com", "https", OFFICIAL_API)

    def test_no_origin_defaults_to_github(self):
        self.check(None, "github", "github.com", "https", OFFICIAL_API)

    def test_file_origin_defaults_to_github(self):
        self.check("file:///somewhere/else.git",
                   "github", "github.com", "https", OFFICIAL_API)

    def test_codeberg_origin_derives_forgejo_api(self):
        self.check("https://codeberg.org/owner/repo.git",
                   "forgejo", "codeberg.org", "https",
                   "https://codeberg.org/api/v1")

    def test_ssh_origin_with_port_derives_https_api_with_port(self):
        self.check("ssh://git@forge.example.test:3000/owner/repo.git",
                   "forgejo", "forge.example.test:3000", "https",
                   "https://forge.example.test:3000/api/v1")

    def test_scp_origin_derives_https_api(self):
        self.check("git@forge.example.test:owner/repo.git",
                   "forgejo", "forge.example.test", "https",
                   "https://forge.example.test/api/v1")

    def test_http_origin_keeps_http_scheme(self):
        self.check("http://forge.internal/owner/repo.git",
                   "forgejo", "forge.internal", "http",
                   "http://forge.internal/api/v1")

    def test_host_is_lowercased(self):
        self.check("https://CodeBerg.ORG/Owner/Repo.git",
                   "forgejo", "codeberg.org", "https",
                   "https://codeberg.org/api/v1")

    def test_explicit_github_api_wins_over_codeberg_derivation(self):
        self.check("https://codeberg.org/owner/repo.git",
                   "forgejo", "codeberg.org", "https",
                   "http://127.0.0.1:9/custom",
                   extra='GITHUB_API="http://127.0.0.1:9/custom"\n')

    def test_explicit_github_api_wins_for_github_origin_too(self):
        self.check("https://github.com/owner/name.git",
                   "github", "github.com", "https",
                   "http://127.0.0.1:9/v3",
                   extra='GITHUB_API="http://127.0.0.1:9/v3"\n')

    def test_existing_config_keys_and_values_are_unchanged(self):
        project = self.make_project(
            "keys", origin="https://codeberg.org/owner/repo.git",
            env_extra=('GITHUB_ENABLED="1"\nGITHUB_REPO="owner/repo"\n'
                       'GITHUB_LABEL="vibe-tasks"\nGITHUB_BASE="develop"\n'
                       'GITHUB_AUTO_MERGE="1"\nGITHUB_ISSUES_ENABLED="1"\n'
                       'GITHUB_ISSUES_IN_PROGRESS="triaged"\n'
                       'GITHUB_ISSUES_READY="freigegeben"\n'
                       'GITHUB_ISSUES_ASSIGNEE="alice"\n'
                       'PACKAGE_BRANCH_PATTERN="feature/{owner}/{id}"\n'))
        config = self.config_for(project)
        self.assertTrue(config["enabled"])
        self.assertEqual("owner/repo", config["repo"])
        self.assertEqual("vibe-tasks", config["label"])
        self.assertEqual("develop", config["base"])
        self.assertIs(config["auto_merge"], True)
        self.assertIs(config["issues_enabled"], True)
        self.assertEqual("triaged", config["issues_in_progress_label"])
        self.assertEqual("freigegeben", config["issues_ready_label"])
        self.assertEqual("alice", config["issues_assignee"])
        self.assertEqual("feature/{owner}/{id}", config["package_branch_pattern"])
        self.assertEqual("Test", config["git_name"])
        self.assertEqual("test@example.invalid", config["git_email"])
        self.assertEqual("https://codeberg.org/api/v1", config["api"])


# ===================================================================== B parse
class ParseRemoteUrlForgeTest(ForgeCase):
    """Non-GitHub forge URLs yield their owner/name slug; GitHub stays strict."""

    def test_codeberg_and_self_hosted_urls_yield_slugs(self):
        cases = (
            ("https://codeberg.org/owner/repo.git", "owner/repo"),
            ("git@codeberg.org:owner/repo.git", "owner/repo"),
            ("https://forge.example.test/owner/my.repo.git", "owner/my.repo"),
            ("ssh://git@forge.example.test:3000/owner/repo.git", "owner/repo"),
            ("git@forge.example.test:owner/repo.git", "owner/repo"),
            ("http://forge.internal/owner/repo.git", "owner/repo"),
        )
        for url, expected in cases:
            with self.subTest(url=url):
                self.assertEqual(expected, self.gh.parse_remote_url(url))

    def test_non_github_host_without_slug_is_permissive(self):
        for url in ("https://forge.example.test/onlyone",
                    "https://forge.example.test/",
                    "git@forge.example.test:onlyone"):
            with self.subTest(url=url):
                self.assertIsNone(self.gh.parse_remote_url(url))


# ===================================================================== C token
class TokenForRestForgeBoundaryTest(ForgeCase):
    """Stored tokens go only to the project's configured forge host/API."""

    def configured(self, name, origin, extra=""):
        return self.make_project(
            name, origin=origin,
            env_extra='GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n' + extra)

    def test_env_token_wins_everywhere(self):
        project = self.configured("envwins", "https://codeberg.org/owner/name.git")
        self.gh.save_project_token(project, STORED_TOKEN)
        os.environ["GITHUB_TOKEN"] = ENV_TOKEN
        self.assertEqual(ENV_TOKEN, self.gh.token_for_rest(
            "https://codeberg.org/api/v1", project))
        self.assertEqual(ENV_TOKEN, self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))

    def test_codeberg_project_token_only_for_codeberg_api(self):
        project = self.configured("cb", "https://codeberg.org/owner/name.git")
        self.gh.save_project_token(project, STORED_TOKEN)
        self.assertEqual(STORED_TOKEN, self.gh.token_for_rest(
            "https://codeberg.org/api/v1", project))
        self.assertEqual("", self.gh.token_for_rest(OFFICIAL_API, project))
        self.assertEqual("", self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))
        self.assertEqual("", self.gh.token_for_rest(
            "https://forge.example.test/api/v1", project))

    def test_explicit_github_api_match_is_allowed_for_forge_project(self):
        project = self.configured(
            "cbx", "https://codeberg.org/owner/name.git",
            extra='GITHUB_API="http://127.0.0.1:9/custom"\n')
        self.gh.save_project_token(project, STORED_TOKEN)
        self.assertEqual(STORED_TOKEN, self.gh.token_for_rest(
            "http://127.0.0.1:9/custom", project))
        self.assertEqual(STORED_TOKEN, self.gh.token_for_rest(
            "https://codeberg.org/api/v1", project))
        self.assertEqual("", self.gh.token_for_rest(
            "http://127.0.0.1:9/other", project))

    def test_legacy_token_for_configured_codeberg_api_only(self):
        project = self.configured("cbl", "https://codeberg.org/owner/name.git")
        self.gh.save_token(LEGACY_TOKEN)
        self.assertEqual(LEGACY_TOKEN, self.gh.token_for_rest(
            "https://codeberg.org/api/v1", project))
        self.assertEqual("", self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))

    def test_github_project_token_only_for_official_api(self):
        project = self.configured("ghp", "https://github.com/owner/name.git")
        self.gh.save_project_token(project, STORED_TOKEN)
        self.assertEqual(STORED_TOKEN, self.gh.token_for_rest(OFFICIAL_API, project))
        self.assertEqual("", self.gh.token_for_rest(
            "https://codeberg.org/api/v1", project))
        self.assertEqual("", self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))

    def test_unconfigured_project_token_never_for_forge_or_fake_api(self):
        project = self.make_project("plain", origin=None)
        self.gh.save_project_token(project, STORED_TOKEN)
        self.assertEqual(STORED_TOKEN, self.gh.token_for_rest(OFFICIAL_API, project))
        self.assertEqual("", self.gh.token_for_rest(
            "https://codeberg.org/api/v1", project))
        self.assertEqual("", self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))


def make_git_stub(calls, remote="https://github.com/owner/name.git",
                  clone_rc=0, clone_stderr=""):
    """Subprocess stub: records argv/env; answers remote/symbolic-ref/config."""

    def stub(argv, **kwargs):
        record = {
            "argv": [str(a) for a in argv],
            "cwd": kwargs.get("cwd"),
            "env": dict(kwargs.get("env") or {}),
        }
        calls.append(record)
        verb = git_verb(record["argv"])
        args = record["argv"]
        if verb == "remote":
            if "get-url" in args:
                return types.SimpleNamespace(returncode=0, stdout=remote + "\n",
                                             stderr="")
            out = ("origin\t%s (fetch)\norigin\t%s (push)" % (remote, remote))
            return types.SimpleNamespace(returncode=0, stdout=out, stderr="")
        if verb == "symbolic-ref":
            if "refs/remotes/origin/HEAD" in args:
                return types.SimpleNamespace(returncode=0, stdout="origin/main\n",
                                             stderr="")
            return types.SimpleNamespace(returncode=0, stdout="main\n", stderr="")
        if verb == "config":
            if "user.email" in args:
                return types.SimpleNamespace(returncode=0,
                                             stdout="test@example.invalid\n", stderr="")
            return types.SimpleNamespace(returncode=0, stdout="Test\n", stderr="")
        if verb == "clone":
            if clone_rc != 0:
                return types.SimpleNamespace(returncode=clone_rc, stdout="",
                                             stderr=clone_stderr)
            target = args[-1]
            try:
                Path(target, ".git").mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    return stub


class GitCredentialScopeTest(ForgeCase):
    """Git credential helper is scoped to exactly the configured forge host."""

    def configured_project(self, name, origin):
        project = self.make_project(
            name, origin=origin,
            env_extra='GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n')
        self.gh.save_project_token(project, STORED_TOKEN)
        return project

    def run_fetch(self, project, origin):
        calls = []
        with mock.patch("subprocess.run",
                        make_git_stub(calls, remote=origin)):
            self.gh.git(project, "fetch", "--dry-run")
        return calls[-1]

    def test_codeberg_project_scopes_only_to_codeberg(self):
        origin = "https://codeberg.org/owner/name.git"
        project = self.configured_project("cred-cb", origin)
        record = self.run_fetch(project, origin)
        self.assertEqual({"credential.https://codeberg.org.helper"},
                         credential_keys(record["argv"]))
        self.assertNotIn("credential.https://github.com.helper",
                         " ".join(record["argv"]))
        self.assertNotIn(STORED_TOKEN, " ".join(record["argv"]))
        self.assertIn(STORED_TOKEN, record["env"].values())

    def test_github_project_scopes_only_to_github(self):
        origin = "https://github.com/owner/name.git"
        project = self.configured_project("cred-gh", origin)
        record = self.run_fetch(project, origin)
        self.assertEqual({"credential.https://github.com.helper"},
                         credential_keys(record["argv"]))
        self.assertNotIn("credential.https://codeberg.org.helper",
                         " ".join(record["argv"]))
        self.assertNotIn(STORED_TOKEN, " ".join(record["argv"]))
        self.assertIn(STORED_TOKEN, record["env"].values())

    def test_http_forge_project_scopes_to_http_url(self):
        origin = "http://forge.internal/owner/name.git"
        project = self.configured_project("cred-http", origin)
        record = self.run_fetch(project, origin)
        self.assertEqual({"credential.http://forge.internal.helper"},
                         credential_keys(record["argv"]))
        self.assertNotIn("credential.https://github.com.helper",
                         " ".join(record["argv"]))

    def test_clone_codeberg_scopes_only_to_codeberg(self):
        calls = []
        target = self.base / "clone-cb"
        with mock.patch("subprocess.run", make_git_stub(
                calls, remote="https://codeberg.org/owner/name.git")):
            rc, message = self.gh.clone(
                "https://codeberg.org/owner/name.git", str(target),
                token=FAKE_TOKEN)
        self.assertEqual(0, rc, message)
        clone_calls = [c for c in calls if git_verb(c["argv"]) == "clone"]
        self.assertEqual(1, len(clone_calls), calls)
        record = clone_calls[0]
        self.assertEqual({"credential.https://codeberg.org.helper"},
                         credential_keys(record["argv"]))
        self.assertNotIn(FAKE_TOKEN, " ".join(record["argv"]))
        self.assertIn(FAKE_TOKEN, record["env"].values())

    def test_clone_github_scopes_only_to_github(self):
        calls = []
        target = self.base / "clone-gh"
        with mock.patch("subprocess.run", make_git_stub(calls)):
            rc, message = self.gh.clone(
                "https://github.com/owner/name.git", str(target),
                token=FAKE_TOKEN)
        self.assertEqual(0, rc, message)
        record = [c for c in calls if git_verb(c["argv"]) == "clone"][0]
        self.assertEqual({"credential.https://github.com.helper"},
                         credential_keys(record["argv"]))
        self.assertNotIn(FAKE_TOKEN, " ".join(record["argv"]))
        self.assertIn(FAKE_TOKEN, record["env"].values())

    def test_clone_failure_masks_the_token(self):
        calls = []
        target = self.base / "clone-fail"
        stderr = "fatal: Authentication failed for token " + FAKE_TOKEN
        with mock.patch("subprocess.run", make_git_stub(
                calls, clone_rc=128, clone_stderr=stderr)):
            rc, message = self.gh.clone(
                "https://codeberg.org/owner/name.git", str(target),
                token=FAKE_TOKEN)
        self.assertNotEqual(0, rc)
        self.assertNotIn(FAKE_TOKEN, message)


# --------------------------------------------------------- checkout with token
TEST_AGENT_TEMPLATE = "LOKALER-PRUEFAGENT-STAND-4711\n"
TICKETS_TEMPLATE = "# TICKETS-LUECKE-A-LDOK\n"
FEEDBACK_TEMPLATE = "# FEEDBACK-LUECKE-A-LDOK\n"
OPENCODE_JSON_TEMPLATE = '{\n  "$schema": "lokale-opencode-vorlage"\n}\n'
GLOBAL_AGENT = ("---\ndescription: Globaler Agent\nmode: subagent\n"
                "model: opencode/global-modell\n---\n\nGlobaler Prompt.\n")
VIBE_AGENT = ("---\ndescription: Vibe-Standardagent\nmode: primary\n"
              "model: opencode/vibe-modell\n---\n\nVibe-Prompt.\n")


def load_cli_checkout(vibe_root, home, testcase=None):
    old = {k: os.environ.get(k) for k in ISOLATED_ENV}
    for key in ISOLATED_ENV:
        os.environ.pop(key, None)
    os.environ.update({
        "VIBE": str(vibe_root),
        "VIBE_NO_CONTAINER": "1",
        "HOME": str(home),
        "VIBE_AGENTS_DIR": str(Path(home) / ".config" / "opencode" / "agents"),
        "VIBE_CONFIG_FILE": str(Path(home) / ".config" / "vibe" / "config.json"),
    })
    try:
        module = load_cli_surface(REPO / "bin" / "vibe",
                                  "vibe_forge_checkout_under_test")
        if testcase is not None:
            pin_current_paths(testcase, module)
        return module
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class CheckoutForgeTokenTest(ForgeCase):
    """checkout_from_github accepts forge URLs; rejects file:// with a token."""

    FAKE_TOKEN = "t-forge-checkout-99"

    def setUp(self):
        super().setUp()
        self.workspace = self.base / "ws"
        self.workspace.mkdir()
        self.install = self.base / "_toolchain"
        self.install.mkdir()
        self.agents_dir = self.home / ".config" / "opencode" / "agents"
        self.agents_dir.mkdir(parents=True)
        environment = mock.patch.dict(os.environ, {
            "VIBE_STORAGE_LOCK_DIR": str(self.workspace / "locks"),
            "VIBE_STATE": str(self.install),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.cli = load_cli_checkout(self.workspace, self.home, self)
        self.build_templates()
        self.build_agents()

    def build_templates(self):
        templates = self.base / "templates"
        for typ, files in (
            ("common", {
                "FEEDBACK.md": FEEDBACK_TEMPLATE,
                "TICKETS.md": TICKETS_TEMPLATE,
                "opencode.json": OPENCODE_JSON_TEMPLATE,
                ".opencode/agents/test-agent.md": TEST_AGENT_TEMPLATE,
            }),
            ("generic", {
                "AGENTS.md": "# AGENTS fuer {{NAME}}\n\n",
                ".vibe/project.env": (
                    "TYPE=generic\nREVIEWER=lokal-reviewer\nTESTER=test-agent\n"
                    'SANDBOX="aus"\nSANDBOX_TOOLS=\nVERIFY_QUICK="echo lokal"\n'
                    'VERIFY_PACKAGE="echo lokal"\nVERIFY_FULL="echo lokal"\n'
                ),
            }),
        ):
            for relative, content in files.items():
                target = templates / typ / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
        self.cli.test_paths = dataclasses.replace(
            self.cli.test_paths, install=str(templates.parent))

    def build_agents(self):
        (self.agents_dir / "tester.md").write_text(GLOBAL_AGENT, encoding="utf-8")
        (self.agents_dir / "vibe-agent.md").write_text(VIBE_AGENT, encoding="utf-8")
        data = self.cli.profiles_load()
        data["rollen"] = dict(data.get("rollen", {}))
        data["rollen"]["vibe-agent"] = "vibe"
        self.cli.profiles_save(data)

    def fake_git(self, calls, clone_ok=True, clone_stderr=""):
        def stub(argv, **kwargs):
            record = {
                "argv": [str(a) for a in argv],
                "cwd": kwargs.get("cwd"),
                "env": dict(kwargs.get("env") or {}),
            }
            calls.append(record)
            if "clone" in record["argv"]:
                if not clone_ok:
                    return types.SimpleNamespace(returncode=128, stdout="",
                                                 stderr=clone_stderr)
                target = record["argv"][-1]
                os.makedirs(os.path.join(target, ".git"), exist_ok=True)
                Path(target, "README.md").write_text("Forge-Inhalt\n",
                                                     encoding="utf-8")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return stub

    def checkout(self, url, calls):
        stub = self.fake_git(calls)
        out = io.StringIO()
        with mock.patch.object(self.cli.vibe_github.subprocess, "run", stub):
            with contextlib.redirect_stdout(out):
                return self.cli.checkout_from_github(url, token=self.FAKE_TOKEN)

    def assert_forge_checkout(self, url, expected_name, expected_repo):
        calls = []
        try:
            found, _summary = self.checkout(url, calls)
        except ValueError as error:
            self.fail("forge URL %r was rejected instead of checked out "
                      "with its token: %s" % (url, error))
        self.assertEqual(expected_name, found)
        project = self.workspace / found
        clone_calls = [c for c in calls if "clone" in c["argv"]]
        self.assertEqual(1, len(clone_calls), calls)
        self.assertIn(self.FAKE_TOKEN, clone_calls[0]["env"].values())
        for record in calls:
            self.assertNotIn(self.FAKE_TOKEN, " ".join(record["argv"]))
        self.assertEqual(self.FAKE_TOKEN,
                         self.cli.vibe_github.read_project_token(project))
        env_text = (project / ".vibe" / "project.env").read_text(encoding="utf-8")
        self.assertIn('GITHUB_ENABLED="1"', env_text)
        self.assertIn('GITHUB_REPO="%s"' % expected_repo, env_text)
        self.assertNotIn("GITHUB_API=", env_text)
        self.assertNotIn("FORGEJO", env_text)
        self.assertNotIn("CODEBERG", env_text)
        return clone_calls[0]

    def test_checkout_codeberg_https_scopes_clone_to_codeberg_only(self):
        record = self.assert_forge_checkout(
            "https://codeberg.org/owner/forge-repo.git",
            "forge-repo", "owner/forge-repo")
        self.assertEqual({"credential.https://codeberg.org.helper"},
                         credential_keys(record["argv"]))

    def test_checkout_codeberg_scp_with_token(self):
        self.assert_forge_checkout(
            "git@codeberg.org:owner/scp-repo.git", "scp-repo", "owner/scp-repo")

    def test_checkout_self_hosted_ssh_with_token(self):
        self.assert_forge_checkout(
            "ssh://git@forge.example.test:3000/owner/lan-repo.git",
            "lan-repo", "owner/lan-repo")

    def test_checkout_file_url_with_token_still_rejected_mentioning_github(self):
        calls = []
        stub = self.fake_git(calls)
        with mock.patch.object(self.cli.vibe_github.subprocess, "run", stub):
            with self.assertRaises(ValueError) as caught:
                self.cli.checkout_from_github(
                    "file:///kein/repo.git", token=self.FAKE_TOKEN)
        self.assertRegex(str(caught.exception), r"(?i)github")
        self.assertNotIn(self.FAKE_TOKEN, str(caught.exception))
        self.assertEqual([], [c for c in calls if "clone" in c["argv"]])


# ===================================================================== D issues
BUG = forge_label(11, "bug")
READY = forge_label(12, "ready")
INPROGRESS = forge_label(13, "in-progress")


class ForgeIssuesTest(ForgeCase):
    """Forgejo issues mapping through vibe_issues on a local fake server."""

    def setUp(self):
        super().setUp()
        os.environ["GITHUB_TOKEN"] = FAKE_TOKEN

    def forge_project(self, name, server, extra_env=""):
        return self.make_project(
            name, origin="https://codeberg.org/owner/name.git",
            env_extra=('GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n'
                       'GITHUB_ISSUES_ENABLED="1"\n'
                       'GITHUB_API="%s"\n' % server.base) + extra_env)

    def sync(self, project):
        return self.issues_mod.sync_issues(str(project), self.config_for(project))

    def test_list_issues_paginates_filters_prs_and_uses_token_auth(self):
        server = self.start_fake(
            issues=[
                forge_issue(101, "Open one", labels=[BUG]),
                forge_issue(102, "PR entry", pull_request=True),
                forge_issue(103, "Closed one", state="closed", labels=[READY]),
            ],
            labels=[BUG, READY])
        project = self.forge_project("list", server)
        items = self.issues_mod.list_issues(self.config_for(project), project)
        self.assertEqual([101, 103], [i["number"] for i in items])
        gets = server.calls("GET", "/repos/owner/name/issues")
        self.assertTrue(gets)
        first = gets[0]
        self.assertEqual("all", first["query"].get("state", [""])[0])
        self.assertEqual("50", first["query"].get("limit", [""])[0])
        self.assertEqual("1", first["query"].get("page", [""])[0])
        self.assertEqual("token " + FAKE_TOKEN,
                         first["headers"].get("authorization"))

    def test_list_issues_follows_limit_pages(self):
        server = self.start_fake(
            issues=[forge_issue(300 + n, "Issue %d" % n, labels=[READY])
                    for n in range(1, 6)],
            labels=[READY], page_caps={"issues": 2})
        project = self.forge_project("pages", server)
        items = self.issues_mod.list_issues(self.config_for(project), project)
        self.assertEqual([301, 302, 303, 304, 305],
                         [i["number"] for i in items])
        gets = server.calls("GET", "/repos/owner/name/issues")
        self.assertEqual(["1", "2", "3"],
                         [g["query"].get("page", [""])[0] for g in gets])
        self.assertTrue(all(g["query"].get("limit", [""])[0] == "50"
                            for g in gets))

    def test_create_issue_sends_label_ids_and_creates_missing_label(self):
        server = self.start_fake(labels=[BUG], next_issue_number=301,
                                 next_label_id=99)
        project = self.forge_project("create", server)
        created = self.issues_mod.create_issue(
            self.config_for(project), project, "New forge issue", "Body text",
            labels=("bug", "ready"), assignees=("alice",))
        self.assertEqual(301, created.get("number"), created)
        label_posts = server.calls("POST", "/repos/owner/name/labels")
        self.assertEqual(1, len(label_posts), server.requests)
        self.assertEqual("ready", label_posts[0]["body"].get("name"))
        self.assertTrue(label_posts[0]["body"].get("color"),
                        label_posts[0]["body"])
        ready_id = [l["id"] for l in server.labels if l["name"] == "ready"][0]
        issue_posts = server.calls("POST", "/repos/owner/name/issues")
        self.assertEqual(1, len(issue_posts), server.requests)
        payload = issue_posts[0]["body"]
        self.assertEqual([BUG["id"], ready_id], payload.get("labels"), payload)
        self.assertTrue(all(isinstance(x, int) for x in payload["labels"]))
        self.assertEqual(["alice"], payload.get("assignees"))
        self.assertEqual("New forge issue", payload.get("title"))
        self.assertEqual("token " + FAKE_TOKEN,
                         issue_posts[0]["headers"].get("authorization"))
        # Label lookup happens before the issue is created.
        paths = [(r["method"], r["path_only"]) for r in server.requests]
        self.assertLess(
            paths.index(("POST", "/repos/owner/name/labels")),
            paths.index(("POST", "/repos/owner/name/issues")))

    def test_get_issue_and_update_issue_state_closed_open(self):
        server = self.start_fake(
            issues=[forge_issue(7, "Seven", labels=[BUG])], labels=[BUG])
        project = self.forge_project("upd", server)
        config = self.config_for(project)
        fetched = self.issues_mod.get_issue(config, project, 7)
        self.assertEqual(7, fetched.get("number"))
        self.assertIn(("GET", "/repos/owner/name/issues/7"),
                      [(r["method"], r["path_only"]) for r in server.requests])
        self.issues_mod.update_issue(config, project, 7, {"state": "closed"})
        self.assertEqual("closed", server.issues[0]["state"])
        self.issues_mod.update_issue(config, project, 7, {"state": "open"})
        self.assertEqual("open", server.issues[0]["state"])
        patches = server.calls("PATCH", "/repos/owner/name/issues/7")
        self.assertEqual([{"state": "closed"}, {"state": "open"}],
                         [p["body"] for p in patches])
        for record in server.requests:
            self.assertEqual("token " + FAKE_TOKEN,
                             record["headers"].get("authorization"), record)

    def test_set_issue_state_patches_label_ids_for_every_state(self):
        server = self.start_fake(
            issues=[forge_issue(7, "Seven", labels=[BUG])],
            labels=[BUG, READY], next_label_id=99)
        project = self.forge_project("states", server)
        self.write_store(project, [
            ticket_record("AP7", "Seven", github=7, state="open")])
        config = self.config_for(project)
        label_id = {l["name"]: l["id"] for l in server.labels}

        def patch_labels():
            patches = server.calls("PATCH", "/repos/owner/name/issues/7")
            return patches[-1]["body"].get("labels") or []

        self.issues_mod.set_issue_state(project, config, "AP7", "ready")
        self.assertEqual([label_id["bug"], label_id["ready"]], patch_labels())
        self.assertEqual("open", self.records(project)["AP7"]["state"])

        self.issues_mod.set_issue_state(project, config, "AP7", "in-progress")
        inprog_id = [l["id"] for l in server.labels
                     if l["name"] == "in-progress"][0]
        self.assertEqual([label_id["bug"], label_id["ready"], inprog_id],
                         patch_labels())
        self.assertEqual("in-progress", self.records(project)["AP7"]["state"])

        self.issues_mod.set_issue_state(project, config, "AP7", "draft")
        self.assertEqual([label_id["bug"]], patch_labels())
        self.assertEqual("draft", self.records(project)["AP7"]["state"])

        self.issues_mod.set_issue_state(project, config, "AP7", "open")
        self.assertEqual([label_id["bug"], label_id["ready"]], patch_labels())
        self.assertEqual("open", self.records(project)["AP7"]["state"])
        for patch in server.calls("PATCH", "/repos/owner/name/issues/7"):
            self.assertTrue(all(isinstance(x, int)
                                for x in patch["body"].get("labels") or []))

    def test_sync_pulls_pushes_and_closes_on_forgejo(self):
        server = self.start_fake(
            issues=[
                forge_issue(101, "Remote open", body="Open body",
                            labels=[BUG], assignees=[{"user_name": "alice"}]),
                forge_issue(102, "Remote progress", body="Progress body",
                            labels=[INPROGRESS]),
                forge_issue(103, "Remote closed", body="Closed body",
                            state="closed"),
                forge_issue(104, "Remote pull request", pull_request=True),
            ],
            labels=[BUG, READY, INPROGRESS], next_issue_number=201)
        project = self.forge_project("sync", server)
        self.write_store(project, [
            ticket_record("GH-103", "Remote closed", github=103, state="open",
                          description="Closed body"),
            ticket_record("AP1", "Local forge bug", type="bug", state="open",
                          description="Do it"),
        ])

        stats = self.sync(project)

        records = self.records(project)
        self.assertEqual("bug", records["GH-101"]["type"])
        self.assertEqual("draft", records["GH-101"]["state"])
        self.assertEqual(101, records["GH-101"]["github"])
        self.assertEqual("Open body", records["GH-101"]["description"])
        self.assertNotIn("forgejo", records["GH-101"])
        self.assertEqual("in-progress", records["GH-102"]["state"])
        self.assertNotIn("GH-104", records)
        self.assertEqual("done", records["GH-103"]["state"])
        self.assertIn("#103", records["GH-103"]["test"])
        self.assertEqual(2, stats["created"], stats)
        self.assertEqual(1, stats["closed"], stats)
        self.assertEqual(1, stats["pushed"], stats)
        self.assertEqual(201, records["AP1"]["github"])
        posts = server.calls("POST", "/repos/owner/name/issues")
        self.assertEqual(1, len(posts), posts)
        self.assertEqual({BUG["id"], READY["id"]},
                         set(posts[0]["body"].get("labels") or []))
        self.assertTrue(all(isinstance(x, int)
                            for x in posts[0]["body"].get("labels") or []))

    def test_sync_assignee_filter_is_client_side(self):
        server = self.start_fake(
            issues=[
                forge_issue(201, "Alice user_name", labels=[READY],
                            assignees=[{"user_name": "alice"}]),
                forge_issue(202, "Bob username", labels=[READY],
                            assignees=[{"username": "bob"}]),
                forge_issue(203, "Alice login", labels=[READY],
                            assignees=[{"login": "alice"}]),
                forge_issue(204, "Nobody", labels=[READY]),
            ],
            labels=[READY])
        project = self.forge_project(
            "assignee", server, extra_env='GITHUB_ISSUES_ASSIGNEE="alice"\n')
        self.write_store(project, [
            ticket_record("AP1", "Local task", state="open",
                          description="Do it")])

        self.sync(project)

        records = self.records(project)
        self.assertIn("GH-201", records)
        self.assertIn("GH-203", records)
        self.assertNotIn("GH-202", records)
        self.assertNotIn("GH-204", records)
        gets = server.calls("GET", "/repos/owner/name/issues")
        self.assertTrue(gets)
        for get in gets:
            self.assertNotIn("assignee", get["query"])
        posts = server.calls("POST", "/repos/owner/name/issues")
        self.assertEqual(1, len(posts), posts)
        self.assertEqual(["alice"], posts[0]["body"].get("assignees"))

    def test_sync_reopen_after_observed_close_preserves_proof(self):
        server = self.start_fake(
            issues=[forge_issue(110, "Reopen me", body="Body",
                                state="closed", labels=[BUG])],
            labels=[BUG, READY])
        project = self.forge_project("reopen", server)
        costs = {"version": 1, "sessions": {"ses_1": {"models": {
            "m1": {"agent": "coder", "input": 10, "cached_input": 2,
                   "output": 5}}}}}
        self.write_store(project, [
            ticket_record("AP110", "Reopen me", github=110, state="open",
                          description="Body", commit="abcdef1",
                          test="test_before_close", costs=costs,
                          sessions=["ses_1"])])

        first = self.sync(project)
        record = self.records(project)["AP110"]
        self.assertEqual("done", record["state"], record)
        self.assertEqual(1, first["closed"], first)

        server.issues[0]["state"] = "open"
        server.issues[0]["labels"] = [dict(BUG), dict(READY)]
        second = self.sync(project)
        record = self.records(project)["AP110"]
        self.assertEqual("open", record["state"], record)
        self.assertEqual(1, second["updated"], second)
        self.assertEqual("abcdef1", record["commit"])
        self.assertEqual("GitHub-Issue #110 geschlossen", record["test"])
        self.assertEqual(costs, record["costs"])
        self.assertEqual(["ses_1"], record["sessions"])
        self.assertEqual(110, record["github"])

        self.sync(project)
        self.assertEqual("open", self.records(project)["AP110"]["state"])
        for record in server.requests:
            self.assertEqual("token " + FAKE_TOKEN,
                             record["headers"].get("authorization"), record)

    def test_errors_are_readable_and_never_leak_the_token(self):
        server = self.start_fake(issues=[], labels=[])
        server.httpd.issues_get_status = 401
        server.httpd.issues_get_message = "Bad credentials"
        project = self.forge_project("err", server)
        with self.assertRaises(self.gh.GitHubError) as caught:
            self.issues_mod.list_issues(self.config_for(project), project)
        message = str(caught.exception)
        self.assertIn("401", message)
        self.assertIn("Bad credentials", message)
        self.assertNotIn(FAKE_TOKEN, message)
        gets = server.calls("GET", "/repos/owner/name/issues")
        self.assertEqual("token " + FAKE_TOKEN,
                         gets[0]["headers"].get("authorization"))


# ===================================================================== D pulls
class ForgePullRequestTest(ForgeCase):
    """Forgejo pull requests: create, find, merged detection, merge, package."""

    def setUp(self):
        super().setUp()
        os.environ["GITHUB_TOKEN"] = FAKE_TOKEN

    def pr_project(self, name, server, origin="https://codeberg.org/owner/name.git",
                   extra_env=""):
        return self.make_project(
            name, origin=origin,
            env_extra=('GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n'
                       'GITHUB_BASE="main"\nGITHUB_API="%s"\n'
                       % server.base) + extra_env)

    def test_create_pull_request_posts_forgejo_payload_and_builds_codeberg_url(self):
        server = self.start_fake(next_pr_number=42)
        project = self.pr_project("pr-create", server)
        result = self.gh.create_pull_request(
            project_path=str(project), repo="owner/name", head="feature/x",
            base="main", title="Forge PR", body="Body", api=server.base,
            token=FAKE_TOKEN)
        self.assertEqual(42, result.get("number"), result)
        self.assertEqual("https://codeberg.org/owner/name/pulls/42",
                         result.get("url"), result)
        posts = server.calls("POST", "/repos/owner/name/pulls")
        self.assertEqual(1, len(posts), server.requests)
        self.assertEqual({"title": "Forge PR", "head": "feature/x",
                          "base": "main", "body": "Body"}, posts[0]["body"])
        self.assertEqual("token " + FAKE_TOKEN,
                         posts[0]["headers"].get("authorization"))

    def test_create_pull_request_error_is_readable_and_leaks_no_token(self):
        server = self.start_fake()
        server.httpd.pr_create_status = 422
        server.httpd.pr_create_message = "Validation Failed"
        project = self.pr_project("pr-err", server)
        with self.assertRaises(self.gh.GitHubError) as caught:
            self.gh.create_pull_request(
                project_path=str(project), repo="owner/name", head="feature/x",
                base="main", title="t", body="b", api=server.base,
                token=FAKE_TOKEN)
        message = str(caught.exception)
        self.assertIn("422", message)
        self.assertIn("Validation Failed", message)
        self.assertNotIn(FAKE_TOKEN, message)
        posts = server.calls("POST", "/repos/owner/name/pulls")
        self.assertEqual("token " + FAKE_TOKEN,
                         posts[0]["headers"].get("authorization"))

    def test_merged_pull_request_finds_by_head_ref_across_pages(self):
        server = self.start_fake(
            pulls=[
                forge_pr(60, "feature/other", state="closed"),
                forge_pr(61, "feature/x", state="closed", merged=True,
                         merged_at="2027-01-01T00:00:00Z"),
            ],
            page_caps={"pulls": 1})
        project = self.pr_project("merged", server)
        result = self.gh.merged_pull_request(project, "feature/x")
        self.assertTrue(result["found"], result)
        self.assertTrue(result["merged"], result)
        self.assertEqual(61, result["number"])
        self.assertEqual("https://codeberg.org/owner/name/pulls/61",
                         result["url"])
        gets = server.calls("GET", "/repos/owner/name/pulls")
        self.assertTrue(any(g["query"].get("state", [""])[0] == "all"
                            for g in gets), gets)
        # The detail request is not part of the list-filtered `gets` above
        # (its path ends in /pulls/61, not /pulls); check all GET requests.
        # endswith also tolerates an /api/v1 prefix on the API base.
        all_gets = server.calls("GET")
        self.assertTrue(
            any(g["path_only"].rstrip("/").endswith("/repos/owner/name/pulls/61")
                for g in all_gets),
            [g["path_only"] for g in all_gets])

    def test_merged_pull_request_falls_back_to_merged_at(self):
        server = self.start_fake(pulls=[
            forge_pr(62, "feature/x", state="closed", merged=False,
                     merged_at="2027-01-02T00:00:00Z")])
        project = self.pr_project("merged-at", server)
        result = self.gh.merged_pull_request(project, "feature/x")
        self.assertTrue(result["found"], result)
        self.assertTrue(result["merged"], result)
        self.assertEqual(62, result["number"])

    def test_unmerged_pull_request_reports_merged_false(self):
        server = self.start_fake(pulls=[
            forge_pr(63, "feature/x", state="open", merged=False)])
        project = self.pr_project("not-merged", server)
        result = self.gh.merged_pull_request(project, "feature/x")
        self.assertTrue(result["found"], result)
        self.assertFalse(result["merged"], result)

    def merge_setup(self, name):
        server = self.start_fake(
            pulls=[
                forge_pr(70, "feature/other"),
                forge_pr(71, "feature/x"),
            ],
            page_caps={"pulls": 1})
        project = self.pr_project(name, server)
        return server, project

    def test_merge_pull_request_posts_squash_do_and_succeeds(self):
        server, project = self.merge_setup("merge-ok")
        ok, message, result = self.gh.merge_pull_request(project, "feature/x")
        self.assertTrue(ok, message)
        self.assertIn("automatisch gemergt", message)
        self.assertEqual(71, result.get("number"), result)
        self.assertFalse(result.get("conflict"), result)
        merges = [r for r in server.requests
                  if r["path_only"] == "/repos/owner/name/pulls/71/merge"]
        self.assertEqual(1, len(merges), server.requests)
        self.assertEqual("POST", merges[0]["method"])
        self.assertEqual("squash", (merges[0]["body"] or {}).get("Do"))
        self.assertEqual("token " + FAKE_TOKEN,
                         merges[0]["headers"].get("authorization"))

    def test_merge_pull_request_http_conflict(self):
        server, project = self.merge_setup("merge-409")
        server.httpd.merge_status = 409
        server.httpd.merge_message = "Conflict"
        ok, message, result = self.gh.merge_pull_request(project, "feature/x")
        self.assertFalse(ok, message)
        self.assertTrue(result.get("conflict"), result)
        self.assertEqual(71, result.get("number"), result)

    def test_merge_pull_request_merged_false_is_conflict(self):
        server, project = self.merge_setup("merge-false")
        server.httpd.merge_payload = {"merged": False,
                                      "message": "not mergeable"}
        ok, message, result = self.gh.merge_pull_request(project, "feature/x")
        self.assertFalse(ok, message)
        self.assertTrue(result.get("conflict"), result)
        self.assertEqual(71, result.get("number"), result)

    # ---------------------------------------------------------- complete_package
    def complete_project(self, name, server, branch):
        bare = self.base / "bare" / (name + ".git")
        bare.parent.mkdir(parents=True, exist_ok=True)
        seed = self.base / "seed" / name
        seed.mkdir(parents=True)
        (seed / "README.md").write_text("seed\n", encoding="utf-8")
        real_git(seed, "init", "-q", "-b", "main")
        real_git(seed, "add", "-A")
        real_git(seed, "commit", "-q", "-m", "seed")
        real_git(bare.parent, "init", "-q", "--bare", "-b", "main", str(bare))
        real_git(seed, "push", "-q", str(bare), "main")
        real_git(bare, "symbolic-ref", "HEAD", "refs/heads/main")

        project = self.pr_project(name, server)
        # Offline transport: the real origin stays codeberg.org (detection)
        # while fetch/push are rewritten to the local bare repository.
        real_git(project, "config",
                 "url.file://%s.insteadOf" % bare,
                 "https://codeberg.org/owner/name.git")
        real_git(project, "fetch", "-q", "origin")
        real_git(project, "reset", "-q", "--hard", "origin/main")
        real_git(project, "symbolic-ref", "refs/remotes/origin/HEAD",
                 "refs/remotes/origin/main")
        real_git(project, "checkout", "-q", "-b", branch)
        (project / "arbeit.txt").write_text("work\n", encoding="utf-8")
        real_git(project, "add", "-A")
        real_git(project, "commit", "-q", "-m", "AP work")
        return project, bare

    def test_complete_package_pr_only_on_forgejo(self):
        server = self.start_fake(next_pr_number=42)
        project, bare = self.complete_project("pkg-ok", server, "feature/forge")
        tip = real_git_out(project, "rev-parse", "HEAD")

        performed, ok, message, result = self.gh.complete_package(
            project, "feature/forge", package_id="F1")

        self.assertTrue(performed, message)
        self.assertTrue(ok, message)
        self.assertEqual("feature/forge", result["branch"])
        self.assertEqual("https://codeberg.org/owner/name/pulls/42",
                         result["pr_url"], result)
        remote_tip = real_git_out(bare, "rev-parse", "refs/heads/feature/forge")
        self.assertEqual(tip, remote_tip)
        posts = server.calls("POST", "/repos/owner/name/pulls")
        self.assertEqual(1, len(posts), server.requests)
        self.assertEqual("feature/forge", posts[0]["body"].get("head"))
        self.assertEqual("main", posts[0]["body"].get("base"))
        merges = [r for r in server.requests if r["path_only"].endswith("/merge")]
        self.assertEqual([], merges)

    def test_complete_package_reuses_existing_open_pr_across_pages(self):
        server = self.start_fake(
            pulls=[
                forge_pr(76, "feature/other"),
                forge_pr(77, "feature/forge"),
            ],
            page_caps={"pulls": 1})
        server.httpd.pr_create_status = 422
        server.httpd.pr_create_message = "pull request already exists"
        project, _bare = self.complete_project("pkg-idem", server, "feature/forge")

        performed, ok, message, result = self.gh.complete_package(
            project, "feature/forge", package_id="F1")

        self.assertTrue(performed, message)
        self.assertTrue(ok, message)
        self.assertEqual("https://codeberg.org/owner/name/pulls/77",
                         result["pr_url"], result)
        gets = server.calls("GET", "/repos/owner/name/pulls")
        self.assertTrue(any(
            g["query"].get("state", [""])[0] == "open"
            and g["query"].get("limit", [""])[0] == "50"
            for g in gets), gets)
        self.assertIn("2", [g["query"].get("page", [""])[0] for g in gets])


# ===================================================================== E UI
class StatusAndWebLinkTest(ForgeCase):
    """status() exposes host/scheme; web links are built from them."""

    def test_status_exposes_codeberg_host_and_scheme(self):
        project = self.make_project(
            "status-cb", origin="https://codeberg.org/owner/name.git",
            env_extra='GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n')
        view = self.gh.status(project, remote=False)
        self.assertEqual("codeberg.org", view.get("host"), view)
        self.assertEqual("https", view.get("scheme"), view)

    def test_status_defaults_to_github_host_and_scheme(self):
        project = self.make_project("status-default", origin=None)
        view = self.gh.status(project, remote=False)
        self.assertEqual("github.com", view.get("host"), view)
        self.assertEqual("https", view.get("scheme"), view)

    def test_project_list_issue_link_uses_host_and_scheme(self):
        text = (WEB / "nova-project-list.js").read_text(encoding="utf-8")
        snippet = self._snippet(text, "function nvpGithubIssueLink")
        number_fn = self._snippet(text, "function nvpGithubIssueNumber")
        # Exact concatenation, in this order: a swapped scheme/host or a
        # hardcoded github.com prefix must not pass.
        self.assertIn(
            "scheme + '://' + host + '/' + repo + '/issues/' + number",
            snippet)
        self.assertIn(
            "var host = String((target && target.host) || '').trim() "
            "|| 'github.com';", snippet)
        self.assertIn(
            "var scheme = String((target && target.scheme) || '').trim() "
            "|| 'https';", snippet)
        self.assertIsNone(
            re.search(r"https://github\.com/['\"]\s*\+", snippet), snippet)

        node = shutil.which("node")
        if not node:
            self.skipTest("node not available to execute nvpGithubIssueLink")
        script = "\n".join([
            "function el(tag, attrs, text) { return {tag: tag, attrs: attrs,"
            " text: text, addEventListener: function () {}}; }",
            "function setAttrTxVars() {}",
            number_fn,
            snippet.rstrip(),
            "var cases = [",
            "  [{id: 'GH-7'}, {repo: 'owner/name'}],",
            "  [{id: 'GH-7'}, {repo: 'owner/name', host: 'codeberg.org',"
            " scheme: 'https'}],",
            "  [{github: 9}, {repo: 'owner/repo', host: 'forge.internal',"
            " scheme: 'http'}],",
            "  [{id: 'GH-7'}, 'owner/name'],",
            "];",
            "var hrefs = cases.map(function (c) {"
            " var a = nvpGithubIssueLink(c[0], c[1]);"
            " return a ? a.attrs.href : null; });",
            "console.log(JSON.stringify(hrefs));",
        ])
        proc = subprocess.run([node, "-e", script], capture_output=True,
                              text=True, timeout=30, check=False)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        hrefs = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual([
            "https://github.com/owner/name/issues/7",
            "https://codeberg.org/owner/name/issues/7",
            "http://forge.internal/owner/repo/issues/9",
            "https://github.com/owner/name/issues/7",
        ], hrefs)

    def test_project_status_link_button_uses_host_and_scheme(self):
        text = (WEB / "nova-project-status.js").read_text(encoding="utf-8")
        snippet = self._snippet(text, "function nvpGithubSection")
        # Exact link URL expression and defaults: a swapped scheme/host or
        # a hardcoded github.com prefix must not pass.
        self.assertIn(
            "scheme + '://' + host + '/' + value + '.git'", snippet)
        self.assertIn(
            "var host = String(g.host || '').trim() || 'github.com';",
            snippet)
        self.assertIn(
            "var scheme = String(g.scheme || '').trim() || 'https';",
            snippet)
        self.assertIsNone(
            re.search(r"https://github\.com/['\"]\s*\+", snippet), snippet[:500])

    @staticmethod
    def _snippet(text, marker):
        start = text.index(marker)
        nxt = text.find("\nfunction ", start + len(marker))
        return text[start:nxt if nxt >= 0 else len(text)]


# ============================================================ preserved GitHub
class PreservedGithubBehaviorTest(ForgeCase):
    """Behavior that must stay green exactly as before this feature."""

    def test_parse_remote_url_github_and_file_rules_unchanged(self):
        self.assertEqual("owner/name", self.gh.parse_remote_url(
            "https://github.com/owner/name.git"))
        self.assertEqual("owner/my.repo", self.gh.parse_remote_url(
            "git@github.com:owner/my.repo.git"))
        self.assertIsNone(self.gh.parse_remote_url("file:///tmp/repo.git"))
        with self.assertRaises(ValueError):
            self.gh.parse_remote_url("https://github.com/owneronly")

    def test_read_config_missing_file_defaults_unchanged(self):
        project = self.base / "nowhere"
        project.mkdir()
        config = self.gh.read_config(str(project / ".vibe" / "project.env"))
        self.assertFalse(config["enabled"])
        self.assertEqual("", config["repo"])
        self.assertEqual(OFFICIAL_API, config["api"])

    def test_env_token_wins_and_stored_token_stays_official_only(self):
        project = self.make_project("preserved", origin=None)
        self.gh.save_project_token(project, STORED_TOKEN)
        os.environ["GITHUB_TOKEN"] = ENV_TOKEN
        self.assertEqual(ENV_TOKEN, self.gh.token_for_rest(OFFICIAL_API, project))
        self.assertEqual(ENV_TOKEN, self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))
        os.environ.pop("GITHUB_TOKEN", None)
        self.assertEqual(STORED_TOKEN, self.gh.token_for_rest(OFFICIAL_API, project))
        self.assertEqual("", self.gh.token_for_rest(
            "http://127.0.0.1:9/v3", project))


if __name__ == "__main__":
    unittest.main()
