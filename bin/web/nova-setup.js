/* ON-1 — Erststart-Assistent: sechs Schritte von der Installation bis zum
   ersten Arbeitspaket. Die Ansicht berechnet beim Öffnen den tatsächlichen
   Zustand neu (POST /api/setup {"action":"sync"}) und wiederholt das, sobald
   der Browser-Tab wieder sichtbar wird. Gespeichert wird nur serverseitig;
   die Oberfläche hält keinen eigenen Fortschritt. */
'use strict';

var NV_SETUP_STEPS = ['systemcheck', 'opencode', 'security', 'workspace',
  'project', 'package'];

var NV_SETUP_STEP_NAMES = {
  systemcheck: 'Systemcheck',
  opencode: 'OpenCode',
  security: 'Sicherheit (Sandbox)',
  workspace: 'Entwicklungsordner',
  project: 'Erstes Projekt',
  package: 'Erstes Arbeitspaket'
};

var NV_SETUP_STATE_LABELS = {
  open: 'Offen',
  done: 'Erledigt',
  skipped: 'Übersprungen',
  error: 'Fehlerhaft',
  waiting: 'Wartet auf externe Aktion'
};

/* Ersatztexte, wenn der Server für einen Zustand keinen Code-Text liefert. */
var NV_SETUP_STATE_MESSAGES = {
  open: 'Dieser Schritt ist noch offen.',
  done: 'Dieser Schritt ist erledigt.',
  skipped: 'Dieser Schritt ist übersprungen.',
  error: 'Dieser Schritt konnte nicht geprüft werden.',
  waiting: 'Dieser Schritt wartet auf eine externe Aktion.'
};

/* Übersetzbare Erklärung je stabilem Server-Code. Die Werte tragen die
   Platzhalter aus ``params`` (z. B. ``{{version}}`` oder ``{{count}}``). */
var NV_SETUP_CODE_MESSAGES = {
  systemcheck_ok: 'Alle benötigten Werkzeuge sind vorhanden.',
  systemcheck_missing: 'Fehlende Werkzeuge: {{tools}}.',
  opencode_unknown_version: 'OpenCode ist installiert; die Version ist unbekannt.',
  opencode_missing: 'OpenCode ist nicht installiert.',
  opencode_error: 'OpenCode konnte nicht geprüft werden: {{message}}',
  security_ok: 'Die Sandbox (bubblewrap) ist verfügbar.',
  security_missing: 'Die Sandbox (bubblewrap) ist nicht installiert.',
  workspace_ok: 'Ein Entwicklungsordner ist eingebunden.',
  workspace_missing: 'Noch kein zusätzlicher Entwicklungsordner eingebunden.',
  project_ok: '{{count}} Projekt(e) gefunden.',
  project_missing: 'Noch kein Projekt vorhanden.',
  package_ok: 'Mindestens ein Arbeitspaket ist vorhanden.',
  package_missing: 'Noch kein Arbeitspaket gestartet.'
};

var NV_SETUP_CODE_HINTS = {
  systemcheck_missing: 'Installiere die fehlenden Werkzeuge und prüfe erneut.',
  opencode_missing: 'Installiere OpenCode und prüfe diesen Schritt erneut.',
  opencode_error: 'OpenCode konnte nicht geprüft werden.',
  security_missing: 'Installiere bubblewrap, damit Agenten in der Sandbox laufen.',
  workspace_missing: 'Binde den Ordner mit deinen Projekten ein.',
  project_missing: 'Lege ein Projekt an oder öffne ein vorhandenes.',
  package_missing: 'Starte das erste Arbeitspaket.'
};

/* Genau eine aktive Assistenten-Ansicht darf auf visibilitychange reagieren. */
var NV_SETUP_ACTIVE = null;

function nvSetupStepName(id) {
  return tr(NV_SETUP_STEP_NAMES[id] || id);
}

function nvSetupStateLabel(state) {
  return tr(NV_SETUP_STATE_LABELS[state] || state);
}

