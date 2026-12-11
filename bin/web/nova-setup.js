/* ON-1 — Erststart-Assistent: sechs Schritte von der Installation bis zum
   ersten Arbeitspaket. Die Ansicht berechnet beim Öffnen den tatsächlichen
   Zustand neu (POST /api/setup {"action":"sync"}) und wiederholt das, sobald
   der Browser-Tab wieder sichtbar wird. Gespeichert wird nur serverseitig;
   die Oberfläche hält keinen eigenen Fortschritt.
   ON-2 — Der Schritt „OpenCode“ hat ein eigenes Panel: Installation, Zugang
   über den verschlüsselten Tresor, Modellwahl und Verbindungstest. Die
   Zugangsdaten verlassen das maskierte Eingabefeld nur im POST-Body. */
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

/* ON-2: stabile Zustände der OpenCode-API. Die Texte werden im UI über den
   Zustands-Code gewählt, nie über den gelieferten Anzeigetext. */
var NV_OPENCODE_STATE_MESSAGES = {
  A: 'OpenCode ist nicht installiert.',
  B: 'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.',
  D: 'Noch kein Modellanbieter verbunden.',
  E: 'Wähle ein Modell.',
  F: 'OpenCode ist bereit.'
};

var NV_OPENCODE_HINT_MESSAGES = {
  oauth_sandbox: 'Bei aktivierter Sandbox kann ein abgelaufenes Anmelde-Token nicht erneuert werden. Ein API-Schlüssel ist dafür robuster.',
  vault_key_missing: 'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.',
  install_without_npm: 'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.',
  version_assumed: 'Diese OpenCode-Version ist neuer als die getestete. Vibe nutzt das nächstpassende Profil.',
  only_opencode: 'Aktuell unterstützt Vibe nur OpenCode.'
};

var NV_OPENCODE_REASONS = {
  provider_not_connected: 'Anbieter ist nicht verbunden.',
  model_removed: 'Modell ist nicht mehr verfügbar.',
  model_unavailable: 'Modell ist nicht verfügbar.',
  not_available: 'Modell ist nicht verfügbar.',
  removed: 'Modell ist nicht mehr verfügbar.',
  unknown: 'Nicht nutzbar.'
};

var NV_OPENCODE_TEST_RESULTS = {
  ok: 'Testanfrage erfolgreich.',
  auth_error: 'Anmeldung fehlgeschlagen.',
  model_error: 'Das Modell ist nicht verfügbar.',
  timeout: 'Zeitüberschreitung.',
  network_error: 'Netzwerkfehler.',
  unknown_error: 'Unbekannter Fehler.'
};

var NV_OPENCODE_ERRORS = {
  consent_required: 'Zustimmung erforderlich.',
  npm_missing: 'npm ist nicht installiert.',
  invalid_provider: 'Unbekannter Anbieter.',
  invalid_secret: 'Der API-Schlüssel darf nicht leer sein.',
  vault_key_missing: 'Kein Tresorschlüssel verfügbar.',
  unknown_key: 'Unbekannter Schlüssel.',
  invalid_model: 'Ungültiges Modell.',
  model_not_usable: 'Das Modell ist nicht nutzbar.',
  model_missing: 'Kein Modell gewählt.',
  harness_error: 'Der aktive Harness ist ungültig.'
};

var NV_OPENCODE_HANDBOOK = 'https://github.com/The-Vibe-Corp/Vibe/blob/main/docs/handbuch.md';

/* GH-291: Doctor-Zeilen werden über ihren stabilen Schlüssel erkannt
   (Gruppierung, OpenCode-Link). Bekannte Schlüssel werden im englischen Modus
   über die Tabelle übersetzt; im deutschen Modus bleibt der deutsche
   Backend-Anzeigetext erhalten. Beide Tabellen decken dieselben Schlüssel mit
   identischen Platzhaltern ab. */
var NV_DOCTOR_LABELS_DE = {git: 'git',
  workspace_writable: 'VIBE-Ordner beschreibbar ({{path}})',
  container: 'im Container',
  tmux: 'tmux',
  java: 'java',
  android: 'android',
  adb: 'adb',
  python3: 'python3',
  curl: 'curl',
  flock: 'flock',
  kvm: '/dev/kvm',
  android_home: 'ANDROID_HOME gesetzt',
  port: 'Dashboard-Port {{port}}',
  harness_selection: 'Harness-Auswahl',
  harness: '{{binary}} installiert',
  opencode_version: 'opencode-Version {{version}}',
  verify_files: 'Abnahme-Dateien + Prüfsummen',
  models_catalog: 'Modellkatalog',
  models_findings: 'Modellkatalog-Warnungen',
  disk_workspace: 'Freier Platz im Arbeitsordner',
  disk_home: 'Freier Platz im Benutzerordner'
};

var NV_DOCTOR_LABELS_EN = {git: 'git',
  workspace_writable: 'VIBE folder writable ({{path}})',
  container: 'inside the container',
  tmux: 'tmux',
  java: 'java',
  android: 'android',
  adb: 'adb',
  python3: 'python3',
  curl: 'curl',
  flock: 'flock',
  kvm: '/dev/kvm',
  android_home: 'ANDROID_HOME set',
  port: 'Dashboard port {{port}}',
  harness_selection: 'Harness selection',
  harness: '{{binary}} installed',
  opencode_version: 'opencode version {{version}}',
  verify_files: 'Acceptance files + checksums',
  models_catalog: 'Model catalog',
  models_findings: 'Model catalog warnings',
  disk_workspace: 'Free space in the workspace',
  disk_home: 'Free space in the home folder'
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

/* GH-291: Hilfen für Systemcheck und Sicherheit. */
function nvDoctorLabel(row) {
  var key = String((row && row.key) || '');
  var label = String((row && row.label) || '').trim();
  var engine = i18n();
  var language = engine && typeof engine.current === 'function' ? engine.current() : 'de';
  var table = language === 'en' ? NV_DOCTOR_LABELS_EN : NV_DOCTOR_LABELS_DE;
  var params = row && row.params && typeof row.params === 'object' ? row.params : {};
  /* Das Backend liefert deutsche Anzeigetexte; im englischen Modus werden
     bekannte Schlüssel über die Tabelle übersetzt. Einen unbekannten oder
     vom Server abweichenden Text zeigen wir unverändert an, damit individuelle
     Diagnosezeilen nicht verschwinden. */
  if (language === 'en' && table[key]) return tr(table[key], params);
  if (!label && table[key]) return tr(table[key], params);
  return bt(label || key);
}

function nvDoctorGroupLabel(group) {
  if (group === 'required') return tr('Pflicht');
  if (group === 'optional') return tr('Optional');
  return '';
}

function nvDoctorSummary(failed) {
  if (!failed) return tr('Alles bereit');
  if (failed === 1) return tr('1 Punkt braucht Aufmerksamkeit');
  return tr('{{n}} Punkte brauchen Aufmerksamkeit', {n: failed});
}

function nvCopyText(text) {
  var value = String(text == null ? '' : text);
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(value).catch(function () { /* Fallback unten */ });
      return;
    }
  } catch (error) { /* ältere Browser: execCommand-Fallback */ }
  try {
    var area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.append(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  } catch (ignored) { /* Kopieren bleibt optional */ }
}

function nvCopyButton(text) {
  return el('button', {class: 'nv-btn nv-ghost nv-icon-btn', type: 'button',
    'data-nv-copy': '', 'aria-label': tr('Kopieren'), title: tr('Kopieren'),
    on: {click: function () {
      nvCopyText(text);
      toast(tr('Befehl kopiert.'));
    }}}, '\u29c9');
}

function nvCommandBlock(text) {
  var command = String(text == null ? '' : text).trim();
  if (!command) return null;
  return el('div', {class: 'nv-opencode-command'},
    el('code', {}, command),
    nvCopyButton(command));
}

function nvDoctorStepLink(row) {
  var key = String((row && row.key) || '');
  var params = row && row.params && typeof row.params === 'object' ? row.params : {};
  var isOpenCode = key === 'opencode_version'
    || (key === 'harness' && String(params.harness || '') === 'opencode');
  if (!isOpenCode) return null;
  return el('a', {class: 'nv-opencode-link', href: '#/setup/opencode',
    'data-nv-step': 'opencode'}, tr('OpenCode in Schritt 2 einrichten'));
}

function nvDoctorRow(row) {
  var ok = !!(row && row.ok);
  var key = String((row && row.key) || '');
  var group = String((row && row.group) || '');
  var nodes = [el('div', {class: 'nv-systemcheck-row-head'},
    el('span', {class: 'nv-systemcheck-mark', 'aria-hidden': 'true'},
      ok ? '\u2713' : '!'),
    el('span', {class: 'nv-systemcheck-label'}, nvDoctorLabel(row)))];
  if (!ok) {
    var hint = String((row && row.hint) || '').trim();
    if (hint) nodes.push(el('p', {class: 'nv-systemcheck-hint'}, bt(hint)));
    var link = nvDoctorStepLink(row);
    if (link) nodes.push(link);
    var command = String((row && (row.remediation || row.command || row.fix)) || '').trim();
    if (command) {
      var guide = el('div', {class: 'nv-opencode-guide nv-systemcheck-fix',
        'data-nv-doctor-fix': key},
        el('p', {class: 'nv-opencode-guide-title'},
          tr('Systempaket installieren')),
        el('p', {}, group === 'required'
          ? tr('Führe diesen Befehl im Terminal aus und prüfe danach erneut.')
          : tr('Installiere das fehlende Systempaket mit dem Befehl für deine Distribution.')),
        nvCommandBlock(command));
      nodes.push(guide);
    }
  }
  return el('div', {class: 'nv-systemcheck-row', 'data-nv-doctor-row': '',
    'data-nv-ok': ok ? 'true' : 'false', 'data-nv-doctor-key': key}, nodes);
}

