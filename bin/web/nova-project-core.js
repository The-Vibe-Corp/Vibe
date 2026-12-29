/* Nova project core — shared helpers, state labels and run polling. */
/* F34 WP5 — Projektdetail (Überblick, Arbeit, Beschreibung, Einstellungen).
 *
 * Held, Tabs, Überblick (Autonom-Karte, Kacheln, Zustand, Sitzungen), Arbeit
 * (Aktionsleiste, NV.search/Chips, Priorisierung mit Live-Vorschau,
 * integrierte Ticketliste samt Kontext-Panel), Beschreibung mit
 * Schrittübersicht und die neu geordneten Projekteinstellungen. Alle Daten
 * kommen aus den bestehenden /api-Endpunkten; die Ansicht verändert kein
 * Backend-Verhalten. Jede asynchrone Fortsetzung prüft NV.stale(token), bevor
 * sie DOM ersetzt (Render-Rennschutz wie AP21). Die Ausgabe delegiert an
 * NV.output.render().
 */
'use strict';

window.nvpRunTimer = null;

function nvpErrorBox() {
  return el('div', {class: 'nv-form-error', 'data-nv-form-error': '', hidden: ''});
}

function nvpShowError(box, message) {
  var text = String(message == null ? '' : message);
  box.textContent = text;
  if (text) box.removeAttribute('hidden');
  else box.setAttribute('hidden', '');
  if (text) NV.notify(bt(text), {kind: 'error'});
}

function nvpButton(label, hook, handler, extraClass) {
  return el('button', {
    class: 'nv-btn ' + (extraClass || ''),
    type: 'button',
    'data-nv-action': hook,
    on: {click: handler}
  }, label);
}

function nvpSection(id, title, children) {
  var section = el('section', {class: 'nv-card nv-psection', 'data-nv-psection': id},
    el('h3', {}, title));
  (children || []).forEach(function (child) { if (child) section.append(child); });
  return section;
}

function nvpLabel(text, control) {
  return el('label', {class: 'nv-field'}, el('span', {}, text), control);
}

function nvpOption(select, value, selected) {
  select.append(el('option', {value: value}, value));
  if (selected) select.value = value;
}

function nvpText(node) {
  return node ? String(node.textContent || '') : '';
}

/* GH-108: Ticketbeschreibungen im Detail als Markdown zeigen. Der Renderer
   aus nova-settings.js baut ausschließlich DOM-Knoten (kein innerHTML);
   fehlt er, bleibt der reine Text als Rückfall erhalten. */
function nvpMarkdownBlock(text) {
  var content = String(text == null ? '' : text);
  /* Eigene Klasse: `.nv-ticket-desc` ist in Karten auf 7,5rem gekürzt; die
     Detailseitenleiste zeigt die vollständige Beschreibung. */
  var body = el('div', {class: 'nv-ticket-detail-desc',
    'data-nv-ticket-description': ''});
  if (!content) {
    body.append(el('p', {class: 'nv-muted'}, tr('Keine Beschreibung vorhanden.')));
    return body;
  }
  var rendered = null;
  if (typeof nvMarkdown === 'function') {
    try { rendered = nvMarkdown(content); } catch (error) { rendered = null; }
  }
  if (rendered) body.append(rendered);
  else body.append(el('p', {}, content));
  return body;
}

/* ---------- F34: gemeinsame Bausteine der Projektansicht ---------- */

/* Freundliche relative Zeit für Sitzungszeilen. */
function nvpRelativeTime(value) {
  var stamp = Number(value);
  if (!isFinite(stamp) || stamp <= 0) return tr('unbekannt');
  var seconds = Math.max(0, Math.floor(Date.now() / 1000 - stamp));
  if (seconds < 60) return tr('gerade eben');
  if (seconds < 3600) return tr('vor {{n}} Min.', {n: Math.floor(seconds / 60)});
  if (seconds < 86400) return tr('vor {{n}} Std.', {n: Math.floor(seconds / 3600)});
  return tr('vor {{n}} Tagen', {n: Math.floor(seconds / 86400)});
}

function nvpShortId(value, max) {
  var text = String(value || '');
  var limit = max || 10;
  return text.length > limit ? text.slice(0, limit - 1) + '…' : text;
}