/* Fortschrittstext mit Einzahl/Mehrzahl; ``withPrefix`` liefert die
   Startseiten-Variante mit „Einrichtung:“. */
function nvSetupProgress(payload, withPrefix) {
  var data = payload || {};
  var total = Number(data.total == null ? NV_SETUP_STEPS.length : data.total);
  var n = Number(data.done || 0);
  var singular = total === 1;
  var key;
  if (withPrefix) {
    key = singular
      ? 'Einrichtung: {{n}} von {{total}} Schritt erledigt'
      : 'Einrichtung: {{n}} von {{total}} Schritten erledigt';
  } else {
    key = singular
      ? '{{n}} von {{total}} Schritt erledigt'
      : '{{n}} von {{total}} Schritten erledigt';
  }
  return tr(key, {n: n, total: total});
}

function nvSetupMessage(step) {
  if (!step) return '';
  var code = String(step.code || '');
  var params = step.params && typeof step.params === 'object' ? step.params : {};
  if (code === 'opencode_ready') {
    return params.version
      ? tr('OpenCode {{version}} ist bereit.', {version: String(params.version)})
      : tr('OpenCode ist bereit.');
  }
  if (NV_SETUP_CODE_MESSAGES[code]) return tr(NV_SETUP_CODE_MESSAGES[code], params);
  if (/_error$/.test(code)) {
    return tr('Prüfung fehlgeschlagen: {{message}}',
      {message: String(params.message || step.message || '')});
  }
  if (NV_SETUP_STATE_MESSAGES[step.state]) {
    return tr(NV_SETUP_STATE_MESSAGES[step.state]);
  }
  return bt(step.message);
}

function nvSetupHint(step) {
  if (!step || !step.hint) return '';
  var mapped = NV_SETUP_CODE_HINTS[step.code];
  return mapped ? tr(mapped) : bt(step.hint);
}

function nvSetupDate(value) {
  if (!value) return '';
  var date = new Date(String(value));
  if (isNaN(date.getTime())) return String(value);
  var engine = i18n();
  var locale = engine && typeof engine.locale === 'function' ? engine.locale() : undefined;
  try { return date.toLocaleString(locale); }
  catch (error) { return date.toLocaleString(); }
}

/* Gemeinsame Text-Helfer für die Startseite (nova-home.js lädt früher, ruft
   sie aber erst nach dem Boot auf). */
NV.setup = {
  stepIds: function () { return NV_SETUP_STEPS.slice(); },
  stepLabel: nvSetupStepName,
  stateLabel: nvSetupStateLabel,
  progress: nvSetupProgress
};

