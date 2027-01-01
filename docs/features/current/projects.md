# Projects and development directories

Status: current as of 2026-11-25 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Vibe lists projects from a set of development roots. A project is identified
by Git metadata or a `.vibe` configuration. Scanning only reads directory
metadata; it never runs builds, installations, or project commands.

## Development roots

- The roots are the effective default folder plus extra paths stored under
  `roots` in `<state>/vibe.json`. The effective default is the `workspace`
  entry of that file when it names an existing directory that is not a
  broad/system/home path, otherwise the configured Vibe workspace.
- Each `GET /api/roots` row carries `path`, `fixed`, `projects`,
  `vibe_workspace`, and `preferred`. `vibe_workspace` is true only for the
  configured Vibe workspace path (compared by `realpath`), not for a stored
  `workspace` override. Exactly one row has `preferred: true`: the last
  configured root that is not the Vibe workspace, or the Vibe workspace when
  no other root exists. New-project forms preselect this row so project
  sources stay separate from Vibe runtime data.
- `vibe roots add <path>` and `vibe roots rm <path>` change the extras. Paths
  are compared by `realpath`, so the same directory is not added twice.
- The default folder can be removed once another root exists: the first other
  root becomes the new default (`workspace` in `<state>/vibe.json`). Without
  another root the removal is refused. Only the configuration changes; no
  file or folder on disk is deleted.
- Broad or system locations are rejected with a clear message (`BAD_ROOTS`:
  `/`, `/usr`, `/etc`, `/tmp`, `/home`, `/var`), as is the user's home
  directory. The error names the rule — a development folder contains the
  project folders as subfolders; system folders and the home directory itself
  are too broad — and gives a valid example path. Removing a root never
  deletes project files.
- The dashboard's development-folder step shows the effective workspace,
  install, log (runtime) and data locations from `GET /api/paths`. If that
  read-only request fails, the step shows a short note instead and keeps the
  roots list, add/scan/remove and browse controls usable. The step can browse
  the filesystem (directories only), create missing folders and add them.
  Creating a folder is idempotent and never deletes anything (`GET/POST
  /api/fs`).

## Discovery

- A scan looks at immediate subdirectories only and accepts a directory when it
  contains `.git` or `.vibe`. A root that is itself such a project (`.git`
  directory or file, or `.vibe`) is listed too, named by its folder basename;
  it is counted for that root in the web UI and in `vibe roots`/`vibe scan`
  and deduplicated by real path like any child.
- A repository root that is not yet initialized appears in the
  `Nicht für vibe vorbereitet` hint like any other uninitialized project.
- Symlink aliases collapse by resolved path, so one project appears once.
- Duplicate project names remain distinct under a `name@root` key; the UI shows
  that qualified name.
- The list shows name, type, branch, changes, open packages, run status, and
  the latest commit. `vibe_git.git_info()` returns the commit as structured
  `hash`, `message`, and `relative` fields without truncating the message;
  `vibe_git.format_commit()` joins the present parts cleanly (no empty
  parentheses) and `vibe list`/`vibe status` print the full line. The project
  row exposes the object as `last_commit` and keeps the formatted compatibility
  string as `last`; the overview truncates only the message as described in
  [Dashboard UI shell](ui-shell.md) (`GH-461`).
- The setup step's folder explanation states this rule: the folder contains
  project folders as subfolders, and a folder that is itself a repository
  counts as a project.

## Type resolution

`TYPE` in `<project>/.vibe/project.env` wins. Otherwise markers decide:
`gradlew` → android, `pubspec.yaml` → flutter, `package.json` → web,
`pyproject.toml` → python, `docker-compose.yml`/`compose.yaml` → docker; else generic.

The selectable project types come from the same template directory list
(`vibe.types()`, exposed as `GET /api/types`) for project creation, the
new-project form, and the project settings. The settings type select shows
those types and additionally the stored type when it has no template (legacy),
so a project is never silently displayed as `generic`. An empty type list falls
back to `generic`. Help text exists for `generic`, `android`, `docker`, `web`,
`rebuild`, `swift`, `python`, `node`, `rust`, and `go`; types without an entry
use a neutral fallback naming the actual stored type.

## Preparing, creating, cloning

- `vibe init <name> [type]` copies `templates/common` and `templates/<type>`
  into an existing directory without overwriting files, ensures `.gitignore`
  excludes `.vibe/`, and does not commit. For a known type it persists
  `TYPE=<type>` in `<project>/.vibe/project.env`, preserving all other keys and
  leaving an unchanged environment file byte-identical. A requested type that
  has no template and differs from the stored type is rejected with an error
  naming the requested type; the stored type is not rewritten to `generic`.
  Requesting the stored type without a template (or omitting the type) keeps
  `TYPE`, copies no type template, and prints the actual type name.
- The project settings change a type through `POST /api/init`. Validation
  matches `POST /api/new`: an unknown requested type other than the stored type
  answers HTTP 400 with `error.code` `type_unknown` and names both the requested
  and the available types. Omitting the type or naming the stored legacy type
  keeps `TYPE` and copies no other template.