function nvpIsDone(row) {
  var state = String(row && row.state || '');
  return state === 'erledigt' || state === 'done';
}

/* GH-56: Die API liefert den Anzeigezustand (deutsch). Das Board arbeitet mit
   dem Rohzustand aus dem Ticketspeicher; die Zuordnung bleibt hier eindeutig. */
function nvpRawState(row) {
  var state = String(row && row.state || '');
  var map = {
    'Draft': 'draft', 'Entwurf': 'draft', 'offen': 'open',
    'In Progress': 'in-progress', 'BLOCKIERT': 'blocked',
    'gesperrt': 'blocked', 'WARTET AUF MERGE': 'waiting-merge',
    'wartet auf Merge': 'waiting-merge', 'fehlt': 'missing',
    'erledigt': 'done', 'draft': 'draft', 'open': 'open',
    'ready': 'open', 'Ready': 'open',
    'in-progress': 'in-progress', 'blocked': 'blocked',
    'waiting-merge': 'waiting-merge', 'done': 'done'
  };
  return map[state] || '';
}

/* GH-115: Implementierungsansicht. Sichtbar sind alle nicht geschlossenen
   Tickets ausser Entwuerfen; die Reihenfolge traegt der Statusvorrang aus
   ``priority.standard`` (in-progress vor open vor blocked vor waiting-merge).
   Draft bleibt aussen vor, weil Entwuerfe nie implementiert werden. */
window.NVP_IMPLEMENTATION_STATES = ['in-progress', 'open', 'blocked', 'waiting-merge'];

function nvpImplementationState(row) {
  var state = nvpRawState(row);
  return NVP_IMPLEMENTATION_STATES.indexOf(state) >= 0 ? state : '';
}

/* Board-Spalte eines Rohzustands; done hat keine Board-Spalte und lebt im
   Erledigt-Raster unterhalb des Boards (GH-82). */
function nvpColOfState(state) {
  if (state === 'draft') return 'draft';
  if (state === 'in-progress') return 'running';
  if (state === 'done') return 'done';
  return 'ready';
}

/* Priorisierte Reihenfolge: konfiguriert, dann Standard, dann Rest. Jede
   Kennung erscheint genau einmal; erledigte Einträge bleiben im DOM (für den
   Erledigt-Filter) und werden nur standardmäßig ausgeblendet. */
function nvpOrderedItems(view, items) {
  var priority = (view && view.priority) || {};
  var rows = (items || []).filter(function (row) {
    return !!String(row && row.id || '');
  });
  var byId = {};
  var seen = {};
  rows.forEach(function (row) {
    var id = String(row && row.id || '');
    if (seen[id]) return;
    seen[id] = true;
    byId[id] = row;
  });
  var result = [];
  function add(entry) {
    var id = typeof entry === 'string' ? entry : String(entry && entry.id || '');
    if (byId[id] && result.indexOf(byId[id]) < 0) result.push(byId[id]);
  }
  (priority.order || []).forEach(add);
  (priority.standard || []).forEach(add);
  rows.forEach(add);
  return result;
}

/* Paket-ID → Sitzungs-ID für den Resume-Knopf der Karten. GH-99 nutzt die
   dauerhaft am Paket gespeicherte Zuordnung (``packages``), wenn die API sie
   liefert; die flache ``sessions``-Liste bleibt als Rückfall erhalten. */
function nvpSessionMap(view) {
  var payload = (view && view.sessions) || {};
  var map = {};
  function add(entry, packageId) {
    var row = typeof entry === 'string' ? {session: entry} : entry;
    var id = String(packageId != null ? packageId : row && row.package_id || '');
    var session = String(row && (row.session || row.id || row.name) || '');
    if (id && session && !map[id]) map[id] = session;
  }
  (payload.packages || []).forEach(function (pkg) {
    var packageId = String(pkg && pkg.id || '');
    (pkg && pkg.sessions || []).forEach(function (row) { add(row, packageId); });
  });
  var rows = payload.sessions || payload.entries || [];
  rows.forEach(function (row) { add(row); });
  return map;
}

/* Jeder Zustand erhält ein nicht interaktives Badge; der Wechsel läuft über
   die separaten Schaltflächen, DnD oder die Auswahl im Detail. */
