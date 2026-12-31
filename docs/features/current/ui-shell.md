# Dashboard UI shell

Status: current as of 2026-12-13 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

The dashboard is a single-page app rendered by `bin/web/nova-*.js`. Its shell
keeps global navigation, contextual panels, notifications, and answers visible
without a static sidebar.

## Header and navigation

- The header has five areas: Start, Agenten & Teams, Aktivität, Auswertungen,
  and Globale Einstellungen (`Global settings`). The global settings area is
  visibly distinguished from the project settings tab
  (`Projekt-Einstellungen` / `Project settings`, `GH-418`). On narrow screens a
  menu button opens the same navigation.
  The former Agents area was renamed in `GH-257`; it now hosts the primary
  Agents tab, a Teams tab, and — while the `models` feature is enabled — a
  Models tab (`GH-264`). The Agents tab's own page heading reads `Agenten`
  (`Agents`); only the main navigation keeps the view name `Agenten & Teams`
  (`GH-275`).
- There is no permanent sidebar. Context, editing, prices, and the question
  mailbox open in a situational right-side panel. The shared controller
  `NV.sidebar` closes a panel with ×, `Escape`, or a click on its background.
- Modal panels (the shared edit view and confirmation dialogs) mark the
  background inert while open: `main`, the header, and other visible body
  content cannot be focused or operated (`GH-418`). Their own panel and scrim
  stay usable; open dialogs, the chat root, and toasts are exempt. Closing the
  modal clears the marking, or recalculates it if another modal panel remains
  open.
- Header actions (setup, theme, animations, notifications, questions, sandbox
  warning) show a visible text label next to their glyph on desktop widths;
  below 1400 px the text is hidden in favor of the glyph plus `aria-label` and
  tooltip (`GH-418`). Their accessible names include the visible label, e.g.
  `Darstellung wechseln`/`Toggle theme` and `Meldungen anzeigen`/`Show notifications`.
- Dashboard and opencode status are shown in the header. There is exactly one
  dashboard surface; the former legacy shell was removed (`GH-210`).

<img src="../../screenshots/dashboard-light.png" alt="Vibe Home view in light theme with the five-area header and demo projects" width="700">

*The header with its five areas above the Home view in the light theme, using fictional demo data.*

## Setup assistant

- `#/setup` (`ON-1`, `GH-289`) is a guided, reopenable six-step checklist from
  a fresh installation to the finished setup: System check, OpenCode, Vibe agent,
  Security (sandbox), Development folder, and Finish (`GH-339`, `GH-341`). The
  former *First project* and *First work package* steps no longer exist; their
  forms and the optional project guide live in the Finish step.
- The optional project guide marks its two optional steps (`entscheidungen`,
  `offene_fragen`) as `(optional)` in the setup fields, in the assistant tab
  (*Beschreibung*) headings, and in its step navigation; required steps carry
  no suffix. The assistant progress line reports required and optional counts
  separately (for example `1/6 required steps · 2 optional`) and its
  Description tab notes that *Mit Agent entwerfen* (*Draft with agent*)
  requires a configured model in OpenCode (`GH-417`).
- The Vibe agent step follows OpenCode and is required. It reports `done` only
  when a global agent holds the `vibe` role and has a model. The panel orders
  name, model choice, and prompt, offers only usable models as buttons, keeps
  mode, permissions, and subagent grants out of the UI, and prefills an editable
  default prompt once a model is chosen. The server writes `mode: primary`, the
  full write/shell preset, and `subagent * allow`; `POST
  /api/setup/vibe_agent` validates the name, the usable model, and existing
  names before writing, and `GET` returns the uncached status plus only usable
  models. No model is called (`GH-339`). Once the agent is configured, the
  panel keeps only the status summary and the name in it; the creation form is
  no longer built, so an `Erledigt`/`Done` step does not present an empty form
  (`GH-383`). When no usable model exists, the panel still links to the
  OpenCode step and names the minimum: *Keine nutzbaren Modelle. Richte zuerst
  den OpenCode-Schritt ein – mindestens ein verbundener Anbieter.* (`GH-408`).
  Keyless OpenCode free models count as usable and are offered here like models
  of a connected provider (`GH-490`).
- The OpenCode step is `done` only when OpenCode is installed **and** usable
  access is connected. Installation alone (a ready or unknown-version harness
  probe while the lightweight access check reports no connected provider and
  no usable keyless free model, e.g. OpenCode state D) keeps the step `open`
  with code `opencode_access_missing` and the detected version in `params`;
  `opencode_version` is still reported and stored while the access is missing
  (`GH-492`). `vibe_setup_opencode.access_connected()` mirrors the state's
  access semantics: a connected provider after the `GH-373` gate suffices
  without reading the model list; otherwise only a usable keyless free model
  with a usable CLI counts. Production calls cache the result per state
  directory for `ACCESS_CACHE_TTL` (2 seconds) so setup polling stays cheap;
  POST actions in the OpenCode step invalidate it immediately, and external
  changes (for example `opencode auth login`) appear after the TTL. While
  access is missing the Finish step lists both the OpenCode step (with the
  missing-provider message in German or English) and the Vibe-agent step, and
  the progress counter counts neither as done (`GH-492`).