function nvDoctorGroup(group, rows) {
  return el('section', {class: 'nv-systemcheck-group', 'data-nv-doctor-group': group},
    el('h3', {}, nvDoctorGroupLabel(group)),
    el('div', {class: 'nv-systemcheck-rows'}, rows.map(nvDoctorRow)));
}

function nvSecurityPlatform(data) {
  var source = data && typeof data === 'object' ? data : {};
  var platform = source.platform && typeof source.platform === 'object'
    ? source.platform : {};
  var state = String(platform.state || source.platform_state || '');
  if (!state) {
    var system = String(platform.system || platform.os || source.os || '');
    var wsl = platform.wsl != null ? !!platform.wsl : !!source.wsl;
    var bwrap = platform.bwrap != null ? !!platform.bwrap : !!source.bwrap;
    if (system === 'Linux') state = bwrap ? 'linux_bwrap' : 'linux_no_bwrap';
    else if (system === 'Windows') state = wsl ? 'windows_wsl' : 'windows_no_wsl';
    else if (system === 'Darwin') state = 'macos';
    else state = 'other';
  }
  var command = platform.command || platform.remediation
    || source.package_command || source.command || source.remediation || '';
  return {
    state: state,
    available: state === 'linux_bwrap',
    distro: String(platform.distro || source.distro || ''),
    command: String(command || '')
  };
}

function nvSecurityProjects(data) {
  return data && Array.isArray(data.projects) ? data.projects : [];
}

function nvSandboxEnabled(project) {
  if (!project || typeof project !== 'object') return false;
  var sandbox = project.sandbox && typeof project.sandbox === 'object'
    ? project.sandbox : {state: project.state, enabled: project.enabled};
  if (typeof sandbox.enabled === 'boolean') return sandbox.enabled;
  var state = String(sandbox.state || '');
  return state === 'on' || state === '1' || state === 'true' || state === 'yes';
}

function nvSecurityConsent(data) {
  var consent = data && data.consent && typeof data.consent === 'object'
    ? data.consent : {};
  return {
    given: !!consent.given,
    at: consent.at || (data && data.acknowledged_at) || null
  };
}