function nvpStateBadge(row) {
  var raw = nvpRawState(row);
  var tone = raw === 'blocked' || raw === 'waiting-merge' ? ' nv-warn'
    : raw === 'in-progress' ? ' nv-ok' : ' nv-muted';
  return el('span', {class: 'nv-pill nv-state' + tone,
    'data-nv-state-badge': ''}, nvpStateLabel(raw));
}

/* GH-133: Läufer tragen ein eigenes, gut erkennbares Badge. Der Titel
   erklärt zugleich, dass sie nicht priorisiert werden können. */
function nvpRunningBadge() {
  var hint = tr('Läuft — Priorisierung gesperrt');
  return el('span', {class: 'nv-pill nv-state nv-ok',
    'data-nv-running-badge': '', title: hint, 'aria-label': hint},
  tr('Laufend'));
}

/* GH-160: Draft- und Bereit-Karten (open, blocked, waiting-merge) sind
   verschiebbar; Läufer und erledigte Karten bleiben gesperrt. Die
   Priorisierbarkeit (Rang-Badge) ist davon getrennt. */
window.NVP_MOVABLE_STATES = ['draft', 'open', 'blocked', 'waiting-merge'];

function nvpStateIsMovable(state) {
  return NVP_MOVABLE_STATES.indexOf(state) >= 0;
}

function nvpIsMovableRow(row) {
  return nvpStateIsMovable(nvpRawState(row));
}

function nvpRowKind(row) {
  if (!row) return 'package';
  if (row.__feedback) return nvpFeedbackKind(row);
  return 'package';
}

/* GH-405: Abhängigkeiten einer Ticketzeile anzeigen. Die Titel und der
   Erledigt-Status kommen aus den bekannten Zeilen; unbekannte IDs bleiben
   sichtbar und gelten als offen. */
function nvpDependencyIds(row) {
  var raw = row && row.dependencies;
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (dep) {
    var id = typeof dep === 'string' ? dep : String(dep && dep.id || '');
    if (id) out.push(id);
  });
  return out;
}

function nvpDependencyList(row, rows) {
  var deps = nvpDependencyIds(row);
  if (!deps.length) {
    return el('div', {class: 'nv-ticket-deps nv-muted',
      'data-nv-dependencies-empty': ''}, tr('Keine Abhängigkeiten'));
  }
  var byId = {};
  (rows || []).forEach(function (item) {
    var id = String(item && item.id || '');
    if (id && !byId[id]) byId[id] = item;
  });
  var box = el('div', {class: 'nv-ticket-deps'});
  deps.forEach(function (depId) {
    var depRow = byId[depId] || null;
    var status = depRow && nvpIsDone(depRow) ? 'done' : 'open';
    var statusWord = status === 'done' ? tr('erledigt') : tr('offen');
    var title = depRow ? String(depRow.title || '') : '';
    var text = depId + (title ? ' — ' + title : '') + ' — ' + statusWord;
    box.append(el('div', {class: 'nv-ticket-dependency',
      'data-nv-dependency': depId,
      'data-nv-dependency-status': status}, text));
  });
  return box;
}

function nvpBlockedBadge(row) {
  if (!row || row.blocked !== true) return null;
  var label = tr('Abhängigkeitsblockiert');
  return el('span', {class: 'nv-pill nv-warn', 'data-nv-blocked-badge': '',
    title: label}, label);
}

/* Auswählbare Abhängigkeiten im Formular: nur bestehende Arbeitspakete,
   ohne das gerade bearbeitete Ticket selbst. */
function nvpDependencyCandidates(rows, excludeId) {
  var out = [];
  var seen = {};
  (rows || []).forEach(function (row) {
    var id = String(row && row.id || '');
    if (!id || seen[id] || (excludeId && id === excludeId)) return;
    if (nvpRowKind(row) !== 'package') return;
    seen[id] = true;
    out.push(row);
  });
  return out;
}

function nvpKindBadge(kind) {
  var label = kind === 'bug' ? tr('Bug')
    : kind === 'feedback' ? tr('Feedback') : tr('Paket');
  return el('span', {class: 'nv-kind-badge', 'data-nv-kind': kind}, label);
}