NV.views.setup = function setup(context, token) {
  if (NV.stale(token)) return;
  var requested = context && context.step;
  var selected = NV_SETUP_STEPS.indexOf(requested) !== -1
    ? requested : NV_SETUP_STEPS[0];
  var state = null;
  var tabs = {};
  var loading = false;
  var pendingSync = null;

  function stepEntry(id) {
    var steps = (state && state.steps) || [];
    for (var index = 0; index < steps.length; index += 1) {
      if (steps[index] && steps[index].id === id) return steps[index];
    }
    return {id: id, state: 'open', code: '', params: {}, message: '',
      hint: '', updated: null};
  }

  var title = el('h2', {class: 'nv-page-title'}, tr('Einrichtung'));
  var progress = el('p', {class: 'nv-setup-progress',
    'data-nv-setup-progress': ''}, nvSetupProgress(null, false));
  var tablist = el('div', {class: 'nv-setup-steps', role: 'tablist',
    'data-nv-setup-steps': '', 'aria-label': tr('Einrichtung')});
  var panel = el('section', {class: 'nv-card nv-setup-panel', role: 'tabpanel',
    id: 'nv-setup-panel', 'data-nv-setup-panel': '', tabindex: '0',
    'aria-labelledby': 'nv-setup-tab-' + selected});
  var run = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-setup-run': ''}, tr('Run starten'));
  run.disabled = true;
  var runHint = el('a', {class: 'nv-setup-run-hint',
    'data-nv-setup-run-hint': '', 'data-nv-step': 'opencode',
    href: '#/setup/opencode'},
    tr('Zuerst Schritt 2 (OpenCode) einrichten.'));
  var runRow = el('div', {class: 'nv-setup-run'}, run, runHint);

  NV_SETUP_STEPS.forEach(function (id) {
    var tab = el('button', {class: 'nv-setup-step', type: 'button',
      role: 'tab', id: 'nv-setup-tab-' + id, 'data-nv-step': id,
      'aria-controls': 'nv-setup-panel',
      'aria-selected': String(id === selected),
      tabindex: id === selected ? '0' : '-1'}, nvSetupStepName(id));
    tab.addEventListener('click', function () { selectStep(id, false, true); });
    tabs[id] = tab;
    tablist.append(tab);
  });

  var root = el('section', {class: 'nv-setup', 'data-nv-setup': ''},
    title, progress, tablist, panel, runRow);

  function updateTabs() {
    NV_SETUP_STEPS.forEach(function (id) {
      var entry = stepEntry(id);
      var tab = tabs[id];
      tab.setAttribute('data-state', String(entry.state || 'open'));
      tab.setAttribute('aria-label',
        String(nvSetupStepName(id)) + ': ' + String(nvSetupStateLabel(entry.state)));
    });
  }

  function updatePanel() {
    var entry = stepEntry(selected);
    var parts = [
      el('h2', {}, nvSetupStepName(selected)),
      el('p', {class: 'nv-setup-state'},
        el('span', {class: 'nv-pill nv-setup-pill',
          'data-state': String(entry.state || 'open')},
          nvSetupStateLabel(entry.state))),
      el('p', {class: 'nv-setup-message'}, nvSetupMessage(entry))
    ];
    var hint = nvSetupHint(entry);
    if (hint) parts.push(el('p', {class: 'nv-muted nv-setup-hint'}, hint));
    var updated = nvSetupDate(entry.updated);
    if (updated) {
      parts.push(el('p', {class: 'nv-muted nv-setup-updated'},
        tr('Aktualisiert: {{date}}', {date: updated})));
    }
    parts.push(el('div', {class: 'nv-setup-actions'},
      el('button', {class: 'nv-btn', type: 'button', 'data-nv-setup-skip': '',
        on: {click: function () { act('skip'); }}}, tr('Überspringen')),
      el('button', {class: 'nv-btn nv-ghost', type: 'button',
        'data-nv-setup-reset': '',
        on: {click: function () { act('reset'); }}}, tr('Zurücksetzen'))));
    panel.replaceChildren.apply(panel, parts);
  }

  function updateRun() {
    var ready = stepEntry('opencode').state === 'done';
    run.disabled = !ready;
    runHint.hidden = ready;
  }

  function renderData(payload) {
    state = payload && typeof payload === 'object' ? payload : {};
    setTx(progress, nvSetupProgress(state, false));
    updateTabs();
    updatePanel();
    updateRun();
  }

  function selectStep(id, focus, updateHash) {
    if (NV_SETUP_STEPS.indexOf(id) === -1) return;
    selected = id;
    NV_SETUP_STEPS.forEach(function (other) {
      var on = other === id;
      tabs[other].setAttribute('aria-selected', on ? 'true' : 'false');
      tabs[other].setAttribute('tabindex', on ? '0' : '-1');
    });
    panel.setAttribute('aria-labelledby', 'nv-setup-tab-' + id);
    updatePanel();
    updateRun();
    if (focus) tabs[id].focus();
    if (updateHash) {
      var hash = '#/setup/' + id;
      if (location.hash !== hash) history.replaceState(null, '', hash);
    }
  }

  tablist.addEventListener('keydown', function (event) {
    var index = NV_SETUP_STEPS.indexOf(selected);
    var next = null;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      next = (index + 1) % NV_SETUP_STEPS.length;
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      next = (index - 1 + NV_SETUP_STEPS.length) % NV_SETUP_STEPS.length;
    } else if (event.key === 'Home') {
      next = 0;
    } else if (event.key === 'End') {
      next = NV_SETUP_STEPS.length - 1;
    }
    if (next === null) return;
    event.preventDefault();
    selectStep(NV_SETUP_STEPS[next], true, true);
  });

  /* Sync schreibt erkannte erledigte Schritte; ein Konflikt (409) oder ein
     Fehler fällt auf den schreibfreien GET-Zustand zurück, statt die Ansicht
     leer zu lassen. */
  async function syncOnce() {
    if (NV.stale(token) || loading) return;
    loading = true;
    try {
      var payload = await api('/api/setup', {action: 'sync'});
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false && Array.isArray(payload.steps)) {
        renderData(payload);
        return;
      }
      var fresh = await api('/api/setup');
      if (!NV.stale(token)) renderData(fresh);
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      try {
        var fallback = await api('/api/setup');
        if (!NV.stale(token)) renderData(fallback);
      } catch (ignored) {
        if (!NV.stale(token)) toast(tr('Einrichtung konnte nicht geladen werden.'));
      }
    } finally {
      loading = false;
    }
  }

  function refresh() {
    pendingSync = syncOnce();
    return pendingSync;
  }

  async function act(action) {
    if (pendingSync) {
      try { await pendingSync; } catch (error) { /* syncOnce fängt selbst */ }
    }
    if (NV.stale(token)) return;
    try {
      var payload = await api('/api/setup', {action: action, step: selected});
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false && Array.isArray(payload.steps)) {
        renderData(payload);
        return;
      }
      var fresh = await api('/api/setup');
      if (!NV.stale(token)) renderData(fresh);
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      toast(tr('Einrichtung konnte nicht geladen werden.'));
    }
  }

  run.addEventListener('click', function () {
    if (run.disabled) return;
    // Der eigentliche Start läuft im Projektassistenten; der Assistent führt
    // zur Startseite mit den vorhandenen Projekten zurück.
    NV.navigate('#/');
  });

  document.getElementById('nv-main').replaceChildren(root);
  renderData(null);
  NV_SETUP_ACTIVE = {token: token, refresh: refresh};
  refresh();
  NV.refreshBell();
};

