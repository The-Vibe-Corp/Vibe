# Independent Review — GH-413

Round 1. Reviewer: independent code-reviewer subagent (read-only).
Base commit `28e6d81`, branch `feature/m0p/gh-413`, change set uncommitted at review time.
Supplied checks: `bash scripts/verify.sh quick` → green, exit 0; `python3 -m unittest tests.unit.test_documentation_contract tests.unit.test_license tests.unit.test_import_manifest` → 29 tests OK.

## Summary

Documentation-only work package addressing PO-Finding 6. All three ticket expectations are met, all new factual claims match the implementation and `SPEC.md`, the change set is confined to relevant documentation, and the supplied checks are green. No Critical, High, or Medium findings.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 3 (suggestions only)

## Reviewed change set

Base commit `28e6d81`; uncommitted working tree on `feature/m0p/gh-413` plus one untracked file:

| File | Change |
|---|---|
| `README.md` | `-b dev` in both clone blocks; headless note in *Before you start*; new *Vibe on a remote VM or headless* section with *Access token and password* |
| `docs/INSTALLATION.md` | `-b dev` in both clone blocks; new *Headless and remote access* section |
| `docs/DEVELOPMENT.md` | `-b dev` in clone block |
| `docs/handbuch.md` | New German subsection *Auf einer Remote-VM oder ohne Browser* |
| `docs/features/README.md` | Index entry under *Installation, update, and release* |
| `docs/import-manifest.json` | `aenderungen` entry for GH-413 |
| `docs/features/GH-413.md` | New (untracked) feature record |

`git diff --stat 28e6d81` and `git status --short` confirm no other files changed, no program files touched, no secrets introduced.

## Acceptance criteria

| Criterion | Status | Implementation evidence | Verification evidence |
|---|---|---|---|
| README adapted to actual repository and `dev` branch | PASS | `README.md:76`, `README.md:231`, explanation `README.md:81`; mirrored at `docs/INSTALLATION.md:45,51,66,71` and `docs/DEVELOPMENT.md:8,12` | All 5 user-facing `git clone` commands in docs use `-b dev` (grep). Canonical URL intentionally remains `The-Vibe-Corp/Vibe`; `github.com/m0p/Vibe` named as fork/mirror. Verified `dev` is default: `origin/HEAD` → `refs/remotes/origin/dev`, `origin` = `https://github.com/The-Vibe-Corp/Vibe.git`; rationale in `docs/features/GH-413.md:29-37`. |
| Section on starting Vibe on a remote VM / headless and opening in browser | PASS | `README.md:65`, `README.md:91-107`; `docs/INSTALLATION.md:75-95`; `docs/handbuch.md:61-86` | `--no-start` exists (`scripts/setup-vibe.py:2296-2300`, help text :422/:666; effect :2986); default bind `127.0.0.1` port `8787` (`src/vibe/vibe_paths.py:56-58`); `vibe ui` CLI (`src/vibe/vibe_cli.py:1991-2001,2058-2060`, `src/vibe/vibe_cli_usage.py:56`); SSH tunnel `ssh -L 8787:127.0.0.1:8787 user@vm` + local browser URL is correct; anchor `#vibe-on-a-remote-vm-or-headless` matches heading `README.md:91` and link `docs/INSTALLATION.md:95`. |
| Hint how to set / recover token or password | PASS | `README.md:109-111`; `docs/INSTALLATION.md:93`; `docs/handbuch.md:66-71,52-59` | `vibe ui` prints `http://<bind>:<port>/#t=<token>` (`src/vibe/vibe_cli.py:2096-2102`); token file `runtime/web.token` with default `workspace/_logs` (`src/vibe/vibe_paths.py:382-385,492-493`; `scripts/setup-vibe.py:1205-1207`, `DEFAULT_WORKSPACE_NAME = "vibe-workspace"` :170; `docs/betrieb.md:57`); regeneration on start (`src/vibe/vibe_web.py:191-201`, except internal `VIBE_WEB_KEEP_TOKEN=1` restart); login accepts token or password (`src/vibe/vibe_web.py:2477-2485`); `vibe ui password [set|clear|status]` (`src/vibe/vibe_cli.py:1974-1990`, `src/vibe/vibe_cli_usage.py:57,73`). |
| SPEC compliance / no public remote access suggested | PASS | `README.md:107`, `docs/INSTALLATION.md:91`, `docs/handbuch.md:85-86`, `docs/features/GH-413.md:38-41,57-61` | `SPEC.md:244-248` puts only "Public remote access to the dashboard" out of scope. New docs explicitly exclude internet exposure and recommend loopback + SSH tunnel or local-network bind with IP literal, allowlist (`docs/SECURITY.md:8-9`), and password. Consistent with existing AP13 bind capability (`src/vibe/vibe_paths.py:122-150`). |
| Documentation consistency, language/tone, feature doc, manifest | PASS | English in README/INSTALLATION/DEVELOPMENT/feature doc; German in handbuch/manifest; `docs/features/README.md:186`; `docs/import-manifest.json:3696-3709`; `docs/features/GH-413.md:1-61` | Manifest `dateien` lists exactly the 6 modified + 1 new file; `files` hashes unchanged (only program files covered), consistent with `test_import_manifest.py:47-68`. Links `docs/SECURITY.md` and `docs/TROUBLESHOOTING.md` exist. `docs/features/GH-413.md` is proportional (outcome, decisions, verification, limitations). |

**Supplied verification (not re-run, per orchestrator):** `bash scripts/verify.sh quick` → green, exit 0 (141 manifest files OK, syntax checks, no-secrets); `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.unit.test_documentation_contract tests.unit.test_license tests.unit.test_import_manifest` → 29 tests OK; tester cross-check of documented commands/paths against source, links/anchors, consistency matrix, no test changes (appropriate for a documentation-only change per `SPEC.md:242` and `AGENTS.md`).

## Required fixes

None.

## Optional suggestions (Minor, non-blocking)

1. **`docs/grenzen.md:20-21` wording drift.** It still says "Ein öffentlicher oder entfernter Zugriff auf das Dashboard ist nicht vorgesehen", which read literally conflicts with the new SSH-tunnel/LAN sections (`README.md:99-107`, `docs/handbuch.md:73-86`), even though `SPEC.md:247` excludes only *public* remote access. Suggest updating it to "öffentlicher Zugriff aus dem Internet" to keep German docs consistent.
2. **Bind address precision.** `validate_bind` accept IPv4 literals only (`"localhost"` aside) and reject IPv6 (`src/vibe/vibe_paths.py:122-150`), while `README.md:107`, `docs/INSTALLATION.md:91`, and `docs/handbuch.md:82` say "IP literal". Adding "IPv4" and a concrete example (e.g. `vibe ui --bind 192.168.1.20`) would prevent failed attempts with IPv6 or confusion about the `<IP-literal>` placeholder.
3. **Living-doc cross-link.** `docs/features/current/install-release.md:123-135` lists related records but not GH-413; adding the GH-413 record there would improve discoverability of the new headless/remote instructions.

## Verification limits

Review was read-only; the supplied `verify.sh quick` and unit-test results were accepted as reported and not re-executed. No live installation or remote VM SSH/browser session was exercised; correctness of commands and paths was established by code inspection. Feature-doc verification note (`docs/features/GH-413.md:45-55`) documents source cross-checks without line numbers, supplemented by the tester evidence supplied by the orchestrator.

Verdict: PASS