- The OpenCode step no longer blocks on a model choice: a connected provider
  suffices for state F/`ready`, and the model list stays in the payload. A
  freshly saved or selected vault key is `pending` and does not count as
  connected — the step stays in state D — until the key check returns `ok`
  and `opencode auth list` reports the provider (`GH-339`, `GH-373`,
  `GH-419`). A keyless free model of the OpenCode harness also suffices:
  a live `opencode/...` model whose local catalog detail is free
  (`preis.status = kostenlos`) and which is not marked `entfernt` is `usable`
  and flagged `keyless` without `auth.json` or a vault key, while
  `provider_connected` stays honestly false (`GH-490`). Only OpenCode-harness
  free models qualify; paid OpenCode models and free models from other
  providers stay `provider_not_connected`. `GET /api/setup/opencode` exposes
  `access.keyless`, `access.keyless_models`, and `access.connected: true`; a
  keyless model alone reaches state F/`ready` (state C when the version is
  only assumed); a cached free model in states A/B/X does not count while the
  CLI is missing or not ready. A matching non-`ok` key check for the selected
  vault entry still blocks the keyless models of that provider in `state`,
  `select_model`, and `test_request` (`GH-373`). `select_model` and
  `test_request` accept a keyless model like a connected one,
  `model_warning` stays empty for it, and `check_key` never uses a keyless
  model as its probe model. The list is collapsed by default behind
  a visible *Modelle (optional)* toggle; provider and key management remain
  available in F (`GH-339`).
- When `access.keyless` is true, states F and C show a non-collapsed
  `section[data-nv-opencode-free-path]` with the heading *Kostenloses Modell
  ohne Schlüssel* / *Free model without key*, an explanation, and a visible
  enabled button per keyless usable free model
  (`data-nv-opencode-use-free-model`). The button text contains the model ID
  and calls `select_model` directly, so the optional model table need not be
  opened. When only keyless access exists, the access status point shows that
  label instead of *Nicht verbunden* / *Not connected* (`GH-490`).
- The OpenCode step separates a stored key from a reachable provider and a
  model that really answers (`GH-420`). `GET /api/setup/opencode` reads
  `<state>/provider_check.json` and `<state>/model_check.json` and exposes a
  per-provider `check`/`reachable`, a per-model `check`/`provider_check`/
  `provider_reachable`/`verified`, and `access.reachable`; `usable` stays the
  eligibility flag. A connected provider without a record yields the
  `provider_unchecked` hint, and the access status point stays *warn* while
  no provider is reachable. `test_request` accepts an optional `model`
  (unknown IDs answer `model_unknown`), stores a model check on every run and
  a provider check only for `ok`, `auth_error`, and `subscription_expired`;
  an expired OpenCode Go subscription classifies as `subscription_expired`.
  The panel shows *Erreichbar*/*Nicht erreichbar*/*Nicht geprüft* next to
  *Verbunden*, a check status beside *Nutzbar* in every model row, and a
  *Modell prüfen* button that posts the consented mini request for that row;
  the consent dialog names the checked model's provider and price warning.
- The OpenCode write actions `add_key`, `select_key`, and `select_model`
  answer with a slim success payload (`ok`, `action`, `message`,
  `refresh: true`, plus their action extras) and no full GET state; the client
  re-reads `GET /api/setup/opencode` itself. `check_key` answers the same way
  with `refresh: true` and its `check` record, without a full GET state
  (`GH-373`). `add_key` accepts providers known from the harness id, the
  provider catalog, the `auth_list` providers, or the vault selection; only
  when none of those knows the provider does it fall back to one read of the
  current model list and accept a provider from there. The fallback builds no
  full GET state (no harness probe, install view, harness selection, or
  selected-model lookup). Error codes, vault writes, and secret non-disclosure
  are unchanged, and the other actions keep their full-state answer (`GH-336`).
- The install action reports only a real success as success: a non-zero exit
  code answers `install_failed` (HTTP 500) with a human cause — permission
  failures name the unwritable target, e.g. *Installation fehlgeschlagen (Exit
  1): Keine Schreibrechte auf /usr/local.* — and a top-level `output` field
  with the installer output (redacted and truncated) that the panel renders as
  the *Original message* block. The step then shows neither *Installation
  completed.* nor a green installed dot. *Install now* posts `install` and
  runs the command matching the write permissions: global `npm install -g
  @opencode/cli`, or directly `npm install -g @opencode/cli --prefix ~/.local`
  when the global npm prefix is not writable (`user_npm_prefix()`), without a
  prior failed global attempt. Alongside *Install now* the section offers
  *Lokal installieren (nach ~/.local)* (`data-nv-opencode-install-local`),
  which asks for the same consent and posts the `install_local` action; it runs
  `npm install -g @opencode/cli --prefix ~/.local` with the prefix fixed
  server-side and turns the installed indicator green on success
  (`B4-install-erfolg-trotz-fehler`). After a successful install,
  `_prepend_user_bin` puts the detected npm prefix bin (`~/.local/bin`) on the
  dashboard process `PATH`; `vibe_harness.binary_path` and `vibe doctor` also
  resolve `~/.local/bin`, so the launcher is recognized without a restart.