/* Linke Farbkante: gleiche Bedienung, unterschiedliche Farbe je Typ. */
function nvpKindColor(kind) {
  if (kind === 'bug') return 'var(--nv-error-text, #b3261e)';
  if (kind === 'feedback') return 'var(--nv-warn-text, #8a5a00)';
  return 'var(--nv-primary, #2b6cb0)';
}

/* ---------- Help: Zustand/Formatierung ---------- */

function nvpStateLabel(state) {
  var raw = nvpRawState({state: state});
  if (raw === 'draft') return tr('Entwurf');
  if (raw === 'open') return tr('Bereit');
  if (raw === 'in-progress') return tr('In Progress');
  if (raw === 'blocked') return tr('Blockiert');
  if (raw === 'waiting-merge') return tr('Bereit zum Merge');
  if (raw === 'missing') return tr('Fehlt');
  if (raw === 'done') return tr('Erledigt');
  return '';
}

function nvpCount(list, state) {
  return (list || []).filter(function (row) {
    return String(row && row.state || '') === state;
  }).length;
}

/* GH-121: Der Erledigt-Schalter zaehlt Pakete und Feedback gemeinsam. */
function nvpDoneCount(list) {
  return (list || []).filter(nvpIsDone).length;
}

/* Die Kennung ist ein zuverlässiger zweiter Hinweis auf die Art: Bugs werden
   mit B…/BUG… angelegt, gewöhnliches Feedback mit F…/FB…. Das Backend liefert
   kind bei korrekt formatierten Blöcken; ältere Blöcke mit „Art“ nach
   „Beschreibung“ werden vom Parser nicht erkannt (siehe Review). */
function nvpFeedbackKind(row) {
  var id = String(row && row.id || '');
  if (/^\s*(?:BUG|B)\s*[-0-9]/i.test(id)) return 'bug';
  return String(row && row.kind || '') === 'bug' ? 'bug' : 'feedback';
}

/* Nächster freier Kennungsvorschlag: höchste vorhandene Nummer + 1. */
function nvpSuggestId(rows, prefix) {
  var highest = 0;
  (rows || []).forEach(function (row) {
    var match = String(row && row.id || '').match(
      new RegExp('^' + prefix + '(\\d+)$', 'i'));
    if (match) highest = Math.max(highest, parseInt(match[1], 10) || 0);
  });
  return prefix + (highest + 1);
}

/* ---------- Held + Lauf-Pille ---------- */

function nvpStartRunPoll(name, token, pill, stopButton, runButton, baseBusy,
    syncError) {
  if (nvpRunTimer) { clearInterval(nvpRunTimer); nvpRunTimer = null; }
  /* GH-133: Ein externer Start/Stopp schreibt die Paketzustände im Store um.
     Nur beim Übergang wird die Arbeitsansicht neu aus dem Backend gelesen;
     der erste Poll kennt den Vorzustand nicht und rendert deshalb nicht. */
  var previousRunning = null;
  var previousState = null;
  var update = async function () {
    if (NV.stale(token)) {
      if (nvpRunTimer) clearInterval(nvpRunTimer);
      nvpRunTimer = null;
      return;
    }
    try {
      var status = await api('/api/run-state?name=' + encodeURIComponent(name));
      if (NV.stale(token)) return;
      var running = !!(status && status.running);
      var runState = running ? 'running' : String((status && status.state) || '');
      if (!window.NV_EVAL_STATE_LABELS[runState]) {
        runState = 'stopped';
      }
      var runActive = running || runState === 'running' || runState === 'starting';
      pill.setAttribute('data-state', runActive ? 'running' : 'stopped');
      pill.textContent = String(tr(window.NV.runStateLabel(
        runState, status && status.error_class)
        || window.NV_EVAL_STATE_LABELS.stopped));
      if (typeof syncError === 'function') syncError(status);
      if (stopButton) stopButton.hidden = !running;
      /* GH-108: Ein aktiver Lauf sperrt „Arbeit starten“; die Sperre hängt am
         Zustand, nicht nur am Attribut, damit ein Klick nie doppelt startet. */
      if (runButton) {
        runButton.disabled = running;
        setAttrTx(runButton, 'title', running
          ? 'Ein Lauf ist bereits aktiv' : 'Startet einen neuen Lauf am Projekt');
      }
      nvpSetResumeBusy(running || !!baseBusy);
      if (previousRunning !== null
          && (previousRunning !== running || previousState !== runState)
          && document.querySelector('[data-nv-work-view]')) {
        previousRunning = running;
        previousState = runState;
        NV.render({soft: true});
        return;
      }
      previousRunning = running;
      previousState = runState;
    } catch (error) { /* Poll darf kurzzeitige Fehler ignorieren. */ }
  };
  update();
  nvpRunTimer = setInterval(update, 4000);
}