function nvSecurityView(answer) {
  if (!answer || typeof answer !== 'object') return null;
  if (answer.platform && Array.isArray(answer.projects)) return answer;
  if (answer.state && answer.state.platform && Array.isArray(answer.state.projects)) {
    return answer.state;
  }
  return null;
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
  var opencode = null;
  var opencodeLoading = false;
  var opencodeError = '';
  var opencodeFeedback = null;
  var opencodeBusy = false;
  var selectedProvider = 'opencode';
  var installConsentOpen = false;
  var testConsentOpen = false;
  var noKeyOpen = false;
  var keyDraft = '';
  var systemcheck = null;
  var systemcheckLoading = false;
  var systemcheckError = '';
  var security = null;
  var securityLoading = false;
  var securityError = '';
  var securityBusy = false;
  var securityProject = '';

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

  /* ---------- ON-2: OpenCode-Panel ---------- */
  function openCodeProviderList(data) {
    var order = [];
    var byId = {};
    function ensure(id, label) {
      var key = String(id || '');
      if (!key) return null;
      if (!byId[key]) {
        byId[key] = {id: key, label: '', connected: false, oauth: false};
        order.push(byId[key]);
      }
      if (label && !byId[key].label) byId[key].label = String(label);
      return byId[key];
    }
    ensure('opencode', 'OpenCode Zen');
    var access = data.access && typeof data.access === 'object' ? data.access : {};
    (Array.isArray(access.providers) ? access.providers : []).forEach(function (item) {
      if (!item || !item.id) return;
      var known = ensure(item.id, item.label);
      if (!known) return;
      known.connected = !!item.connected;
      known.oauth = !!item.oauth;
    });
    var selectedKey = access.selected_key;
    if (selectedKey && selectedKey.provider) ensure(selectedKey.provider, '');
    (Array.isArray(data.models) ? data.models : []).forEach(function (model) {
      if (model && model.provider) ensure(model.provider, '');
    });
    return order;
  }

  function openCodeProviderName(item) {
    if (!item) return '';
    if (item.id === 'opencode') return 'OpenCode Zen';
    return item.label ? String(item.label) : String(item.id);
  }

  function openCodeConnectedProviders(access) {
    var names = [];
    (Array.isArray(access.providers) ? access.providers : []).forEach(function (item) {
      if (!item || !item.connected) return;
      var name = openCodeProviderName(item);
      if (name && names.indexOf(name) === -1) names.push(name);
    });
    if (!names.length && access.selected_key) {
      var selected = access.selected_key;
      var name = String(selected.name || selected.provider || '');
      if (name) names.push(name);
    }
    return names.length ? names.join(', ') : tr('Nicht verbunden');
  }

  function openCodeStatusValues(data) {
    var info = data.opencode && typeof data.opencode === 'object' ? data.opencode : {};
    var access = data.access && typeof data.access === 'object' ? data.access : {};
    var model = data.model && typeof data.model === 'object' ? data.model : {};
    var overall = String(data.state || '');
    var installedState;
    if (!info.installed) installedState = 'bad';
    else if (overall === 'B' || info.assumed) installedState = 'warn';
    else installedState = 'ok';
    var accessState = access.connected ? (access.auth_error ? 'warn' : 'ok') : 'bad';
    var modelState = model.selected ? 'ok' : 'bad';
    if (overall === 'X') {
      installedState = 'bad';
      accessState = 'bad';
      modelState = 'bad';
    }
    var version = info.installed
      ? (info.version ? String(info.version) : tr('Version unbekannt'))
      : tr('Nicht installiert');
    return {
      installed: {state: installedState, value: version},
      access: {state: accessState, value: access.connected
        ? openCodeConnectedProviders(access) : tr('Nicht verbunden')},
      model: {state: modelState, value: model.selected
        ? String(model.selected) : tr('Kein Modell gewählt')}
    };
  }

  function openCodeStatusItem(key, label, value) {
    return el('div', {class: 'nv-opencode-status-item',
      'data-nv-opencode-status-item': key, 'data-state': value.state},
      el('span', {class: 'nv-opencode-status-dot', 'aria-hidden': 'true'}),
      el('div', {class: 'nv-opencode-status-text'},
        el('span', {class: 'nv-opencode-status-label'}, label),
        el('span', {class: 'nv-opencode-status-value'}, value.value)));
  }

  function openCodeStatusBar(data) {
    var values = openCodeStatusValues(data);
    return el('div', {class: 'nv-opencode-status', 'data-nv-opencode-status': '',
      role: 'group', 'aria-label': tr('OpenCode-Status')},
      openCodeStatusItem('installed', tr('Installiert'), values.installed),
      openCodeStatusItem('access', tr('Zugang'), values.access),
      openCodeStatusItem('model', tr('Modell'), values.model));
  }

  function openCodeBanner(state, text) {
    var tone = state === 'F' ? 'ok' : (state === 'B' || state === 'X' ? 'bad' : 'warn');
    var attrs = {class: 'nv-opencode-banner', 'data-nv-opencode-banner': state,
      'data-state': tone};
    if (state === 'B' || state === 'X') attrs.role = 'alert';
    return el('div', attrs, el('p', {}, text));
  }

  function openCodeAlert(text) {
    return el('p', {class: 'nv-opencode-error', 'data-nv-opencode-message-error': '',
      role: 'alert'}, text);
  }

  function openCodeActions() {
    return el('div', {class: 'nv-opencode-actions'},
      Array.prototype.slice.call(arguments));
  }

  function openCodeRefreshButton() {
    return el('button', {class: 'nv-btn', type: 'button',
      'data-nv-opencode-refresh': '',
      on: {click: function () { loadOpenCode(); }}}, tr('Neu prüfen'));
  }

  function openCodeContinueButton() {
    return el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-opencode-continue': '',
      on: {click: function () { NV.navigate('#/setup/security'); }}}, tr('Weiter'));
  }

  function openCodeHandbookLink(label, anchor) {
    return el('a', {class: 'nv-opencode-link',
      href: NV_OPENCODE_HANDBOOK + (anchor || ''),
      target: '_blank', rel: 'noopener noreferrer'}, label);
  }

  function openCodeOriginal(kind, text) {
    if (text == null || String(text) === '') return null;
    return el('details', {class: 'nv-opencode-original',
      'data-nv-opencode-original': kind || ''},
      el('summary', {}, tr('Originalmeldung')),
      el('pre', {class: 'nv-opencode-pre'}, String(text)));
  }

  function openCodeFactText(unknown, value) {
    if (unknown || value == null || String(value) === '' || String(value) === 'unbekannt') {
      return tr('unbekannt');
    }
    return String(value);
  }

  function openCodeReasonText(model) {
    var reason = String(model.reason || '');
    if (NV_OPENCODE_REASONS[reason]) return tr(NV_OPENCODE_REASONS[reason]);
    if (String(model.id_status || '') === 'entfernt') {
      return tr(NV_OPENCODE_REASONS.model_removed);
    }
    if (!model.available) return tr(NV_OPENCODE_REASONS.not_available);
    return tr(NV_OPENCODE_REASONS.unknown);
  }

  function openCodeTestResultText(result) {
    var key = NV_OPENCODE_TEST_RESULTS[String(result || '')];
    return tr(key || 'Unbekannter Fehler.');
  }

  function openCodeErrorMessage(answer) {
    var error = answer && answer.error && typeof answer.error === 'object'
      ? answer.error : {};
    var code = String(error.code || (typeof (answer && answer.error) === 'string'
      ? answer.error : ''));
    if (NV_OPENCODE_ERRORS[code]) return tr(NV_OPENCODE_ERRORS[code]);
    var message = String(error.message || (answer && answer.message) || '');
    return message ? bt(message) : tr('Die Aktion ist fehlgeschlagen.');
  }

  function openCodeProvidersReply(list) {
    return (Array.isArray(list) ? list : []).map(function (item) {
      if (item && typeof item === 'object') {
        return String(item.label || item.id || '');
      }
      return String(item == null ? '' : item);
    }).filter(function (name) { return !!name; });
  }

  function openCodeFeedbackNode() {
    if (!opencodeFeedback) return null;
    var feedback = opencodeFeedback;
    if (feedback.kind === 'error') {
      return openCodeAlert(feedback.message);
    }
    var nodes = [];
    if (feedback.kind === 'install') {
      nodes.push(el('p', {class: 'nv-opencode-result',
        'data-nv-opencode-install-result': ''}, feedback.message));
    } else if (feedback.kind === 'auth') {
      nodes.push(el('p', {class: 'nv-opencode-result',
        'data-nv-opencode-auth-result': ''},
        feedback.authenticated ? tr('Anmeldung bestätigt.') : tr('Keine Anmeldung gefunden.')));
      var providers = openCodeProvidersReply(feedback.providers);
      if (providers.length) {
        nodes.push(el('p', {class: 'nv-muted'},
          tr('Anbieter: {{providers}}', {providers: providers.join(', ')})));
      }
    } else if (feedback.kind === 'request') {
      nodes.push(el('p', {class: 'nv-opencode-result',
        'data-nv-opencode-request-result': String(feedback.result || '')},
        openCodeTestResultText(feedback.result)));
    } else if (feedback.kind === 'key') {
      nodes.push(el('p', {class: 'nv-opencode-result'}, feedback.message));
    }
    var original = openCodeOriginal(feedback.kind, feedback.output);
    if (original) nodes.push(original);
    return el('div', {class: 'nv-opencode-feedback'}, nodes);
  }

  function openCodeConsent(kind, titleText, body, confirmLabel, confirm, cancel) {
    return el('div', {class: 'nv-opencode-consent',
      'data-nv-opencode-consent': kind, role: 'group', 'aria-label': titleText},
      el('p', {class: 'nv-opencode-consent-title'}, titleText),
      body,
      el('div', {class: 'nv-opencode-actions'},
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-opencode-confirm': kind, 'data-nv-opencode-consent-yes': kind,
          on: {click: confirm}}, confirmLabel),
        el('button', {class: 'nv-btn nv-ghost', type: 'button',
          'data-nv-opencode-cancel': kind, on: {click: cancel}}, tr('Abbrechen'))));
  }

  function openCodeInstallSection(data) {
    var install = data.install && typeof data.install === 'object' ? data.install : {};
    var nodes = [];
    if (Array.isArray(install.command) && install.command.length) {
      nodes.push(el('div', {class: 'nv-opencode-command'},
        el('span', {class: 'nv-muted'}, tr('Vorgeschlagener Befehl')),
        el('code', {}, install.command.join(' '))));
    }
    if (install.message) {
      nodes.push(el('p', {class: 'nv-muted'}, bt(String(install.message))));
    }
    if (install.npm && !installConsentOpen) {
      nodes.push(el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-opencode-install': '',
        on: {click: function () {
          installConsentOpen = true;
          renderOpenCodePanel();
        }}}, tr('Jetzt installieren')));
    } else if (install.npm && installConsentOpen) {
      nodes.push(openCodeConsent('install', tr('Installation starten?'),
        [el('p', {}, tr('Vibe installiert OpenCode mit npm. Die Ausgabe erscheint nach der Installation.'))],
        tr('Zustimmen und installieren'),
        function () { installOpenCode(); },
        function () { installConsentOpen = false; renderOpenCodePanel(); }));
    } else {
      nodes.push(el('div', {class: 'nv-opencode-guide',
        'data-nv-opencode-system-package': ''},
        el('p', {class: 'nv-opencode-guide-title'},
          tr('Systempaket installieren')),
        el('p', {}, tr('npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.')),
        openCodeHandbookLink(tr('Zum Handbuch: OpenCode installieren'),
          '#opencode-installieren')));
    }
    return el('div', {class: 'nv-opencode-section',
      'data-nv-opencode-install-section': ''}, nodes);
  }

  function openCodeProviderCard(item, title, subtitle) {
    var input = el('input', {type: 'radio', name: 'nv-opencode-provider',
      value: String(item.id), 'data-nv-opencode-provider': String(item.id),
      checked: String(item.id) === selectedProvider,
      on: {change: function () { selectedProvider = String(item.id); }}});
    return el('label', {class: 'nv-opencode-provider',
      'data-nv-opencode-provider-card': String(item.id),
      'data-connected': item.connected ? 'true' : 'false'},
      input,
      el('span', {class: 'nv-opencode-provider-text'},
        el('span', {class: 'nv-opencode-provider-title'}, title),
        subtitle ? el('span', {class: 'nv-opencode-provider-subtitle'}, subtitle) : null,
        item.connected ? el('span', {class: 'nv-opencode-provider-badge'},
          tr('Verbunden')) : null));
  }

  function openCodeProviderCards(providers) {
    var ids = providers.map(function (item) { return item.id; });
    if (ids.indexOf(selectedProvider) === -1) {
      selectedProvider = ids.length ? ids[0] : 'opencode';
    }
    var cards = [];
    var hasCustom = false;
    providers.forEach(function (item) {
      if (item.id === 'opencode') {
        cards.push(openCodeProviderCard(item,
          tr('OpenCode Zen (enthält kostenlose Modelle)'), null));
      } else {
        hasCustom = true;
        cards.push(openCodeProviderCard(item,
          tr('Eigener Anbieter (API-Schlüssel)'), openCodeProviderName(item)));
      }
    });
    if (!hasCustom) {
      cards.push(el('div', {class: 'nv-opencode-provider nv-opencode-provider-empty',
        'data-nv-opencode-provider-card': 'custom'},
        el('span', {class: 'nv-opencode-provider-text'},
          el('span', {class: 'nv-opencode-provider-title'},
            tr('Eigener Anbieter (API-Schlüssel)')),
          el('span', {class: 'nv-opencode-provider-subtitle'},
            tr('Weitere Anbieter erscheinen hier, sobald OpenCode sie kennt.')))));
    }
    return el('div', {class: 'nv-opencode-providers',
      'data-nv-opencode-providers': ''}, cards);
  }

  function openCodeChosenProvider() {
    var checked = panel.querySelector('input[data-nv-opencode-provider]:checked');
    return checked ? String(checked.value) : '';
  }

  function openCodeKeyForm(data) {
    var vault = data.vault && typeof data.vault === 'object' ? data.vault : {};
    var input = el('input', {type: 'password', autocomplete: 'new-password',
      'data-nv-opencode-secret': '', 'aria-label': tr('API-Schlüssel'),
      on: {input: function () { keyDraft = String(input.value || ''); }}});
    input.value = keyDraft;
    var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-opencode-save': '', 'data-nv-opencode-save-key': '',
      on: {click: function () { addOpenCodeKey(input); }}}, tr('Speichern'));
    if (!vault.available) save.disabled = true;
    return el('div', {class: 'nv-opencode-key'},
      el('label', {class: 'nv-opencode-key-label'},
        el('span', {}, tr('API-Schlüssel')), input),
      save,
      el('p', {class: 'nv-muted'}, tr('Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.')));
  }

  function openCodeNoKeySection() {
    var nodes = [
      el('button', {class: 'nv-btn nv-ghost', type: 'button',
        'data-nv-opencode-no-key': '', 'aria-expanded': noKeyOpen ? 'true' : 'false',
        on: {click: function () {
          noKeyOpen = !noKeyOpen;
          renderOpenCodePanel();
        }}}, tr('Ich habe noch keinen Schlüssel'))
    ];
    if (noKeyOpen) {
      nodes.push(el('div', {class: 'nv-opencode-guide',
        'data-nv-opencode-no-key-guide': ''},
        el('p', {}, tr('Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein. OpenCode Zen enthält kostenlose Modelle.')),
        el('a', {href: 'https://opencode.ai/docs/zen/', target: '_blank',
          rel: 'noopener noreferrer'}, tr('OpenCode Zen öffnen'))));
    }
    return el('div', {class: 'nv-opencode-section'}, nodes);
  }

  function openCodeVaultSection(data) {
    var vault = data.vault && typeof data.vault === 'object' ? data.vault : {};
    var entries = Array.isArray(vault.entries) ? vault.entries : [];
    if (!entries.length) return null;
    var selectedEntry = vault.selected && typeof vault.selected === 'object'
      ? vault.selected : null;
    var rows = entries.map(function (entry) {
      if (!entry || typeof entry !== 'object') return null;
      var name = String(entry.name || '');
      var selectedKey = false;
      if (selectedEntry) {
        if (selectedEntry.id && entry.id) {
          selectedKey = String(selectedEntry.id) === String(entry.id);
        } else {
          selectedKey = String(selectedEntry.name || '') === name;
        }
      }
      var select = el('button', {class: 'nv-btn', type: 'button',
        'data-nv-opencode-select-key': name,
        on: {click: function () { chooseOpenCodeKey(name); }}},
        tr('Auswählen'));
      if (selectedKey) {
        select.disabled = true;
        setTx(select, tr('Ausgewählt'));
      }
      return el('div', {class: 'nv-opencode-vault-row',
        'data-nv-opencode-vault-entry': name},
        el('span', {class: 'nv-opencode-vault-name'}, name),
        el('span', {class: 'nv-muted'}, String(entry.provider || '')),
        el('span', {class: 'nv-muted nv-opencode-mono'}, String(entry.masked || '')),
        select);
    });
    return el('div', {class: 'nv-opencode-section', 'data-nv-opencode-vault': ''},
      el('h3', {}, tr('Vorhandene Schlüssel')), rows);
  }

  function openCodeVaultMissingNote() {
    return el('div', {class: 'nv-opencode-note', 'data-nv-opencode-vault-missing': ''},
      el('p', {}, tr('Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.')),
      openCodeHandbookLink(tr('Zum Handbuch: Schlüsseltresor'),
        '#schl%C3%BCsseltresor'));
  }

  function openCodeOauthNote() {
    return el('p', {class: 'nv-opencode-note', 'data-nv-opencode-oauth-note': ''},
      tr('Bei aktivierter Sandbox kann ein abgelaufenes Anmelde-Token nicht erneuert werden. Ein API-Schlüssel ist dafür robuster.'));
  }

  /* F26: Eine lesbare, aber neuere Version bleibt nutzbar. Der Hinweis
     erscheint in C und ebenso in D/E, solange Zugang oder Modell fehlen. */
  function openCodeAssumedHint(data) {
    var info = data.opencode && typeof data.opencode === 'object' ? data.opencode : {};
    if (!info.assumed) return null;
    return el('p', {class: 'nv-opencode-note', 'data-nv-opencode-assumed': '',
      role: 'status'}, tr(NV_OPENCODE_HINT_MESSAGES.version_assumed));
  }

  function openCodeModelTable(data) {
    var models = Array.isArray(data.models) ? data.models : [];
    var section = el('div', {class: 'nv-opencode-section',
      'data-nv-opencode-models-section': ''});
    if (!models.length) {
      section.append(el('p', {class: 'nv-muted'}, tr('Keine Modelle gefunden.')));
      /* Der Server bereinigt ``models_error`` bereits; er erscheint nur als
         Text im Detailbereich, nie in einem Attribut oder geloggt. */
      var modelsError = data.models_error == null ? '' : String(data.models_error);
      var modelsWarning = data.models_warning == null
        ? '' : String(data.models_warning);
      var errorDetail = openCodeOriginal('models', modelsError);
      if (errorDetail) {
        section.append(errorDetail);
      } else if (modelsWarning) {
        section.append(el('p', {class: 'nv-opencode-note',
          'data-nv-opencode-models-warning': ''}, bt(modelsWarning)));
      }
      return section;
    }
    var body = el('tbody');
    var hasFree = false;
    models.forEach(function (model) {
      if (!model || typeof model !== 'object') return;
      if (model.free) hasFree = true;
      var id = String(model.id || '');
      var usable = !!model.usable;
      var modelCell = el('td', {},
        el('span', {class: 'nv-opencode-model-id'}, id));
      if (usable) {
        modelCell.append(el('button', {class: 'nv-btn nv-opencode-select-model',
          type: 'button', 'data-nv-opencode-select-model': id,
          on: {click: function () { selectOpenCodeModel(id); }}},
          tr('Modell wählen')));
      }
      body.append(el('tr', {class: 'nv-opencode-model-row',
        'data-nv-opencode-model-row': id,
        'data-nv-opencode-model': id, 'data-state': usable ? 'ok' : 'disabled',
        'aria-disabled': usable ? 'false' : 'true'},
        modelCell,
        el('td', {}, String(model.provider || '')),
        el('td', {}, usable ? tr('Nutzbar')
          : el('span', {class: 'nv-opencode-reason'}, openCodeReasonText(model))),
        el('td', {}, openCodeFactText(model.price_unknown, model.price)),
        el('td', {}, openCodeFactText(false, model.data_terms))));
    });
    var table = el('div', {class: 'nv-opencode-table-wrap'},
      el('table', {class: 'nv-table nv-opencode-models',
        'data-nv-opencode-models': ''},
        el('thead', {}, el('tr', {},
          el('th', {scope: 'col'}, tr('Modell')),
          el('th', {scope: 'col'}, tr('Anbieter')),
          el('th', {scope: 'col'}, tr('Verfügbarkeit')),
          el('th', {scope: 'col'}, tr('Preis')),
          el('th', {scope: 'col'}, tr('Datenbedingungen')))),
        body));
    section.append(table);
    if (hasFree) {
      section.append(el('p', {class: 'nv-opencode-free-note',
        'data-nv-opencode-free-note': ''},
        tr('Kostenlose Angebote können sich ändern und andere Datenbedingungen haben.')));
    }
    return section;
  }

  function openCodeTestProvider(data) {
    var model = data.model && typeof data.model === 'object' ? data.model : {};
    var provider = String(model.provider || '');
    if (!provider) return tr('unbekannt');
    var providers = openCodeProviderList(data);
    for (var index = 0; index < providers.length; index += 1) {
      if (providers[index].id === provider) return openCodeProviderName(providers[index]);
    }
    return provider;
  }

  function openCodeTestPriceUnknown(data) {
    var selectedModel = String((data.model && data.model.selected) || '');
    var models = Array.isArray(data.models) ? data.models : [];
    for (var index = 0; index < models.length; index += 1) {
      var model = models[index];
      if (!model || String(model.id || '') !== selectedModel) continue;
      if (model.price_unknown === false) return false;
      return !model.price || String(model.price) === 'unbekannt';
    }
    return true;
  }

  function openCodeTestConsent(data) {
    var body = [el('p', {}, tr('Diese Anfrage geht an {{provider}} und kann Kosten verursachen.',
      {provider: openCodeTestProvider(data)}))];
    if (openCodeTestPriceUnknown(data)) {
      body.push(el('p', {class: 'nv-muted'},
        tr('Der Preis ist unbekannt. Die Anfrage kann kostenpflichtig sein.')));
    }
    return openCodeConsent('test', tr('Testanfrage senden?'), body,
      tr('Zustimmen und senden'),
      function () { testOpenCodeRequest(); },
      function () { testConsentOpen = false; renderOpenCodePanel(); });
  }

  function openCodeStateBody(data) {
    var overall = String(data.state || '');
    if (overall === 'A') {
      return [
        openCodeBanner('A', tr(NV_OPENCODE_STATE_MESSAGES.A)),
        openCodeInstallSection(data),
        openCodeActions(openCodeRefreshButton())
      ];
    }
    if (overall === 'B') {
      var nodes = [openCodeBanner('B', tr(NV_OPENCODE_STATE_MESSAGES.B))];
      var info = data.opencode && typeof data.opencode === 'object' ? data.opencode : {};
      if (info.message) nodes.push(el('p', {class: 'nv-muted'}, bt(String(info.message))));
      var original = openCodeOriginal('opencode',
        data.original && data.original.opencode);
      if (original) nodes.push(original);
      nodes.push(openCodeActions(openCodeRefreshButton()));
      return nodes;
    }
    if (overall === 'C') {
      return [
        openCodeBanner('C', tr(NV_OPENCODE_HINT_MESSAGES.version_assumed)),
        openCodeActions(openCodeRefreshButton(), openCodeContinueButton())
      ];
    }
    if (overall === 'D') {
      var providers = openCodeProviderList(data);
      var vault = data.vault && typeof data.vault === 'object' ? data.vault : {};
      var dNodes = [
        openCodeBanner('D', tr(NV_OPENCODE_STATE_MESSAGES.D)),
        openCodeAssumedHint(data),
        openCodeProviderCards(providers),
        openCodeKeyForm(data),
        openCodeNoKeySection()
      ];
      var vaultRows = openCodeVaultSection(data);
      if (vaultRows) dNodes.push(vaultRows);
      if (!vault.available) dNodes.push(openCodeVaultMissingNote());
      dNodes.push(openCodeOauthNote());
      dNodes.push(openCodeActions(openCodeRefreshButton()));
      return dNodes;
    }
    if (overall === 'E') {
      return [
        openCodeBanner('E', tr(NV_OPENCODE_STATE_MESSAGES.E)),
        openCodeAssumedHint(data),
        openCodeModelTable(data),
        openCodeActions(openCodeRefreshButton())
      ];
    }
    if (overall === 'F') {
      var status = openCodeStatusValues(data);
      var fNodes = [
        el('div', {class: 'nv-opencode-ready', 'data-nv-opencode-ready': ''},
          el('p', {class: 'nv-opencode-ready-title'},
            el('span', {class: 'nv-opencode-ready-check',
              'aria-hidden': 'true'}, '\u2713'),
            ' ',
            tr(NV_OPENCODE_STATE_MESSAGES.F)),
          el('p', {class: 'nv-opencode-ready-summary',
            'data-nv-opencode-ready-summary': ''},
            tr('Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.', {
              version: status.installed.value,
              provider: status.access.value,
              model: status.model.value
            })))
      ];
      var fHints = Array.isArray(data.hints) ? data.hints : [];
      if (fHints.indexOf('oauth_sandbox') !== -1) fNodes.push(openCodeOauthNote());
      fNodes.push(openCodeActions(
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-test-auth': '',
          on: {click: function () { testOpenCodeAuth(); }}},
          tr('Anmeldung prüfen')),
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-test-request': '',
          on: {click: function () {
            testConsentOpen = true;
            renderOpenCodePanel();
          }}}, tr('Testanfrage senden'))
      ));
      if (testConsentOpen) fNodes.push(openCodeTestConsent(data));
      var assumed = openCodeAssumedHint(data);
      if (assumed) {
        fNodes.push(assumed);
      } else if (fHints.indexOf('version_assumed') !== -1) {
        fNodes.push(openCodeBanner('C', tr(NV_OPENCODE_HINT_MESSAGES.version_assumed)));
      }
      fNodes.push(openCodeModelTable(data));
      fNodes.push(openCodeActions(openCodeRefreshButton(),
        openCodeContinueButton()));
      return fNodes;
    }
    return [openCodeAlert(tr('Unbekannter Harness im Einrichtungsschritt.'))];
  }

  function openCodeWrap(data, parts) {
    return el('div', {class: 'nv-opencode', 'data-nv-opencode': '',
      'data-nv-opencode-state': String(data.state || ''),
      'data-nv-opencode-code': String(data.state_code || '')}, parts);
  }

  function renderOpenCodeLoading() {
    panel.replaceChildren(el('div', {class: 'nv-opencode', 'data-nv-opencode': ''},
      el('h2', {}, tr('OpenCode einrichten')),
      el('p', {class: 'nv-opencode-intro',
        'data-nv-opencode-intro': ''},
        tr('Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.')),
      el('p', {class: 'nv-muted nv-opencode-harness',
        'data-nv-opencode-harness': ''},
        tr('Aktiver Harness: {{harness}}', {harness: 'OpenCode'})),
      el('div', {class: 'nv-opencode-status', 'data-nv-opencode-status': '',
        role: 'group', 'aria-label': tr('OpenCode-Status')},
        openCodeStatusItem('installed', tr('Installiert'),
          {state: 'warn', value: '…'}),
        openCodeStatusItem('access', tr('Zugang'),
          {state: 'warn', value: '…'}),
        openCodeStatusItem('model', tr('Modell'),
          {state: 'warn', value: '…'})),
      el('p', {class: 'nv-muted', 'data-nv-opencode-loading': ''},
        tr('Lade OpenCode-Zustand …'))));
  }

  function renderOpenCodePanel() {
    if (opencodeError && !opencode) {
      renderGenericPanel();
      panel.prepend(openCodeAlert(opencodeError));
      return;
    }
    if (!opencode) {
      renderOpenCodeLoading();
      return;
    }
    var data = opencode;
    var harness = data.harness && typeof data.harness === 'object' ? data.harness : {};
    var parts = [
      el('h2', {}, tr('OpenCode einrichten')),
      el('p', {class: 'nv-opencode-intro', 'data-nv-opencode-intro': ''},
        tr('Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.')),
      el('p', {class: 'nv-muted nv-opencode-harness',
        'data-nv-opencode-harness': ''},
        tr('Aktiver Harness: {{harness}}',
          {harness: harness.selected ? String(harness.selected) : 'OpenCode'})),
      openCodeStatusBar(data)
    ];
    if (opencodeError) parts.push(openCodeAlert(opencodeError));
    if (String(data.state || '') === 'X') {
      var message = String(harness.error || data.message || '');
      parts.push(openCodeBanner('X', message
        ? bt(message) : tr('Der aktive Harness ist ungültig.')));
      parts.push(openCodeActions(openCodeRefreshButton()));
      parts.push(setupFooter());
      panel.replaceChildren(openCodeWrap(data, parts));
      return;
    }
    parts = parts.concat(openCodeStateBody(data));
    var feedback = openCodeFeedbackNode();
    if (feedback) parts.push(feedback);
    parts.push(setupFooter());
    panel.replaceChildren(openCodeWrap(data, parts));
  }

  /* ---------- ON-2: Aktionen ---------- */
  async function loadOpenCode() {
    if (NV.stale(token) || opencodeLoading) return;
    opencodeLoading = true;
    try {
      var payload = await api('/api/setup/opencode');
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false) {
        opencode = payload;
        opencodeError = '';
        if (payload.state !== 'D') keyDraft = '';
      } else {
        opencodeError = tr('OpenCode-Zustand konnte nicht geladen werden.');
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      opencodeError = tr('OpenCode-Zustand konnte nicht geladen werden.');
    } finally {
      opencodeLoading = false;
      if (!NV.stale(token)) {
        updateRun();
        if (selected === 'opencode') renderOpenCodePanel();
      }
    }
  }

  async function openCodePost(body) {
    if (opencodeBusy || NV.stale(token)) return null;
    opencodeBusy = true;
    try {
      var answer = await api('/api/setup/opencode', body);
      if (NV.stale(token)) return null;
      if (!answer || answer.ok === false) {
        opencodeFeedback = {kind: 'error', message: openCodeErrorMessage(answer)};
        if (answer && answer.state && typeof answer.state === 'object') {
          opencode = answer.state;
          updateRun();
        }
        if (selected === 'opencode') renderOpenCodePanel();
        toast(opencodeFeedback.message);
        return null;
      }
      if (answer.state && typeof answer.state === 'object') {
        opencode = answer.state;
        opencodeError = '';
        if (answer.state.state !== 'D') keyDraft = '';
        updateRun();
      } else {
        await loadOpenCode();
      }
      await syncOnce();
      return answer;
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return null;
      opencodeFeedback = {kind: 'error',
        message: tr('Die Aktion ist fehlgeschlagen: {{message}}',
          {message: String(error && error.message || error)})};
      if (selected === 'opencode') renderOpenCodePanel();
      toast(opencodeFeedback.message);
      return null;
    } finally {
      opencodeBusy = false;
    }
  }

  async function installOpenCode() {
    var answer = await openCodePost({action: 'install', consent: true});
    installConsentOpen = false;
    if (answer) {
      opencodeFeedback = {kind: 'install',
        message: tr('Installation abgeschlossen.'),
        output: answer.output || ''};
    }
    if (selected === 'opencode') renderOpenCodePanel();
  }

  async function addOpenCodeKey(input) {
    if (!opencode || !opencode.vault || !opencode.vault.available) {
      toast(tr('Kein Tresorschlüssel verfügbar.'));
      return;
    }
    var provider = openCodeChosenProvider();
    var secret = input && typeof input.value === 'string' && input.value
      ? input.value : keyDraft;
    if (!provider) {
      toast(tr('Unbekannter Anbieter.'));
      return;
    }
    if (!secret) {
      toast(tr('Der API-Schlüssel darf nicht leer sein.'));
      return;
    }
    var answer;
    try {
      answer = await openCodePost({action: 'add_key', provider: provider,
        secret: secret});
    } finally {
      keyDraft = '';
      if (input) input.value = '';
    }
    if (!answer) return;
    opencodeFeedback = {kind: 'key', message: tr('Schlüssel gespeichert.')};
    if (selected === 'opencode') renderOpenCodePanel();
    toast(tr('Schlüssel gespeichert.'));
  }

  async function chooseOpenCodeKey(name) {
    var answer = await openCodePost({action: 'select_key', name: name});
    if (!answer) return;
    opencodeFeedback = {kind: 'key', message: tr('Schlüssel ausgewählt.')};
    if (selected === 'opencode') renderOpenCodePanel();
    toast(tr('Schlüssel ausgewählt.'));
  }

  async function selectOpenCodeModel(model) {
    var answer = await openCodePost({action: 'select_model', model: model});
    if (!answer) return;
    opencodeFeedback = {kind: 'key', message: tr('Modell gespeichert.')};
    if (selected === 'opencode') renderOpenCodePanel();
    toast(tr('Modell gespeichert.'));
  }

  async function testOpenCodeAuth() {
    var answer = await openCodePost({action: 'test_auth'});
    if (!answer) return;
    opencodeFeedback = {kind: 'auth', authenticated: !!answer.authenticated,
      providers: Array.isArray(answer.providers) ? answer.providers : [],
      output: answer.output || ''};
    if (selected === 'opencode') renderOpenCodePanel();
  }

  async function testOpenCodeRequest() {
    var answer = await openCodePost({action: 'test_request', consent: true});
    testConsentOpen = false;
    if (answer) {
      opencodeFeedback = {kind: 'request', result: String(answer.result || ''),
        output: answer.output || ''};
    }
    if (selected === 'opencode') renderOpenCodePanel();
  }

  /* ---------- GH-291: Systemcheck ---------- */
  function renderSystemcheckPanel() {
    var parts = [el('h2', {}, tr('Systemcheck'))];
    if (systemcheckError) {
      parts.push(openCodeAlert(systemcheckError));
    } else if (!systemcheck) {
      parts.push(el('p', {class: 'nv-muted', 'data-nv-systemcheck-loading': ''},
        tr('Lade Systemcheck …')));
    } else {
      var rows = Array.isArray(systemcheck) ? systemcheck
        : (Array.isArray(systemcheck.entries) ? systemcheck.entries : []);
      var failed = rows.filter(function (row) { return row && !row.ok; }).length;
      parts.push(el('p', {class: 'nv-systemcheck-summary',
        'data-nv-systemcheck-summary': failed ? 'attention' : 'ready'},
        nvDoctorSummary(failed)));
      parts.push(el('div', {class: 'nv-opencode-actions'},
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-doctor-recheck': '',
          on: {click: function () { loadSystemcheck(); }}}, tr('Erneut prüfen'))));
      ['required', 'optional'].forEach(function (group) {
        var groupRows = rows.filter(function (row) {
          return String((row && row.group) || '') === group;
        });
        if (groupRows.length) parts.push(nvDoctorGroup(group, groupRows));
      });
    }
    parts.push(setupFooter());
    panel.replaceChildren(el('div', {class: 'nv-systemcheck', 'data-nv-systemcheck': ''},
      parts));
  }

  async function loadSystemcheck() {
    if (NV.stale(token) || systemcheckLoading) return;
    systemcheckLoading = true;
    try {
      var payload = await api('/api/doctor');
      if (NV.stale(token)) return;
      systemcheck = Array.isArray(payload) ? payload
        : (payload && Array.isArray(payload.entries) ? payload.entries : []);
      systemcheckError = '';
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      systemcheckError = tr('Systemcheck konnte nicht geladen werden.');
    } finally {
      systemcheckLoading = false;
      if (!NV.stale(token) && selected === 'systemcheck') renderSystemcheckPanel();
    }
  }

  /* ---------- GH-291: Sicherheit (Sandbox) ---------- */
  function securitySelectedProject() {
    var list = nvSecurityProjects(security);
    for (var index = 0; index < list.length; index += 1) {
      if (String(list[index].name || '') === securityProject) return list[index];
    }
    return null;
  }

  function securityChooseProject() {
    var list = nvSecurityProjects(security);
    var names = list.map(function (project) { return String(project.name || ''); });
    if (names.indexOf(securityProject) !== -1) return;
    var preferred = String((security && security.selected) || '');
    securityProject = names.indexOf(preferred) !== -1 ? preferred : (names[0] || '');
  }

  function securityProjectRow(project) {
    var name = String(project.name || '');
    return el('div', {class: 'nv-security-project-row',
      'data-nv-security-project-row': name,
      'data-selected': name === securityProject ? 'true' : 'false'},
      el('span', {class: 'nv-security-project-name'}, name),
      el('span', {class: 'nv-security-project-state'}, nvSandboxEnabled(project)
        ? tr('Sandbox ist für dieses Projekt eingeschaltet.')
        : tr('Sandbox ist für dieses Projekt ausgeschaltet.')));
  }

  function securityProjectControls(project) {
    if (!project) return null;
    var enabled = nvSandboxEnabled(project);
    var select = el('select', {'data-nv-security-project': '',
      'aria-label': tr('Projekt auswählen'),
      on: {change: function () {
        securityProject = String(select.value || '');
        renderSecurityPanel();
      }}});
    nvSecurityProjects(security).forEach(function (item) {
      var name = String(item.name || '');
      select.append(el('option', {value: name,
        selected: name === securityProject ? 'selected' : null}, name));
    });
    select.value = String(project.name || '');
    return el('div', {class: 'nv-security-project-controls'},
      el('label', {class: 'nv-security-project-label'},
        el('span', {}, tr('Projekt')), select),
      el('div', {class: 'nv-security-projects'},
        nvSecurityProjects(security).map(securityProjectRow)),
      el('div', {class: 'nv-opencode-actions'},
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-sandbox-check': '',
          on: {click: function () { sandboxAction(project, 'check'); }}},
          tr('Prüfen')),
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-sandbox-toggle': '',
          on: {click: function () {
            sandboxAction(project, enabled ? 'off' : 'on');
          }}}, enabled ? tr('Ausschalten') : tr('Einschalten'))));
  }

  function securityUnavailable() {
    return [
      el('div', {class: 'nv-opencode-banner', 'data-state': 'warn',
        'data-nv-sandbox-unavailable': ''},
        el('p', {}, tr('Auf diesem System ist keine Sandbox verfügbar.')),
        el('p', {}, tr('Nutze Docker, Podman oder WSL.')))
    ];
  }

  function securityNoBwrap(platform) {
    var nodes = [
      el('div', {class: 'nv-opencode-banner', 'data-state': 'warn',
        'data-nv-sandbox-missing': ''},
        el('p', {}, tr('Auf diesem System ist keine Sandbox verfügbar.')))
    ];
    var guide = el('div', {class: 'nv-opencode-guide', 'data-nv-sandbox-guide': ''},
      el('p', {class: 'nv-opencode-guide-title'},
        tr('Sandbox (bubblewrap) installieren')),
      el('p', {}, tr('Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.')));
    if (platform.distro) {
      guide.append(el('p', {class: 'nv-muted'},
        tr('Erkannte Distribution: {{distro}}', {distro: platform.distro})));
    }
    var command = nvCommandBlock(platform.command);
    if (command) guide.append(command);
    nodes.push(guide);
    return nodes;
  }

  function securityConsentBlock(active) {
    if (active) return null;
    var consent = nvSecurityConsent(security);
    var checkbox = el('input', {type: 'checkbox', 'data-nv-sandbox-consent': '',
      on: {change: function () { setSandboxConsent(checkbox.checked); }}});
    checkbox.checked = consent.given;
    var nodes = [
      el('label', {class: 'nv-security-consent-line'},
        checkbox,
        el('span', {}, tr('Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.')))
    ];
    if (consent.given && consent.at) {
      nodes.push(el('p', {class: 'nv-muted', 'data-nv-sandbox-consent-at': ''},
        tr('Zustimmung gespeichert am {{date}}', {date: nvSetupDate(consent.at)})));
    }
    return el('div', {class: 'nv-opencode-consent nv-security-consent',
      'data-nv-sandbox-consent-box': ''}, nodes);
  }

  function renderSecurityPanel() {
    var parts = [el('h2', {}, tr('Sicherheit'))];
    if (securityError) {
      parts.push(openCodeAlert(securityError));
    } else if (!security) {
      parts.push(el('p', {class: 'nv-muted', 'data-nv-security-loading': ''},
        tr('Lade Sicherheitsstatus …')));
    } else {
      securityChooseProject();
      var platform = nvSecurityPlatform(security);
      parts.push(el('h3', {class: 'nv-security-title'}, tr('Sandbox')));
      parts.push(el('p', {class: 'nv-opencode-intro',
        'data-nv-sandbox-explanation': ''},
        tr('Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.')));
      if (platform.state === 'linux_bwrap') {
        var project = securitySelectedProject();
        if (project) parts = parts.concat([securityProjectControls(project)]);
        else parts.push(el('p', {class: 'nv-muted'}, tr('Noch kein Projekt vorhanden.')));
      } else if (platform.state === 'linux_no_bwrap') {
        parts = parts.concat(securityNoBwrap(platform));
      } else {
        parts = parts.concat(securityUnavailable());
      }
      var active = platform.state === 'linux_bwrap'
        && nvSandboxEnabled(securitySelectedProject());
      var consentBlock = securityConsentBlock(active);
      if (consentBlock) parts.push(consentBlock);
      parts.push(el('div', {class: 'nv-setup-actions'},
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-security-continue': '',
          on: {click: function () { NV.navigate('#/setup/workspace'); }}},
          tr('Weiter'))));
    }
    parts.push(setupFooter());
    panel.replaceChildren(el('div', {class: 'nv-opencode nv-security',
      'data-nv-security': ''}, parts));
  }

  async function loadSecurity() {
    if (NV.stale(token) || securityLoading) return;
    securityLoading = true;
    try {
      var payload = await api('/api/setup/security');
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false && payload.platform) {
        security = payload;
        securityError = '';
        securityChooseProject();
        NV.applySandboxWarning(payload);
      } else {
        securityError = tr('Sandbox-Zustand konnte nicht geladen werden.');
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      securityError = tr('Sandbox-Zustand konnte nicht geladen werden.');
    } finally {
      securityLoading = false;
      if (!NV.stale(token) && selected === 'security') renderSecurityPanel();
    }
  }

  async function sandboxAction(project, action) {
    if (!project || securityBusy || NV.stale(token)) return;
    securityBusy = true;
    try {
      var answer = await api('/api/sandbox', {name: String(project.name || ''),
        action: action});
      if (NV.stale(token)) return;
      if (answer && answer.ok !== false && answer.sandbox
          && typeof answer.sandbox === 'object') {
        var merged = Object.assign({}, project.sandbox || {}, answer.sandbox);
        if (!Object.prototype.hasOwnProperty.call(answer.sandbox, 'enabled')) {
          merged.enabled = String(merged.state || '') === 'on';
        }
        project.sandbox = merged;
      }
      if (answer && answer.ok === false) {
        toast(bt(answer.message) || tr('Die Aktion ist fehlgeschlagen.'));
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      toast(tr('Die Aktion ist fehlgeschlagen: {{message}}',
        {message: String(error && error.message || error)}));
    } finally {
      securityBusy = false;
      if (!NV.stale(token) && selected === 'security') renderSecurityPanel();
      NV.refreshSandboxWarning();
    }
  }

  async function setSandboxConsent(given) {
    if (securityBusy || NV.stale(token)) return;
    securityBusy = true;
    try {
      var answer = await api('/api/setup/security',
        {action: given ? 'acknowledge' : 'revoke'});
      if (NV.stale(token)) return;
      var view = nvSecurityView(answer);
      if (view) {
        security = view;
        securityChooseProject();
      } else if (security) {
        security.consent = {given: given, at: given ? new Date().toISOString() : null};
      }
      NV.applySandboxWarning(security);
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      toast(tr('Die Aktion ist fehlgeschlagen: {{message}}',
        {message: String(error && error.message || error)}));
    } finally {
      securityBusy = false;
      if (!NV.stale(token) && selected === 'security') renderSecurityPanel();
    }
  }

  /* ---------- ON-1: generisches Panel für die übrigen Schritte ---------- */
  function renderGenericPanel() {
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

  function setupFooter() {
    return el('div', {class: 'nv-setup-actions nv-opencode-footer'},
      el('button', {class: 'nv-btn', type: 'button', 'data-nv-setup-skip': '',
        on: {click: function () { act('skip'); }}}, tr('Überspringen')),
      el('button', {class: 'nv-btn nv-ghost', type: 'button',
        'data-nv-setup-reset': '',
        on: {click: function () { act('reset'); }}}, tr('Zurücksetzen')));
  }

  function updatePanel() {
    if (selected === 'opencode') {
      renderOpenCodePanel();
      return;
    }
    if (selected === 'systemcheck') {
      renderSystemcheckPanel();
      return;
    }
    if (selected === 'security') {
      renderSecurityPanel();
      return;
    }
    renderGenericPanel();
  }

  function updateRun() {
    var stepDone = stepEntry('opencode').state === 'done';
    /* Fail closed: Ohne geladenen OpenCode-Zustand oder bei einem Ladefehler
       bleibt Run deaktiviert. Nur C oder F gelten als bereit; der GH-289-
       Schrittzustand allein genügt nicht. */
    var overall = opencode ? String(opencode.state || '') : '';
    var ready = stepDone && !opencodeError && !!opencode
      && (overall === 'F' || overall === 'C');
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
    if (id !== 'opencode') {
      keyDraft = '';
      installConsentOpen = false;
      testConsentOpen = false;
    }
    NV_SETUP_STEPS.forEach(function (other) {
      var on = other === id;
      tabs[other].setAttribute('aria-selected', on ? 'true' : 'false');
      tabs[other].setAttribute('tabindex', on ? '0' : '-1');
    });
    panel.setAttribute('aria-labelledby', 'nv-setup-tab-' + id);
    updatePanel();
    updateRun();
    if (id === 'opencode') loadOpenCode();
    if (id === 'systemcheck') loadSystemcheck();
    if (id === 'security') loadSecurity();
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
    /* Der OpenCode-Zustand wird bei jedem Assistenten-Laden geholt, nicht nur
       auf dem OpenCode-Tab. Sonst bliebe ``opencode`` auf dem Standard-Tab
       null und Run könnte fälschlich allein über den GH-289-Schritt freigeben. */
    var tasks = [syncOnce(), loadOpenCode()];
    if (selected === 'systemcheck') tasks.push(loadSystemcheck());
    if (selected === 'security') tasks.push(loadSecurity());
    pendingSync = Promise.all(tasks);
    return pendingSync;
  }

  async function act(action) {
    keyDraft = '';
    installConsentOpen = false;
    testConsentOpen = false;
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
      'Sicherheit': 'Security',
      'Sicherheit (Sandbox)': 'Security (Sandbox)',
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
      'Starte das erste Arbeitspaket.': 'Start the first work package.',
      'OpenCode einrichten': 'Set up OpenCode',
      'Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.': 'Vibe plans, starts, and verifies work. OpenCode does the programming work: a program that drives AI models. Currently Vibe supports only OpenCode.',
      'Aktiver Harness: {{harness}}': 'Active harness: {{harness}}',
      'Aktuell unterstützt Vibe nur OpenCode.': 'Currently Vibe supports only OpenCode.',
      'OpenCode-Status': 'OpenCode status',
      'Installiert': 'Installed',
      'Zugang': 'Access',
      'Modell': 'Model',
      'Version unbekannt': 'Version unknown',
      'Nicht installiert': 'Not installed',
      'Nicht verbunden': 'Not connected',
      'Kein Modell gewählt': 'No model selected',
      'Originalmeldung': 'Original message',
      'Lade OpenCode-Zustand …': 'Loading OpenCode state …',
      'OpenCode-Zustand konnte nicht geladen werden.': 'OpenCode state could not be loaded.',
      'Der aktive Harness ist ungültig.': 'The active harness is invalid.',
      'Vorgeschlagener Befehl': 'Suggested command',
      'Jetzt installieren': 'Install now',
      'Systempaket installieren': 'Install system package',
      'Installation starten?': 'Start installation?',
      'Vibe installiert OpenCode mit npm. Die Ausgabe erscheint nach der Installation.': 'Vibe installs OpenCode with npm. The output appears after the installation.',
      'Zustimmen und installieren': 'Agree and install',
      'Abbrechen': 'Cancel',
      'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.': 'npm is not available. Install OpenCode as a system package through your system package manager.',
      'Zum Handbuch: OpenCode installieren': 'Handbook: install OpenCode',
      'Neu prüfen': 'Check again',
      'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.': 'OpenCode does not respond. Vibe therefore does not use it.',
      'Diese OpenCode-Version ist neuer als die getestete. Vibe nutzt das nächstpassende Profil.': 'This OpenCode version is newer than the tested one. Vibe uses the closest matching profile.',
      'Weiter': 'Continue',
      'Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.': 'Ready: OpenCode {{version}} with {{provider}} and model {{model}}.',
      'Noch kein Modellanbieter verbunden.': 'No model provider is connected yet.',
      'OpenCode Zen (enthält kostenlose Modelle)': 'OpenCode Zen (includes free models)',
      'Eigener Anbieter (API-Schlüssel)': 'Own provider (API key)',
      'Weitere Anbieter erscheinen hier, sobald OpenCode sie kennt.': 'More providers appear here once OpenCode knows them.',
      'Verbunden': 'Connected',
      'API-Schlüssel': 'API key',
      'Speichern': 'Save',
      'Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.': 'The key is only stored in the encrypted vault and never displayed.',
      'Ich habe noch keinen Schlüssel': 'I do not have a key yet',
      'Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein. OpenCode Zen enthält kostenlose Modelle.': 'You need an account and an API key with the provider. Create the account, generate a key, and enter it above. OpenCode Zen includes free models.',
      'OpenCode Zen öffnen': 'Open OpenCode Zen',
      'Vorhandene Schlüssel': 'Existing keys',
      'Auswählen': 'Select',
      'Ausgewählt': 'Selected',
      'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.': 'A key for the encrypted vault is missing. Vibe uses the OS keyring or the VIBE_KEYS_VAULT_KEY environment variable.',
      'Zum Handbuch: Schlüsseltresor': 'Handbook: key vault',
      'Bei aktivierter Sandbox kann ein abgelaufenes Anmelde-Token nicht erneuert werden. Ein API-Schlüssel ist dafür robuster.': 'With the sandbox enabled, an expired login token cannot be renewed. An API key is more robust for this.',
      'Wähle ein Modell.': 'Choose a model.',
      'Keine Modelle gefunden.': 'No models found.',
      'Modell wählen': 'Choose model',
      'Nutzbar': 'Usable',
      'Anbieter': 'Provider',
      'Verfügbarkeit': 'Availability',
      'Preis': 'Price',
      'Datenbedingungen': 'Data terms',
      'Kostenlose Angebote können sich ändern und andere Datenbedingungen haben.': 'Free offerings can change and may have different data terms.',
      'Anmeldung prüfen': 'Check login',
      'Testanfrage senden': 'Send test request',
      'Testanfrage senden?': 'Send test request?',
      'Diese Anfrage geht an {{provider}} und kann Kosten verursachen.': 'This request goes to {{provider}} and may incur costs.',
      'Der Preis ist unbekannt. Die Anfrage kann kostenpflichtig sein.': 'The price is unknown. The request may be billable.',
      'Zustimmen und senden': 'Agree and send',
      'Anmeldung bestätigt.': 'Login confirmed.',
      'Keine Anmeldung gefunden.': 'No login found.',
      'Anbieter: {{providers}}': 'Providers: {{providers}}',
      'Unbekannter Fehler.': 'Unknown error.',
      'Installation abgeschlossen.': 'Installation completed.',
      'Die Aktion ist fehlgeschlagen: {{message}}': 'The action failed: {{message}}',
      'Die Aktion ist fehlgeschlagen.': 'The action failed.',
      'Modell gespeichert.': 'Model saved.',
      'Schlüssel gespeichert.': 'Key saved.',
      'Schlüssel ausgewählt.': 'Key selected.',
      'Unbekannter Anbieter.': 'Unknown provider.',
      'Der API-Schlüssel darf nicht leer sein.': 'The API key must not be empty.',
      'Kein Tresorschlüssel verfügbar.': 'No vault key available.',
      'unbekannt': 'unknown',
      'Anbieter ist nicht verbunden.': 'Provider is not connected.',
      'Modell ist nicht mehr verfügbar.': 'Model is no longer available.',
      'Modell ist nicht verfügbar.': 'Model is not available.',
      'Nicht nutzbar.': 'Not usable.',
      'Testanfrage erfolgreich.': 'Test request succeeded.',
      'Anmeldung fehlgeschlagen.': 'Login failed.',
      'Das Modell ist nicht verfügbar.': 'The model is not available.',
      'Zeitüberschreitung.': 'Timeout.',
      'Netzwerkfehler.': 'Network error.',
      'Zustimmung erforderlich.': 'Consent required.',
      'npm ist nicht installiert.': 'npm is not installed.',
      'Ungültiges Modell.': 'Invalid model.',
      'Das Modell ist nicht nutzbar.': 'The model is not usable.',
      'Kein Modell gewählt.': 'No model selected.',
      'Unbekannter Schlüssel.': 'Unknown key.',
      'Unbekannter Harness im Einrichtungsschritt.': 'Unknown harness in the setup step.',
      'Pflicht': 'Required',
      'Optional': 'Optional',
      'Alles bereit': 'All ready',
      '1 Punkt braucht Aufmerksamkeit': '1 point needs attention',
      '{{n}} Punkte brauchen Aufmerksamkeit': '{{n}} points need attention',
      'Erneut prüfen': 'Check again',
      'Kopieren': 'Copy',
      'Befehl kopiert.': 'Command copied.',
      'Führe diesen Befehl im Terminal aus und prüfe danach erneut.': 'Run this command in a terminal and then check again.',
      'Installiere das fehlende Systempaket mit dem Befehl für deine Distribution.': 'Install the missing system package with the command for your distribution.',
      'OpenCode in Schritt 2 einrichten': 'Set up OpenCode in step 2',
      'Lade Systemcheck …': 'Loading system check …',
      'Systemcheck konnte nicht geladen werden.': 'System check could not be loaded.',
      'Lade Sicherheitsstatus …': 'Loading security state …',
      'Lade Sandbox-Zustand …': 'Loading sandbox state …',
      'Sandbox-Zustand konnte nicht geladen werden.': 'Sandbox state could not be loaded.',
      'Projekt': 'Project',
      'Projekt auswählen': 'Choose project',
      'Sandbox ist für dieses Projekt eingeschaltet.': 'The sandbox is enabled for this project.',
      'Sandbox ist für dieses Projekt ausgeschaltet.': 'The sandbox is disabled for this project.',
      'Prüfen': 'Check',
      'Einschalten': 'Turn on',
      'Ausschalten': 'Turn off',
      'Auf diesem System ist keine Sandbox verfügbar.': 'No sandbox is available on this system.',
      'Nutze Docker, Podman oder WSL.': 'Use Docker, Podman, or WSL.',
      'Sandbox (bubblewrap) installieren': 'Install sandbox (bubblewrap)',
      'Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.': 'Install bubblewrap with the command for your distribution and then check again.',
      'Erkannte Distribution: {{distro}}': 'Detected distribution: {{distro}}',
      'Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.': 'I understand that agents run without a write boundary when no sandbox is active.',
      'Zustimmung gespeichert am {{date}}': 'Consent saved on {{date}}',
      'Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.': 'The sandbox ensures that the AI agent can only write inside your project folder. Reading and network remain allowed.'
    },
    de: {
      'Einrichtung': 'Einrichtung',
      'Einrichtung öffnen': 'Einrichtung öffnen',
      'Systemcheck': 'Systemcheck',
      'OpenCode': 'OpenCode',
      'Sicherheit': 'Sicherheit',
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
      'Starte das erste Arbeitspaket.': 'Starte das erste Arbeitspaket.',
      'OpenCode einrichten': 'OpenCode einrichten',
      'Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.': 'Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.',
      'Aktiver Harness: {{harness}}': 'Aktiver Harness: {{harness}}',
      'Aktuell unterstützt Vibe nur OpenCode.': 'Aktuell unterstützt Vibe nur OpenCode.',
      'OpenCode-Status': 'OpenCode-Status',
      'Installiert': 'Installiert',
      'Zugang': 'Zugang',
      'Modell': 'Modell',
      'Version unbekannt': 'Version unbekannt',
      'Nicht installiert': 'Nicht installiert',
      'Nicht verbunden': 'Nicht verbunden',
      'Kein Modell gewählt': 'Kein Modell gewählt',
      'Originalmeldung': 'Originalmeldung',
      'Lade OpenCode-Zustand …': 'Lade OpenCode-Zustand …',
      'OpenCode-Zustand konnte nicht geladen werden.': 'OpenCode-Zustand konnte nicht geladen werden.',
      'Der aktive Harness ist ungültig.': 'Der aktive Harness ist ungültig.',
      'Vorgeschlagener Befehl': 'Vorgeschlagener Befehl',
      'Jetzt installieren': 'Jetzt installieren',
      'Systempaket installieren': 'Systempaket installieren',
      'Installation starten?': 'Installation starten?',
      'Vibe installiert OpenCode mit npm. Die Ausgabe erscheint nach der Installation.': 'Vibe installiert OpenCode mit npm. Die Ausgabe erscheint nach der Installation.',
      'Zustimmen und installieren': 'Zustimmen und installieren',
      'Abbrechen': 'Abbrechen',
      'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.': 'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.',
      'Zum Handbuch: OpenCode installieren': 'Zum Handbuch: OpenCode installieren',
      'Neu prüfen': 'Neu prüfen',
      'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.': 'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.',
      'Diese OpenCode-Version ist neuer als die getestete. Vibe nutzt das nächstpassende Profil.': 'Diese OpenCode-Version ist neuer als die getestete. Vibe nutzt das nächstpassende Profil.',
      'Weiter': 'Weiter',
      'Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.': 'Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.',
      'Noch kein Modellanbieter verbunden.': 'Noch kein Modellanbieter verbunden.',
      'OpenCode Zen (enthält kostenlose Modelle)': 'OpenCode Zen (enthält kostenlose Modelle)',
      'Eigener Anbieter (API-Schlüssel)': 'Eigener Anbieter (API-Schlüssel)',
      'Weitere Anbieter erscheinen hier, sobald OpenCode sie kennt.': 'Weitere Anbieter erscheinen hier, sobald OpenCode sie kennt.',
      'Verbunden': 'Verbunden',
      'API-Schlüssel': 'API-Schlüssel',
      'Speichern': 'Speichern',
      'Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.': 'Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.',
      'Ich habe noch keinen Schlüssel': 'Ich habe noch keinen Schlüssel',
      'Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein. OpenCode Zen enthält kostenlose Modelle.': 'Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein. OpenCode Zen enthält kostenlose Modelle.',
      'OpenCode Zen öffnen': 'OpenCode Zen öffnen',
      'Vorhandene Schlüssel': 'Vorhandene Schlüssel',
      'Auswählen': 'Auswählen',
      'Ausgewählt': 'Ausgewählt',
      'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.': 'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.',
      'Zum Handbuch: Schlüsseltresor': 'Zum Handbuch: Schlüsseltresor',
      'Bei aktivierter Sandbox kann ein abgelaufenes Anmelde-Token nicht erneuert werden. Ein API-Schlüssel ist dafür robuster.': 'Bei aktivierter Sandbox kann ein abgelaufenes Anmelde-Token nicht erneuert werden. Ein API-Schlüssel ist dafür robuster.',
      'Wähle ein Modell.': 'Wähle ein Modell.',
      'Keine Modelle gefunden.': 'Keine Modelle gefunden.',
      'Modell wählen': 'Modell wählen',
      'Nutzbar': 'Nutzbar',
      'Anbieter': 'Anbieter',
      'Verfügbarkeit': 'Verfügbarkeit',
      'Preis': 'Preis',
      'Datenbedingungen': 'Datenbedingungen',
      'Kostenlose Angebote können sich ändern und andere Datenbedingungen haben.': 'Kostenlose Angebote können sich ändern und andere Datenbedingungen haben.',
      'Anmeldung prüfen': 'Anmeldung prüfen',
      'Testanfrage senden': 'Testanfrage senden',
      'Testanfrage senden?': 'Testanfrage senden?',
      'Diese Anfrage geht an {{provider}} und kann Kosten verursachen.': 'Diese Anfrage geht an {{provider}} und kann Kosten verursachen.',
      'Der Preis ist unbekannt. Die Anfrage kann kostenpflichtig sein.': 'Der Preis ist unbekannt. Die Anfrage kann kostenpflichtig sein.',
      'Zustimmen und senden': 'Zustimmen und senden',
      'Anmeldung bestätigt.': 'Anmeldung bestätigt.',
      'Keine Anmeldung gefunden.': 'Keine Anmeldung gefunden.',
      'Anbieter: {{providers}}': 'Anbieter: {{providers}}',
      'Unbekannter Fehler.': 'Unbekannter Fehler.',
      'Installation abgeschlossen.': 'Installation abgeschlossen.',
      'Die Aktion ist fehlgeschlagen: {{message}}': 'Die Aktion ist fehlgeschlagen: {{message}}',
      'Die Aktion ist fehlgeschlagen.': 'Die Aktion ist fehlgeschlagen.',
      'Modell gespeichert.': 'Modell gespeichert.',
      'Schlüssel gespeichert.': 'Schlüssel gespeichert.',
      'Schlüssel ausgewählt.': 'Schlüssel ausgewählt.',
      'Unbekannter Anbieter.': 'Unbekannter Anbieter.',
      'Der API-Schlüssel darf nicht leer sein.': 'Der API-Schlüssel darf nicht leer sein.',
      'Kein Tresorschlüssel verfügbar.': 'Kein Tresorschlüssel verfügbar.',
      'unbekannt': 'unbekannt',
      'Anbieter ist nicht verbunden.': 'Anbieter ist nicht verbunden.',
      'Modell ist nicht mehr verfügbar.': 'Modell ist nicht mehr verfügbar.',
      'Modell ist nicht verfügbar.': 'Modell ist nicht verfügbar.',
      'Nicht nutzbar.': 'Nicht nutzbar.',
      'Testanfrage erfolgreich.': 'Testanfrage erfolgreich.',
      'Anmeldung fehlgeschlagen.': 'Anmeldung fehlgeschlagen.',
      'Das Modell ist nicht verfügbar.': 'Das Modell ist nicht verfügbar.',
      'Zeitüberschreitung.': 'Zeitüberschreitung.',
      'Netzwerkfehler.': 'Netzwerkfehler.',
      'Zustimmung erforderlich.': 'Zustimmung erforderlich.',
      'npm ist nicht installiert.': 'npm ist nicht installiert.',
      'Ungültiges Modell.': 'Ungültiges Modell.',
      'Das Modell ist nicht nutzbar.': 'Das Modell ist nicht nutzbar.',
      'Kein Modell gewählt.': 'Kein Modell gewählt.',
      'Unbekannter Schlüssel.': 'Unbekannter Schlüssel.',
      'Unbekannter Harness im Einrichtungsschritt.': 'Unbekannter Harness im Einrichtungsschritt.',
      'Pflicht': 'Pflicht',
      'Optional': 'Optional',
      'Alles bereit': 'Alles bereit',
      '1 Punkt braucht Aufmerksamkeit': '1 Punkt braucht Aufmerksamkeit',
      '{{n}} Punkte brauchen Aufmerksamkeit': '{{n}} Punkte brauchen Aufmerksamkeit',
      'Erneut prüfen': 'Erneut prüfen',
      'Kopieren': 'Kopieren',
      'Befehl kopiert.': 'Befehl kopiert.',
      'Führe diesen Befehl im Terminal aus und prüfe danach erneut.': 'Führe diesen Befehl im Terminal aus und prüfe danach erneut.',
      'Installiere das fehlende Systempaket mit dem Befehl für deine Distribution.': 'Installiere das fehlende Systempaket mit dem Befehl für deine Distribution.',
      'OpenCode in Schritt 2 einrichten': 'OpenCode in Schritt 2 einrichten',
      'Lade Systemcheck …': 'Lade Systemcheck …',
      'Systemcheck konnte nicht geladen werden.': 'Systemcheck konnte nicht geladen werden.',
      'Lade Sicherheitsstatus …': 'Lade Sicherheitsstatus …',
      'Lade Sandbox-Zustand …': 'Lade Sandbox-Zustand …',
      'Sandbox-Zustand konnte nicht geladen werden.': 'Sandbox-Zustand konnte nicht geladen werden.',
      'Projekt': 'Projekt',
      'Projekt auswählen': 'Projekt auswählen',
      'Sandbox ist für dieses Projekt eingeschaltet.': 'Sandbox ist für dieses Projekt eingeschaltet.',
      'Sandbox ist für dieses Projekt ausgeschaltet.': 'Sandbox ist für dieses Projekt ausgeschaltet.',
      'Prüfen': 'Prüfen',
      'Einschalten': 'Einschalten',
      'Ausschalten': 'Ausschalten',
      'Auf diesem System ist keine Sandbox verfügbar.': 'Auf diesem System ist keine Sandbox verfügbar.',
      'Nutze Docker, Podman oder WSL.': 'Nutze Docker, Podman oder WSL.',
      'Sandbox (bubblewrap) installieren': 'Sandbox (bubblewrap) installieren',
      'Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.': 'Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.',
      'Erkannte Distribution: {{distro}}': 'Erkannte Distribution: {{distro}}',
      'Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.': 'Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.',
      'Zustimmung gespeichert am {{date}}': 'Zustimmung gespeichert am {{date}}',
      'Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.': 'Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.'
    }
  });
}