- OpenCode is not pinned to a tested version (`GH-457`). Install actions
  submit only consent and run `npm install -g @opencode/cli` unpinned (the
  local variant and a non-writable global prefix add `--prefix ~/.local`); a
  `version` field in the request body is ignored. The state payload carries no
  `tested_version`, `version_tested`, or `local_install`; any readable
  installed version is shown as installed and marked `ok` without a
  test-version suffix, untested notice, or tested-version action.
  Unknown-version and missing-npm behavior stay unchanged, and the busy line
  keeps the 1–3 minute npm hint.
- Saving a key or choosing a model reacts immediately: the existing trigger
  stays in place but disabled and a visible busy line (`data-nv-opencode-busy`)
  appears while the POST runs. The success message (`Schlüssel gespeichert.` /
  `Modell gespeichert.`) is rendered before the awaited follow-up requests; the
  state refresh follows it and `syncOnce()` runs unawaited in the background. A
  visible models-loading line (`data-nv-opencode-models-loading`) covers the
  whole refresh, keeps the save and model-selection triggers disabled, and
  *Keine Modelle gefunden.* does not appear until it is done (`GH-336`).
- Saving or selecting a key starts the light key check: the client posts
  `check_key` with `consent: true`, and a render that still sees a `pending`
  record schedules the same request once per pending state. Saving/selecting
  the key and the automatic check are serialized (`GH-496`): while the
  `add_key`/`select_key` POST runs, `pending` polls neither schedule nor start a
  check; after it completes, exactly one `check_key` runs, and an
  `openCodePost` call skipped because another OpenCode action is busy is
  signalled separately and never treated as a check failure or as a red error
  state. The result is stored in `<state>/key_check.json` as `ok`, `rejected`,
  `unchecked`, or `pending` (still running, no verdict yet). For a matching
  record, the vault provider counts as connected only for `ok`; since `GH-419`
  connection itself is derived from `opencode auth list`, so without a matching
  record (no record yet or a record for another key) the auth-list report
  decides. A `rejected` key shows a warning in the setup panel and blocks
  the provider guide card (`provider_key_rejected`); a pending or `unchecked`
  key leaves the guide card open (`provider_key_unchecked`) (`GH-373`).
  While the loaded check record is pending (`access.check.result =
  pending`), a check is active in the client, or an `add_key`/`select_key`
  POST is running, and no local check error is shown, the step shows a
  dedicated checking notice (`data-nv-opencode-key-check="pending"`,
  "Prüfung läuft – das kann bis zu einer Minute dauern." / "The check is
  running – this may take up to a minute.") instead of the state-D banner and
  the model status item; the access item reads *Wird geprüft …* / *Checking …*
  and the generic busy and models-loading lines stay hidden, so no
  contradictory "not connected" or "no model selected" warning appears while
  saving or checking (`GH-496`). The running notice takes precedence over an
  older `rejected`/`unchecked` record while a save or retry is in progress. An
  `unchecked` result is a visible `role="alert"` with *nicht geprüft* / *not
  checked* and the localized reason (for example *Zeitüberschreitung.* /
  *Timeout.*) (`GH-496`). A `rejected` result is a visible `role="alert"` with
  a *Erneut prüfen* / *Check again* button as well. If the `check_key` POST
  fails, aborts, exceeds its 90-second client timeout, or the terminal result
  cannot be loaded, the step shows an error alert and a *Erneut prüfen* /
  *Check again* button (`data-nv-opencode-key-check-retry`) whose retry posts
  `check_key` with `consent: true` again, instead of leaving a permanent
  checking state (`GH-496`).
- The OpenCode model section explains (`data-nv-opencode-model-help`) that a
  model chosen here becomes the standard model for the coder and reviewer role
  agents and the default team, and that the Vibe agent step asks for its own
  model. The Vibe agent panel explains
  (`data-nv-vibe-agent-model-help`) to choose a model and then create the agent,
  why the central agent cannot work without a model, and that its model is the
  default unless a project or team overrides it. Both texts are German and
  English (`GH-336`).
- The OpenCode step shows a decision aid (`section[data-nv-opencode-decision-aid]`)
  in states A–F. It states the minimum (one connected provider via OAuth, a
  vault API key, or — if available — a keyless free model; model choice is
  optional), the beginner path (OAuth without copying a key), the cost rule
  (Vibe causes no provider costs; providers bill by their own prices; the model
  table shows price and data terms from the local catalog without guarantee),
  and the free local alternative (Ollama is free and local, requires
  installation, launch, and setup in OpenCode, and does not replace the
  connected provider). The aid links to the Ollama documentation (`GH-408`).
  Without keyless access it states that a provider account and API key (or
  OAuth) are needed; with keyless access it names the keyless path; in state A
  it adds that after installation Vibe checks whether a keyless free model is
  available and that otherwise a provider account and API key (or OAuth) are
  needed. The earlier blanket claim that a model marked free needs no payment
  details is gone (`GH-490`).
- The OpenCode step updates in place instead of flashing. Choosing a provider
  in the explorer or in the radio cards only marks the selection and refreshes
  the provider setup; the guide poll replaces just the guide card
  (`[data-nv-guide]`), and `GET /api/setup/opencode` re-renders the panel only
  when the payload actually changed. Provider search text, the manual provider
  ID, the selected provider, and a typed key survive renders and polls; the key
  draft is cleared only after a successful save or when leaving the step
  (`GH-335`).
- In states D, E, and F a provider-scoped setup section
  (`[data-nv-opencode-setup]`) names the selected provider, links its HTTPS
  documentation (`data-nv-opencode-setup-doc`), and shows numbered setup steps
  plus the key field and save button. Saving posts `add_key` with the selected
  provider and starts the key check (`GH-373`). A provider connected through
  OpenCode login is marked as such, and
  saved keys stay selectable under *Existing keys*, so several providers can be
  set up one after another (`GH-335`).
- When `data.vault.available` is false in D/E/F, a prominent `role="alert"`
  vault gate (`data-nv-opencode-vault-gate`, keeping
  `data-nv-opencode-vault-missing`) appears after the panel heading and before
  the introduction, status, provider catalog, and setup. It explains why the
  vault key is required, offers *Create vault key*, and keeps key saving
  disabled until the key exists. The gate blocks provider/key setup but not the
  rest of the wizard; the former low-placed note is gone (`GH-335`).
- Transition cards follow the step state (`GH-377`). A waiting or skipped card
  collapses to a compact hint with a reachable *Fortsetzen* control and shows
  no steps, action, check, or *Überspringen* control; a finished (`done`) card
  shows only its title and result, never a waiting banner or the instructions.
- Clicking *Später fortsetzen* confirms visibly with a toast and stores
  `waiting`; the card stays in place and keeps its *Fortsetzen* control. A
  click during a running check is queued and executed after the current action
  finishes instead of being dropped, and the click immediately shows a toast
  that the action follows (`GH-408`).
  Creating the vault key confirms in the panel while the vault gate disappears
  in the same render, without changing the selected step. Saving or selecting
  an OpenCode key marks the provider card `done` immediately; guide-relevant
  OpenCode writes (installation, vault key, add/select key) reload the guide
  cards, while read-only checks and model selection do not. Once configured,
  the Vibe-agent step shows only its result,
  including on reopen. After a successful creation the project form is cleared
  or replaced by its guide, and the work-package form is cleared, locked, and
  its save action disabled so a second trigger creates no duplicate.
- The Finish step is `done` once the five required steps are done or skipped;
  it states *Die Pflichtschritte sind erledigt. Die nächsten Schritte sind
  optional.* A stored skip on Finish stays skipped. While required steps are
  open, the Finish step lists each one with its step name, current message,
  and a *Schritt öffnen* button that jumps directly to that step (`GH-408`).
  Step name and message are separated by `: ` in both languages, for example
  `Vibe-Agent: Noch kein Vibe-Agent eingerichtet.` / `Vibe agent: No vibe agent
  is set up yet.` (`GH-462`). An installed OpenCode without connected access
  is listed as well with code `opencode_access_missing` (`GH-492`).
  Four option buttons start
  guided, DOM-only tutorials on the target routes: *First project* (`#/home`),
  *First work package* (the project's work view, available only when a
  non-demo project exists), *First agents* (`#/agents`), and *First team*
  (`#/teams`). The tutorials use an overlay in `body` that survives
  re-renders, highlight their target, rebuild their texts on a language change,
  send no request, and close without starting a run (`GH-341`).
- The work-package form in the Finish step stores the description canonically
  as the goal followed by `## Akzeptanzkriterien` and `- [ ]` criteria lines.
  Existing tickets without that heading are still read through the checkbox
  fallback described in
  [Work packages, feedback, and the ticket store](work-packages.md) (`GH-449`).
- The first-project form in the Finish step and the *Neues Projekt* card on
  the home view offer a folder choice (`[data-nv-project-folder]`) for the
  configured development roots. The `preferred` root from `GET /api/roots` is
  preselected: the last configured development folder that is not the Vibe
  workspace, falling back to the Vibe workspace when no other root exists.
  Selecting a root sends its path as `folder` to `POST /api/new` and creates
  the project there. Both forms contain a warning
  (`[data-nv-workspace-warning]`) that is hidden for a development folder and
  visible with explanatory text while the Vibe workspace is selected,
  including immediately when the Vibe workspace is the only root (`GH-453`).
  If the root list cannot be loaded, the field is omitted and the server
  default applies (`GH-378`). After a successful creation the setup assistant
  records the project's guide as `open` (`POST /api/setup` with
  `action:"project_guide"`); a page reload restores the guide in the Finish
  step for that project (via `GET /api/guide?name=`) until it is saved or
  skipped. Starting the project guide never retries in a loop, and a missing
  project falls back to the first-project form (`GH-455`).