/* GH-108: Läuft für dieses Projekt bereits eine Agentensitzung? Die API
   liefert ``running`` und je Eintrag ``state``/``state_label``; beides wird
   berücksichtigt, damit die Fortsetzen-Knöpfe nicht doppelt starten. */
function nvpSessionsBusy(payload) {
  var data = payload || {};
  if (data.running) return true;
  var flat = data.sessions || data.entries || [];
  var bySession = {};
  flat.forEach(function (row) {
    var session = String(row && (row.session || row.id || row.name) || '');
    if (session && !bySession[session]) bySession[session] = row;
  });
  function live(row) {
    var entry = typeof row === 'string' ? (bySession[row] || {}) : (row || {});
    var state = String(entry.state || entry.status || '');
    return state === 'starting' || state === 'running';
  }
  var packages = data.packages || [];
  for (var index = 0; index < packages.length; index += 1) {
    var rows = (packages[index] && packages[index].sessions) || [];
    for (var inner = 0; inner < rows.length; inner += 1) {
      if (live(rows[inner])) return true;
    }
  }
  return flat.some(live);
}

/* GH-108: Fortsetzen der In-Progress-Karten sperren, solange eine Sitzung
   dieses Projekts läuft. Die vorhandene Laufabfrage ruft das nach jedem Poll. */
function nvpSetResumeBusy(busy) {
  document.querySelectorAll(
    'article[data-nv-ticket][data-nv-state="in-progress"] '
    + '[data-nv-action="ticket-resume"]').forEach(function (button) {
    button.disabled = !!busy;
    var card = button.closest('article[data-nv-ticket]');
    var hasSession = !!(card && card.hasAttribute('data-nv-session'));
    setAttrTx(button, 'title', busy ? 'Eine Sitzung läuft bereits'
      : hasSession ? 'Sitzung fortsetzen' : 'Keine Sitzung zum Fortsetzen');
  });
}

function nvpPost(name, path, body, successKey, token) {
  return api(path, Object.assign({name: name}, body || {})).then(function (result) {
    if (NV.stale(token)) return result;
    if (result && result.ok === false) {
      NV.notify(bt(result.message) || tr('Aktion fehlgeschlagen'),
        {kind: 'error'});
      return result;
    }
    var message = bt(result && result.message) || tr(successKey);
    toast(message);
    return result;
  }).catch(function (error) {
    NV.notify(tr('Aktion fehlgeschlagen: ')
      + String(error && error.message || error), {kind: 'error'});
    return null;
  });
}

/* GH-370: Scheitert ein Lauf am Sandbox-Preflight, erklärt der Dialog die
   Servermeldung und schaltet die Sandbox für dieses Projekt direkt ab. */