- `vibe new` creates the directory under the effective default development
  folder, runs `git init` plus an initial commit, and then turns the repository
  into a real clone of the managed local bare remote (`$VIBE_DATA`): `origin`
  points at the bare repository, and the base branch tracks `origin` with
  `origin/HEAD` set. The worktree and ignored `.vibe` files are preserved. If
  the data root is not usable the project is still created; the next run
  prepares the remote.
- `POST /api/new` creates the first project in the default development folder
  unless an optional `folder` string names a configured development root
  (`GET /api/roots`). Missing, empty, or non-string values keep the default.
  A path that does not exist answers `path_not_found`, a file answers
  `path_not_directory`, and a directory outside the roots answers
  `folder_not_root` (all HTTP 400). `project_exists` is checked inside the
  selected folder only. Internally, `cmd_new` accepts the same optional
  `folder` keyword without a separate `vibe new` flag; it only expands `~` and
  makes the path absolute and does not check roots or existence (it creates
  the path as needed), because that validation belongs to `POST /api/new`. The
  finish form in the setup assistant and the *Neues Projekt* card on the home
  view expose the roots as a choice (`GH-378`). Both preselect the
  `preferred` root and show a visible warning while the Vibe workspace is
  selected, so runtime data and project sources stay apart (`GH-453`).
- `vibe remote-clone <project|path> [--base <branch>]` establishes the same
  clone-equivalent tracking for an existing local project without replacing
  `.git`, so local branches, hooks, and configuration survive. It refuses
  GitHub projects, foreign origins, missing data roots, and non-repositories.
- `vibe clone <url> [name] [--branch <branch>]` checks out a repository, adds
  missing template files, keeps non-managed environment keys, remaps project
  agents to local agents, and stores repositories with an `owner/name` slug on
  `github.com`, Codeberg, or a self-hosted Forgejo host as `GITHUB_ENABLED=1`
  with `GITHUB_REPO=<owner/name>` (`GH-559`). It does not commit the adopted
  changes.
- The web template ships `templates/web/README.md` with concrete `Start`
  (`npm start`, default port 8080 and URL `http://127.0.0.1:8080`, `PORT`
  override) and `Tests` (`npm test`) sections (`GH-454`). `vibe new <name> web`
  copies it with `{{NAME}}` replaced.

## Project assistant and detail view

The assistant (`bin/vibe_guide.py`) walks through eight questions and writes
`SPEC.md`. It creates a missing `AGENTS.md`, `.vibe/project.env`, and
`README.md` without overwriting existing content. A missing `README.md` is
taken from the project type's template when one exists (for example the web
template with its start/test instructions, `GH-454`); otherwise the generic
assistant README is written. Newly created root `README.md` and/or `SPEC.md`
are committed immediately with the message
`chore: Projektassistent-Dokumente (README.md, SPEC.md) übernehmen`; only the
newly created documents are staged, pre-existing files and other dirty files
stay untouched, and a missing repository or failed commit does not fail the
assistant. Drafts are only applied on an explicit action.

Generated `SPEC.md` headings, boilerplate, placeholder, and the fallback
`README.md` follow the effective global UI language (there is no per-project
language). German UI writes eight German headings (`Produktziel`,
`Zielgruppe und Nutzung`, `Funktionsumfang`, `Nicht im Umfang`,
`Zielumgebung`, `Qualität und Abnahme`, `Festgelegte Entscheidungen`,
`Offene Fragen`) with German boilerplate and README; English UI keeps the
eight existing English headings with English boilerplate and README. Existing
legacy `SPEC.md` files with English headings remain readable and fillable in
both languages without duplicating sections, and generated German headings are
read and updated in German mode. After `POST /api/language`, the next guide
save uses the new language (`GH-459`).

In the assistant tab (*Beschreibung*), optional steps (`entscheidungen`,
`offene_fragen`) are marked `(optional)` in the heading and step overview and
carry `data-nv-guide-step-optional`; required steps have no suffix. The
progress line counts required steps and names optional steps separately (for
example `1/6 required steps · 2 optional`), and a note explains that *Mit
Agent entwerfen* requires a configured model in OpenCode (`GH-417`).

The project detail view has five tabs: overview, work, output, assistant
(labelled "Beschreibung"), and settings (labelled `Projekt-Einstellungen` /
`Project settings`, distinct from the global navigation's `Globale
Einstellungen` / `Global settings`, `GH-418`; `bin/web/nova-project.js`).

## Discrepancy note

F9.md's file list and F13.md's four tabs are historical; the current detail
view has five tabs.

## Entry points

- CLI: `vibe roots`, `vibe types`, `vibe init`, `vibe new`, `vibe clone`,
  `vibe remote-clone`.
- HTTP: `/api/roots`, `/api/paths`, `/api/init`, `/api/new`, `/api/types`,
  `/api/clone`, `/api/guide` (project assistant).
- Files: `<state>/vibe.json`, `<project>/.vibe/project.env`,
  `templates/<type>/`.

## Records

- [F2](../F2.md) — project detail and editable feedback
- [F9](../F9.md) — project assistant for the functional setup
- [F13](../F13.md) — restructured project detail
- [GH-418](../GH-418.md) — distinct project/global settings names and context-specific save labels
- [F14](../F14.md) — project type "Rebuild"
- [AP15](../AP15.md) — fast project view opening
- [V-008](../V-008.md) — project management and template regression checks
- [GH-415](../GH-415.md) — development folder rule and example; root project discovery