- The Finish step contains one *Demo ansehen*/*View demo* button with a visible
  explanation paragraph. It creates or opens the read-only demo project and
  immediately starts the six-station demo tour, so no extra press on *Tour
  starten* is needed (`GH-340`).
- The setup view has no *Skip*, *Reset*, or *Start run* controls. Runs start in
  the project view; `POST /api/setup` still accepts `skip` and `reset` for
  scripts (`GH-340`).
- The state of every step is recomputed from the real environment whenever the
  view opens and again when the browser tab becomes visible
  (`visibilitychange`): `open`, `done`, `skipped`, `error`, or `waiting` for an
  external action. A later OpenCode installation or a newly created project
  corrects the progress automatically.
- The System check is evaluated freshly in a short-lived login-shell
  subprocess, so **Check again** reports the same state as `vibe doctor`
  without restarting the dashboard. `GET /api/doctor` returns
  `{entries, fresh, restart_required}`; when a fresh check is not possible and
  required checks are missing, the message names `vibe ui stop` and
  `vibe ui start` (step code `systemcheck_restart`). Re-checking also reloads
  the setup state so the step counter updates immediately (`GH-369`). The
  entries cover only general Vibe requirements (no Android, KVM, container,
  Java, per-agent or per-project sandbox checks) and are served in the active
  UI language; the CLI defaults to English, and `--lang de` localizes only
  the entry labels and hints (heading, status words, and usage line remain
  English) (`GH-311`).
- The packages transition card and doctor remediation boxes separate system
  packages with administrator rights from user-local tools without them:
  commands carry a stable `system`/`user` category, `pip` and `npm --prefix`
  commands appear under **User-local tools (without administrator rights)**,
  and failed doctor rows label them **Install user-local (without
  administrator rights)** instead of **Install system package**. A missing
  OpenCode appears once with the command matching the npm write permissions
  (with `--prefix ~/.local` when the global prefix is not writable); installed
  versions remain diagnostic rows with a distinct label (`GH-456`).
- Progress is stored server-side in `<data>/setup.json` through
  `vibe_storage.write_text` (atomic replace, mode `0600`, embedded SHA-256
  checksum). It contains only `done`/`skipped` states, timestamps, the `seen`
  flag, the detected OpenCode version, transition-card states, and the
  optional `project_guide` marker (`name`, `state` in `open`/`saved`/
  `skipped`, `updated`) - never credentials. The schema stays 2; old files
  without the marker load as `null`, other writes preserve it, a full `reset`
  clears it, and a step `reset` keeps it (`GH-455`).
- The Home view shows a progress card (`Einrichtung: n von 6 Schritten
  erledigt`) with clickable step chips and the `Weiter einrichten` button; the
  existing dismiss control stays local (`nv-guide-dismissed`). Only the very
  first start (no progress file and no project) redirects to `#/setup`; the
  redirect marks the start as `seen` and never repeats. The Home view renders
  its project content (search, pinned and project cards, quick actions, new
  project, optional clone, roots) without waiting for `GET /api/setup`: it
  starts that request in the background, shows the static guide fallback until
  the answer arrives, and then updates the guide progress card or performs the
  first-run redirect in place. If the request fails or returns no state, the
  static fallback guide stays.
- Before the first `/api/setup` state with a step list arrives — including
  direct loads of `#/setup/security` or `#/setup/finish` — the progress line
  shows the localized loading text (*Lade Einrichtung …* / *Loading setup …*)
  instead of a premature `0 von 6`. While a setup sync or refresh is running,
  a status hint `[data-nv-setup-updating]` (*wird aktualisiert …* / *updating
  …*) is visible and the last known progress value stays in place. A sync
  requested during a running sync is queued as exactly one follow-up and is
  not dropped (`GH-537`).
- After a successful `select_model` response that carries `refresh: true`
  without a full state, the OpenCode status shows the newly selected model
  immediately while the model list reload hint is visible; the following
  `GET /api/setup/opencode` remains authoritative and overwrites the
  optimistic value (`GH-537`).
- Entry points: a header button (`data-nv-setup-link`) and a quick action on
  the Home view. The step rail is a `tablist` with roving `tabindex`,
  Arrow/Home/End keys, and a visible focus; the layout works at 390 px without
  horizontal page scrolling in German and English.
- API: `GET /api/setup` returns the recalculated state including
  `project_guide`; `POST /api/setup` accepts `skip`, `reset`, `sync`, `seen`,
  and `project_guide` (with `name` and `state` in `open`/`saved`/`skipped`).
  Both routes require the dashboard token; unknown steps/actions and invalid
  guide values answer 400 and a checksum conflict 409. A successful
  `POST /api/guide` save with `action:"save"` marks a matching open guide
  marker `saved` best effort; skips mark it `skipped` without calling
  `/api/guide` (`GH-455`).

## Demo project and guided tour

- The demo project provides a general guided tour through six real views:
  project list, ticket board, run output, result card, settings, and the Vibe
  assistant (`GH-295`, `GH-343`). The tour is an overlay in `body`, so it
  survives view changes; progress reads `Station n von 6` and back, next and
  close stay available. On the last stop the primary button stays enabled and
  reads *Tour beenden* / *End tour* instead of *Weiter*; it ends the tour with
  the same effect as the `×` control, so the tour always has a visible finish
  (`GH-410`). Each station embeds a glossary term; a language change
  rebuilds the station texts and keeps the current station.
- The last station explains the floating support chat and shows its real
  launcher as a preview instead of a copied chat window. Without a global agent
  holding the `vibe` role the preview is disabled and the station explains that
  the entry point appears with that agent; with the agent the preview opens the
  real chat through `NV.chat.open()`. Opening only loads the chat state; it
  sends no message and invokes no model (`GH-343`).

## Notifications and questions

- Notifications appear in exactly one place and use two channels (`GH-460`):
  transient toasts under the bell carry routine confirmations (saved, created,
  deleted, copied, started, stopped) and never write to
  localStorage `nv-notifications` or change the bell counter. Persistent bell
  entries (opt-in via `NV.notify` or `toast(..., {persist:true})`, storing
  `kind`) carry errors, warnings, and action-required events and survive a
  reload. Each entry can be closed individually; “Alle als gelesen” clears the
  stored list, and a counter shows unread stored entries plus visible live
  rows.
- The bell orders important entries before ordinary info/running rows:
  errors/failed/blocked first, then questions, warnings, and completed
  verifications, with info last. Stored `kind` values remain unchanged.
  Live rows cover open questions, blocked packages, failed/running runs, and
  completed manual verification states (`passed`/`failed`) per project; the
  verification rows link to the output tab and use stable session-dismiss keys
  derived from project, state, mode, and run timestamp.
- Transient toasts stay visible while a right-anchored side panel is open
  (`GH-322`). On desktop the toast column moves fully to the left of the open
  context panel or edit view and sits above its scrim and panel, so it can be
  read and clicked. The offset follows the actual edit-view width, including a
  user-resized ticket editor and the stored `nv-editview-width`; when both
  panels are open, the wider one wins. Closing the panel returns the toast to
  its normal top-right position. On mobile widths the drawer is nearly
  full-screen, so the toast instead stays on top of it inside the viewport.
- Agent questions appear as a banner below the header, a highlighted counter,
  a bell entry, and a mailbox in the side panel. The answer is sent inline and
  removes the question without reloading the page. The question behavior itself
  is documented in [Agent runs and the output view](runs-output.md) (`F16`).
  Question text renders Markdown `[label](target)` links: `#/...` targets
  navigate in the dashboard without answering or removing the card, and
  `http(s)://`/`mailto:` targets open in a new tab (`GH-372`).
- While no central Vibe agent is defined, a warning banner sits below the
  header on every view and links to the Agents view (`GH-323`). It is static
  shell markup toggled through `hidden`; the status is refreshed on boot and
  every five seconds for visible tabs, so an assignment in another tab appears
  without a restart.

## Language and settings

- Fresh installations without a saved language follow the supported browser
  locale: the server negotiates `Accept-Language` and the frontend falls back
  to `navigator.languages`/`navigator.language` when no meta is present, so
  `de-*` starts German and `en-*` starts English. The negotiated initial
  language is stored in `ui.json`; a saved choice always wins, and missing or
  unsupported locales keep the English default (`GH-459`). The interface can
  be switched globally between English and German under Einstellungen →
  Darstellung. The choice is saved in `ui.json` through `/api/language` and
  applies to the whole interface (`AP21`). The setup assistant writes its
  resolved language (`--lang` flag or locale) into `<state>/ui.json` on first
  setup and never overwrites an existing choice (`GH-412`).
- Backend messages and toasts are emitted in the configured UI language, and
  stored bell entries (persistent channel) carry their i18n source key so they
  are re-translated on a language switch (`GH-412`, `GH-460`). Doctor/systemcheck
  rows and hints, the missing-opencode model diagnostic, the project-card
  no-commit status and origin-guard rejections render without German fragments
  in English mode (`GH-459`). The structured overview commit display shows the
  localized no-commit key when the payload is empty (`GH-461`).
- Known language exceptions (`GH-376`): three groups stay identical in both
  languages and are allowlisted in `tests/unit/test_ui_language_consistency.py`
  — role and product names spelled the same (`Coder`, `Reviewer`, `Tester`,
  Vibe agent), words that are spelled identically in English and German
  (`Sandbox`, `Agent`, `Status`, `optional`, `Guide`, `Team`, `preflight`,
  `Token`), and technical identifiers such as `VERIFY_PACKAGE`,
  `SANDBOX=off`, `.vibe/project.env`, `cryptography`, `bubblewrap` and tool
  names. Free answers typed by the user, project and agent names, log and
  protocol text, and unknown backend messages are passed through untranslated
  (`AP21`). Generated `SPEC.md` headings, boilerplate and assistant README
  follow the active global UI language (`GH-459`); see
  [Projects](projects.md).
- Appearance and favorites are persisted in the local application state
  directory (`<state>/settings.json`) through `/api/settings` (`GH-117`): theme
  (`light`, `dark`, `auto`), accent (12 choices, `blue` default), enabled /
  disabled features, favorite projects and favorite agents. The file is
  versioned (`{"version": 1, "settings": {...}}`), written atomically and merged
  per key. Unknown keys and a higher schema version are preserved; missing or
  invalid values fall back individually to `light`, `blue`, no enabled features
  and empty favorites without touching the other saved values. The server
  injects the effective view as an HTML-escaped `vibe-settings` meta tag, so
  settings are restored after a restart or an application update. Values already
  in browser `localStorage` are migrated on first load and still mirrored there
  for compatibility; the server file is authoritative once it exists.
- Settings use their own responsive navigation with seven sections: global
  AGENTS.md, appearance, access security, features, gates, MCP servers, and
  harness (`AP7`, `GH-57`). `GH-257` removed the Teams and Profiles sections;
  `GH-264` moved the model list out of Settings into the Agents & Teams Models
  tab, so the `models` section and navigation link are gone while the `models`
  feature toggle stays in the Functions section. Teams now live in the Agents &
  Teams view and saved model profiles are cleared by a one-time migration. The
  former "Run behaviour" section and its toggle were removed; legacy
  `limits.json` files cannot reintroduce them or influence runs (GH-99). Since
  GH-117 the appearance controls and the project/agent pin buttons write through
  to `/api/settings`. The Schranken table shows the global value, the project
  override and its deviation badge; the always-empty origin column and the
  effective-value column that duplicated the project value were removed in
  `GH-275`. Since `GH-418` each row's help text names the valid value range
  and the `entry.default` value from `GET /api/gates`, and the section hint
  explains the runner default, global override, project override, and empty
  project fallback. Save buttons name their context instead of a generic
  `Save` (for example `Save gates`, `Save currency`, `Save access security`,
  `Save MCP server`, `Save AGENTS.md`).
- Section actions redraw only their own section. Harness selection reflects
  what is installed: an uninstalled harness is disabled and cannot be saved;
  the persisted `harness.json` remains the displayed state (`B18`).

## Work view

- The project detail has five tabs; the Work tab contains the ticket surface.
  It shows a three-column board on desktop (draft, ready, in progress) and a
  list on mobile, with shared filter and search controls. Completed tickets
  appear in their own grid below it and stay behind the `Show done` toggle;
  users can set only draft/open, while blocked and done belong to the runner.
  A `waiting-merge` package offers `Paket abschließen` in the detail panel so
  the owner can finish it after the manual merge (`GH-82`, `GH-108`,
  `GH-180`). Native dropdowns share one Nova select style.
- When a project enables teams per work package, each work-package card in draft
  or ready gets a team dropdown between its title and its actions. It starts at
  the project default team, writes the selection locally to
  `.vibe/tickets.json` and is never synced to GitHub. Cards in progress or done,
  and bug/feedback cards, have no dropdown (`GH-257`).
- Since `GH-108`, the quick filters occupy a row above the search field, which
  uses only its content width instead of the full panel; `Show done` sits
  directly to its right. `Add package`, `Report bug`, and `Give feedback` live
  permanently in the hero row on every tab, while `Check` and `Full
  verification` are reachable through a collapsed `More actions` menu there.
  `Start working` is disabled while a run is active; its title explains whether
  it starts a new run or why it is blocked, and the pause control's title
  explains that a requested pause takes effect on the next run. The In Progress
  `Continue` button is disabled while a session of the project is running. With
  the GitHub feature and the project issue-sync opt-in enabled, `Sync issues`
  is another action in the shared project header, visible above the Work
  board; the settings section keeps only the opt-in and its explanation
  (`GH-128`). In a GitHub-linked project every work-package card carries a
  small issue link behind its ticket number, independent of type and status
  (`GH-275`).
- Since `GH-142`, the hero actions are grouped by purpose — run controls,
  verification, create actions, and the optional issue sync — separated by a
  thin vertical rule. All groups remain in the existing single action row, so
  the header keeps its two rows and its height. The two quick-filter groups
  above the work packages are separated in the same way, without a new row or
  added height.
- The editor and detail view open in the shared context panel. Status changes,
  prioritization, and drag-and-drop update the ticket store without a full page
  reload. In-progress tickets can be returned to draft or ready from the card
  or the detail sidebar (`GH-108`); since `GH-133` they are no longer drag
  sources and carry a locked *Running* badge. Ticket descriptions
  render as formatted Markdown in detail view, and ticket form fields use the
  full sidebar width (`GH-108`). Ticket semantics belong to
  [Work packages](work-packages.md) (`GH-56`, `F33`, `F34`).
- The project overview lists the registered sessions, including sessions
  without a package assignment (subject to the session limit and filters),
  grouped under their work package: the package and project give orientation,
  while the technical session ID is muted, truncated and equipped with a
  tooltip containing the full ID (GH-99). Sessions without a package
  assignment appear after the assigned groups under *No package* / *Ohne
  Arbeitspaket*; the *No sessions available* message appears only when no
  sessions exist at all. Since `GH-450` the session resume button and the output
  view resume controls open a confirmation dialog naming the target package and
  whether the existing session continues or a new one starts, with an optional
  follow-up instruction; the label/tooltip follow that mode (*Sitzung
  fortsetzen* or *Nächstes Paket starten*), and cancelling has no side effects.
  Unavailable rows (harness cannot resume, or no open package) render a
  disabled *Fortsetzen* button with an explanatory tooltip instead of
  advertising a start.
- The overview state card names the last open entry from `PACKAGE_ORDER`
  followed by the standard order, falling back to the last non-done entry when
  no open entry exists. Its label follows the priority `queue` (`Ready` only
  for queued entries, otherwise `Dependency-blocked`), the package status
  (`Blocked`, `Ready for Merge`, `Draft`, `Missing`) and the
  `closed-pending.json` marker (`Closed` for a closed package that is not yet
  done). The last commit is rendered from the structured `last_commit` payload
  (`hash`, `message`, `relative`): hash and relative time always appear in
  full, the message is trimmed only at a word boundary to at most 60 visible
  characters including `…`, and the full message stays in the `title`
  attribute. An empty structured payload shows the localized
  `Kein Commit vorhanden` / `No commit available` text; the legacy `last`
  string is used only when `last_commit` is absent (`GH-461`).
- The six overview tiles (`data-nv-tile`: open, progress, blocked, waiting,
  done, draft) count all ticket-store entries — work packages, bugs, and
  feedback — per displayed state; the tile tooltips name that scope, the
  `open` tile explicitly excludes drafts, and the `draft` tile announces
  *Noch nicht freigegebene Arbeitspakete, Bugs und Feedback*. A newly created
  draft bug therefore increases the *Entwurf* tile and appears immediately as
  the last work package without a manual reload. The Home project card labels
  its non-done count explicitly as *Offene Arbeitspakete (inkl. Entwürfe)* /
  *Open work items (incl. drafts)*; its value equals the sum of the five
  non-done overview tiles (`GH-537`).
- `GH-67` consolidated the shared sidebar and cleaned up the work view: one
  priority strip on mobile, localized labels, and a single card in the DOM.
  The binding design contracts are in the
  [GH-56 design notes](../GH-56-design-notes.md).
- `GH-115` extends the mobile priority strip to the implementation order: it
  lists every ticket that is not closed and not a draft — `in-progress` first,
  then `open`/Ready, `blocked`, and `waiting-merge` — with priority only
  ordering within a status group. Saved positions remain authoritative; the
  strip no longer shows only Ready tickets.
- `GH-133` makes the board and the mobile priority strip share one order state.
  Both adopt the fresh `/api/priority` response in place after dragging,
  saving, or changing a ticket's status; no full view re-render is needed for
  those UI actions. Any run-state change observed by the poll (not only a
  `running` toggle) renders the Work view once in place, so an externally
  started or finished run also updates its locked badge and columns. Running
  tickets cannot be reordered. Draft cards can be dragged and
  reordered in the board but still have no rank badge or priority buttons in
  either view, and the mobile priority strip continues to hide them (GH-160).

## Visual style

Since `GH-94`, Nova follows the “Precise Frames × Technical Density” reference stored at [`../style.html`](../style.html): matte light/dark palettes, 1 px frames, radii of 2–6 px, compact control heights, a 4/8/12/16/24/32 px spacing scale, and technical typography (Inter for UI text, JetBrains Mono for technical values). All styling lives in `bin/web/nova.css` and uses `--nv-*` custom properties. Theme and accent selection keep their visual contract (12 accents, `blue` default, attributes on `html`) but are now persisted server-side as described above (`GH-117`).

The agents list applies the same header alignment to its title, search field
and "New Agent" action, and its cards use a flex column so Edit/Delete stay on a
common bottom line across cards of different content height (`GH-109`; details
in [Agents, models, and teams](agents-models.md)).

The Home project search field shares one height and one vertical axis with its
clear button. It uses the same frame, radius, background, and padding as the
other Nova search fields instead of a shorter, unframed input (`GH-142`). Its
hit counter sits below the field without overlapping it (`GH-275`) and is
written only while a query is entered: an empty query, initially and after
Clear, shows no hit count (`GH-383`).

Form controls share one Nova style across the interface (`GH-275`): text
inputs, textareas and native selects in the settings edit view and in agent
question cards follow the same frame, radius, background, padding and font as
fields inside cards. Two deliberate exceptions remain: the combobox keeps a
larger left padding for its search icon, and edit-view textareas keep their
monospace font for code and Markdown editing.

<img src="../../screenshots/dashboard-dark.png" alt="Vibe Home view in dark theme showing the matte palette and 1 px frames" width="700">

*The matte dark palette with 1 px frames and compact controls on the Home view, using fictional demo data.*

## Verification note

The shell behavior above was checked against `bin/web/nova-core.js`,
`nova-settings.js`, `nova-project.js`, `nova-widgets.js`, and the handbook.
Exact responsive breakpoints and visual styling were not verified here.

## Entry points

- Routes: `#/home`, `#/agents`, `#/activity`, `#/evaluations/<tab>`,
  `#/settings`, `#/project/<name>/<tab>`.
- HTTP: `/api/language`, `/api/settings`, `/api/security`, `/api/questions`,
  `/api/ticket`.
- Files: `bin/web/index.html`, `bin/web/nova-*.js`, `bin/web/nova.css`,
  `bin/web/i18n.js`, `ui.json`, `settings.json`.

## Records

- Shell and settings: [AP7](../AP7.md), [GH-57](../GH-57.md),
  [B18](../B18.md), [F11](../F11.md), [GH-117](../GH-117.md).
- Language: [AP21](../AP21.md).
- Work view: [F33](../F33.md), [F34](../F34.md), [GH-56](../GH-56.md),
  [GH-56-design-notes](../GH-56-design-notes.md), [GH-67](../GH-67.md),
  [GH-99](../GH-99.md), [GH-108](../GH-108.md), [GH-115](../GH-115.md),
  [GH-537](../GH-537.md).
- Visual style: [GH-94](../GH-94.md), [GH-88](../GH-88.md).
- Central-agent warning: [GH-323](../GH-323.md).
- Demo tour and Vibe assistant station: [GH-295](../GH-295.md),
  [GH-343](../GH-343.md).
- Foundation: [AP22](../AP22.md).
- Single dashboard surface: [GH-210](../GH-210.md).
- Header labels, distinct settings names, modal inert background, context save
  labels, gates help: [GH-418](../GH-418.md).