function nvpOpenSandboxErrorDialog(name, token, message) {
  var text = String(bt(message == null ? '' : message));
  var disable = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'sandbox-disable-project'}, tr('Sandbox für dieses Projekt deaktivieren'));
  var cancel = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'sandbox-dialog-close'}, tr('Abbrechen'));
  var dialog = el('dialog', {class: 'nv-dialog', 'data-nv-sandbox-dialog': '',
    tabindex: '-1', 'aria-label': tr('Sandbox nicht startbar')},
  el('h3', {}, tr('Sandbox nicht startbar')),
  el('p', {class: 'nv-dialog-message'}, text),
  el('div', {class: 'nv-dialog-actions'}, disable, cancel));
  function closeDialog() {
    if (typeof dialog.close === 'function') dialog.close();
    else dialog.remove();
  }
  disable.addEventListener('click', function () {
    disable.disabled = true;
    api('/api/sandbox', {name: name, action: 'off'}).then(function (result) {
      disable.disabled = false;
      if (NV.stale(token)) { closeDialog(); return; }
      if (result && result.ok === false) {
        NV.notify(bt(result && result.message) || tr('Aktion fehlgeschlagen'),
          {kind: 'error'});
        return;
      }
      closeDialog();
      toast(bt(result && result.message) || tr('Sandbox ausgeschaltet'));
      NV.render();
    }).catch(function (error) {
      disable.disabled = false;
      if (NV.stale(token)) return;
      NV.notify(tr('Aktion fehlgeschlagen: ')
        + String(error && error.message || error), {kind: 'error'});
    });
  });
  cancel.addEventListener('click', closeDialog);
  dialog.addEventListener('close', function () { dialog.remove(); });
  document.body.append(dialog);
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
  if (typeof dialog.focus === 'function') dialog.focus();
  return dialog;
}

/* GH-408: Fehlt der Vibe-Agent, erklärt der Dialog die Servermeldung und
   führt mit einem Primärknopf direkt in die Agentenverwaltung. */
function nvpOpenVibeAgentMissingDialog(message) {
  var text = String(bt(message == null ? '' : message));
  var openAgents = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'open-agent-management'},
    tr('Agentenverwaltung öffnen'));
  var cancel = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'vibe-agent-dialog-close'}, tr('Abbrechen'));
  var dialog = el('dialog', {class: 'nv-dialog', 'data-nv-vibe-agent-dialog': '',
    tabindex: '-1', 'aria-label': tr('Vibe-Agent fehlt')},
    el('h3', {}, tr('Vibe-Agent fehlt')),
    el('p', {class: 'nv-dialog-message'}, text),
    el('div', {class: 'nv-dialog-actions'}, openAgents, cancel));
  function closeDialog() {
    if (typeof dialog.close === 'function') dialog.close();
    else dialog.remove();
  }
  openAgents.addEventListener('click', function () {
    closeDialog();
    if (window.NV && typeof NV.navigate === 'function') {
      NV.navigate('#/agents');
    }
  });
  cancel.addEventListener('click', closeDialog);
  dialog.addEventListener('close', function () { dialog.remove(); });
  document.body.append(dialog);
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
  if (typeof dialog.focus === 'function') dialog.focus();
  return dialog;
}

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpErrorBox, nvpShowError, nvpButton, nvpSection, nvpLabel, nvpOption, nvpText, nvpMarkdownBlock, nvpRelativeTime, nvpShortId, nvpIsDone, nvpRawState, nvpImplementationState, nvpColOfState, nvpOrderedItems, nvpSessionMap, nvpStateBadge, nvpRunningBadge, nvpStateIsMovable, nvpIsMovableRow, nvpRowKind, nvpDependencyIds, nvpDependencyList, nvpBlockedBadge, nvpDependencyCandidates, nvpKindBadge, nvpKindColor, nvpStateLabel, nvpCount, nvpDoneCount, nvpFeedbackKind, nvpSuggestId, nvpStartRunPoll, nvpSessionsBusy, nvpSetResumeBusy, nvpPost, nvpOpenSandboxErrorDialog, nvpOpenVibeAgentMissingDialog };
Object.assign(window, { nvpErrorBox, nvpShowError, nvpButton, nvpSection, nvpLabel, nvpOption, nvpText, nvpMarkdownBlock, nvpRelativeTime, nvpShortId, nvpIsDone, nvpRawState, nvpImplementationState, nvpColOfState, nvpOrderedItems, nvpSessionMap, nvpStateBadge, nvpRunningBadge, nvpStateIsMovable, nvpIsMovableRow, nvpRowKind, nvpDependencyIds, nvpDependencyList, nvpBlockedBadge, nvpDependencyCandidates, nvpKindBadge, nvpKindColor, nvpStateLabel, nvpCount, nvpDoneCount, nvpFeedbackKind, nvpSuggestId, nvpStartRunPoll, nvpSessionsBusy, nvpSetResumeBusy, nvpPost, nvpOpenSandboxErrorDialog, nvpOpenVibeAgentMissingDialog });