document.addEventListener('visibilitychange', function () {
  if (document.visibilityState !== 'visible') return;
  var active = NV_SETUP_ACTIVE;
  if (!active) return;
  if (NV.stale(active.token)) { NV_SETUP_ACTIVE = null; return; }
  active.refresh();
});

/* ON-1: neue Texte des Assistenten und der Fortschrittskarte (Schlüssel =
   deutscher Quelltext, Werte identisch in beiden Sprachen der Platzhalter). */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Einrichtung': 'Setup',
      'Einrichtung öffnen': 'Open setup',
      'Systemcheck': 'System check',
      'OpenCode': 'OpenCode',
      'Sicherheit (Sandbox)': 'Security (sandbox)',
      'Entwicklungsordner': 'Development folder',
      'Erstes Projekt': 'First project',
      'Erstes Arbeitspaket': 'First work package',
      'Offen': 'Open',
      'Erledigt': 'Done',
      'Übersprungen': 'Skipped',
      'Fehlerhaft': 'Failed',
      'Wartet auf externe Aktion': 'Waiting for external action',
      '{{n}} von {{total}} Schritten erledigt': '{{n}} of {{total}} steps done',
      '{{n}} von {{total}} Schritt erledigt': '{{n}} of {{total}} step done',
      'Einrichtung: {{n}} von {{total}} Schritten erledigt': 'Setup: {{n}} of {{total}} steps done',
      'Einrichtung: {{n}} von {{total}} Schritt erledigt': 'Setup: {{n}} of {{total}} step done',
      'Überspringen': 'Skip',
      'Zurücksetzen': 'Reset',
      'Run starten': 'Start run',
      'Weiter einrichten': 'Continue setup',
      'Zuerst Schritt 2 (OpenCode) einrichten.': 'First set up step 2 (OpenCode).',
      'Aktualisiert: {{date}}': 'Updated: {{date}}',
      'Einrichtung konnte nicht geladen werden.': 'Setup could not be loaded.',
      'OpenCode {{version}} ist bereit.': 'OpenCode {{version}} is ready.',
      'OpenCode ist bereit.': 'OpenCode is ready.',
      'OpenCode ist installiert; die Version ist unbekannt.': 'OpenCode is installed; the version is unknown.',
      'OpenCode ist nicht installiert.': 'OpenCode is not installed.',
      'OpenCode konnte nicht geprüft werden: {{message}}': 'OpenCode could not be checked: {{message}}',
      'Alle benötigten Werkzeuge sind vorhanden.': 'All required tools are available.',
      'Fehlende Werkzeuge: {{tools}}.': 'Missing tools: {{tools}}.',
      'Die Sandbox (bubblewrap) ist verfügbar.': 'The sandbox (bubblewrap) is available.',
      'Die Sandbox (bubblewrap) ist nicht installiert.': 'The sandbox (bubblewrap) is not installed.',
      'Ein Entwicklungsordner ist eingebunden.': 'A development folder is connected.',
      'Noch kein zusätzlicher Entwicklungsordner eingebunden.': 'No additional development folder is connected yet.',
      '{{count}} Projekt(e) gefunden.': '{{count}} project(s) found.',
      'Noch kein Projekt vorhanden.': 'No project exists yet.',
      'Mindestens ein Arbeitspaket ist vorhanden.': 'At least one work package exists.',
      'Noch kein Arbeitspaket gestartet.': 'No work package started yet.',
      'Dieser Schritt ist noch offen.': 'This step is still open.',
      'Dieser Schritt ist erledigt.': 'This step is done.',
      'Dieser Schritt ist übersprungen.': 'This step is skipped.',
      'Dieser Schritt konnte nicht geprüft werden.': 'This step could not be checked.',
      'Dieser Schritt wartet auf eine externe Aktion.': 'This step waits for an external action.',
      'Prüfung fehlgeschlagen: {{message}}': 'Check failed: {{message}}',
      'Installiere die fehlenden Werkzeuge und prüfe erneut.': 'Install the missing tools and check again.',
      'Installiere OpenCode und prüfe diesen Schritt erneut.': 'Install OpenCode and check this step again.',
      'OpenCode konnte nicht geprüft werden.': 'OpenCode could not be checked.',
      'Installiere bubblewrap, damit Agenten in der Sandbox laufen.': 'Install bubblewrap so agents can run in the sandbox.',
      'Binde den Ordner mit deinen Projekten ein.': 'Connect the folder with your projects.',
      'Lege ein Projekt an oder öffne ein vorhandenes.': 'Create a project or open an existing one.',
      'Starte das erste Arbeitspaket.': 'Start the first work package.'
    },
    de: {
      'Einrichtung': 'Einrichtung',
      'Einrichtung öffnen': 'Einrichtung öffnen',
      'Systemcheck': 'Systemcheck',
      'OpenCode': 'OpenCode',
      'Sicherheit (Sandbox)': 'Sicherheit (Sandbox)',
      'Entwicklungsordner': 'Entwicklungsordner',
      'Erstes Projekt': 'Erstes Projekt',
      'Erstes Arbeitspaket': 'Erstes Arbeitspaket',
      'Offen': 'Offen',
      'Erledigt': 'Erledigt',
      'Übersprungen': 'Übersprungen',
      'Fehlerhaft': 'Fehlerhaft',
      'Wartet auf externe Aktion': 'Wartet auf externe Aktion',
      '{{n}} von {{total}} Schritten erledigt': '{{n}} von {{total}} Schritten erledigt',
      '{{n}} von {{total}} Schritt erledigt': '{{n}} von {{total}} Schritt erledigt',
      'Einrichtung: {{n}} von {{total}} Schritten erledigt': 'Einrichtung: {{n}} von {{total}} Schritten erledigt',
      'Einrichtung: {{n}} von {{total}} Schritt erledigt': 'Einrichtung: {{n}} von {{total}} Schritt erledigt',
      'Überspringen': 'Überspringen',
      'Zurücksetzen': 'Zurücksetzen',
      'Run starten': 'Run starten',
      'Weiter einrichten': 'Weiter einrichten',
      'Zuerst Schritt 2 (OpenCode) einrichten.': 'Zuerst Schritt 2 (OpenCode) einrichten.',
      'Aktualisiert: {{date}}': 'Aktualisiert: {{date}}',
      'Einrichtung konnte nicht geladen werden.': 'Einrichtung konnte nicht geladen werden.',
      'OpenCode {{version}} ist bereit.': 'OpenCode {{version}} ist bereit.',
      'OpenCode ist bereit.': 'OpenCode ist bereit.',
      'OpenCode ist installiert; die Version ist unbekannt.': 'OpenCode ist installiert; die Version ist unbekannt.',
      'OpenCode ist nicht installiert.': 'OpenCode ist nicht installiert.',
      'OpenCode konnte nicht geprüft werden: {{message}}': 'OpenCode konnte nicht geprüft werden: {{message}}',
      'Alle benötigten Werkzeuge sind vorhanden.': 'Alle benötigten Werkzeuge sind vorhanden.',
      'Fehlende Werkzeuge: {{tools}}.': 'Fehlende Werkzeuge: {{tools}}.',
      'Die Sandbox (bubblewrap) ist verfügbar.': 'Die Sandbox (bubblewrap) ist verfügbar.',
      'Die Sandbox (bubblewrap) ist nicht installiert.': 'Die Sandbox (bubblewrap) ist nicht installiert.',
      'Ein Entwicklungsordner ist eingebunden.': 'Ein Entwicklungsordner ist eingebunden.',
      'Noch kein zusätzlicher Entwicklungsordner eingebunden.': 'Noch kein zusätzlicher Entwicklungsordner eingebunden.',
      '{{count}} Projekt(e) gefunden.': '{{count}} Projekt(e) gefunden.',
      'Noch kein Projekt vorhanden.': 'Noch kein Projekt vorhanden.',
      'Mindestens ein Arbeitspaket ist vorhanden.': 'Mindestens ein Arbeitspaket ist vorhanden.',
      'Noch kein Arbeitspaket gestartet.': 'Noch kein Arbeitspaket gestartet.',
      'Dieser Schritt ist noch offen.': 'Dieser Schritt ist noch offen.',
      'Dieser Schritt ist erledigt.': 'Dieser Schritt ist erledigt.',
      'Dieser Schritt ist übersprungen.': 'Dieser Schritt ist übersprungen.',
      'Dieser Schritt konnte nicht geprüft werden.': 'Dieser Schritt konnte nicht geprüft werden.',
      'Dieser Schritt wartet auf eine externe Aktion.': 'Dieser Schritt wartet auf eine externe Aktion.',
      'Prüfung fehlgeschlagen: {{message}}': 'Prüfung fehlgeschlagen: {{message}}',
      'Installiere die fehlenden Werkzeuge und prüfe erneut.': 'Installiere die fehlenden Werkzeuge und prüfe erneut.',
      'Installiere OpenCode und prüfe diesen Schritt erneut.': 'Installiere OpenCode und prüfe diesen Schritt erneut.',
      'OpenCode konnte nicht geprüft werden.': 'OpenCode konnte nicht geprüft werden.',
      'Installiere bubblewrap, damit Agenten in der Sandbox laufen.': 'Installiere bubblewrap, damit Agenten in der Sandbox laufen.',
      'Binde den Ordner mit deinen Projekten ein.': 'Binde den Ordner mit deinen Projekten ein.',
      'Lege ein Projekt an oder öffne ein vorhandenes.': 'Lege ein Projekt an oder öffne ein vorhandenes.',
      'Starte das erste Arbeitspaket.': 'Starte das erste Arbeitspaket.'
    }
  });
}
