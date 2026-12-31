/* ON-1 — Erststart-Assistent: sechs Schritte von der Installation bis zum
   Abschluss; der letzte Schritt bündelt die optionalen nächsten Schritte.
   Die Ansicht berechnet beim Öffnen den tatsächlichen
   Zustand neu (POST /api/setup {"action":"sync"}) und wiederholt das, sobald
   der Browser-Tab wieder sichtbar wird. Gespeichert wird nur serverseitig;
   die Oberfläche hält keinen eigenen Fortschritt.
   ON-2 — Der Schritt „OpenCode“ hat ein eigenes Panel: Installation, Zugang
   über den verschlüsselten Tresor, Modellwahl und Verbindungstest. Die
   Zugangsdaten verlassen das maskierte Eingabefeld nur im POST-Body. */
'use strict';

var NV_SETUP_STEPS = ['systemcheck', 'opencode', 'vibe_agent', 'security',
  'workspace', 'finish'];

var NV_SETUP_STEP_NAMES = {
  systemcheck: 'Systemcheck',
  opencode: 'OpenCode',
  vibe_agent: 'Vibe-Agent',
  security: 'Sicherheit (Sandbox)',
  workspace: 'Entwicklungsordner',
  finish: 'Fertig'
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
  systemcheck_missing: 'Fehlende Prüfungen: {{tools}}.',
  systemcheck_restart: 'Fehlende Prüfungen: {{tools}}. Eine frische Neuprüfung war nicht möglich; starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.',
  opencode_unknown_version: 'OpenCode ist installiert; die Version ist unbekannt.',
  opencode_access_missing: 'OpenCode ist installiert, aber noch kein Modellanbieter verbunden.',
  opencode_missing: 'OpenCode ist nicht installiert.',
  opencode_error: 'OpenCode konnte nicht geprüft werden: {{message}}',
  vibe_agent_ready: 'Der Vibe-Agent ist eingerichtet.',
  vibe_agent_missing: 'Noch kein Vibe-Agent eingerichtet.',
  vibe_agent_model_missing: 'Dem Vibe-Agenten fehlt noch ein Modell.',
  security_ok: 'Die Sandbox (bubblewrap) ist verfügbar.',
  security_missing: 'Die Sandbox (bubblewrap) ist nicht installiert.',
  security_off: 'Die Sandbox ist ausgeschaltet.',
  security_no_project: 'Noch kein Projekt vorhanden.',
  security_no_sandbox: 'Auf diesem System ist keine Sandbox verfügbar.',
  security_unavailable_acknowledged: 'Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.',
  security_acknowledged: 'Agenten laufen ohne Sandbox; die Zustimmung ist gespeichert.',
  workspace_ok: 'Ein Entwicklungsordner ist eingebunden.',
  workspace_missing: 'Noch kein zusätzlicher Entwicklungsordner eingebunden.',
  project_ok: '{{count}} Projekt(e) gefunden.',
  project_missing: 'Noch kein Projekt vorhanden.',
  package_ok: 'Mindestens ein Arbeitspaket ist vorhanden.',
  package_missing: 'Noch kein Arbeitspaket gestartet.',
  finish_ready: 'Die Pflichtschritte sind erledigt. Die nächsten Schritte sind optional.'
};

var NV_SETUP_CODE_HINTS = {
  systemcheck_missing: 'Installiere die fehlenden Werkzeuge und prüfe erneut.',
  systemcheck_restart: 'Starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.',
  opencode_access_missing: 'Verbinde im OpenCode-Schritt einen Anbieter oder wähle ein nutzbares Free-Modell.',
  opencode_missing: 'Installiere OpenCode und prüfe diesen Schritt erneut.',
  opencode_error: 'OpenCode konnte nicht geprüft werden.',
  vibe_agent_model_missing: 'Wähle im Vibe-Agent-Schritt ein Modell.',
  vibe_agent_missing: 'Lege im Vibe-Agent-Schritt den zentralen Agenten an.',
  security_missing: 'Installiere bubblewrap, damit Agenten in der Sandbox laufen.',
  security_off: 'Schalte die Sandbox ein oder bestätige den Betrieb ohne Sandbox.',
  security_no_project: 'Lege ein Projekt an und schalte die Sandbox ein.',
  security_no_sandbox: 'Die Sandbox braucht das Paket bubblewrap und Adminrechte (sudo). Lass bubblewrap von einer Administratorin, einem Administrator oder eurer IT installieren oder bestätige den Betrieb ohne Sandbox.',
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
  version_assumed: 'OpenCode meldet eine nur angenommene Version. Vibe nutzt sie mit Hinweis; Weiter bleibt erlaubt.',
  only_opencode: 'Aktuell unterstützt Vibe nur OpenCode.',
  provider_unchecked: 'Mindestens ein verbundener Anbieter wurde noch nicht geprüft. Ob ein Modell wirklich antwortet, ist noch nicht sicher.'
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
  subscription_expired: 'Mitgliedschaft abgelaufen.',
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
  vault_key_error: 'Der Tresorschlüssel konnte nicht angelegt werden.',
  unknown_key: 'Unbekannter Schlüssel.',
  invalid_model: 'Ungültiges Modell.',
  model_not_usable: 'Das Modell ist nicht nutzbar.',
  model_missing: 'Kein Modell gewählt.',
  not_connected: 'Anbieter ist nicht verbunden.',
  harness_error: 'Der aktive Harness ist ungültig.'
};

var NV_OPENCODE_HANDBOOK = 'https://github.com/The-Vibe-Corp/Vibe/blob/main/docs/handbuch.md';

/* GH-496: Obergrenze für den check_key-POST, damit die Oberfläche nicht
   dauerhaft im Prüfzustand hängen bleibt. */
var NV_OPENCODE_KEY_CHECK_TIMEOUT_MS = 90000;

/* GH-335: Anbieterbezogene Erstschritte der geführten Einrichtung. Weitere
   Anbieter nutzen den allgemeinen Schritt; Katalogname, Dokumentation und
   dieser Eintrag machen die Anleitung anbieterbezogen. */
var NV_OPENCODE_SETUP_FIRST_STEPS = {
  opencode: 'Öffne die OpenCode-Konsole und lege dort ein Konto an.',
  openai: 'Öffne die OpenAI Platform und lege dort ein Konto an.',
  anthropic: 'Öffne die Anthropic Console und lege dort ein Konto an.',
  google: 'Öffne Google AI Studio und lege dort ein Konto an.',
  openrouter: 'Öffne OpenRouter und lege dort ein Konto an.'
};
var NV_OPENCODE_SETUP_FIRST_STEP_DEFAULT =
  'Öffne die Dokumentation von {{provider}} und lege dort ein Konto an.';
var NV_OPENCODE_SETUP_STEP_OAUTH =
  '{{provider}} ist bereits über OpenCode angemeldet. Ein eigener API-Schlüssel ist optional, aber robuster.';
var NV_OPENCODE_SETUP_STEP_KEYS = [
  'Erzeuge im Anbieterkonto einen API-Schlüssel für Vibe.',
  'Trage den Schlüssel unten ein und speichere ihn im verschlüsselten Tresor.'
];

/* GH-339: editierbarer Standardtext; der Server schreibt denselben Gedanken,
   wenn ein Skript einen leeren Prompt sendet. */
var NV_VIBE_AGENT_DEFAULT_PROMPT =
  'Du bist der zentrale Vibe-Agent. Du planst Aufgaben, koordinierst Subagenten und prüfst Ergebnisse, bevor du sie meldest.';

/* GH-297: Übergangskarten. Titel, Schritte und Erklärungen kommen aus
   ``GET /api/guides`` (Datenpakete je Sprache); hier stehen nur Gerüsttexte,
   das Prüfintervall und die stabilen Fehlercodes der Fortschritts-API. */
var NV_GUIDE_POLL_MS = 5000;

var NV_GUIDE_ERRORS = {
  unknown_guide: 'Unbekannte Anleitung.',
  unknown_action: 'Unbekannte Aktion.',
  progress_conflict: 'Der Fortschritt wurde anderswo geändert. Lade die Seite neu.'
};

/* Genau ein Prüftimer für die aktuell sichtbare Übergangskarte. */
var NV_SETUP_GUIDE_TIMER = null;

function nvSetupGuideTimerClear() {
  if (NV_SETUP_GUIDE_TIMER !== null) {
    clearTimeout(NV_SETUP_GUIDE_TIMER);
    NV_SETUP_GUIDE_TIMER = null;
  }
}

/* Ein Routenwechsel verlässt die Karte; der nächste Assistenten-Render
   plant bei Bedarf neu. */
window.addEventListener('hashchange', function () {
  nvSetupGuideTimerClear();
});

/* GH-291/GH-311: Doctor-Zeilen werden über ihren stabilen Schlüssel erkannt
   (Gruppierung, OpenCode-Link). Bekannte Schlüssel werden im englischen Modus
   über die Tabelle übersetzt; im deutschen Modus bleibt der lokalisierte
   Backend-Anzeigetext erhalten. Beide Tabellen decken dieselben Schlüssel mit
   identischen Platzhaltern ab. */
var NV_DOCTOR_LABELS_DE = {git: 'git',
  workspace_writable: 'VIBE-Ordner beschreibbar ({{path}})',
  tmux: 'tmux',
  python3: 'python3',
  curl: 'curl',
  flock: 'flock',
  cryptography: 'Python-Paket cryptography (GitHub-Token-Verschlüsselung)',
  port: 'Dashboard-Port {{port}}',
  harness_selection: 'Harness-Auswahl',
  harness: '{{binary}} installiert',
  opencode_version: 'opencode-Version {{version}}',
  vibe_agent: 'Vibe-Agent eingerichtet',
  models_catalog: 'Modellkatalog',
  models_findings: 'Modellkatalog-Warnungen',
  disk_workspace: 'Freier Platz im Arbeitsordner',
  disk_home: 'Freier Platz im Benutzerordner'
};

var NV_DOCTOR_LABELS_EN = {git: 'git',
  workspace_writable: 'VIBE folder writable ({{path}})',
  tmux: 'tmux',
  python3: 'python3',
  curl: 'curl',
  flock: 'flock',
  cryptography: 'Python package cryptography (GitHub token encryption)',
  port: 'Dashboard port {{port}}',
  harness_selection: 'Harness selection',
  harness: '{{binary}} installed',
  opencode_version: 'opencode version {{version}}',
  vibe_agent: 'Vibe agent configured',
  models_catalog: 'Model catalog',
  models_findings: 'Model catalog warnings',
  disk_workspace: 'Free space in the workspace',
  disk_home: 'Free space in the home folder'
};

/* GH-292: stabile Fehlercodes der Entwicklungsordner-Aktionen. Die Texte
   werden über den Code gewählt, nie über den gelieferten Anzeigetext; ohne
   passenden Code bleibt die Servermeldung über ``bt`` sichtbar. */
var NV_WORKSPACE_ERRORS = {
  path_required: 'Pfad fehlt.',
  path_too_broad: 'Der Pfad {{path}} ist zu allgemein. Ein Entwicklungsordner enthält Ihre Projektordner als Unterordner; Systemordner und das Benutzerverzeichnis selbst sind zu breit. Beispiel: {{example}}',
  path_not_found: 'Der Ordner existiert nicht: {{path}}',
  workspace_not_removable: 'Der Standardordner kann nicht entfernt werden.'
};

/* GH-338: Die vier effektiven Pfade des Setups mit dem deutschen
   Quellschlüssel ihrer Beschriftung. Die Werte selbst kommen unverändert aus
   ``GET /api/paths``. */
var NV_WORKSPACE_SETUP_PATHS = [
  {role: 'workspace', label: 'Arbeitsbereich'},
  {role: 'install', label: 'Installationsort'},
  {role: 'runtime', label: 'Logverzeichnis'},
  {role: 'data', label: 'Datenablage'}
];

/* GH-316: Fehlercodes des Dateisystem-Browsers (``/api/fs``). */
var NV_FS_ERRORS = {
  path_required: 'Pfad fehlt.',
  path_too_broad: 'Der Pfad {{path}} ist zu allgemein. Ein Entwicklungsordner enthält Ihre Projektordner als Unterordner; Systemordner und das Benutzerverzeichnis selbst sind zu breit. Beispiel: {{example}}',
  path_not_found: 'Der Ordner existiert nicht: {{path}}',
  path_not_directory: 'Der Pfad ist kein Ordner: {{path}}',
  mkdir_failed: 'Der Ordner konnte nicht angelegt werden: {{path}}'
};

var NV_PROJECT_ERRORS = {
  name_required: 'Name fehlt.',
  name_invalid: 'Nur a–z, 0–9 und - erlaubt.',
  type_unknown: 'Unbekannter Projekttyp.',
  project_exists: 'Ein Projekt mit diesem Namen gibt es bereits.',
  path_not_found: 'Der Ordner existiert nicht: {{path}}',
  path_not_directory: 'Der Pfad ist kein Ordner: {{path}}',
  folder_not_root: 'Der Ordner ist kein eingetragener Entwicklungsordner.'
};

/* GH-292: ein Satz je Projekttyp. Unbekannte Servertypen (z. B. rebuild)
   bekommen den neutralen Rückfalltext. openwrt wird nur angeboten, wenn der
   Server den Typ in ``/api/types`` führt. */
var NV_PROJECT_TYPE_DESCRIPTIONS = {
  generic: 'Ein allgemeines Projekt ohne besondere Vorgaben.',
  web: 'Eine Web-Oberfläche mit einem Server und statischen Dateien.',
  android: 'Eine Android-App mit Gradle-Build und einem Testgerät.',
  docker: 'Eine Anwendung im Container mit einem Dockerfile.',
  openwrt: 'Eine OpenWrt-Firmware oder ein Router-Paket für eingebettete Geräte.'
};

/* GH-292: Vorlagen für das erste Arbeitspaket. Die Texte sind deutsche
   Quellschlüssel und werden beim Einsetzen in die aktuelle UI-Sprache
   übersetzt; gespeichert wird danach exakt der Inhalt der Felder. */
var NV_PACKAGE_TEMPLATES = {
  generic: {
    title: 'Erste Schritte im Projekt',
    goal: 'Das Projekt startet mit einem kleinen, sichtbaren Ergebnis.',
    criteria: [
      'Die wichtigsten Befehle sind in der README beschrieben.',
      'Die Prüfungen laufen ohne Fehler.',
      'Die Änderung ist im Repository sichtbar.'
    ]
  },
  web: {
    title: 'Startseite prüfen',
    goal: 'Die Web-Oberfläche lädt zuverlässig und zeigt auf kleinen und großen Bildschirmen alle Inhalte.',
    criteria: [
      'Die Startseite lädt ohne Serverfehler.',
      'Die Seite ist bei 390 Pixel Breite ohne horizontales Scrollen nutzbar.',
      'Die wichtigsten Bedienelemente sind per Tastatur erreichbar.'
    ]
  },
  android: {
    title: 'App-Start prüfen',
    goal: 'Die Android-App startet auf einem Testgerät, und die erste Ansicht lädt ohne Absturz.',
    criteria: [
      'Der Startbildschirm erscheint nach dem Start.',
      'Die App stürzt beim Wechsel der Ansicht nicht ab.',
      'Der Build läuft ohne Fehler.'
    ]
  },
  docker: {
    title: 'Container-Start prüfen',
    goal: 'Der Container baut und startet, und die Anwendung antwortet auf die erste Anfrage.',
    criteria: [
      'Das Image baut ohne Fehler.',
      'Der Container startet und bleibt aktiv.',
      'Die Anwendung antwortet auf die Prüfanfrage.'
    ]
  },
  openwrt: {
    title: 'Gerät nach dem Update prüfen',
    goal: 'Die Firmware startet auf dem Testgerät, und die Netzwerkverbindung steht.',
    criteria: [
      'Das Gerät startet nach dem Update ohne Fehlermeldung.',
      'Die Netzwerkverbindung ist erreichbar.',
      'Die wichtigsten Einstellungen bleiben erhalten.'
    ]
  }
};

/* Genau eine aktive Assistenten-Ansicht darf auf visibilitychange reagieren. */
var NV_SETUP_ACTIVE = null;

/* GH-341: Die Formulare im Abschlussschritt behalten ihre Eingaben über einen
   Sprachwechsel hinweg; der Wechsel rendert die Ansicht neu. Die Werte leben
   deshalb im Modul statt in der Ansichtsinstanz. */
var projectNameDraft = '';
var projectTypeDraft = '';
var projectNameTouched = false;
var projectError = '';
var packageDraft = {title: '', goal: '', criteria: ''};
var packageErrors = {title: '', goal: '', criteria: ''};
var packageServerError = '';
var packageResult = null;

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

function nvDoctorSummary(failed, hasOptionalFailure) {
  if (failed) {
    if (failed === 1) return tr('1 Punkt braucht Aufmerksamkeit');
    return tr('{{n}} Punkte brauchen Aufmerksamkeit', {n: failed});
  }
  if (hasOptionalFailure) return tr('Alles Wichtige ist bereit');
  return tr('Alles bereit');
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
  var isOptionalFailure = !ok && group === 'optional';
  var head = el('div', {class: 'nv-systemcheck-row-head'},
    el('span', {class: 'nv-systemcheck-mark', 'aria-hidden': 'true'},
      ok ? '\u2713' : (isOptionalFailure ? 'i' : '!')),
    el('span', {class: 'nv-systemcheck-label'}, nvDoctorLabel(row)));
  if (isOptionalFailure) {
    head.append(el('span', {class: 'nv-systemcheck-optional-tag'}, tr('Hinweis')));
  }
  var nodes = [head];
  if (!ok) {
    var hint = String((row && row.hint) || '').trim();
    if (hint) nodes.push(el('p', {class: 'nv-systemcheck-hint'}, bt(hint)));
    var link = nvDoctorStepLink(row);
    if (link) nodes.push(link);
    var command = String((row && (row.remediation || row.command || row.fix)) || '').trim();
    if (command) {
      var rowCategory = String((row && row.category) || '').toLowerCase();
      var userLocal = rowCategory === 'user'
        || /--user\b|--prefix\b/.test(command)
        || (/(^|\s)(pip|pip3|npm)(\s|$)/.test(command)
          && !/(^|\s)sudo(\s|$)/.test(command));
      var heading = userLocal
        ? tr('Benutzerlokal installieren (ohne Administratorrechte)')
        : tr('Systempaket installieren');
      var guide = el('div', {class: 'nv-opencode-guide nv-systemcheck-fix',
        'data-nv-doctor-fix': key},
        el('p', {class: 'nv-opencode-guide-title'}, heading),
        el('p', {}, group === 'required'
          ? tr('Führe diesen Befehl im Terminal aus und prüfe danach erneut.')
          : tr('Installiere das fehlende Werkzeug mit dem Befehl für deine Umgebung.')),
        nvCommandBlock(command));
      nodes.push(guide);
    }
  }
  return el('div', {class: 'nv-systemcheck-row'
    + (isOptionalFailure ? ' nv-systemcheck-hint-row' : ''), 'data-nv-doctor-row': '',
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
  var sudo = platform.sudo != null ? !!platform.sudo
    : (source.sudo != null ? !!source.sudo : true);
  return {
    state: state,
    available: state === 'linux_bwrap',
    distro: String(platform.distro || source.distro || ''),
    command: String(command || ''),
    sudo: sudo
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

/* GH-337: abgeleitete Zusammenfassung. Der Server liefert sandbox_all; ältere
   Antworten werden aus den vorbereiteten Nicht-Demo-Projekten berechnet. */
function nvSecuritySandboxAll(data) {
  var raw = data && data.sandbox_all && typeof data.sandbox_all === 'object'
    ? data.sandbox_all : null;
  if (raw) {
    return {
      enabled: !!raw.enabled,
      total: Number(raw.total) || 0,
      on: Number(raw.on) || 0
    };
  }
  var platform = nvSecurityPlatform(data);
  var eligible = nvSecurityProjects(data).filter(function (project) {
    return !!project && project.prepared !== false && !project.demo;
  });
  var on = 0;
  eligible.forEach(function (project) {
    if (nvSandboxEnabled(project)) on += 1;
  });
  return {
    enabled: !!(platform.available && eligible.length > 0
      && on === eligible.length),
    total: eligible.length,
    on: on
  };
}

function nvSecurityConsentRequired(data) {
  if (data && typeof data.consent_required === 'boolean') return data.consent_required;
  var platform = nvSecurityPlatform(data);
  var summary = nvSecuritySandboxAll(data);
  return !(platform.available
    && (summary.total === 0 || summary.on === summary.total));
}

function nvSecurityView(answer) {
  if (!answer || typeof answer !== 'object') return null;
  if (answer.platform && Array.isArray(answer.projects)) return answer;
  if (answer.state && answer.state.platform && Array.isArray(answer.state.projects)) {
    return answer.state;
  }
  return null;
}

/* GH-292: Fehlerantworten defensiv lesen. Die stabile Kennung kann am
   geworfenen Fehler, im Antwortkörper oder im ``error``-Objekt stehen; der
   Text bleibt nur der Rückfall. */
function nvSetupErrorInfo(answer, error) {
  var payload = answer && typeof answer === 'object' ? answer : {};
  var detail = payload.error && typeof payload.error === 'object'
    ? payload.error : {};
  var thrown = error && typeof error === 'object' ? error : {};
  return {
    code: String(thrown.code || detail.code || payload.code || ''),
    message: String(thrown.message || detail.message || payload.message
      || (typeof payload.error === 'string' ? payload.error : '')
      || (typeof error === 'string' ? error : '')),
    params: Object.assign({}, thrown.params || {}, detail.params || {},
      payload.params || {})
  };
}

function nvSetupErrorMessage(answer, error, codes, fallbackParams) {
  var info = nvSetupErrorInfo(answer, error);
  var params = Object.assign({example: nvSetupExamplePath()},
    fallbackParams || {}, info.params || {});
  if (info.code && codes && codes[info.code]) {
    return tr(codes[info.code], params);
  }
  if (info.message) return bt(info.message);
  return tr('Die Aktion ist fehlgeschlagen.');
}

/* Pfade werden nie übersetzt; nur der Betriebssystem-Zweig ändert den Wert. */
function nvSetupExamplePath() {
  var agent = String((typeof navigator !== 'undefined' && navigator.userAgent)
    || '');
  if (/windows/i.test(agent)) return 'C:\\Users\\user\\Entwicklung';
  if (/mac os x|macintosh/i.test(agent)) return '/Users/user/Entwicklung';
  return '/home/user/Entwicklung';
}

function nvSetupTypeName(item) {
  if (typeof item === 'string') return item;
  if (!item || typeof item !== 'object') return '';
  return String(item.type || item.name || '');
}

function nvSetupTypeDescription(type) {
  var value = String(type || '');
  if (NV_PROJECT_TYPE_DESCRIPTIONS[value]) {
    return tr(NV_PROJECT_TYPE_DESCRIPTIONS[value]);
  }
  return tr('Ein Projekt vom Typ {{type}}.', {type: value || 'generic'});
}

function nvSetupPackageTemplate(type) {
  var value = String(type || '');
  var template = NV_PACKAGE_TEMPLATES[value] || NV_PACKAGE_TEMPLATES.generic;
  return {
    title: String(tr(template.title)),
    goal: String(tr(template.goal)),
    criteria: template.criteria.map(function (line) {
      return String(tr(line));
    }).join('\n')
  };
}

/* Gemeinsame Text-Helfer für die Startseite (nova-home.js lädt früher, ruft
   sie aber erst nach dem Boot auf). */
NV.setup = {
  stepIds: function () { return NV_SETUP_STEPS.slice(); },
  stepLabel: nvSetupStepName,
  stateLabel: nvSetupStateLabel,
  progress: nvSetupProgress
};

/* ---------- GH-341: geführte Tutorials der vier Abschlussoptionen -------- */
var NV_TUTORIAL_TOPICS = {
  project: {
    label: 'Erstes Projekt',
    stations: [
      {route: '#/home', target: '[data-nv-new-project]',
        title: 'Neues Projekt',
        text: 'Auf der Startseite legst du ein Projekt im Standardordner an. Name und Typ genügen für den Anfang.'},
      {route: '#/home', target: '[data-nv-new-project] input[data-nv-field="name"]',
        title: 'Projektname',
        text: 'Der Name wird schon beim Tippen geprüft: Erlaubt sind a–z, 0–9 und -.'},
      {route: '#/home', target: '[data-nv-new-project]',
        title: 'Projekt anlegen',
        text: 'Nach dem Anlegen öffnet sich die Projektansicht. Dort findest du Arbeitspakete, Ausgabe und Einstellungen.'}
    ]
  },
  package: {
    label: 'Erstes Arbeitspaket',
    stations: [
      {route: 'work', target: '[data-nv-work-view]',
        title: 'Ticketbrett',
        text: 'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung.'},
      {route: 'work', target: "[data-nv-action='new-package']",
        title: 'Neues Arbeitspaket',
        text: 'Mit „Neues Arbeitspaket“ legst du eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien an.'},
      {route: 'work', target: '[data-nv-work-view]',
        title: 'Nächster Schritt',
        text: 'Sobald ein Paket bereit ist, kann ein Agent es im Run bearbeiten.'}
    ]
  },
  agents: {
    label: 'Erste Agenten',
    stations: [
      {route: '#/agents', target: '[data-nv-agent-list]',
        title: 'Agentenliste',
        text: 'Hier siehst du die Agenten, die Vibe für Projekte und Teams einsetzen kann.'},
      {route: '#/agents', target: "[data-nv-action='agent-new']",
        title: 'Neuer Agent',
        text: 'Mit „Neuer Agent“ legst du einen Agenten mit Rolle und Anweisungen an.'}
    ]
  },
  team: {
    label: 'Erstes Team',
    stations: [
      {route: '#/teams', target: '[data-nv-teams-view]',
        title: 'Teams',
        text: 'Teams bündeln mehrere Agenten für ein Projekt.'},
      {route: '#/teams', target: "[data-nv-action='team-new']",
        title: 'Neues Team',
        text: 'Mit „Neues Team“ stellst du eine Gruppe von Agenten zusammen.'}
    ]
  }
};

var NV_TUTORIAL_ACTIVE = null;

function nvTutorialVisible(node) {
  return !!(node && (node.offsetWidth || node.offsetHeight
    || (node.getClientRects && node.getClientRects().length)));
}

function nvTutorialClearFocus() {
  if (!NV_TUTORIAL_ACTIVE || !NV_TUTORIAL_ACTIVE.focused) return;
  var node = NV_TUTORIAL_ACTIVE.focused;
  node.classList.remove('nv-tutorial-focus');
  NV_TUTORIAL_ACTIVE.focused = null;
}

function nvTutorialRoute(topic, station, project) {
  if (station.route !== 'work') return station.route;
  return '#/project/' + encodeURIComponent(project || '') + '/work';
}

function nvTutorialHighlight(selector, sequence, done) {
  var active = NV_TUTORIAL_ACTIVE;
  if (!active || active.sequence !== sequence) return;
  var deadline = Date.now() + 15000;
  var tick = function () {
    if (!NV_TUTORIAL_ACTIVE || NV_TUTORIAL_ACTIVE !== active
        || active.sequence !== sequence) return;
    var node = document.querySelector(selector);
    if (nvTutorialVisible(node)) {
      nvTutorialClearFocus();
      active.focused = node;
      node.classList.add('nv-tutorial-focus');
      if (node.scrollIntoView) {
        try { node.scrollIntoView({block: 'center'}); }
        catch (error) { node.scrollIntoView(); }
      }
      if (done) done();
      return;
    }
    if (Date.now() >= deadline) {
      if (done) done();
      return;
    }
    setTimeout(tick, 60);
  };
  tick();
}

function nvTutorialReveal() {
  var active = NV_TUTORIAL_ACTIVE;
  if (!active) return;
  var def = NV_TUTORIAL_TOPICS[active.topic];
  if (!def) return;
  var station = def.stations[active.index] || def.stations[0];
  active.sequence += 1;
  var sequence = active.sequence;
  nvTutorialClearFocus();
  setTx(active.progress, tr('Station {{n}} von {{total}}',
    {n: active.index + 1, total: def.stations.length}));
  setTx(active.title, tr(station.title));
  setTx(active.text, tr(station.text));
  setTx(active.topicNode, tr(def.label));
  active.topicNode.setAttribute('data-topic', active.topic);
  active.next.disabled = active.index >= def.stations.length - 1;
  var route = nvTutorialRoute(active.topic, station, active.project);
  if (location.hash !== route) NV.navigate(route);
  nvTutorialHighlight(station.target, sequence);
}

function nvTutorialClose() {
  var active = NV_TUTORIAL_ACTIVE;
  if (!active) return;
  nvTutorialClearFocus();
  NV_TUTORIAL_ACTIVE = null;
  if (active.root && active.root.parentNode) {
    active.root.parentNode.removeChild(active.root);
  }
}

function nvTutorialStart(topic, options) {
  var def = NV_TUTORIAL_TOPICS[topic];
  if (!def) return false;
  var project = '';
  if (options && options.project) project = String(options.project);
  if (topic === 'package') {
    /* GH-341: Das Arbeitspaket-Tutorial braucht ein echtes Projekt. Ohne
       Projekt startet es nicht und sendet keine Anfrage. */
    if (!project) return false;
  }
  nvTutorialClose();
  var topicNode = el('h3', {'data-nv-tutorial-topic': '',
    'data-topic': topic});
  var close = el('button', {class: 'nv-btn nv-ghost nv-compact',
    type: 'button', 'data-nv-tutorial-close': '',
    'aria-label': tr('Tutorial schließen'),
    title: tr('Tutorial schließen'),
    on: {click: nvTutorialClose}}, '×');
  var head = el('div', {class: 'nv-tour-head'}, topicNode, close);
  var progress = el('p', {class: 'nv-tour-progress',
    'data-nv-tutorial-progress': ''});
  var title = el('h4', {});
  var text = el('p', {});
  var body = el('div', {class: 'nv-tour-step', 'data-nv-tutorial-station': ''},
    title, text);
  var next = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-tutorial-next': '',
    on: {click: function () {
      var active = NV_TUTORIAL_ACTIVE;
      if (!active || active.index >= def.stations.length - 1) return;
      active.index += 1;
      nvTutorialReveal();
    }}}, tr('Weiter'));
  var actions = el('div', {class: 'nv-tour-actions'}, next);
  var root = el('section', {class: 'nv-tour nv-tutorial',
    'data-nv-tutorial': '', role: 'dialog',
    'aria-label': tr(def.label)},
    head, progress, body, actions);
  document.body.append(root);
  NV_TUTORIAL_ACTIVE = {
    topic: topic, index: 0, project: project, root: root,
    topicNode: topicNode, progress: progress, title: title, text: text,
    next: next, focused: null, sequence: 0
  };
  nvTutorialReveal();
  return true;
}

NV.tutorial = {start: nvTutorialStart, close: nvTutorialClose};

/* Sprachwechsel: Texte neu aufbauen und die Markierung nach dem Render erneut
   setzen; das Overlay selbst liegt in ``body`` und überlebt den Render. */
window.addEventListener('vibe:langchange', function () {
  if (!NV_TUTORIAL_ACTIVE) return;
  nvTutorialReveal();
  setTimeout(function () {
    var active = NV_TUTORIAL_ACTIVE;
    if (!active) return;
    var def = NV_TUTORIAL_TOPICS[active.topic];
    var station = def && def.stations[active.index];
    if (station) nvTutorialHighlight(station.target, active.sequence);
  }, 120);
});

NV.views.setup = function setup(context, token) {
  if (NV.stale(token)) return;
  nvSetupGuideTimerClear();
  var requested = context && context.step;
  /* GH-341: Alte Links auf die entfernten Schritte fallen sicher auf den
     Abschlussschritt zurück, statt einen unbekannten Schritt zu rendern. */
  if (requested === 'project' || requested === 'package') requested = 'finish';
  var selected = NV_SETUP_STEPS.indexOf(requested) !== -1
    ? requested : NV_SETUP_STEPS[0];
  var state = null;
  var tabs = {};
  var loading = false;
  var loadedState = false;
  var syncPending = false;
  var syncPromise = null;
  var opencode = null;
  var opencodeLoading = false;
  var opencodeLoadPromise = null;
  var opencodeError = '';
  var opencodeFeedback = null;
  var opencodeBusy = false;
  var opencodeBusyAction = '';
  /* GH-336: Nach einer schlanken Schreibantwort lädt die Oberfläche den
     Zustand selbst nach und zeigt dabei eine sichtbare Ladezeile. */
  var opencodeModelsLoading = false;
  var selectedProvider = 'opencode';
  /* GH-335: Suchtext und manuelle Anbieter-ID sind DOM-Eingaben; die Entwürfe
     halten sie über einen echten Neuaufbau des Panels hinweg. */
  var providerSearchDraft = '';
  var providerCustomDraft = '';
  /* GH-339: optionale Modellliste im OpenCode-Schritt, standardmäßig zu. */
  var opencodeModelsOpen = false;
  /* GH-339: Vibe-Agent-Schritt. ``draft`` erhält Eingaben ohne Neuaufbau. */
  var vibeAgent = null;
  var vibeAgentLoading = false;
  var vibeAgentError = '';
  var vibeAgentBusy = false;
  var vibeAgentDraft = {name: '', model: '', prompt: ''};
  var installConsentOpen = false;
  var installLocalConsentOpen = false;
  var testConsentOpen = false;
  var testConsentModel = '';
  var noKeyOpen = false;
  var keyDraft = '';
  var systemcheck = null;
  var systemcheckLoading = false;
  var systemcheckError = '';
  var systemcheckRestartRequired = false;
  var security = null;
  var securityLoading = false;
  var securityError = '';
  var securityBusy = false;
  var securityProject = '';
  /* GH-292: gemeinsame Projektliste für Run, Projekt- und Paketschritt. */
  var projects = [];
  var types = [];
  var metaLoaded = false;
  var metaLoading = false;
  var metaError = '';
  var selectedProject = '';
  /* Entwicklungsordner. */
  var roots = null;
  var rootsLoading = false;
  var rootsError = '';
  /* GH-338: effektive Pfade des Setups aus ``GET /api/paths``. Die Werte
     werden nur angezeigt, nie übersetzt oder gekürzt. */
  var setupPaths = null;
  var setupPathsLoading = false;
  var setupPathsError = '';
  var workspaceError = '';
  var workspaceBusy = false;
  var rootDraft = '';
  /* GH-316: fehlender Pfad zum Anlegen und der Dateisystem-Browser. */
  var workspaceMissingPath = '';
  var workspaceBrowserOpen = false;
  var workspaceBrowserPath = '';
  var workspaceBrowserParent = '';
  var workspaceBrowserEntries = [];
  var workspaceBrowserName = '';
  var workspaceBrowserError = '';
  var workspaceBrowserBusy = false;
  var workspaceBrowserSeq = 0;
  /* GH-316: Der Startpfad kam aus dem Eingabefeld und darf nicht still
     durch den ersten Root ersetzt werden. */
  var workspaceBrowserExplicit = false;
  /* Erstes Projekt. */
  var projectBusy = false;
  /* GH-378: gewählter Zielordner für das erste Projekt. Leer bedeutet, dass
     der effektive Standardordner (``fixed:true`` aus GET /api/roots) gilt. */
  var projectFolderDraft = '';
  /* GH-317: Der optionale Projektleitfaden gehört zum Projekt-Schritt. Er wird
     erst nach dem Anlegen geladen und unterbricht die Einrichtung nicht. */
  var projectGuide = null;
  var projectGuideBusy = false;
  var projectGuideError = '';
  /* GH-455: Schluessel des zuletzt automatisch wiederhergestellten
     Serververmerks; verhindert wiederholtes Laden bei jedem Rendern. */
  var projectGuideRestoreKey = '';
  /* Erstes Arbeitspaket. */
  var packageBusy = false;
  /* GH-297: Übergangskarten. ``guides`` hält die Serverkarten je Id; der
     Fortschritt bleibt ausschließlich serverseitig. */
  var guides = null;
  var guideBusy = false;
  var guideMountedId = '';
  var guidePollTarget = '';
  var guideRemaining = {provider: '', packages: ''};
  /* GH-373: Automatische Schlüsselprüfung genau einmal je pending-Stand. */
  var keyCheckActive = false;
  var keyCheckAttempted = '';
  var keyCheckTimer = null;
  /* GH-496: Lokaler Fehlerzustand der Schlüsselprüfung (POST-/Refresh-Fehler).
     Er überstimmt den pending-Datensatz bis zum Retry, einer neuen Prüfung,
     einem neuen Schlüssel oder einem geladenen Endzustand. */
  var keyCheckError = '';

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
    'data-nv-setup-progress': ''}, tr('Lade Einrichtung …'));
  var updating = el('p', {class: 'nv-setup-updating nv-muted',
    'data-nv-setup-updating': '', role: 'status', hidden: ''},
    tr('wird aktualisiert …'));
  var tablist = el('div', {class: 'nv-setup-steps', role: 'tablist',
    'data-nv-setup-steps': '', 'aria-label': tr('Einrichtung')});
  var panel = el('section', {class: 'nv-card nv-setup-panel', role: 'tabpanel',
    id: 'nv-setup-panel', 'data-nv-setup-panel': '', tabindex: '0',
    'aria-labelledby': 'nv-setup-tab-' + selected});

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
    title, progress, updating,
    el('p', {class: 'nv-term-hint'}, tr('Begriffshilfe: '),
      NV.termOnce('harness')),
    tablist, panel);

  function updateTabs() {
    NV_SETUP_STEPS.forEach(function (id) {
      var entry = stepEntry(id);
      var tab = tabs[id];
      tab.setAttribute('data-state', String(entry.state || 'open'));
      tab.setAttribute('aria-label',
        String(nvSetupStepName(id)) + ': ' + String(nvSetupStateLabel(entry.state)));
    });
  }

  /* ---------- GH-297: Übergangskarten ---------- */
  function guideStateOf(card) {
    var result = card && card.return_state && typeof card.return_state === 'object'
      ? card.return_state : {};
    var state = String(result.state || '');
    var code = String(result.code || '');
    /* Ein abgelehnter oder ungeprüfter Schlüssel darf die Karte nie als
       erledigt erscheinen lassen, auch wenn ein Payload fälschlich ``done``
       trägt. */
    if (state === 'done' && code !== 'provider_key_rejected'
        && code !== 'provider_key_unchecked') return 'done';
    var progress = card && card.progress && typeof card.progress === 'object'
      ? card.progress : {};
    var stored = String(progress.state || '');
    if (stored === 'waiting' || stored === 'skipped') return stored;
    if (code === 'provider_key_rejected' || state === 'blocked') return 'blocked';
    if (code === 'provider_key_unchecked') return 'open';
    if (state === 'open' || state === 'waiting') return state;
    return 'open';
  }

  function guideDateText(value) {
    var raw = String(value == null ? '' : value);
    if (!raw) return '';
    var date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(raw)
      ? raw + 'T00:00:00' : raw);
    if (isNaN(date.getTime())) return raw;
    var engine = i18n();
    var locale = engine && typeof engine.locale === 'function'
      ? engine.locale() : undefined;
    try { return date.toLocaleDateString(locale); }
    catch (error) { return date.toLocaleDateString(); }
  }

  function guideRemainingText(card) {
    var result = card && card.return_state && typeof card.return_state === 'object'
      ? card.return_state : {};
    var code = String(result.code || '');
    var params = result.params && typeof result.params === 'object'
      ? result.params : {};
    if (code === 'packages_missing') {
      var keys = Array.isArray(params.keys) ? params.keys.join(', ')
        : String(params.keys || '');
      return tr('Weiterhin fehlende Pakete: {{keys}}.', {keys: keys});
    }
    if (code === 'provider_key_missing') {
      return tr('Noch kein API-Schlüssel hinterlegt. Füge ihn oben ein.');
    }
    if (code === 'provider_harness_A') {
      return tr('OpenCode ist nicht installiert.');
    }
    if (code === 'provider_harness_B') {
      return tr('OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.');
    }
    if (code === 'provider_harness_X') {
      return tr('Der aktive Harness ist ungültig.');
    }
    if (code === 'provider_key_rejected') {
      return tr('Der API-Schlüssel wurde abgelehnt. Prüfe den Schlüssel und versuche es erneut.');
    }
    if (code === 'provider_key_unchecked') {
      return tr('Der API-Schlüssel wurde noch nicht geprüft.');
    }
    if (code === 'packages_ok' || code === 'provider_connected'
        || code === 'dashboard_terminal') return '';
    return tr('Die Prüfung ist noch nicht abgeschlossen.');
  }

  /* Leitet den verbleibenden Fehler aus dem aktuellen Rückkehrzustand ab;
     ``done`` ergibt keine Fehlerzeile mehr. */
  function guideRemainingFromCard(card) {
    var result = card && card.return_state && typeof card.return_state === 'object'
      ? card.return_state : {};
    var code = String(result.code || '');
    if (!card || (String(result.state || '') === 'done'
        && code !== 'provider_key_rejected'
        && code !== 'provider_key_unchecked')) return '';
    return guideRemainingText(card);
  }

  /* Zieht eine bereits angezeigte Fehlerzeile nach einem Neuladen nach. Vor
     der ersten Prüfung bleibt die Karte ohne Fehlerzeile. */
  function refreshGuideRemaining(id) {
    if (!id || !guideRemaining[id]) return;
    guideRemaining[id] = guideRemainingFromCard(guides && guides[id]);
  }

  /* Ein erfolgreich gespeicherter oder ausgewählter Anbieterschlüssel
     verbindet den Anbieter; die Anbieterkarte folgt dem Schritt sofort,
     noch bevor der frische Serverzustand geladen ist. */
  function markProviderGuideDone() {
    if (!guides || !guides.provider || typeof guides.provider !== 'object') {
      return;
    }
    guides.provider.return_state = {state: 'done',
      code: 'provider_connected', params: {}};
    guideRemaining.provider = '';
  }

  /* Nach einem OpenCode-Schreibvorgang, der den Schrittstatus der Karten
     ändern kann (Installation, Tresorschlüssel, Anbieterschlüssel), hängt der
     Karten-Rückkehrzustand (z. B. „Anbieter verbunden“) von diesem Status ab.
     Die Karten werden deshalb unmittelbar nachgeladen, nicht erst beim
     nächsten Poll. Read-only-Aktionen (``test_auth``, ``test_request``) und
     die Modellauswahl lösen kein Neuladen aus, damit sich die Karte nicht
     ungefragt neu aufbaut. */
  var guideRefreshActions = {
    install: true,
    install_local: true,
    add_key: true,
    create_vault_key: true,
    select_key: true
  };

  function refreshGuidesAfterOpenCodeChange() {
    loadGuides().then(function () {
      if (NV.stale(token)) return;
      if (selected === 'opencode') refreshOpenCodeGuideCard();
      else renderCurrentGuideHost();
    });
  }

  function guideActionNode(card) {
    var action = card && card.action && typeof card.action === 'object'
      ? card.action : null;
    if (!action) return null;
    var kind = String(action.kind || '');
    if (kind === 'link') {
      var url = String(action.url || '');
      if (!/^https:\/\//i.test(url)) return null;
      return el('a', {class: 'nv-btn nv-primary nv-guide-action-link',
        'data-nv-guide-action': '', href: url, target: '_blank',
        rel: 'noopener noreferrer'},
        action.label ? String(action.label) : tr('Seite öffnen'));
    }
    if (kind !== 'command') return null;
    var nodes = [];
    if (action.label) {
      nodes.push(el('p', {class: 'nv-guide-action-label'},
        String(action.label)));
    }
    var commands = Array.isArray(action.commands) ? action.commands : [];
    var categories = action.categories && typeof action.categories === 'object'
      ? action.categories : {};
    var groups = {system: [], user: []};
    commands.forEach(function (entry) {
      var record = entry && typeof entry === 'object' ? entry : {};
      var command = String(record.command || '').trim();
      var label = String(record.label || '');
      var note = String(record.note || '').trim();
      var category = String(record.category || 'system').toLowerCase();
      if (category !== 'user') category = 'system';
      var recordNodes = [];
      if (command) {
        var block = nvCommandBlock(command);
        if (block) {
          var copy = block.querySelector('[data-nv-copy]');
          if (copy) copy.setAttribute('data-nv-guide-copy', '');
          recordNodes.push(el('div', {class: 'nv-guide-command',
            'data-nv-guide-command': String(record.key || '')},
            label ? el('p', {class: 'nv-guide-command-label'}, label) : null,
            block));
        }
      } else if (record.container) {
        recordNodes.push(el('p', {class: 'nv-guide-command-note'},
          label || tr('Auf diesem System läuft die Installation im Container.')));
      }
      /* Der Hinweis je Befehl ist optional; ältere Payloads ohne ``note``
         rendern unverändert. */
      if (note) {
        recordNodes.push(el('p', {class: 'nv-guide-command-note',
          'data-nv-guide-note': ''}, note));
      }
      groups[category] = groups[category].concat(recordNodes);
    });
    ['system', 'user'].forEach(function (category) {
      if (!groups[category].length) return;
      var fallback = category === 'user'
        ? 'Benutzerlokale Werkzeuge (ohne Administratorrechte)'
        : 'Systempakete (Administratorrechte)';
      var heading = categories[category] ? String(categories[category]) : tr(fallback);
      nodes.push(el('div', {class: 'nv-guide-command-group',
        'data-nv-guide-category': category},
        el('h3', {class: 'nv-guide-command-group-title'}, heading),
        groups[category]));
    });
    if (action.privilege_note) {
      nodes.push(el('p', {class: 'nv-guide-privilege'},
        String(action.privilege_note)));
    }
    if (!nodes.length) return null;
    return el('div', {class: 'nv-guide-action', 'data-nv-guide-action': ''},
      nodes);
  }

  function guideTroubleNode(card) {
    var items = Array.isArray(card && card.troubleshooting)
      ? card.troubleshooting : [];
    if (!items.length) return null;
    return el('details', {class: 'nv-guide-trouble',
      'data-nv-guide-trouble': ''},
      el('summary', {}, tr('Wenn es hakt')),
      el('ul', {class: 'nv-guide-trouble-list'}, items.map(function (item) {
        var record = item && typeof item === 'object'
          ? item : {text: String(item == null ? '' : item)};
        return el('li', {},
          record.title ? el('strong', {}, String(record.title)) : null,
          record.title && record.text ? ' ' : null,
          record.text ? el('span', {}, String(record.text)) : null);
      })));
  }

  function guideLinksNode(card) {
    var links = Array.isArray(card && card.links) ? card.links : [];
    var usable = links.filter(function (item) {
      return item && typeof item === 'object'
        && /^https:\/\//i.test(String(item.url || ''));
    });
    if (!usable.length) return null;
    return el('ul', {class: 'nv-guide-links', 'data-nv-guide-links': ''},
      usable.map(function (item) {
        return el('li', {}, el('a', {href: String(item.url),
          target: '_blank', rel: 'noopener noreferrer'},
          String(item.label || item.url)));
      }));
  }

  /* Erledigte, wartende und übersprungene Karten zeigen nur ihren
     Zustand: die vollständige Anleitung bleibt dem offenen Schritt
     vorbehalten. */
  function guideCompactSection(id, state, titleId, titleNode, bodyNode) {
    return el('section', {class: 'nv-guide nv-guide-compact',
      'data-nv-guide': id, 'data-nv-guide-state': state,
      'aria-labelledby': titleId},
      titleNode,
      bodyNode);
  }

  function guideSection(id) {
    var card = guides && guides[id];
    if (!card || typeof card !== 'object') return null;
    var state = guideStateOf(card);
    var titleId = 'nv-guide-title-' + String(id);
    var titleNode = el('h3', {class: 'nv-guide-title', id: titleId,
      'data-nv-guide-title': ''},
      card.title ? String(card.title) : tr('Anleitung'));
    if (state === 'done') {
      var resultNode = el('p', {class: 'nv-guide-result',
        'data-nv-guide-result': ''},
        tr('Dieser Schritt ist erledigt.'));
      return guideCompactSection(id, state, titleId, titleNode,
        resultNode);
    }
    if (state === 'waiting' || state === 'skipped') {
      var waitingText = state === 'skipped'
        ? tr('Diese Anleitung ist übersprungen.')
        : tr('Wartet auf eine Aktion außerhalb von Vibe.');
      var waitingButton = el('button', {class: 'nv-btn',
        type: 'button', 'data-nv-guide-resume': '',
        on: {click: function () { guideAction(id, 'resume'); }}},
        tr('Fortsetzen'));
      var waitingNode = el('div', {class: 'nv-guide-waiting',
        'data-nv-guide-waiting': '', role: 'status'},
        el('p', {}, waitingText),
        waitingButton);
      return guideCompactSection(id, state, titleId, titleNode,
        waitingNode);
    }
    var parts = [];
    if (card.duration) {
      parts.push(el('p', {class: 'nv-guide-duration',
        'data-nv-guide-duration': ''}, String(card.duration)));
    }
    parts.push(titleNode);
    if (card.why) {
      parts.push(el('p', {class: 'nv-guide-why', 'data-nv-guide-why': ''},
        String(card.why)));
    }
    var platform = card.platform_info && typeof card.platform_info === 'object'
      ? card.platform_info : null;
    if (platform && (platform.label || platform.terminal || platform.note)) {
      var platformParts = [];
      if (platform.label) {
        platformParts.push(el('p', {class: 'nv-guide-platform-label'},
          String(platform.label)));
      }
      if (platform.terminal) {
        platformParts.push(el('p', {class: 'nv-guide-platform-terminal'},
          String(platform.terminal)));
      }
      if (platform.note) {
        platformParts.push(el('p', {class: 'nv-guide-platform-note nv-muted'},
          String(platform.note)));
      }
      parts.push(el('div', {class: 'nv-guide-platform',
        'data-nv-guide-platform': ''}, platformParts));
    }
    var steps = Array.isArray(card.steps) ? card.steps : [];
    if (steps.length) {
      parts.push(el('h4', {class: 'nv-guide-heading'}, tr('Was du tust')));
      parts.push(el('ol', {class: 'nv-guide-steps'}, steps.map(function (step) {
        var record = step && typeof step === 'object'
          ? step : {text: String(step == null ? '' : step)};
        return el('li', {class: 'nv-guide-step', 'data-nv-guide-step': ''},
          record.title ? el('span', {class: 'nv-guide-step-title'},
            String(record.title)) : null,
          record.text ? el('p', {}, String(record.text)) : null);
      })));
    }
    var action = guideActionNode(card);
    if (action) parts.push(action);
    if (card.success) {
      parts.push(el('h4', {class: 'nv-guide-heading'},
        tr('Woran du es erkennst')));
      parts.push(el('p', {class: 'nv-guide-success',
        'data-nv-guide-success': ''}, String(card.success)));
    }
    var links = guideLinksNode(card);
    if (links) parts.push(links);
    var actions = [el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-guide-check': '',
      on: {click: function () { runGuideCheck(id, true); }}},
      card.return && card.return.label
        ? String(card.return.label) : tr('Ich bin fertig, jetzt prüfen'))];
    if (state !== 'waiting' && state !== 'skipped') {
      actions.push(el('button', {class: 'nv-btn nv-ghost', type: 'button',
        'data-nv-guide-skip': '',
        on: {click: function () { guideAction(id, 'wait'); }}},
        card.skip && card.skip.label
          ? String(card.skip.label) : tr('Später fortsetzen')));
    }
    parts.push(el('div', {class: 'nv-guide-actions'}, actions));
    if (state !== 'waiting' && state !== 'skipped' && card.skip
        && card.skip.text) {
      parts.push(el('p', {class: 'nv-guide-skip-note'},
        String(card.skip.text)));
    }
    var remainingText = guideRemaining[id];
    if (!remainingText) {
      var result = card && card.return_state && typeof card.return_state === 'object'
        ? card.return_state : {};
      var resultCode = String(result.code || '');
      if (state === 'blocked' || resultCode === 'provider_key_rejected'
          || resultCode === 'provider_key_unchecked') {
        remainingText = guideRemainingFromCard(card);
      }
    }
    if (remainingText) {
      parts.push(el('p', {class: 'nv-guide-remaining',
        'data-nv-guide-remaining': '', role: 'status'}, remainingText));
    }
    var trouble = guideTroubleNode(card);
    if (trouble) parts.push(trouble);
    var stand = guideDateText(card.stand);
    if (stand) {
      parts.push(el('p', {class: 'nv-guide-stand', 'data-nv-guide-stand': ''},
        tr('Stand: {{date}}', {date: stand})));
    }
    if (card.disclaimer) {
      parts.push(el('p', {class: 'nv-guide-disclaimer',
        'data-nv-guide-disclaimer': ''}, String(card.disclaimer)));
    }
    if (card.english_only_hint) {
      parts.push(el('p', {class: 'nv-guide-hint nv-muted',
        'data-nv-guide-english-only': ''}, String(card.english_only_hint)));
    }
    return el('section', {class: 'nv-guide', 'data-nv-guide': id,
      'data-nv-guide-state': state, 'aria-labelledby': titleId}, parts);
  }

  function guideCardNode(id) {
    return guideSection(id);
  }

  function guideMountedNow() {
    var node = panel.querySelector('[data-nv-guide]');
    return node ? String(node.getAttribute('data-nv-guide') || '') : '';
  }

  function scheduleGuideCheck() {
    if (NV_SETUP_GUIDE_TIMER !== null) return;
    if (!guideMountedId) return;
    if (typeof document === 'undefined'
        || document.visibilityState !== 'visible') return;
    NV_SETUP_GUIDE_TIMER = setTimeout(function () {
      NV_SETUP_GUIDE_TIMER = null;
      if (NV.stale(token) || !guideMountedId) return;
      if (typeof document === 'undefined'
          || document.visibilityState !== 'visible') return;
      runGuideCheck(guideMountedId, false).then(function () {
        if (!NV.stale(token)) syncGuidePolling();
      });
    }, NV_GUIDE_POLL_MS);
  }

  function syncGuidePolling() {
    var id = guideMountedNow();
    guideMountedId = id;
    if (!id) {
      guidePollTarget = '';
      nvSetupGuideTimerClear();
      return;
    }
    if (guidePollTarget !== id) {
      guidePollTarget = id;
      nvSetupGuideTimerClear();
    }
    scheduleGuideCheck();
  }

  function renderCurrentGuideHost() {
    if (NV.stale(token)) return;
    if (selected === 'opencode') refreshOpenCodeGuideCard();
    else if (selected === 'systemcheck') renderSystemcheckPanel();
  }

  function openCodeGuideId(data) {
    var letter = String(data && data.state || '');
    if (letter === 'A') return 'packages';
    if (letter === 'D' || letter === 'E' || letter === 'F') return 'provider';
    return '';
  }

  /* GH-335: Ein Poll darf nur die Anleitungskarte ersetzen. Der restliche
     OpenCode-Panel-Knoten, Eingaben und Auswahl bleiben unangetastet. Fehlt
     die Karte noch (erster Aufbau), kann nur ein vollständiges Rendern sie an
     ihrer Stelle einsetzen. */
  function refreshOpenCodeGuideCard() {
    if (!panel || !opencode) return;
    var existing = panel.querySelector('[data-nv-guide]');
    var id = existing
      ? String(existing.getAttribute('data-nv-guide') || '')
      : openCodeGuideId(opencode);
    var fresh = id ? guideCardNode(id) : null;
    if (existing && existing.parentNode) {
      if (fresh) existing.parentNode.replaceChild(fresh, existing);
      return;
    }
    if (fresh) renderOpenCodePanel();
  }

  function focusOpenCodeSecret() {
    var input = panel.querySelector('[data-nv-opencode-secret]');
    if (input && typeof input.focus === 'function') input.focus();
  }

  async function loadGuides(guideId) {
    if (NV.stale(token)) return;
    var query = [];
    if (guideId) query.push('guide=' + encodeURIComponent(String(guideId)));
    var engine = i18n();
    var language = engine && typeof engine.current === 'function'
      ? String(engine.current() || '') : '';
    /* Die UI-Sprache kann im laufenden Ablauf wechseln, ohne dass die
       gespeicherte Server-Sprache schon nachgezogen ist. Der Override hält
       Karteninhalt und Gerüsttexte in derselben Sprache. */
    if (language) query.push('lang=' + encodeURIComponent(language));
    var path = '/api/guides' + (query.length ? '?' + query.join('&') : '');
    try {
      var payload = await api(path);
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false
          && Array.isArray(payload.guides)) {
        if (!guideId) guides = {};
        payload.guides.forEach(function (card) {
          if (!card || typeof card !== 'object' || !card.id) return;
          if (!guides) guides = {};
          guides[String(card.id)] = card;
        });
      }
    } catch (error) {
      /* Ohne Anleitungsdaten bleibt die Karte aus; der Schritt funktioniert
         unverändert weiter. */
    }
  }

  async function runGuideCheck(id, manual) {
    if (guideBusy || NV.stale(token)) return;
    guideBusy = true;
    var focusSecret = false;
    try {
      /* GH-369: Der periodische Guide-Poll darf auf dem Systemcheck-Panel
         keinen frischen Doctor-Subprozess auslösen. Die Systemprüfung läuft
         beim Öffnen/Neuladen und beim manuellen Prüfen der Karte. */
      if (selected === 'systemcheck' && manual) await loadSystemcheck();
      else if (selected === 'opencode') await loadOpenCode();
      if (NV.stale(token)) return;
      await loadGuides(id);
      if (NV.stale(token)) return;
      var card = guides && guides[id];
      if (card) guideRemaining[id] = guideRemainingFromCard(card);
      focusSecret = !!manual && id === 'provider'
        && selected === 'opencode' && !!opencode
        && String(opencode.state || '') === 'D';
    } catch (error) {
      if (!NV.stale(token) && !(error && error.status === 403)) {
        NV.notify(tr('Die Aktion ist fehlgeschlagen.'), {kind: 'error'});
      }
    } finally {
      guideBusy = false;
      if (!NV.stale(token)) {
        renderCurrentGuideHost();
        if (focusSecret) focusOpenCodeSecret();
        syncGuidePolling();
        runPendingGuideAction();
      }
    }
  }

  /* GH-408: Ein Klick während einer laufenden Prüfung darf nicht still
     verloren gehen. Die Aktion wird gemerkt und nach dem Ende der laufenden
     Arbeit ausgeführt; der Klick erhält sofort eine sichtbare Rückmeldung. */
  var pendingGuideAction = null;

  function runPendingGuideAction() {
    var pending = pendingGuideAction;
    pendingGuideAction = null;
    if (!pending || guideBusy || NV.stale(token)) return;
    guideAction(pending.id, pending.action);
  }

  async function guideAction(id, action) {
    if (NV.stale(token)) return;
    if (guideBusy) {
      pendingGuideAction = {id: id, action: action};
      toast(tr(action === 'resume'
        ? 'Die laufende Prüfung endet gleich; „Fortsetzen“ wird danach ausgeführt.'
        : 'Die laufende Prüfung endet gleich; „Später fortsetzen“ wird danach ausgeführt.'));
      return;
    }
    guideBusy = true;
    try {
      var answer = await api('/api/guides', {guide: id, action: action});
      if (NV.stale(token)) return;
      if (!answer || answer.ok === false) {
        NV.notify(nvSetupErrorMessage(answer, null, NV_GUIDE_ERRORS, {}),
          {kind: 'error'});
      } else {
        guideRemaining[id] = '';
        if (action === 'wait') {
          toast(tr('Als wartend gespeichert – die Karte bleibt hier und lässt sich mit „Fortsetzen“ wieder öffnen.'));
        }
        await loadGuides(id);
      }
    } catch (error) {
      if (!NV.stale(token) && !(error && error.status === 403)) {
        NV.notify(nvSetupErrorMessage(null, error, NV_GUIDE_ERRORS, {}),
          {kind: 'error'});
      }
    } finally {
      guideBusy = false;
      if (!NV.stale(token)) {
        renderCurrentGuideHost();
        syncGuidePolling();
        runPendingGuideAction();
      }
    }
  }

  /* ---------- ON-2: OpenCode-Panel ---------- */
  function openCodeProviderList(data) {
    var order = [];
    var byId = {};
    var access = data.access && typeof data.access === 'object' ? data.access : {};
    var checkBlocksAccess = openCodeCheckBlocksAccess(data);
    function ensure(id, label) {
      var key = String(id || '');
      if (!key) return null;
      if (!byId[key]) {
        byId[key] = {id: key, label: '', name: '', doc: '',
          connected: false, oauth: false, check: null, reachable: false};
        order.push(byId[key]);
      }
      if (label && !byId[key].label) byId[key].label = String(label);
      return byId[key];
    }
    /* GH-315: ``access.catalog`` ist die Quelle für Anzeigenamen und
       Doku-Links. Katalognamen sind Klartext und werden niemals übersetzt. */
    (Array.isArray(access.catalog) ? access.catalog : []).forEach(function (item) {
      if (!item || !item.id) return;
      var known = ensure(item.id, '');
      if (!known) return;
      if (item.name) known.name = String(item.name);
      if (item.doc) known.doc = String(item.doc);
      if (item.connected && !checkBlocksAccess) known.connected = true;
    });
    (Array.isArray(access.providers) ? access.providers : []).forEach(function (item) {
      if (!item || !item.id) return;
      var known = ensure(item.id, item.label);
      if (!known) return;
      if (item.connected && !checkBlocksAccess) known.connected = true;
      known.oauth = !!item.oauth;
      if (item.check && typeof item.check === 'object') known.check = item.check;
      known.reachable = !!item.reachable;
    });
    var harness = ensure('opencode', '');
    if (!harness.name) harness.name = 'OpenCode';
    var selectedKey = access.selected_key;
    if (selectedKey && selectedKey.provider) ensure(selectedKey.provider, '');
    (Array.isArray(data.models) ? data.models : []).forEach(function (model) {
      if (model && model.provider) ensure(model.provider, '');
    });
    return order;
  }

  function openCodeProviderName(item) {
    if (!item) return '';
    if (item.name) return String(item.name);
    if (item.label) return String(item.label);
    if (item.id === 'opencode') return 'OpenCode';
    return String(item.id);
  }

  function openCodeConnectedProviders(access) {
    var names = [];
    (Array.isArray(access.providers) ? access.providers : []).forEach(function (item) {
      if (!item || !item.connected) return;
      var name = openCodeProviderName(item);
      if (name && names.indexOf(name) === -1) names.push(name);
    });
    if (!names.length && access.keyless) {
      return tr('Kostenloses Modell ohne Schlüssel');
    }
    if (!names.length && access.selected_key) {
      var selected = access.selected_key;
      var name = String(selected.name || selected.provider || '');
      if (name) names.push(name);
    }
    return names.length ? names.join(', ') : tr('Nicht verbunden');
  }

  function openCodeExtractCheck(data) {
    if (!data || typeof data !== 'object') return null;
    if (data.check && typeof data.check === 'object') return data.check;
    var access = data.access && typeof data.access === 'object' ? data.access : null;
    if (access && access.check && typeof access.check === 'object') return access.check;
    return null;
  }

  function openCodeCheckResult(data) {
    var check = openCodeExtractCheck(data);
    return check ? String(check.result || '') : '';
  }

  function openCodeCheckBlocksAccess(data) {
    var result = openCodeCheckResult(data);
    return result === 'rejected' || result === 'unchecked'
      || result === 'pending';
  }

  function openCodeKeyCheckRunning(data) {
    if (keyCheckError) return false;
    if (keyCheckActive) return true;
    if (opencodeBusy && (opencodeBusyAction === 'add_key'
        || opencodeBusyAction === 'select_key')) return true;
    return openCodeCheckResult(data) === 'pending';
  }

  function openCodeKeyCheckReasonText(reason) {
    var raw = String(reason || '').trim();
    if (!raw) return '';
    var base = raw.split(':')[0].trim();
    if (base === 'timeout') return tr(NV_OPENCODE_TEST_RESULTS.timeout);
    if (base === 'network_error') return tr(NV_OPENCODE_TEST_RESULTS.network_error);
    if (base === 'subscription_expired') {
      return tr(NV_OPENCODE_TEST_RESULTS.subscription_expired);
    }
    if (base === 'model_error') return tr('Modell ist nicht verfügbar.');
    if (base === 'sync_error') {
      return tr('Synchronisierung mit OpenCode fehlgeschlagen.');
    }
    if (base === 'no_model') {
      return tr('Kein passendes Modell für die Prüfung gefunden.');
    }
    return tr(NV_OPENCODE_TEST_RESULTS.unknown_error);
  }

  function setKeyCheckFailure(message) {
    keyCheckError = String(message || tr('Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.'));
  }

  function retryKeyCheck() {
    if (keyCheckActive || opencodeBusy || NV.stale(token)) return;
    keyCheckAttempted = '';
    if (requestKeyCheck() && selected === 'opencode') renderOpenCodePanel();
  }

  function openCodeKeyCheckNotice(data) {
    if (keyCheckError) {
      return el('div', {class: 'nv-opencode-key-check nv-opencode-key-check-failed',
        'data-nv-opencode-key-check': 'error'},
        el('p', {role: 'alert'}, keyCheckError),
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-key-check-retry': '',
          on: {click: function () { retryKeyCheck(); }}},
          tr('Erneut prüfen')));
    }
    if (openCodeKeyCheckRunning(data)) {
      return el('p', {class: 'nv-opencode-key-check nv-opencode-key-check-pending nv-muted',
        'data-nv-opencode-key-check': 'pending', role: 'status'},
        tr('Prüfung läuft – das kann bis zu einer Minute dauern.'));
    }
    var result = openCodeCheckResult(data);
    if (result === 'rejected') {
      return el('div', {class: 'nv-opencode-key-check nv-opencode-key-check-rejected',
        'data-nv-opencode-key-check': 'rejected', role: 'alert'},
        el('p', {}, tr('Der API-Schlüssel wurde vom Anbieter abgelehnt. Prüfe den Schlüssel und versuche es erneut.')),
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-key-check-retry': '',
          on: {click: function () { retryKeyCheck(); }}},
          tr('Erneut prüfen')));
    }
    if (result === 'unchecked') {
      var check = openCodeExtractCheck(data) || {};
      var reasonText = openCodeKeyCheckReasonText(check.reason);
      var uncheckedText = reasonText
        ? tr('Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft). Grund: {{reason}}',
            {reason: reasonText})
        : tr('Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft).');
      return el('p', {class: 'nv-opencode-key-check nv-opencode-key-check-unchecked',
        'data-nv-opencode-key-check': 'unchecked', role: 'alert'},
        uncheckedText);
    }
    return null;
  }

  function openCodeProviderCheckState(item) {
    var check = item && item.check && typeof item.check === 'object'
      ? item.check : null;
    var result = check ? String(check.result || '') : '';
    if (result === 'ok') return 'ok';
    if (result === 'failed') return 'failed';
    return 'unchecked';
  }

  function openCodeProviderCheckBadge(item) {
    if (!item || !item.connected) return null;
    var state = openCodeProviderCheckState(item);
    var text = state === 'ok' ? tr('Erreichbar')
      : (state === 'failed' ? tr('Nicht erreichbar') : tr('Nicht geprüft'));
    return el('span', {class: 'nv-opencode-provider-badge nv-opencode-provider-check',
      'data-nv-opencode-provider-check': String(item.id),
      'data-result': state}, text);
  }

  /* Optimistische Modellwahl: Nach einer schlanken select_model-Antwort
     ohne Serverzustand zeigt die Statusleiste sofort das neue Modell, bis
     das nachgeladene GET den Serverstand liefert. Der Anbieter kommt aus
     der passenden Modellzeile, sonst aus dem Präfix der Kennung. */
  function openCodeOptimisticModel(data, model) {
    var selectedId = String(model || '');
    if (!data || !selectedId) return;
    var models = Array.isArray(data.models) ? data.models : [];
    var provider = '';
    var found = false;
    for (var index = 0; index < models.length; index += 1) {
      var row = models[index];
      if (!row || String(row.id || '') !== selectedId) continue;
      provider = String(row.provider || '');
      found = true;
      break;
    }
    if (!found) {
      var slash = selectedId.indexOf('/');
      if (slash > 0) provider = selectedId.slice(0, slash);
    }
    var current = data.model && typeof data.model === 'object'
      ? data.model : {};
    data.model = Object.assign({}, current, {selected: selectedId,
      provider: provider});
  }

  function openCodeStatusValues(data) {
    var info = data.opencode && typeof data.opencode === 'object' ? data.opencode : {};
    var access = data.access && typeof data.access === 'object' ? data.access : {};
    var model = data.model && typeof data.model === 'object' ? data.model : {};
    var overall = String(data.state || '');
    var checkResult = openCodeCheckResult(data);
    var installedState;
    if (!info.installed) installedState = 'bad';
    else if (overall === 'B' || info.assumed) installedState = 'warn';
    else installedState = 'ok';
    var accessState = access.connected
      ? ((access.auth_error || !access.reachable) ? 'warn' : 'ok') : 'bad';
    var accessValue = access.connected
      ? openCodeConnectedProviders(access) : tr('Nicht verbunden');
    if (openCodeKeyCheckRunning(data)) {
      accessState = 'warn';
      accessValue = tr('Wird geprüft …');
    } else if (checkResult === 'rejected') {
      accessState = 'bad';
      accessValue = tr('Abgelehnt');
    } else if (checkResult === 'unchecked') {
      accessState = 'warn';
      accessValue = tr('Nicht geprüft');
    } else if (checkResult === 'pending') {
      accessState = 'warn';
      accessValue = tr('Wird geprüft …');
    }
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
      access: {state: accessState, value: accessValue},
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
    var items = [
      openCodeStatusItem('installed', tr('Installiert'), values.installed),
      openCodeStatusItem('access', tr('Zugang'), values.access)
    ];
    if (!openCodeKeyCheckRunning(data)) {
      items.push(openCodeStatusItem('model', tr('Modell'), values.model));
    }
    return el('div', {class: 'nv-opencode-status', 'data-nv-opencode-status': '',
      role: 'group', 'aria-label': tr('OpenCode-Status')}, items);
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
      on: {click: function () { NV.navigate('#/setup/vibe_agent'); }}}, tr('Weiter'));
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
    var message = String(error.message || (answer && answer.message) || '');
    /* GH-324: ``vault_key_error`` trägt eine bereits redigierte Erklärung des
       Backends (z. B. bei ungültigem VIBE_KEYS_VAULT_KEY); sie ist hilfreicher
       als der generische Text und fällt sonst darauf zurück. */
    if (code === 'vault_key_error' && message) return bt(message);
    if (NV_OPENCODE_ERRORS[code]) return tr(NV_OPENCODE_ERRORS[code]);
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
      /* Die Originalausgabe eines gescheiterten Installationsbefehls
         bleibt neben der Ursache sichtbar. */
      var errorOriginal = openCodeOriginal(feedback.action || 'install', feedback.output);
      if (!errorOriginal) return openCodeAlert(feedback.message);
      return el('div', {class: 'nv-opencode-feedback'},
        [openCodeAlert(feedback.message), errorOriginal]);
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
      if (Array.isArray(feedback.deviating) && feedback.deviating.length) {
        nodes.push(el('p', {class: 'nv-opencode-note',
          'data-nv-opencode-deviating': ''},
          tr('Noch abweichende Agenten: {{agents}}. Sie laufen weiter mit einem anderen Modell.',
            {agents: feedback.deviating.join(', ')})));
        nodes.push(el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-apply-all-models': '',
          on: {click: function () {
            selectOpenCodeModel(feedback.model, true);
          }}},
          tr('Alle Agenten auf dieses Modell umstellen')));
      }
      if (feedback.warning) {
        nodes.push(el('p', {class: 'nv-opencode-note',
          'data-nv-opencode-sync-warning': '', role: 'status'},
          feedback.warning));
      }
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
    if (install.npm && !installConsentOpen && !installLocalConsentOpen) {
      nodes.push(el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-opencode-install': '',
        on: {click: function () {
          installConsentOpen = true;
          renderOpenCodePanel();
        }}}, tr('Jetzt installieren')));
      /* Ohne Systemrechte bleibt die nutzerlokale Variante; das Präfix ist
         serverseitig fest auf ~/.local gesetzt. */
      nodes.push(el('button', {class: 'nv-btn', type: 'button',
        'data-nv-opencode-install-local': '',
        on: {click: function () {
          installLocalConsentOpen = true;
          renderOpenCodePanel();
        }}}, tr('Lokal installieren (nach ~/.local)')));
    } else if (install.npm && installConsentOpen) {
      nodes.push(openCodeConsent('install', tr('Installation starten?'),
        [el('p', {}, tr('Vibe installiert OpenCode mit npm. Die Ausgabe erscheint nach der Installation.'))],
        tr('Zustimmen und installieren'),
        function () { installOpenCode(); },
        function () { installConsentOpen = false; renderOpenCodePanel(); }));
    } else if (install.npm && installLocalConsentOpen) {
      nodes.push(openCodeConsent('install_local', tr('Lokale Installation starten?'),
        [el('p', {}, tr('Vibe installiert OpenCode mit npm im Nutzerverzeichnis ~/.local. Dafür sind keine Systemrechte nötig.'))],
        tr('Zustimmen und lokal installieren'),
        function () { installOpenCodeLocal(); },
        function () { installLocalConsentOpen = false; renderOpenCodePanel(); }));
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

  /* GH-315: durchsuchbarer Anbieter-Explorer aus dem Katalog. */
  function openCodeProviderExplorer(data) {
    var containerAttrs = {class: 'nv-opencode-provider-catalog', role: 'group',
      'aria-label': tr('Anbieter suchen')};
    containerAttrs['data-nv-opencode-provider-catalog'] = '';
    var providers = openCodeProviderList(data);
    var options = [];
    var list = el('div', {class: 'nv-opencode-provider-options',
      'data-nv-opencode-provider-options': ''});
    var empty = el('p', {class: 'nv-opencode-provider-empty-result nv-muted',
      'data-nv-opencode-provider-empty': ''}, tr('Kein Anbieter gefunden.'));
    empty.hidden = true;
    var search = el('input', {type: 'search',
      'data-nv-opencode-provider-search': '',
      placeholder: tr('Anbieter suchen'),
      'aria-label': tr('Anbieter suchen'),
      on: {input: function () {
        providerSearchDraft = String(search.value || '');
        applyFilter();
      }}});
    search.value = providerSearchDraft;
    function applyFilter() {
      var query = String(search.value || '').trim().toLowerCase();
      var visible = 0;
      options.forEach(function (option) {
        var matches = !query
          || option.name.indexOf(query) !== -1
          || option.id.indexOf(query) !== -1;
        option.node.hidden = !matches;
        if (matches) visible += 1;
      });
      empty.hidden = visible > 0;
    }
    /* Klick auf die Doku-Links wählt den Anbieter nicht. */
    function isDocTarget(event) {
      return !!(event.target && event.target.closest
        && event.target.closest('[data-nv-opencode-provider-doc]'));
    }
    providers.forEach(function (item) {
      var name = openCodeProviderName(item);
      var selected = String(item.id) === String(selectedProvider);
      var choose = function () {
        selectOpenCodeProvider(item.id);
      };
      var doc = item.doc ? String(item.doc) : '';
      /* ``doc`` stammt aus dem lokalen OpenCode-Cache; nur https-Links
         rendern, damit keine javascript:/data:-URLs klickbar werden. */
      var docLink = null;
      if (/^https:\/\//i.test(doc)) {
        docLink = el('a', {class: 'nv-opencode-provider-doc-link',
          'data-nv-opencode-provider-doc': '', href: doc,
          target: '_blank', rel: 'noopener noreferrer',
          on: {click: function (event) { event.stopPropagation(); }}},
          tr('Dokumentation'));
      }
      var node = el('div', {class: 'nv-opencode-provider-option', role: 'button',
        tabindex: '0',
        'data-nv-opencode-provider-option': String(item.id),
        'data-provider-name': name,
        'aria-pressed': selected ? 'true' : 'false',
        'data-selected': selected ? 'true' : 'false',
        on: {
          click: function (event) {
            if (isDocTarget(event)) return;
            choose();
          },
          keydown: function (event) {
            if (isDocTarget(event)) return;
            var key = String(event.key || '');
            if (key !== 'Enter' && key !== ' ' && key !== 'Spacebar') return;
            event.preventDefault();
            choose();
          }
        }},
        el('span', {class: 'nv-opencode-provider-option-name'}, name),
        el('span', {class: 'nv-opencode-provider-option-id nv-opencode-mono'},
          String(item.id)),
        item.connected ? el('span', {class: 'nv-opencode-provider-badge'},
          tr('Verbunden')) : null,
        openCodeProviderCheckBadge(item),
        docLink);
      list.append(node);
      options.push({id: String(item.id).toLowerCase(),
        name: name.toLowerCase(), node: node});
    });
    applyFilter();
    return el('div', containerAttrs, search, list, empty);
  }

  /* GH-315: Auswahl ohne Neuaufbau sichtbar halten (Explorer und Radiokarten). */
  function syncProviderSelection() {
    if (!panel) return;
    Array.prototype.forEach.call(
      panel.querySelectorAll('[data-nv-opencode-provider-option]'),
      function (node) {
        var selected = String(node.getAttribute('data-nv-opencode-provider-option'))
          === String(selectedProvider);
        node.setAttribute('aria-pressed', selected ? 'true' : 'false');
        node.setAttribute('data-selected', selected ? 'true' : 'false');
      });
    Array.prototype.forEach.call(
      panel.querySelectorAll('input[data-nv-opencode-provider]'),
      function (node) {
        node.checked = String(node.value) === String(selectedProvider);
      });
  }

  /* GH-335: Eine Anbieterwahl aktualisiert nur Markierung und Einrichtung,
     nicht das ganze Panel. So bleiben Suchtext, manuelle ID und
     Schlüsseleingabe stehen. */
  function selectOpenCodeProvider(providerId) {
    selectedProvider = String(providerId || '');
    providerCustomDraft = '';
    if (panel) {
      var custom = panel.querySelector('[data-nv-opencode-provider-custom-id]');
      if (custom) custom.value = '';
    }
    syncProviderSelection();
    refreshOpenCodeSetupSection();
  }

  function refreshOpenCodeSetupSection() {
    if (!panel || !opencode) return;
    var existing = panel.querySelector('[data-nv-opencode-setup]');
    if (!existing || !existing.parentNode) return;
    existing.parentNode.replaceChild(openCodeSetupSection(opencode), existing);
  }

  function openCodeProviderCard(item, title, subtitle) {
    var input = el('input', {type: 'radio', name: 'nv-opencode-provider',
      value: String(item.id), 'data-nv-opencode-provider': String(item.id),
      checked: String(item.id) === selectedProvider,
      on: {change: function () {
        selectOpenCodeProvider(item.id);
      }}});
    return el('label', {class: 'nv-opencode-provider',
      'data-nv-opencode-provider-card': String(item.id),
      'data-connected': item.connected ? 'true' : 'false'},
      input,
      el('span', {class: 'nv-opencode-provider-text'},
        el('span', {class: 'nv-opencode-provider-title'}, title),
        subtitle ? el('span', {class: 'nv-opencode-provider-subtitle'}, subtitle) : null,
        item.connected ? el('span', {class: 'nv-opencode-provider-badge'},
          tr('Verbunden')) : null,
        openCodeProviderCheckBadge(item)));
  }

  function openCodeProviderCards(providers) {
    var cards = [];
    providers.forEach(function (item) {
      /* GH-315: Nur der Harness und bereits verbundene Anbieter bekommen eine
         Karte; alle anderen erscheinen im Explorer. Anzeigenamen stammen aus
         dem Katalog. */
      if (item.id !== 'opencode' && !item.connected) return;
      cards.push(openCodeProviderCard(item, openCodeProviderName(item), null));
    });
    cards.push(openCodeProviderCustomCard());
    return el('div', {class: 'nv-opencode-providers',
      'data-nv-opencode-providers': ''}, cards);
  }

  function openCodeProviderCustomCard() {
    var input = el('input', {type: 'text', autocomplete: 'off',
      'data-nv-opencode-provider-custom-id': '',
      placeholder: tr('Anbieter-ID'),
      'aria-label': tr('Anbieter-ID'),
      on: {input: function () {
        /* GH-315: Die manuelle ID ist maßgeblich; Explorer- und
           Radio-Markierung werden neutralisiert. */
        providerCustomDraft = String(input.value || '');
        selectedProvider = '';
        syncProviderSelection();
        refreshOpenCodeSetupSection();
      }}});
    input.value = providerCustomDraft;
    return el('div', {class: 'nv-opencode-provider nv-opencode-provider-custom',
      'data-nv-opencode-provider-custom': ''},
      el('span', {class: 'nv-opencode-provider-text'},
        el('span', {class: 'nv-opencode-provider-title'},
          tr('Eigener Anbieter (API-Schlüssel)')),
        el('span', {class: 'nv-opencode-provider-subtitle'},
          tr('Anbieter-ID eingeben, die OpenCode kennt.'))),
      el('label', {class: 'nv-opencode-provider-custom-field'},
        el('span', {}, tr('Anbieter-ID')), input));
  }

  function openCodeProviderId() {
    var customValue = String(providerCustomDraft || '').trim();
    if (customValue) return customValue;
    var checked = panel
      ? panel.querySelector('input[data-nv-opencode-provider]:checked') : null;
    if (checked) return String(checked.value);
    return selectedProvider ? String(selectedProvider) : 'opencode';
  }

  function openCodeChosenProvider() {
    return openCodeProviderId();
  }

  function openCodeProviderEntry(data, providerId) {
    var providers = openCodeProviderList(data);
    for (var index = 0; index < providers.length; index += 1) {
      if (String(providers[index].id) === String(providerId)) return providers[index];
    }
    return null;
  }

  /* GH-335: Die geführte Einrichtung gehört zum aktuell gewählten Anbieter.
     Sie bleibt in D/E/F sichtbar und lässt sich ohne Panel-Neuaufbau
     aktualisieren, damit mehrere Anbieter nacheinander eingerichtet werden. */
  function openCodeSetupSection(data) {
    var chosen = openCodeProviderId();
    var item = openCodeProviderEntry(data, chosen);
    var name = item ? openCodeProviderName(item) : (chosen || tr('Anbieter'));
    var heading = el('div', {class: 'nv-opencode-setup-head'},
      el('h3', {}, tr('Anbieter einrichten: {{provider}}', {provider: name})));
    if (item && item.oauth) {
      heading.append(el('span', {class: 'nv-opencode-provider-badge',
        'data-nv-opencode-setup-badge': 'oauth'}, tr('Über OpenCode angemeldet')));
    } else if (item && item.connected) {
      heading.append(el('span', {class: 'nv-opencode-provider-badge',
        'data-nv-opencode-setup-badge': 'connected'}, tr('Verbunden')));
    }
    var checkBadge = openCodeProviderCheckBadge(item);
    if (checkBadge) heading.append(checkBadge);
    var doc = item && /^https:\/\//i.test(String(item.doc || ''))
      ? el('a', {class: 'nv-opencode-link', 'data-nv-opencode-setup-doc': '',
          href: String(item.doc), target: '_blank', rel: 'noopener noreferrer'},
          tr('Konto und API-Schlüssel bei {{provider}}', {provider: name}))
      : null;
    var stepKeys = [];
    if (item && item.oauth) {
      stepKeys.push(NV_OPENCODE_SETUP_STEP_OAUTH);
    } else {
      stepKeys.push(NV_OPENCODE_SETUP_FIRST_STEPS[String(chosen).toLowerCase()]
        || NV_OPENCODE_SETUP_FIRST_STEP_DEFAULT);
    }
    stepKeys = stepKeys.concat(NV_OPENCODE_SETUP_STEP_KEYS);
    var steps = el('ol', {class: 'nv-opencode-setup-steps'},
      stepKeys.map(function (key) {
        return el('li', {}, tr(key, {provider: name}));
      }));
    return el('section', {class: 'nv-opencode-section nv-opencode-setup',
      'data-nv-opencode-setup': ''},
      heading,
      doc,
      steps,
      openCodeKeyForm(data),
      el('p', {class: 'nv-muted nv-opencode-setup-hint'},
        tr('Weitere Anbieter fügst du genauso hinzu. Gespeicherte Schlüssel bleiben unter „Vorhandene Schlüssel“ wählbar.')));
  }

  function openCodeKeyForm(data) {
    var vault = data.vault && typeof data.vault === 'object' ? data.vault : {};
    var input = el('input', {type: 'password', autocomplete: 'new-password',
      'data-nv-opencode-secret': '', 'aria-label': tr('API-Schlüssel'),
      on: {input: function () { keyDraft = String(input.value || ''); }}});
    input.value = keyDraft;
    var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-opencode-save': '', 'data-nv-opencode-save-key': '',
      on: {click: function () { addOpenCodeKey(input); }}}, tr('Schlüssel speichern'));
    if (!vault.available || opencodeBusy || opencodeModelsLoading) save.disabled = true;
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
        el('p', {}, tr('Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein.'))));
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

  /* GH-335: Der fehlende Tresorschlüssel ist ein blockierender Schritt und
     steht als Warnung am Anfang des Panels. Er blockiert die
     Anbieter-/Schlüsseleinrichtung (Speichern bleibt gesperrt), nicht den
     ganzen Assistenten. */
  function openCodeVaultGate() {
    return el('div', {class: 'nv-opencode-vault-gate', role: 'alert',
      'data-nv-opencode-vault-gate': '',
      'data-nv-opencode-vault-missing': ''},
      el('p', {class: 'nv-opencode-vault-gate-title'}, tr('Tresorschlüssel fehlt')),
      el('p', {}, tr('Vibe speichert API-Schlüssel nur im verschlüsselten Tresor. Lege zuerst den Tresorschlüssel an; bis dahin bleibt das Speichern von Schlüsseln gesperrt.')),
      openCodeActions(
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-opencode-create-vault-key': '',
          on: {click: function () { createVaultKey(); }}},
          tr('Tresorschlüssel anlegen')),
        openCodeHandbookLink(tr('Zum Handbuch: Schlüsseltresor'),
          '#schl%C3%BCsseltresor')));
  }

  function openCodeOauthNote() {
    return el('p', {class: 'nv-opencode-note', 'data-nv-opencode-oauth-note': ''},
      tr('Bei aktivierter Sandbox kann ein abgelaufenes Anmelde-Token nicht erneuert werden. Ein API-Schlüssel ist dafür robuster.'));
  }

  /* F26: Eine nur angenommene Version bleibt nutzbar. Der Hinweis
     erscheint in C und ebenso in D/E, solange Zugang oder Modell fehlen. */
  function openCodeAssumedHint(data) {
    var info = data.opencode && typeof data.opencode === 'object' ? data.opencode : {};
    if (!info.assumed) return null;
    return el('p', {class: 'nv-opencode-note', 'data-nv-opencode-assumed': '',
      role: 'status'}, tr(NV_OPENCODE_HINT_MESSAGES.version_assumed));
  }

  function openCodeModelCheckStatus(model) {
    var check = model && model.check && typeof model.check === 'object'
      ? model.check : null;
    var result = check ? String(check.result || '') : '';
    var status = 'unchecked';
    var text = tr('Nicht geprüft');
    if (result === 'ok') {
      status = 'ok';
      text = tr('Modell geprüft');
    } else if (result === 'failed') {
      status = 'failed';
      var reasonKey = NV_OPENCODE_TEST_RESULTS[String(check.reason || '')];
      text = tr(reasonKey || 'Unbekannter Fehler.');
    }
    return el('span', {class: 'nv-opencode-model-check-status',
      'data-nv-opencode-model-check-status': String(model && model.id || ''),
      'data-result': status}, text);
  }

  function openCodeModelTable(data) {
    var models = Array.isArray(data.models) ? data.models : [];
    var section = el('div', {class: 'nv-opencode-section',
      'data-nv-opencode-models-section': ''});
    if (!models.length) {
      /* GH-336: Während der Nachladezeit erscheint die Ladezeile; die
         Meldung „Keine Modelle gefunden.“ erst danach, damit sie nicht
         fälschlich aufblitzt. */
      if (opencodeModelsLoading) return section;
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
        var choose = el('button', {class: 'nv-btn nv-opencode-select-model',
          type: 'button', 'data-nv-opencode-select-model': id,
          on: {click: function () { selectOpenCodeModel(id); }}},
          tr('Modell wählen'));
        if (opencodeBusy || opencodeModelsLoading) choose.disabled = true;
        modelCell.append(choose);
      }
      var availabilityCell = el('td', {},
        usable ? tr('Nutzbar')
          : el('span', {class: 'nv-opencode-reason'}, openCodeReasonText(model)),
        ' ',
        openCodeModelCheckStatus(model));
      if (usable) {
        var checkModel = el('button', {class: 'nv-btn nv-opencode-check-model',
          type: 'button', 'data-nv-opencode-model-check': id,
          on: {click: function () {
            testConsentModel = id;
            testConsentOpen = true;
            renderOpenCodePanel();
          }}}, tr('Modell prüfen'));
        if (opencodeBusy || opencodeModelsLoading) checkModel.disabled = true;
        availabilityCell.append(' ', checkModel);
      }
      body.append(el('tr', {class: 'nv-opencode-model-row',
        'data-nv-opencode-model-row': id,
        'data-nv-opencode-model': id, 'data-state': usable ? 'ok' : 'disabled',
        'aria-disabled': usable ? 'false' : 'true'},
        modelCell,
        el('td', {}, String(model.provider || '')),
        availabilityCell,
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

  /* GH-339: Die Modellliste ist optional und standardmäßig eingeklappt.
     Der sichtbare Schalter trägt den Hinweis „optional“; die Zeilen selbst
     bleiben unverändert die bestehende Tabelle. */
  function openCodeModelSection(data) {
    var toggle = el('button', {class: 'nv-btn nv-ghost', type: 'button',
      'data-nv-opencode-models-toggle': '',
      'aria-expanded': opencodeModelsOpen ? 'true' : 'false',
      on: {click: function () {
        opencodeModelsOpen = !opencodeModelsOpen;
        renderOpenCodePanel();
      }}}, tr('Modelle (optional)'));
    var section = openCodeModelTable(data);
    if (!opencodeModelsOpen) section.hidden = true;
    return el('div', {class: 'nv-opencode-section',
      'data-nv-opencode-models-optional': ''},
      el('p', {class: 'nv-opencode-model-help nv-muted',
        'data-nv-opencode-model-help': ''},
        tr('Das hier gewählte Modell wird zum Standardmodell für die Rollenagenten coder und reviewer und für das Standardteam. So arbeiten Umsetzung und Prüfung von Anfang an mit demselben Modell. Pflicht: Wähle das Modell hier, bevor du im nächsten Schritt den Vibe-Agenten anlegst.')),
      toggle, section);
  }

  function openCodeTestModel(data) {
    if (testConsentModel) {
      var models = Array.isArray(data.models) ? data.models : [];
      for (var index = 0; index < models.length; index += 1) {
        var candidate = models[index];
        if (!candidate || String(candidate.id || '') !== testConsentModel) continue;
        return candidate;
      }
      return {};
    }
    return data.model && typeof data.model === 'object' ? data.model : {};
  }

  function openCodeTestProvider(data) {
    var model = openCodeTestModel(data);
    var provider = String(model.provider || '');
    if (!provider) return tr('unbekannt');
    var providers = openCodeProviderList(data);
    for (var index = 0; index < providers.length; index += 1) {
      if (providers[index].id === provider) return openCodeProviderName(providers[index]);
    }
    return provider;
  }

  function openCodeTestPriceUnknown(data) {
    var selectedModel = testConsentModel
      || String((data.model && data.model.selected) || '');
    var models = Array.isArray(data.models) ? data.models : [];
    for (var index = 0; index < models.length; index += 1) {
      var model = models[index];
      if (!model || String(model.id || '') !== selectedModel) continue;
      if (model.price_unknown === false) return false;
      return !model.price || String(model.price) === 'unbekannt';
    }
    return true;
  }

  /* GH-419: Eine Testanfrage ist nur möglich, wenn ein Modell gewählt und
     dessen Zeile nutzbar ist. Sonst bleibt der Zustimmungsdialog zu und der
     Grund erscheint in der bestehenden Rückmeldung. */
  function openCodeTestRequestBlockReason(data) {
    var selectedModel = String((data && data.model && data.model.selected) || '');
    if (!selectedModel) return tr(NV_OPENCODE_ERRORS.model_missing);
    var models = Array.isArray(data && data.models) ? data.models : [];
    for (var index = 0; index < models.length; index += 1) {
      var model = models[index];
      if (!model || String(model.id || '') !== selectedModel) continue;
      return model.usable ? '' : openCodeReasonText(model);
    }
    return tr(NV_OPENCODE_REASONS.model_unavailable);
  }

  function openCodeTestConsent(data) {
    var body = [el('p', {}, tr('Diese Anfrage geht an {{provider}} und kann Kosten verursachen.',
      {provider: openCodeTestProvider(data)}))];
    if (openCodeTestPriceUnknown(data)) {
      body.push(el('p', {class: 'nv-muted'},
        tr('Der Preis ist unbekannt. Die Anfrage kann kostenpflichtig sein.')));
    }
    var consentModel = testConsentModel;
    return openCodeConsent('test', tr('Testanfrage senden?'), body,
      tr('Zustimmen und senden'),
      function () { testOpenCodeRequest(consentModel); },
      function () { testConsentOpen = false; testConsentModel = ''; renderOpenCodePanel(); });
  }

  /* GH-490: Keylose Free-Modelle des OpenCode-Harness, sofort sichtbar
     wählbar – ohne die optionale Modelltabelle aufzuklappen. */
  function openCodeFreePath(data) {
    var access = data && data.access && typeof data.access === 'object'
      ? data.access : {};
    if (!access.keyless) return null;
    var models = Array.isArray(data && data.models) ? data.models : [];
    var free = models.filter(function (model) {
      return model && model.free && model.keyless && model.usable;
    });
    if (!free.length) return null;
    var nodes = [
      el('h3', {}, tr('Kostenloses Modell ohne Schlüssel')),
      el('p', {class: 'nv-muted'}, tr('OpenCode bietet keylose Free-Modelle ohne API-Schlüssel. Wähle ein Modell, um es direkt zu verwenden.'))
    ];
    free.forEach(function (model) {
      var id = String(model.id || '');
      if (!id) return;
      var choose = el('button', {class: 'nv-btn nv-primary nv-opencode-use-free-model',
        type: 'button', 'data-nv-opencode-use-free-model': id,
        on: {click: function () { selectOpenCodeModel(id); }}},
        tr('Kostenloses Modell verwenden: {{model}}', {model: id}));
      if (opencodeBusy || opencodeModelsLoading) choose.disabled = true;
      nodes.push(choose);
    });
    return el('section', {class: 'nv-opencode-section nv-opencode-free-path',
      'data-nv-opencode-free-path': ''}, nodes);
  }

  /* GH-408: Entscheidungshilfe für den OpenCode-Schritt. Sie beantwortet
     die vier Fragen nach Mindestvoraussetzung, Einsteigerweg, Kosten und
     lokaler Alternative und bleibt in allen Zuständen A–F sichtbar.
     GH-490: Der keylose Weg steht gleichwertig neben OAuth und Tresorschlüssel. */
  function openCodeDecisionAid(data) {
    var access = data && data.access && typeof data.access === 'object'
      ? data.access : {};
    var overall = String((data && data.state) || '');
    var items = [
      el('li', {}, tr('Minimum: Du brauchst mindestens einen verbundenen Anbieter – per OAuth-Anmeldung, API-Schlüssel im Tresor oder – falls verfügbar – ein keyloses Free-Modell. Die Modellwahl ist optional.')),
      el('li', {}, tr('Einsteiger: Die OAuth-Anmeldung funktioniert ohne Schlüsselkopieren.'))
    ];
    if (access.keyless) {
      items.push(el('li', {}, tr('Keylos: Ein keyloses Free-Modell von OpenCode funktioniert ohne API-Key und ohne Schlüssel; wähle es unten aus, ohne ein Konto anzulegen.')));
    } else {
      items.push(el('li', {}, tr('Ohne keyloses Free-Modell brauchst du ein Provider-Konto und einen API-Schlüssel (oder eine OAuth-Anmeldung).')));
    }
    if (overall === 'A') {
      items.push(el('li', {}, tr('Nach der Installation wird geprüft, ob ein keyloses Free-Modell verfügbar ist; sonst brauchst du ein Provider-Konto und einen API-Schlüssel (oder OAuth).')));
    }
    items.push(
      el('li', {}, tr('Kosten: Vibe verursacht keine Anbieterkosten. Die Anbieter berechnen die Nutzung nach eigenen Preisen. Die Modelltabelle zeigt Preis und Datenbedingungen aus dem lokalen Katalog ohne Gewähr.')),
      el('li', {}, tr('Kostenlos und lokal: Ollama ist kostenlos und lokal. Es erfordert Installation und Start sowie die Einrichtung in OpenCode.')),
      el('li', {}, tr('Dieser Schritt braucht trotzdem einen verbundenen Anbieter; Ollama ersetzt ihn nicht.')),
      el('li', {}, el('a', {class: 'nv-opencode-link',
        'data-nv-opencode-decision-doc': '', href: 'https://docs.ollama.com',
        target: '_blank', rel: 'noopener noreferrer'},
        tr('Ollama-Dokumentation'))));
    return el('section', {class: 'nv-opencode-section nv-opencode-decision-aid',
      'data-nv-opencode-decision-aid': ''},
      el('h3', {}, tr('Entscheidungshilfe')),
      el('ul', {class: 'nv-opencode-decision-aid-list'}, items));
  }

  function openCodeStateBody(data) {
    var overall = String(data.state || '');
    if (overall === 'A') {
      var install = data.install && typeof data.install === 'object'
        ? data.install : {};
      var aNodes = [
        openCodeBanner('A', tr(NV_OPENCODE_STATE_MESSAGES.A)),
        openCodeDecisionAid(data),
        openCodeInstallSection(data)
      ];
      if (!install.npm) aNodes.push(guideCardNode('packages'));
      aNodes.push(openCodeActions(openCodeRefreshButton()));
      return aNodes;
    }
    if (overall === 'B') {
      var nodes = [openCodeBanner('B', tr(NV_OPENCODE_STATE_MESSAGES.B)),
        openCodeDecisionAid(data)];
      var info = data.opencode && typeof data.opencode === 'object' ? data.opencode : {};
      if (info.message) nodes.push(el('p', {class: 'nv-muted'}, bt(String(info.message))));
      var original = openCodeOriginal('opencode',
        data.original && data.original.opencode);
      if (original) nodes.push(original);
      /* GH-294: Die unlesbare Version ist die stabile Klasse
         ``opencode_version``. Die Kartenaktion löst denselben Reload aus wie
         „Neu prüfen“, statt den Schritt zu verlassen. */
      var versionCode = String(data.state_code || '');
      if ((versionCode === 'opencode_unknown_version'
          || versionCode === 'opencode_unreadable'
          || versionCode === '') && typeof NV.errorCard === 'function') {
        nodes.push(NV.errorCard('opencode_version', {
          raw: data.original && data.original.opencode,
          onAction: loadOpenCode
        }));
      } else {
        nodes.push(openCodeActions(openCodeRefreshButton()));
      }
      return nodes;
    }
    if (overall === 'C') {
      var cNodes = [
        openCodeBanner('C', tr(NV_OPENCODE_HINT_MESSAGES.version_assumed)),
        openCodeDecisionAid(data)
      ];
      var cFree = openCodeFreePath(data);
      if (cFree) cNodes.push(cFree);
      cNodes.push(openCodeActions(openCodeRefreshButton(), openCodeContinueButton()));
      return cNodes;
    }
    if (overall === 'D') {
      var providers = openCodeProviderList(data);
      var dNodes = [];
      if (!openCodeKeyCheckRunning(data)) {
        dNodes.push(openCodeBanner('D', tr(NV_OPENCODE_STATE_MESSAGES.D)));
      }
      dNodes.push(
        openCodeDecisionAid(data),
        openCodeAssumedHint(data),
        openCodeProviderExplorer(data),
        openCodeProviderCards(providers),
        openCodeSetupSection(data),
        guideCardNode('provider'),
        openCodeNoKeySection()
      );
      var vaultRows = openCodeVaultSection(data);
      if (vaultRows) dNodes.push(vaultRows);
      dNodes.push(openCodeOauthNote());
      dNodes.push(openCodeActions(openCodeRefreshButton()));
      return dNodes;
    }
    if (overall === 'E') {
      var eProviders = openCodeProviderList(data);
      return [
        openCodeBanner('E', tr(NV_OPENCODE_STATE_MESSAGES.E)),
        openCodeDecisionAid(data),
        openCodeAssumedHint(data),
        openCodeProviderExplorer(data),
        openCodeProviderCards(eProviders),
        openCodeSetupSection(data),
        guideCardNode('provider'),
        openCodeModelTable(data),
        openCodeActions(openCodeRefreshButton())
      ];
    }
    if (overall === 'F') {
      var status = openCodeStatusValues(data);
      var readySummary = status.model.value
        ? tr('Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.', {
            version: status.installed.value,
            provider: status.access.value,
            model: status.model.value
          })
        : tr('Bereit: OpenCode {{version}} mit {{provider}}. Die Modellwahl ist optional.', {
            version: status.installed.value,
            provider: status.access.value
          });
      var fNodes = [
        openCodeDecisionAid(data),
        el('div', {class: 'nv-opencode-ready', 'data-nv-opencode-ready': ''},
          el('p', {class: 'nv-opencode-ready-title'},
            el('span', {class: 'nv-opencode-ready-check',
              'aria-hidden': 'true'}, '\u2713'),
            ' ',
            tr(NV_OPENCODE_STATE_MESSAGES.F)),
          el('p', {class: 'nv-opencode-ready-summary',
            'data-nv-opencode-ready-summary': ''}, readySummary))
      ];
      var freePath = openCodeFreePath(data);
      if (freePath) fNodes.push(freePath);
      var fHints = Array.isArray(data.hints) ? data.hints : [];
      if (fHints.indexOf('oauth_sandbox') !== -1) fNodes.push(openCodeOauthNote());
      if (fHints.indexOf('provider_unchecked') !== -1) {
        fNodes.push(el('p', {class: 'nv-opencode-note nv-muted',
          'data-nv-opencode-provider-unchecked-hint': '', role: 'status'},
          tr(NV_OPENCODE_HINT_MESSAGES.provider_unchecked)));
      }
      fNodes.push(guideCardNode('provider'));
      /* GH-339: Auch im bereiten Zustand bleiben Anbieterwechsel und
         Schlüsselverwaltung erreichbar; die Modellwahl ist davon unabhängig. */
      fNodes.push(openCodeProviderExplorer(data));
      fNodes.push(openCodeProviderCards(openCodeProviderList(data)));
      fNodes.push(openCodeSetupSection(data));
      var fVaultRows = openCodeVaultSection(data);
      if (fVaultRows) fNodes.push(fVaultRows);
      fNodes.push(openCodeActions(
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-test-auth': '',
          on: {click: function () { testOpenCodeAuth(); }}},
          tr('Anmeldung prüfen')),
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-opencode-test-request': '',
          on: {click: function () {
            var blocked = openCodeTestRequestBlockReason(data);
            if (blocked) {
              testConsentOpen = false;
              opencodeFeedback = {kind: 'error', message: blocked};
              renderOpenCodePanel();
              return;
            }
            testConsentModel = '';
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
      fNodes.push(openCodeModelSection(data));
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

  function openCodePrerequisites() {
    return el('ul', {class: 'nv-opencode-prereqs', 'data-nv-opencode-prereqs': ''},
      el('li', {}, tr('Voraussetzung: OpenCode ist installiert (npm install -g @opencode/cli).')),
      el('li', {}, tr('Voraussetzung: Modell-Provider oder OAuth-Anmeldung (vibe models).')));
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
      openCodePrerequisites(),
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
    syncGuidePolling();
  }

  function renderOpenCodePanel() {
    if (opencodeError && !opencode) {
      renderGenericPanel();
      panel.prepend(openCodeAlert(opencodeError));
      syncGuidePolling();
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
      openCodePrerequisites(),
      openCodeStatusBar(data)
    ];
    var keyCheckNotice = openCodeKeyCheckNotice(data);
    if (keyCheckNotice) parts.push(keyCheckNotice);
    /* GH-335: Der fehlende Tresorschlüssel steht als Warnung direkt nach der
       Überschrift und vor Einleitung, Status und Anbieterauswahl. */
    var stateLetter = String(data.state || '');
    var vaultInfo = data.vault && typeof data.vault === 'object' ? data.vault : {};
    if ((stateLetter === 'D' || stateLetter === 'E' || stateLetter === 'F')
        && vaultInfo.available !== true) {
      parts.splice(1, 0, openCodeVaultGate());
    }
    if (opencodeError) parts.push(openCodeAlert(opencodeError));
    if (String(data.state || '') === 'X') {
      var message = String(harness.error || data.message || '');
      parts.push(openCodeBanner('X', message
        ? bt(message) : tr('Der aktive Harness ist ungültig.')));
      parts.push(openCodeActions(openCodeRefreshButton()));
      panel.replaceChildren(openCodeWrap(data, parts));
      syncGuidePolling();
      return;
    }
    /* GH-336: Sofortige Rückmeldung direkt unter der Statusleiste, damit sie
       auch im schmalen Viewport ohne Scrollen sichtbar ist. Die busy-Zeile
       steht während des POST, die Ladezeile, solange der Zustand danach neu
       geholt wird; die Erfolgsmeldung erscheint daneben. Der Block bleibt beim
       Scrollen am oberen Rand sichtbar (CSS ``.nv-opencode-live``). */
    var liveNodes = [];
    var keyCheckRunning = openCodeKeyCheckRunning(data);
    var feedback = openCodeFeedbackNode();
    if (feedback) liveNodes.push(feedback);
    if (opencodeBusy && !keyCheckRunning) {
      var busyMessage = [tr('Wird ausgeführt …')];
      if (opencodeBusyAction === 'install'
          || opencodeBusyAction === 'install_local') {
        busyMessage.push(' ',
          tr('npm läuft. Die Installation kann 1–3 Minuten dauern.'));
      }
      liveNodes.push(el('p', {class: 'nv-opencode-busy nv-muted',
        'data-nv-opencode-busy': '', role: 'status'}, busyMessage));
    }
    if (opencodeModelsLoading && !keyCheckRunning) {
      liveNodes.push(el('p', {class: 'nv-opencode-models-loading nv-muted',
        'data-nv-opencode-models-loading': '', role: 'status'},
        tr('Modelle werden geladen …')));
    }
    if (liveNodes.length) {
      parts.push(el('div', {class: 'nv-opencode-feedback nv-opencode-live'}, liveNodes));
    }
    parts = parts.concat(openCodeStateBody(data));
    panel.replaceChildren(openCodeWrap(data, parts));
    maybeAutoCheckKey();
    syncGuidePolling();
  }

  /* ---------- ON-2: Aktionen ---------- */
  /* GH-335: Nur ein echter Zustandswechsel darf das Panel neu aufbauen.
     Sonst würde jeder Poll Eingaben und Markierungen verwerfen. */
  function openCodePayloadChanged(previous, next) {
    if (!previous) return true;
    try {
      return JSON.stringify(previous) !== JSON.stringify(next);
    } catch (error) {
      return true;
    }
  }

  /* GH-336: Meldet, ob wirklich geladen wurde. ``false`` bedeutet, dass ein
     anderer Ladevorgang lief und dieser Aufruf gewartet hat; der Aufrufer
     kann danach einmal erneut lesen, statt veraltete Daten zu behalten. */
  async function loadOpenCode(options) {
    if (NV.stale(token)) return false;
    if (opencodeLoading) {
      /* Erst das laufende Laden abwarten; danach ist ``false`` eine echte
         Auskunft und ein erneuter Aufruf liest frisch. */
      if (opencodeLoadPromise) {
        try {
          await opencodeLoadPromise;
        } catch (error) { /* der andere Aufruf behandelt seine Fehler */ }
      }
      return false;
    }
    var settings = options || {};
    opencodeLoading = true;
    var fetched = false;
    var changed = false;
    opencodeLoadPromise = (async function () {
      try {
        var payload = await api('/api/setup/opencode');
        if (NV.stale(token)) return;
        fetched = true;
        if (payload && payload.ok !== false) {
          changed = !!opencodeError || openCodePayloadChanged(opencode, payload);
          opencode = payload;
          opencodeError = '';
          if (openCodeCheckResult(payload) !== 'pending') keyCheckError = '';
        } else {
          changed = true;
          opencodeError = tr('OpenCode-Zustand konnte nicht geladen werden.');
        }
      } catch (error) {
        if (NV.stale(token) || (error && error.status === 403)) return;
        /* Auch ein Fehler ist ein endgültiges Ergebnis: die bestehende
           Fehlermeldung wird gezeigt und die Ladezeile darf verschwinden. */
        fetched = true;
        changed = true;
        opencodeError = tr('OpenCode-Zustand konnte nicht geladen werden.');
      } finally {
        opencodeLoading = false;
        if (!NV.stale(token) && settings.render !== false
            && selected === 'opencode' && changed) {
          renderOpenCodePanel();
        }
      }
    })();
    try {
      await opencodeLoadPromise;
    } finally {
      opencodeLoadPromise = null;
    }
    return fetched;
  }

  function openCodeRefreshAfterWrite() {
    /* GH-336: Der Zustand wird im Hintergrund neu geholt, während die
       Ladezeile sichtbar bleibt. Die Erfolgsmeldung ist bereits gerendert.
       Wurde der Leseversuch wegen eines laufenden Ladevorgangs übersprungen,
       wird nach dessen Ende genau einmal erneut gelesen; die Ladezeile
       verschwindet erst nach dem frischen Zustand.
       GH-419: Läuft daneben noch die Schlüsselprüfung, bleibt die Ladezeile
       bis zu deren Abschluss stehen; sie deckt den ganzen Speichern- und
       Prüfzyklus ab. */
    opencodeModelsLoading = true;
    if (selected === 'opencode') renderOpenCodePanel();
    function finish() {
      if (!keyCheckActive) opencodeModelsLoading = false;
      if (!NV.stale(token) && selected === 'opencode') renderOpenCodePanel();
    }
    loadOpenCode({render: false}).then(function (fetched) {
      if (fetched) {
        finish();
        return;
      }
      loadOpenCode({render: false}).then(finish);
    });
  }

  function keyCheckRecordSignature(check) {
    if (!check || typeof check !== 'object') return '';
    return [String(check.name || ''), String(check.provider || ''),
      String(check.result || ''), String(check.checked_at || '')].join('|');
  }

  function maybeAutoCheckKey() {
    if (!opencode || selected !== 'opencode' || NV.stale(token)) return;
    if (opencodeBusy) return;
    var check = openCodeExtractCheck(opencode);
    if (!check || String(check.result || '') !== 'pending') return;
    var signature = keyCheckRecordSignature(check);
    if (keyCheckActive) {
      keyCheckAttempted = signature;
      return;
    }
    if (keyCheckAttempted === '__direct__') {
      keyCheckAttempted = signature;
      return;
    }
    if (keyCheckAttempted === signature) return;
    keyCheckAttempted = signature;
    scheduleKeyCheck(signature);
  }

  function clearKeyCheckTimer() {
    if (keyCheckTimer !== null) {
      clearTimeout(keyCheckTimer);
      keyCheckTimer = null;
    }
  }

  function scheduleKeyCheck(signature) {
    if (keyCheckTimer !== null || keyCheckActive || opencodeBusy
        || NV.stale(token)) return;
    keyCheckTimer = setTimeout(function () {
      keyCheckTimer = null;
      if (NV.stale(token) || keyCheckActive) return;
      if (opencodeBusy) {
        keyCheckAttempted = '';
        return;
      }
      var check = openCodeExtractCheck(opencode);
      if (!check || String(check.result || '') !== 'pending') return;
      if (keyCheckRecordSignature(check) !== signature) return;
      requestKeyCheck();
    }, 1000);
  }

  function requestKeyCheck() {
    clearKeyCheckTimer();
    if (keyCheckActive || opencodeBusy || NV.stale(token)) return false;
    keyCheckError = '';
    keyCheckActive = true;
    Promise.resolve().then(runKeyCheck);
    return true;
  }

  async function runKeyCheck() {
    try {
      if (NV.stale(token)) return null;
      var answer = await openCodePost({action: 'check_key', consent: true});
      if (NV.stale(token)) return null;
      if (openCodePostSkipped(answer)) {
        keyCheckAttempted = '';
        return null;
      }
      if (!answer) {
        opencodeModelsLoading = false;
        if (!keyCheckError) {
          setKeyCheckFailure(tr('Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.'));
        }
        if (selected === 'opencode') renderOpenCodePanel();
        return null;
      }
      var result = openCodeCheckResult(answer);
      /* GH-419: Eine Warnung aus dem vorangegangenen Speichern/ Auswählen
         bleibt neben dem Prüfergebnis sichtbar; sonst verdeckt die
         automatische Prüfung den Sync-Fehler sofort. */
      var keyWarning = opencodeFeedback && opencodeFeedback.kind === 'key'
        ? (opencodeFeedback.warning || '') : '';
      if (result === 'ok') {
        /* GH-419: Der bestandene Schlüsselprüfung bestätigt den verbundenen
           Anbieter; die Karte gilt sofort als erledigt, bevor der langsame
           Guide-Nachladevorgang den bestätigten Zustand einholt. */
        markProviderGuideDone();
        opencodeFeedback = {kind: 'key', warning: keyWarning,
          message: tr('Der Schlüssel wurde geprüft und ist gültig.')};
      } else if (result === 'rejected') {
        opencodeFeedback = {kind: 'key', warning: keyWarning,
          message: tr('Der Schlüssel wurde abgelehnt.')};
      } else if (result === 'unchecked') {
        opencodeFeedback = {kind: 'key', warning: keyWarning,
          message: tr('Der Schlüssel konnte nicht geprüft werden.')};
      } else if (answer.message) {
        opencodeFeedback = {kind: 'key', warning: keyWarning,
          message: bt(String(answer.message))};
      } else {
        setKeyCheckFailure(tr('Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.'));
        opencodeModelsLoading = false;
        if (selected === 'opencode') renderOpenCodePanel();
        return null;
      }
      await refreshAfterKeyCheck();
      return answer;
    } catch (error) {
      opencodeModelsLoading = false;
      if (!NV.stale(token)) {
        setKeyCheckFailure(tr('Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.'));
        if (selected === 'opencode') renderOpenCodePanel();
      }
      return null;
    } finally {
      keyCheckActive = false;
      if (!NV.stale(token) && selected === 'opencode') renderOpenCodePanel();
    }
  }

  async function refreshAfterKeyCheck() {
    var fetched = false;
    for (var attempt = 0; attempt < 3 && !fetched; attempt += 1) {
      fetched = await loadOpenCode({render: false});
      if (NV.stale(token)) return false;
    }
    if (!fetched || openCodeCheckResult(opencode) === 'pending') {
      /* GH-496: Ein terminales Prüfergebnis, dessen Zustand nicht geladen
         werden konnte, darf nicht als dauerhafter Prüfzustand stehen
         bleiben; stattdessen gibt es eine Fehlermeldung mit Retry. */
      opencodeModelsLoading = false;
      setKeyCheckFailure(tr('Der Prüfstatus konnte nicht geladen werden. Bitte versuche es erneut.'));
      if (!NV.stale(token) && selected === 'opencode') renderOpenCodePanel();
      return false;
    }
    opencodeModelsLoading = false;
    await loadGuides();
    if (NV.stale(token)) return false;
    refreshGuideRemaining('provider');
    if (selected === 'opencode') {
      renderOpenCodePanel();
      refreshOpenCodeGuideCard();
    }
    syncGuidePolling();
    return true;
  }

  function openCodePostSkipped(answer) {
    return !!(answer && typeof answer === 'object' && answer.skipped === true);
  }

  async function openCodePost(body) {
    if (NV.stale(token)) return null;
    if (opencodeBusy) return {skipped: true, reason: 'busy'};
    opencodeBusy = true;
    var action = String((body && body.action) || '');
    opencodeBusyAction = action;
    var keyWrite = !!body
      && (body.action === 'add_key' || body.action === 'select_key');
    var checkAction = action === 'check_key';
    var checkController = null;
    var checkTimeout = null;
    var checkTimedOut = false;
    if (checkAction && typeof AbortController === 'function') {
      checkController = new AbortController();
      checkTimeout = setTimeout(function () {
        checkTimedOut = true;
        checkController.abort();
      }, NV_OPENCODE_KEY_CHECK_TIMEOUT_MS);
    }
    /* GH-419: Schon der Schreib-POST synchronisiert den Schlüssel und
       frischt die Modellliste auf. Die Ladezeile begleitet deshalb den
       gesamten Speichern-Nachladen-Zyklus und nicht erst das anschließende
       GET; bei Fehlern wird sie wieder entfernt. */
    if (keyWrite) opencodeModelsLoading = true;
    /* GH-336: Sofort sichtbar machen, dass der Klick angekommen ist; der
       vorhandene Auslöser bleibt dabei stehen und wird deaktiviert. */
    if (selected === 'opencode') renderOpenCodePanel();
    try {
      var answer = await api('/api/setup/opencode', body,
        checkController ? {signal: checkController.signal} : null);
      if (NV.stale(token)) return null;
      if (!answer || answer.ok === false) {
        if (keyWrite) opencodeModelsLoading = false;
        if (checkAction) {
          opencodeModelsLoading = false;
          setKeyCheckFailure(openCodeErrorMessage(answer));
          if (selected === 'opencode') renderOpenCodePanel();
          NV.notify(keyCheckError, {kind: 'error'});
          return null;
        }
        opencodeFeedback = {kind: 'error',
          action: action || 'install',
          message: openCodeErrorMessage(answer),
          /* Die Originalausgabe des Installers bleibt auch im Fehlerfall
             sichtbar; sie kommt als eigenes Feld der Fehlerantwort. */
          output: answer && answer.output ? String(answer.output) : ''};
        if (answer && answer.state && typeof answer.state === 'object') {
          opencode = answer.state;
        }
        if (selected === 'opencode') renderOpenCodePanel();
        NV.notify(opencodeFeedback.message, {kind: 'error'});
        return null;
      }
      if (answer.state && typeof answer.state === 'object') {
        opencode = answer.state;
        opencodeError = '';
      } else if (body && body.action === 'select_model') {
        openCodeOptimisticModel(opencode, body.model);
      }
      if (body && (body.action === 'add_key' || body.action === 'select_key')) {
        keyCheckAttempted = '';
        keyCheckError = '';
      }
      /* GH-336: Fortschritt und Schrittstatus im Hintergrund nachziehen; die
         Erfolgsmeldung des Aufrufers wartet nicht auf diese Anfrage. Der
         Zustand selbst wird nur bei ``refresh`` (schlanke Antwort) geholt. */
      syncOnce();
      if (guideRefreshActions[action]) refreshGuidesAfterOpenCodeChange();
      return answer;
    } catch (error) {
      if (keyWrite) opencodeModelsLoading = false;
      if (NV.stale(token) || (error && error.status === 403)) return null;
      if (checkAction) {
        opencodeModelsLoading = false;
        setKeyCheckFailure(checkTimedOut
          ? tr('Die Prüfung des Schlüssels hat zu lange gedauert. Bitte versuche es erneut.')
          : tr('Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.'));
        if (selected === 'opencode') renderOpenCodePanel();
        NV.notify(keyCheckError, {kind: 'error'});
        return null;
      }
      opencodeFeedback = {kind: 'error',
        message: tr('Die Aktion ist fehlgeschlagen: {{message}}',
          {message: String(error && error.message || error)})};
      if (selected === 'opencode') renderOpenCodePanel();
      NV.notify(opencodeFeedback.message, {kind: 'error'});
      return null;
    } finally {
      if (checkTimeout !== null) {
        clearTimeout(checkTimeout);
        checkTimeout = null;
      }
      opencodeBusy = false;
      opencodeBusyAction = '';
      if (!NV.stale(token) && selected === 'opencode') renderOpenCodePanel();
    }
  }

  async function installOpenCode() {
    var answer = await openCodePost({action: 'install', consent: true});
    if (openCodePostSkipped(answer)) return;
    installConsentOpen = false;
    if (answer) {
      opencodeFeedback = {kind: 'install',
        message: tr('Installation abgeschlossen.'),
        output: answer.output || ''};
    }
    if (selected === 'opencode') renderOpenCodePanel();
  }

  async function installOpenCodeLocal() {
    var answer = await openCodePost({action: 'install_local', consent: true});
    if (openCodePostSkipped(answer)) return;
    installLocalConsentOpen = false;
    if (answer) {
      opencodeFeedback = {kind: 'install',
        message: tr('Lokale Installation abgeschlossen.'),
        output: answer.output || ''};
    }
    if (selected === 'opencode') renderOpenCodePanel();
  }

  function openCodeSyncWarning(answer) {
    var sync = answer && answer.sync && typeof answer.sync === 'object'
      ? answer.sync : null;
    if (!sync || sync.ok !== false) return '';
    var message = String(sync.message || '').trim();
    return message ? bt(message)
      : tr('OpenCode hat den Schlüssel nicht übernommen.');
  }

  async function addOpenCodeKey(input) {
    keyCheckError = '';
    if (!opencode || !opencode.vault || !opencode.vault.available) {
      NV.notify(tr('Kein Tresorschlüssel verfügbar.'), {kind: 'warning'});
      return;
    }
    var provider = openCodeChosenProvider();
    var secret = input && typeof input.value === 'string' && input.value
      ? input.value : keyDraft;
    if (!provider) {
      NV.notify(tr('Unbekannter Anbieter.'), {kind: 'warning'});
      return;
    }
    if (!secret) {
      NV.notify(tr('Der API-Schlüssel darf nicht leer sein.'), {kind: 'warning'});
      return;
    }
    var answer = await openCodePost({action: 'add_key', provider: provider,
      secret: secret});
    if (openCodePostSkipped(answer)) return;
    if (!answer) return;
    /* GH-419: Ein während des POST neu eingetippter Schlüssel eines anderen
       Anbieters darf durch die Antwort nicht geleert werden. */
    if (keyDraft === secret) keyDraft = '';
    if (input && input.value === secret) input.value = '';
    markProviderGuideDone();
    var syncWarning = openCodeSyncWarning(answer);
    opencodeFeedback = {kind: 'key', message: tr('Schlüssel gespeichert.'),
      warning: syncWarning};
    if (selected === 'opencode') renderOpenCodePanel();
    if (syncWarning) NV.notify(syncWarning, {kind: 'warning'});
    else toast(tr('Schlüssel gespeichert.'));
    if (answer.refresh) openCodeRefreshAfterWrite();
    keyCheckAttempted = '__direct__';
    requestKeyCheck();
  }

  async function createVaultKey() {
    var answer = await openCodePost({action: 'create_vault_key'});
    if (openCodePostSkipped(answer)) return;
    if (!answer) return;
    opencodeFeedback = {kind: 'key',
      message: tr(answer.source === 'existing'
        ? 'Tresorschlüssel ist bereits verfügbar.'
        : 'Tresorschlüssel angelegt.')};
    if (selected === 'opencode') renderOpenCodePanel();
    toast(opencodeFeedback.message);
  }

  async function chooseOpenCodeKey(name) {
    keyCheckError = '';
    var answer = await openCodePost({action: 'select_key', name: name});
    if (openCodePostSkipped(answer)) return;
    if (!answer) return;
    markProviderGuideDone();
    var syncWarning = openCodeSyncWarning(answer);
    opencodeFeedback = {kind: 'key', message: tr('Schlüssel ausgewählt.'),
      warning: syncWarning};
    if (selected === 'opencode') renderOpenCodePanel();
    if (syncWarning) NV.notify(syncWarning, {kind: 'warning'});
    else toast(tr('Schlüssel ausgewählt.'));
    if (answer.refresh) openCodeRefreshAfterWrite();
    keyCheckAttempted = '__direct__';
    requestKeyCheck();
  }

  async function selectOpenCodeModel(model, applyAll) {
    var body = {action: 'select_model', model: model};
    if (applyAll) body.all = true;
    var answer = await openCodePost(body);
    if (openCodePostSkipped(answer)) return;
    if (!answer) return;
    var updated = Array.isArray(answer.updated) ? answer.updated : [];
    var deviating = Array.isArray(answer.deviating_agents)
      ? answer.deviating_agents.map(function (name) { return String(name); })
        .filter(function (name) { return !!name; })
      : [];
    var message;
    if (updated.length === 1) {
      message = tr('Modell gespeichert: 1 Agent aktualisiert.');
    } else if (updated.length) {
      message = tr('Modell gespeichert: {{count}} Agenten aktualisiert.',
        {count: String(updated.length)});
    } else {
      message = tr('Modell gespeichert.');
    }
    opencodeFeedback = {kind: 'key', message: message,
      deviating: deviating, model: String(model)};
    if (selected === 'opencode') renderOpenCodePanel();
    toast(message);
    if (answer.refresh) openCodeRefreshAfterWrite();
  }

  async function testOpenCodeAuth() {
    var answer = await openCodePost({action: 'test_auth'});
    if (openCodePostSkipped(answer)) return;
    if (!answer) return;
    opencodeFeedback = {kind: 'auth', authenticated: !!answer.authenticated,
      providers: Array.isArray(answer.providers) ? answer.providers : [],
      output: answer.output || ''};
    if (selected === 'opencode') renderOpenCodePanel();
  }

  async function testOpenCodeRequest(model) {
    var body = {action: 'test_request', consent: true};
    if (model) body.model = String(model);
    var answer = await openCodePost(body);
    if (openCodePostSkipped(answer)) return;
    testConsentOpen = false;
    testConsentModel = '';
    if (answer) {
      opencodeFeedback = {kind: 'request', result: String(answer.result || ''),
        output: answer.output || ''};
    }
    if (selected === 'opencode') renderOpenCodePanel();
  }

  /* ---------- GH-339: Vibe-Agent ---------- */
  function vibeAgentDefaultPrompt() {
    return String(tr(NV_VIBE_AGENT_DEFAULT_PROMPT));
  }

  function vibeAgentStatusText(current) {
    if (current && current.configured) {
      return tr('Vibe-Agent „{{name}}“ ist eingerichtet.',
        {name: String(current.name || '')});
    }
    return tr('Noch kein Vibe-Agent eingerichtet.');
  }

  function renderVibeAgentPanel() {
    if (!vibeAgent) {
      var pending = [el('h2', {}, tr('Vibe-Agent'))];
      if (vibeAgentError) {
        pending.push(openCodeAlert(vibeAgentError));
      } else {
        pending.push(el('p', {class: 'nv-muted',
          'data-nv-vibe-agent-loading': ''}, tr('Lade Vibe-Agent …')));
      }
      panel.replaceChildren.apply(panel, pending);
      syncGuidePolling();
      return;
    }
    var parts = [el('h2', {}, tr('Vibe-Agent'))];
    if (vibeAgentError) parts.push(openCodeAlert(vibeAgentError));
    var data = vibeAgent || {};
    var current = data.vibe_agent && typeof data.vibe_agent === 'object'
      ? data.vibe_agent : {};
    var agentModels = Array.isArray(data.models) ? data.models : [];
    var configured = !!current.configured;
    var state = configured ? 'done' : 'open';
    parts.push(el('p', {class: 'nv-setup-state'},
      el('span', {class: 'nv-pill nv-setup-pill', 'data-state': state},
        nvSetupStateLabel(state))));
    parts.push(el('p', {class: 'nv-setup-message',
      'data-nv-vibe-agent-status': '', 'data-state': state},
      vibeAgentStatusText(current)));
    /* GH-383: ist der Agent eingerichtet, bleibt nur die Zusammenfassung;
       das Anlege-Formular wird gar nicht erst aufgebaut. */
    if (!configured) {
      parts.push(el('p', {class: 'nv-muted'}, tr('Der Vibe-Agent ist der zentrale Agent für alle Projekte. Modus, Rechte und Subagenten-Freigaben setzt Vibe automatisch.')));
      parts.push(el('p', {class: 'nv-vibe-agent-model-help nv-muted',
        'data-nv-vibe-agent-model-help': ''},
        tr('Wähle zuerst ein Modell und klicke dann auf „Vibe-Agent anlegen“. Als zentraler Agent plant, koordiniert und prüft er alle Projekte und kann ohne Modell nicht arbeiten. Sein Modell gilt als Standard, solange ein Projekt oder Team nichts anderes vorgibt.')));

      var nameInput = el('input', {type: 'text', 'data-nv-vibe-agent-name': '',
        autocomplete: 'off'});
      nameInput.value = vibeAgentDraft.name;
      nameInput.addEventListener('input', function () {
        vibeAgentDraft.name = nameInput.value;
      });
      parts.push(el('label', {class: 'nv-setup-field'},
        el('span', {}, tr('Name des Vibe-Agenten')), nameInput));

      var modelsBlock = el('div', {class: 'nv-opencode-section',
        'data-nv-vibe-agent-models': ''},
        el('p', {class: 'nv-setup-field-label'}, tr('Modell auswählen')));
      if (!agentModels.length) {
        modelsBlock.append(el('p', {class: 'nv-muted',
          'data-nv-vibe-agent-no-models': ''},
          tr('Keine nutzbaren Modelle. Richte zuerst den OpenCode-Schritt ein – mindestens ein verbundener Anbieter.')));
        modelsBlock.append(el('a', {class: 'nv-opencode-link',
          href: '#/setup/opencode'}, tr('Zum OpenCode-Schritt')));
      } else {
        var modelRow = el('div', {class: 'nv-opencode-actions'});
        agentModels.forEach(function (row) {
          if (!row || !row.id) return;
          var id = String(row.id);
          var selected = id === vibeAgentDraft.model;
          var button = el('button', {class: 'nv-btn' + (selected ? ' nv-primary' : ''),
            type: 'button', 'data-nv-vibe-agent-model': id,
            'aria-pressed': selected ? 'true' : 'false',
            on: {click: function () { chooseVibeAgentModel(id); }}}, id);
          modelRow.append(button);
        });
        modelsBlock.append(modelRow);
      }
      parts.push(modelsBlock);

      var promptInput = el('textarea', {'data-nv-vibe-agent-prompt': ''});
      promptInput.value = vibeAgentDraft.prompt;
      promptInput.disabled = !vibeAgentDraft.model;
      promptInput.addEventListener('input', function () {
        vibeAgentDraft.prompt = promptInput.value;
      });
      parts.push(el('label', {class: 'nv-setup-field'},
        el('span', {}, tr('Prompt für den Vibe-Agenten')), promptInput));

      var create = el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-vibe-agent-create': '',
        on: {click: function () { createVibeAgent(); }}},
        tr('Vibe-Agent anlegen'));
      create.disabled = vibeAgentBusy || !agentModels.length;
      parts.push(el('div', {class: 'nv-opencode-actions'}, create));
    }


    panel.replaceChildren(el('div', {class: 'nv-vibe-agent',
      'data-nv-vibe-agent': ''}, parts));
    syncGuidePolling();
  }

  function chooseVibeAgentModel(model) {
    if (vibeAgentBusy) return;
    vibeAgentDraft.model = String(model || '');
    if (!vibeAgentDraft.prompt.trim()) {
      vibeAgentDraft.prompt = vibeAgentDefaultPrompt();
    }
    renderVibeAgentPanel();
  }

  async function loadVibeAgent() {
    if (NV.stale(token) || vibeAgentLoading) return;
    vibeAgentLoading = true;
    try {
      var payload = await api('/api/setup/vibe_agent');
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false) {
        vibeAgent = payload;
        vibeAgentError = '';
      } else {
        vibeAgentError = tr('Vibe-Agent konnte nicht geladen werden.');
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      vibeAgentError = tr('Vibe-Agent konnte nicht geladen werden.');
    } finally {
      vibeAgentLoading = false;
      if (!NV.stale(token) && selected === 'vibe_agent') renderVibeAgentPanel();
    }
  }

  async function createVibeAgent() {
    if (vibeAgentBusy || NV.stale(token)) return;
    var nameInput = panel.querySelector('[data-nv-vibe-agent-name]');
    var promptInput = panel.querySelector('[data-nv-vibe-agent-prompt]');
    var body = {
      name: nameInput ? String(nameInput.value) : vibeAgentDraft.name,
      model: vibeAgentDraft.model,
      prompt: promptInput ? String(promptInput.value) : vibeAgentDraft.prompt
    };
    if (!body.model) {
      NV.notify(tr('Bitte zuerst ein Modell wählen.'), {kind: 'warning'});
      return;
    }
    vibeAgentBusy = true;
    try {
      var answer = await api('/api/setup/vibe_agent', body);
      if (NV.stale(token)) return;
      if (!answer || answer.ok === false) {
        var message = answer && answer.error && answer.error.message
          ? String(answer.error.message) : '';
        NV.notify(message || tr('Der Vibe-Agent konnte nicht angelegt werden.'),
          {kind: 'error'});
        return;
      }
      vibeAgentDraft.name = String(answer.name || body.name);
      vibeAgentDraft.model = String((answer.vibe_agent || {}).model || body.model);
      vibeAgent = {ok: true, vibe_agent: answer.vibe_agent || {},
        models: Array.isArray(answer.models) ? answer.models
          : (vibeAgent && Array.isArray(vibeAgent.models) ? vibeAgent.models : [])};
      if (typeof NV.refreshVibeAgentWarning === 'function') {
        NV.refreshVibeAgentWarning();
      }
      await syncOnce();
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      NV.notify(tr('Der Vibe-Agent konnte nicht angelegt werden.'),
        {kind: 'error'});
    } finally {
      vibeAgentBusy = false;
      if (!NV.stale(token) && selected === 'vibe_agent') renderVibeAgentPanel();
    }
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
      var rows = Array.isArray(systemcheck) ? systemcheck : [];
      var failed = rows.filter(function (row) {
        return row && !row.ok && String(row.group || '') === 'required';
      }).length;
      var hasOptionalFailure = rows.some(function (row) {
        return row && !row.ok && String(row.group || '') === 'optional';
      });
      parts.push(el('p', {class: 'nv-systemcheck-summary',
        'data-nv-systemcheck-summary': failed ? 'attention' : 'ready'},
        nvDoctorSummary(failed, hasOptionalFailure)));
      if (systemcheckRestartRequired) {
        parts.push(el('div', {class: 'nv-opencode-banner', 'data-state': 'warn',
          'data-nv-systemcheck-restart': '', role: 'status'},
          el('p', {}, tr('Eine frische Neuprüfung war nicht möglich. Das Dashboard muss neu gestartet werden: vibe ui stop und vibe ui start.'))));
      }
      parts.push(el('div', {class: 'nv-opencode-actions'},
        el('button', {class: 'nv-btn', type: 'button',
          'data-nv-doctor-recheck': '',
          on: {click: async function () {
            /* GH-369: Erst die frische Systemprüfung, dann der Sync. Beide
               lösen serverseitig einen frischen Doctor-Lauf aus; seriell
               statt parallel. */
            await loadSystemcheck();
            await syncOnce();
          }}}, tr('Erneut prüfen'))));
      var requiredMissing = rows.some(function (row) {
        return row && String(row.group || '') === 'required' && !row.ok;
      });
      if (requiredMissing) parts.push(guideCardNode('packages'));
      ['required', 'optional'].forEach(function (group) {
        var groupRows = rows.filter(function (row) {
          return String((row && row.group) || '') === group;
        });
        if (groupRows.length) parts.push(nvDoctorGroup(group, groupRows));
      });
    }
    panel.replaceChildren(el('div', {class: 'nv-systemcheck', 'data-nv-systemcheck': ''},
      parts));
    syncGuidePolling();
  }

  async function loadSystemcheck() {
    if (NV.stale(token) || systemcheckLoading) return;
    systemcheckLoading = true;
    try {
      var payload = await api('/api/doctor');
      if (NV.stale(token)) return;
      var doctor = payload && typeof payload === 'object' && !Array.isArray(payload)
        ? payload : {};
      systemcheck = Array.isArray(payload) ? payload
        : (Array.isArray(doctor.entries) ? doctor.entries : []);
      /* GH-369: Der Server setzt ``restart_required`` nur, wenn die frische
         Auswertung fehlschlug und eine Pflichtprüfung fehlt. Der Fallback
         für Antworten ohne dieses Feld folgt derselben Bedingung. */
      var requiredMissing = systemcheck.some(function (row) {
        return row && String(row.group || '') === 'required' && !row.ok;
      });
      systemcheckRestartRequired = typeof doctor.restart_required === 'boolean'
        ? doctor.restart_required
        : (doctor.fresh === false && requiredMissing);
      systemcheckError = '';
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      systemcheckRestartRequired = false;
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

  function securityAvailable() {
    return el('p', {class: 'nv-security-available',
      'data-nv-sandbox-available': ''},
      tr('Sandbox verfügbar (bubblewrap ist installiert).'));
  }

  function securityUnavailable() {
    return [
      el('div', {class: 'nv-opencode-banner', 'data-state': 'warn',
        'data-nv-sandbox-unavailable': ''},
        el('p', {}, tr('Auf diesem System ist keine Sandbox verfügbar.')),
        el('p', {}, tr('Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker werden nicht als Sandbox verwendet.')),
        el('p', {}, tr('Unter Windows kannst du Vibe in WSL betreiben und dort bubblewrap installieren; auf macOS gibt es derzeit keine Sandbox.')))
    ];
  }

  function securityNoBwrap(platform) {
    var nodes = [
      el('div', {class: 'nv-opencode-banner', 'data-state': 'warn',
        'data-nv-sandbox-missing': ''},
        el('p', {}, tr('Auf diesem System ist keine Sandbox verfügbar.')),
        el('p', {}, tr('Bubblewrap ist die einzige Sandbox in Vibe; Podman und Docker werden nicht als Sandbox verwendet.')))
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
    nodes.push(el('p', {class: 'nv-muted', 'data-nv-sandbox-sudo': ''},
      platform.sudo === false
        ? tr('Dieses Konto hat keine Adminrechte (sudo). Der Befehl braucht Administratorrechte; bitte eine Administratorin oder einen Administrator ausführen lassen.')
        : tr('Der Befehl braucht Administratorrechte (sudo).')));
    nodes.push(el('div', {class: 'nv-opencode-guide nv-sandbox-no-admin',
      'data-nv-sandbox-no-admin': ''},
      el('p', {class: 'nv-opencode-guide-title'},
        tr('Ohne Adminrechte ohne Sandbox weiterfahren')),
      el('p', {}, tr('Ohne Sandbox laufen Agenten ohne Schreibgrenze: Sie lesen und schreiben überall, wo dieses Konto Zugriff hat – nicht nur im Projektordner.')),
      el('p', {}, tr('Das gilt für diese Installation, solange bubblewrap fehlt, und nicht nur in einer Testumgebung. Eine weitere Sandbox-Option gibt es derzeit nicht.')),
      el('p', {}, tr('Mit dem Häkchen unten setzt du ohne Sandbox fort; das Warnsymbol ⚠ in der Kopfzeile bleibt, bis eine Sandbox aktiv ist.'))));
    nodes.push(el('div', {class: 'nv-opencode-guide nv-sandbox-prerequisites',
      'data-nv-sandbox-prerequisites': ''},
      el('p', {}, tr('Voraussetzungen: Die Sandbox braucht bubblewrap und Adminrechte (sudo); ohne Administratorrechte ist sie nicht aktivierbar. Der Installationsbefehl braucht eine Administratorin, einen Administrator oder eure IT.'))));
    nodes.push(el('div', {class: 'nv-opencode-guide nv-sandbox-limits',
      'data-nv-sandbox-limits': ''},
      el('p', {}, tr('Ohne Sandbox läuft der Agent ohne Schreibgrenze: Er darf überall schreiben, wo dieses Konto Zugriff hat – im Projektordner, in Home, in anderen Projekten und sogar in .vibe-Dateien. Damit entfallen der Schutz von .vibe und die Schreibgrenze für Läufe und die Paketprüfung. Lesen und Netzwerk sind auch mit Sandbox nicht eingeschränkt und bleiben erlaubt.'))));
    nodes.push(el('div', {class: 'nv-opencode-guide nv-sandbox-fallback',
      'data-nv-sandbox-fallback': ''},
      el('p', {}, tr('Es gibt keinen user-lokalen oder containerbasierten Fallback: Podman und Docker werden nicht als Sandbox verwendet.'))));
    return nodes;
  }

  function securityAllToggle() {
    var summary = nvSecuritySandboxAll(security);
    var platform = nvSecurityPlatform(security);
    var checkbox = el('input', {type: 'checkbox', 'data-nv-sandbox-all': '',
      on: {change: function () { setSandboxAll(checkbox.checked); }}});
    checkbox.checked = !!summary.enabled;
    checkbox.disabled = !platform.available || summary.total === 0;
    return el('div', {class: 'nv-security-all'},
      el('label', {class: 'nv-security-all-line'},
        checkbox,
        el('span', {}, tr('Sandbox für alle Projekte einschalten'))));
  }

  function securityHelp() {
    return el('details', {class: 'nv-security-help', 'data-nv-sandbox-help': ''},
      el('summary', {}, tr('Mehr über die Sandbox')),
      el('div', {class: 'nv-security-help-body'},
        el('p', {}, tr('Die Sandbox ist eine Schreibgrenze, keine vollständige Isolation. Sie begrenzt, wo der Agent schreiben darf; Lesen ist nicht eingeschränkt, und Netzwerk bleibt erlaubt. Der .vibe-Ordner des Projekts bleibt schreibgeschützt.')),
        el('p', {}, tr('Schalte die Sandbox pro Projekt in den Einstellungen mit „Einschalten“ oder über den Schalter für alle Projekte ein; wenn ein Build Caches braucht, trage sie als Sandbox-Werkzeuge in den Projekt-Einstellungen oder in der Konfiguration ein.'))));
  }

  function securityConsentBlock(required) {
    if (!required) return null;
    var consent = nvSecurityConsent(security);
    var checkbox = el('input', {type: 'checkbox', 'data-nv-sandbox-consent': '',
      on: {change: function () { setSandboxConsent(checkbox.checked); }}});
    checkbox.checked = consent.given;
    var nodes = [];
    if (!consent.given) {
      nodes.push(el('p', {class: 'nv-security-consent-required',
        'data-nv-sandbox-consent-required': ''},
        tr('Zustimmung erforderlich, um fortzufahren.')));
    }
    nodes.push(el('label', {class: 'nv-security-consent-line'},
      checkbox,
      el('span', {}, tr('Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.'))));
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
      var consent = nvSecurityConsent(security);
      var required = nvSecurityConsentRequired(security);
      parts.push(el('h3', {class: 'nv-security-title'}, tr('Sandbox')));
      parts.push(el('p', {class: 'nv-opencode-intro',
        'data-nv-sandbox-explanation': ''},
        tr('Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.')));
      if (platform.state === 'linux_bwrap') {
        parts.push(securityAvailable());
        var project = securitySelectedProject();
        if (project) parts = parts.concat([securityProjectControls(project)]);
        else parts.push(el('p', {class: 'nv-muted'}, tr('Noch kein Projekt vorhanden.')));
      } else if (platform.state === 'linux_no_bwrap') {
        parts = parts.concat(securityNoBwrap(platform));
      } else {
        parts = parts.concat(securityUnavailable());
      }
      parts.push(securityAllToggle());
      parts.push(securityHelp());
      var consentBlock = securityConsentBlock(required);
      if (consentBlock) parts.push(consentBlock);
      var continueButton = el('button', {class: 'nv-btn nv-primary',
        type: 'button', 'data-nv-security-continue': '',
        on: {click: function () { NV.navigate('#/setup/workspace'); }}},
        tr('Weiter'));
      continueButton.disabled = !!(required && !consent.given);
      parts.push(el('div', {class: 'nv-setup-actions'}, continueButton));
    }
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

  async function refreshSecurityView() {
    try {
      var payload = await api('/api/setup/security');
      if (NV.stale(token)) return;
      if (payload && payload.ok !== false && payload.platform) {
        security = payload;
        securityChooseProject();
        NV.applySandboxWarning(payload);
      }
    } catch (error) {
      // Die vorhandene Sicht bleibt nutzbar; der nächste Aufruf korrigiert sie.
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
        NV.notify(bt(answer.message) || tr('Die Aktion ist fehlgeschlagen.'),
          {kind: 'error'});
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      NV.notify(tr('Die Aktion ist fehlgeschlagen: {{message}}',
        {message: String(error && error.message || error)}), {kind: 'error'});
    } finally {
      securityBusy = false;
      if (!NV.stale(token) && selected === 'security') {
        // GH-337: sandbox_all, Zustandspflicht und "Weiter" neu ableiten.
        await refreshSecurityView();
        renderSecurityPanel();
      }
      NV.refreshSandboxWarning();
    }
  }

  function applySandboxAllLocally(enabled) {
    if (!security) return;
    var summary = nvSecuritySandboxAll(security);
    nvSecurityProjects(security).forEach(function (project) {
      if (!project || project.prepared === false || project.demo) return;
      var sandbox = project.sandbox && typeof project.sandbox === 'object'
        ? project.sandbox : {};
      project.sandbox = Object.assign({}, sandbox, {
        enabled: enabled,
        state: enabled ? 'on' : 'off'
      });
    });
    var platform = nvSecurityPlatform(security);
    var total = summary.total;
    security.sandbox_all = {
      enabled: !!(platform.available && total > 0 && enabled),
      total: total,
      on: enabled ? total : 0
    };
    security.consent_required = !(platform.available
      && (total === 0 || enabled));
  }

  async function setSandboxAll(enabled) {
    if (securityBusy || NV.stale(token)) return;
    enabled = !!enabled;
    securityBusy = true;
    // Sofort sichtbar machen; die Antwort ersetzt die Sicht gleich darauf.
    applySandboxAllLocally(enabled);
    if (!NV.stale(token) && selected === 'security') renderSecurityPanel();
    try {
      var answer = await api('/api/setup/security',
        {action: 'sandbox_all', enabled: enabled});
      if (NV.stale(token)) return;
      var view = nvSecurityView(answer);
      if (view) {
        security = view;
        securityChooseProject();
        NV.applySandboxWarning(security);
      } else {
        await refreshSecurityView();
      }
      if (answer && answer.message && answer.ok === false) {
        NV.notify(bt(answer.message), {kind: 'error'});
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      await refreshSecurityView();
      NV.notify(tr('Die Aktion ist fehlgeschlagen: {{message}}',
        {message: String(error && error.message || error)}), {kind: 'error'});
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
      NV.notify(tr('Die Aktion ist fehlgeschlagen: {{message}}',
        {message: String(error && error.message || error)}), {kind: 'error'});
    } finally {
      securityBusy = false;
      if (!NV.stale(token) && selected === 'security') renderSecurityPanel();
    }
  }

  /* ---------- GH-292: gemeinsame Projektliste für Projekt und Paket ---------- */
  function ensureSelectedProject() {
    var names = projects.map(function (row) {
      return String((row && row.name) || '');
    });
    if (names.indexOf(selectedProject) === -1) {
      selectedProject = names[0] || '';
    }
    return selectedProject;
  }

  function selectedProjectName() {
    return ensureSelectedProject();
  }

  async function loadMeta() {
    if (NV.stale(token) || metaLoading) return;
    metaLoading = true;
    metaError = '';
    try {
      try {
        var projectRows = await api('/api/projects');
        if (NV.stale(token)) return;
        projects = Array.isArray(projectRows) ? projectRows : [];
      } catch (error) {
        if (NV.stale(token) || (error && error.status === 403)) return;
        projects = [];
        metaError = tr('Projekte konnten nicht geladen werden.');
      }
      try {
        var serverTypes = await api('/api/types');
        if (NV.stale(token)) return;
        var list = Array.isArray(serverTypes) ? serverTypes
          : (Array.isArray(serverTypes && serverTypes.types)
            ? serverTypes.types : []);
        types = [];
        list.forEach(function (item) {
          var name = nvSetupTypeName(item);
          if (name && types.indexOf(name) === -1) types.push(name);
        });
      } catch (error) {
        if (NV.stale(token) || (error && error.status === 403)) return;
        types = [];
        if (!metaError) {
          metaError = tr('Projekttypen konnten nicht geladen werden.');
        }
      }
      if (!types.length) types = ['generic'];
      metaLoaded = true;
      ensureSelectedProject();
    } finally {
      metaLoading = false;
      if (!NV.stale(token)) {
        if (selected === 'finish') renderFinishPanel();
      }
    }
  }

  /* ---------- GH-292: Entwicklungsordner ---------- */
  function setupField(id, labelKey, control, errorNode, hintNode) {
    var nodes = [el('label', {for: id}, tr(labelKey)), control];
    if (hintNode) nodes.push(hintNode);
    if (errorNode) nodes.push(errorNode);
    return el('div', {class: 'nv-setup-field'}, nodes);
  }

  function workspaceProjectCount(n) {
    return Number(n) === 1
      ? tr('{{n}} Projekt', {n: n})
      : tr('{{n}} Projekte', {n: n});
  }

  function workspaceRootRow(row, total) {
    var path = String((row && row.path) || '');
    var fixed = !!(row && row.fixed);
    var count = Array.isArray(row && row.projects) ? row.projects.length : 0;
    var nodes = [
      el('code', {class: 'nv-workspace-root-path', title: path}, path),
      el('span', {class: 'nv-workspace-root-meta'},
        workspaceProjectCount(count))
    ];
    if (fixed) {
      nodes.push(el('span', {class: 'nv-pill nv-type',
        'data-nv-workspace-fixed': ''}, tr('Standardordner')));
    }
    /* GH-316: Der Standardordner ist entfernbar, sobald ein weiterer Root ihn
       als neuen Standard übernehmen kann. */
    if (!fixed || Number(total) > 1) {
      nodes.push(el('button', {class: 'nv-btn nv-ghost nv-compact',
        type: 'button', 'data-nv-workspace-remove': '',
        'aria-label': tr('Ordner entfernen'), title: tr('Ordner entfernen'),
        on: {click: function () {
          if (fixed) workspaceConfirmRemove(path);
          else workspaceAction('remove', path);
        }}},
        tr('Entfernen')));
    }
    return el('div', {class: 'nv-workspace-root-row',
      'data-nv-workspace-root': path}, nodes);
  }

  function workspaceNextRoot(path) {
    var list = Array.isArray(roots) ? roots : [];
    for (var index = 0; index < list.length; index += 1) {
      var candidate = String((list[index] && list[index].path) || '');
      if (candidate && candidate !== path) return candidate;
    }
    return '';
  }

  function workspaceConfirmRemove(path) {
    var next = workspaceNextRoot(path);
    var message = next
      ? tr('Der Standardordner {{path}} wird aus der Konfiguration entfernt. {{next}} wird der neue Standardordner. Dateien und Ordner auf der Festplatte bleiben erhalten.', {path: path, next: next})
      : tr('Der Standardordner {{path}} wird aus der Konfiguration entfernt. Dateien und Ordner auf der Festplatte bleiben erhalten.', {path: path});
    NV.confirmView({
      title: tr('Standardordner entfernen?'),
      message: el('p', {}, message),
      confirmLabel: tr('Entfernen'),
      danger: true,
      onConfirm: function () { workspaceAction('remove', path); }
    });
  }

  function workspaceBrowserFallback() {
    var list = Array.isArray(roots) ? roots : [];
    for (var index = 0; index < list.length; index += 1) {
      var candidate = String((list[index] && list[index].path) || '');
      if (candidate) return candidate;
    }
    return '~';
  }

  function workspaceBrowserStart(value) {
    var raw = String(value == null ? '' : value).trim();
    return raw || workspaceBrowserFallback();
  }

  function workspaceBrowserClose() {
    workspaceBrowserOpen = false;
    workspaceBrowserEntries = [];
    workspaceBrowserName = '';
    workspaceBrowserError = '';
    workspaceBrowserExplicit = false;
    if (selected === 'workspace') renderWorkspacePanel();
  }

  function workspaceBrowserSelectFolder() {
    if (!workspaceBrowserPath) return;
    rootDraft = workspaceBrowserPath;
    workspaceBrowserOpen = false;
    workspaceBrowserEntries = [];
    workspaceBrowserError = '';
    if (selected === 'workspace') renderWorkspacePanel();
  }

  function openWorkspaceBrowser(value) {
    if (NV.stale(token)) return;
    workspaceBrowserExplicit = !!String(value == null ? '' : value).trim();
    var start = workspaceBrowserStart(value);
    workspaceBrowserOpen = true;
    workspaceBrowserPath = start;
    workspaceBrowserParent = '';
    workspaceBrowserEntries = [];
    workspaceBrowserName = '';
    workspaceBrowserError = '';
    workspaceBrowserBusy = false;
    if (selected === 'workspace') renderWorkspacePanel();
    workspaceBrowserNavigate(start);
  }

  async function workspaceBrowserNavigate(target, triedFallback) {
    if (NV.stale(token)) return;
    var path = String(target == null ? '' : target).trim();
    if (!path) path = workspaceBrowserFallback();
    var seq = ++workspaceBrowserSeq;
    workspaceBrowserBusy = true;
    workspaceBrowserError = '';
    if (selected === 'workspace') renderWorkspacePanel();
    try {
      var data = await api('/api/fs?path=' + encodeURIComponent(path));
      if (NV.stale(token) || seq !== workspaceBrowserSeq) return;
      workspaceBrowserPath = String((data && data.path) || path);
      workspaceBrowserParent = String((data && data.parent) || '');
      workspaceBrowserEntries = data && Array.isArray(data.entries)
        ? data.entries : [];
      workspaceBrowserError = '';
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)
          || seq !== workspaceBrowserSeq) return;
      if (!triedFallback && !workspaceBrowserExplicit) {
        var fallback = workspaceBrowserFallback();
        if (fallback && fallback !== path) {
          workspaceBrowserNavigate(fallback, true);
          return;
        }
      }
      workspaceBrowserEntries = [];
      workspaceBrowserParent = '';
      workspaceBrowserPath = path;
      workspaceBrowserError = nvSetupErrorMessage(null, error, NV_FS_ERRORS,
        {path: path});
    } finally {
      if (NV.stale(token) || seq !== workspaceBrowserSeq) return;
      workspaceBrowserBusy = false;
      if (selected === 'workspace') renderWorkspacePanel();
    }
  }

  async function workspaceBrowserMkdir(nameValue) {
    if (workspaceBrowserBusy || NV.stale(token)) return;
    var name = String(nameValue == null ? '' : nameValue).trim();
    workspaceBrowserError = '';
    if (!name) {
      workspaceBrowserError = tr('Name fehlt.');
      if (selected === 'workspace') renderWorkspacePanel();
      return;
    }
    if (name.indexOf('/') !== -1 || name.indexOf('\\') !== -1) {
      workspaceBrowserError = tr('Der Name darf keine Schrägstriche enthalten.');
      if (selected === 'workspace') renderWorkspacePanel();
      return;
    }
    var base = workspaceBrowserPath || workspaceBrowserFallback();
    var target = base.replace(/[\\/]+$/, '') + '/' + name;
    workspaceBrowserBusy = true;
    if (selected === 'workspace') renderWorkspacePanel();
    try {
      var answer = await api('/api/fs', {action: 'mkdir', path: target});
      if (NV.stale(token)) return;
      if (!answer || answer.ok === false) {
        workspaceBrowserError = nvSetupErrorMessage(answer, null,
          NV_FS_ERRORS, {path: target});
        return;
      }
      workspaceBrowserName = '';
      await workspaceBrowserNavigate(String(answer.path || target), true);
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      workspaceBrowserError = nvSetupErrorMessage(null, error,
        NV_FS_ERRORS, {path: target});
    } finally {
      workspaceBrowserBusy = false;
      if (!NV.stale(token) && selected === 'workspace') {
        renderWorkspacePanel();
      }
    }
  }

  function renderWorkspaceBrowser() {
    var pathNode = el('code', {class: 'nv-workspace-browser-path',
      'data-nv-workspace-browser-path': '', title: workspaceBrowserPath},
      workspaceBrowserPath || tr('Lade Ordner …'));
    var up = el('button', {class: 'nv-btn nv-compact', type: 'button',
      'data-nv-workspace-browser-up': '',
      on: {click: function () {
        workspaceBrowserNavigate(workspaceBrowserParent);
      }}}, tr('Nach oben'));
    up.disabled = workspaceBrowserBusy || !workspaceBrowserParent;
    var close = el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-workspace-browser-close': '',
      on: {click: workspaceBrowserClose}}, tr('Schließen'));
    var entries;
    if (workspaceBrowserEntries.length) {
      entries = el('div', {class: 'nv-workspace-browser-entries'},
        workspaceBrowserEntries.map(function (entry) {
          var entryPath = String((entry && entry.path) || '');
          var entryName = String((entry && entry.name) || entryPath);
          return el('button', {class: 'nv-workspace-browser-entry',
            type: 'button', 'data-nv-workspace-browser-entry': '',
            'data-nv-path': entryPath,
            on: {click: function () {
              workspaceBrowserNavigate(entryPath);
            }}}, entryName);
        }));
    } else {
      entries = el('p', {class: 'nv-muted nv-workspace-browser-empty'},
        tr(workspaceBrowserBusy ? 'Lade Ordner …' : 'Keine Unterordner.'));
    }
    var nameInput = el('input', {id: 'nv-workspace-browser-name',
      type: 'text', 'data-nv-workspace-browser-name': '',
      autocomplete: 'off', value: workspaceBrowserName,
      placeholder: tr('Neuer Ordnername')});
    nameInput.addEventListener('input', function () {
      workspaceBrowserName = nameInput.value;
    });
    var mkdir = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-workspace-browser-mkdir': '',
      on: {click: function () { workspaceBrowserMkdir(nameInput.value); }}},
      tr('Ordner anlegen'));
    mkdir.disabled = workspaceBrowserBusy;
    var select = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-workspace-browser-select': '',
      on: {click: workspaceBrowserSelectFolder}},
      tr('Diesen Ordner wählen'));
    select.disabled = workspaceBrowserBusy || !workspaceBrowserPath;
    var errorNode = el('p', {class: 'nv-form-error nv-workspace-browser-error',
      'data-nv-workspace-browser-error': '', role: 'alert',
      'aria-live': 'assertive'}, workspaceBrowserError);
    if (!workspaceBrowserError) errorNode.setAttribute('hidden', '');
    return el('div', {class: 'nv-workspace-browser',
      'data-nv-workspace-browser': ''},
      el('div', {class: 'nv-workspace-browser-head'}, pathNode, up, close),
      entries,
      el('div', {class: 'nv-workspace-browser-create'},
        el('label', {for: 'nv-workspace-browser-name'}, tr('Neuer Ordner')),
        nameInput,
        mkdir),
      errorNode,
      el('div', {class: 'nv-setup-actions'}, select));
  }

  /* GH-338: Die effektiven Pfade des Setups aus ``GET /api/paths``. Fehlt
     die Antwort, nennt der Schritt den Grund, ohne die übrige Bedienung zu
     blockieren. */
  function renderWorkspaceSetup() {
    var node = el('div', {class: 'nv-workspace-setup',
      id: 'nv-workspace-setup'});
    if (setupPaths) {
      node.setAttribute('data-nv-workspace-setup', '');
      node.append(el('dl', {class: 'nv-workspace-setup-list'},
        NV_WORKSPACE_SETUP_PATHS.map(function (entry) {
          var value = setupPaths[entry.role] == null
            ? '' : String(setupPaths[entry.role]);
          return el('div', {class: 'nv-workspace-setup-row',
            'data-nv-workspace-setup-path': entry.role},
            el('dt', {class: 'nv-workspace-setup-label'},
              tr(entry.label)),
            el('dd', {class: 'nv-workspace-setup-value'}, value));
        })));
    } else if (setupPathsError) {
      node.append(el('p', {class: 'nv-muted nv-workspace-setup-note',
        'data-nv-workspace-setup-error': ''}, setupPathsError));
    } else {
      node.append(el('p', {class: 'nv-muted nv-workspace-setup-note',
        'data-nv-workspace-setup-loading': ''},
        tr('Lade Installationspfade …')));
    }
    return node;
  }

  function renderWorkspacePanel() {
    var example = nvSetupExamplePath();
    var input = el('input', {id: 'nv-workspace-path', type: 'text',
      'data-nv-workspace-input': '', value: rootDraft,
      placeholder: example,
      'aria-describedby': 'nv-workspace-setup nv-workspace-error'});
    input.addEventListener('input', function () {
      rootDraft = input.value;
    });
    var add = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-workspace-add': '',
      on: {click: function () {
        workspaceAction('add', input.value || rootDraft);
      }}},
      tr('Hinzufügen'));
    add.disabled = workspaceBusy;
    var scan = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-workspace-scan': '',
      on: {click: function () { workspaceAction('scan', ''); }}},
      tr('Neu einlesen'));
    scan.disabled = workspaceBusy;
    var browse = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-workspace-browse': '',
      on: {click: function () {
        openWorkspaceBrowser(input.value || rootDraft);
      }}},
      tr('Durchsuchen'));
    browse.disabled = workspaceBusy;
    var errorNode = el('p', {class: 'nv-form-error nv-workspace-error',
      id: 'nv-workspace-error', 'data-nv-workspace-error': '',
      role: 'alert', 'aria-live': 'assertive'}, workspaceError);
    if (!workspaceError) errorNode.setAttribute('hidden', '');
    var parts = [
      el('h2', {}, tr('Entwicklungsordner')),
      el('p', {class: 'nv-workspace-explanation',
        'data-nv-workspace-explanation': ''},
        tr('Vibe sucht dort nach Git-Projekten. Es führt keine Befehle aus und löscht nichts. Entfernen aus der Liste löscht keine Dateien. Der Ordner enthält Ihre Projektordner als Unterordner; ist der Ordner selbst ein Repository, zählt er als Projekt.')),
      renderWorkspaceSetup()
    ];
    if (rootsError) parts.push(el('p', {class: 'nv-form-error',
      'data-nv-workspace-load-error': ''}, rootsError));
    if (!roots) {
      if (!rootsError) {
        parts.push(el('p', {class: 'nv-muted',
          'data-nv-workspace-loading': ''}, tr('Lade Entwicklungsordner …')));
      }
    } else if (!roots.length) {
      parts.push(el('p', {class: 'nv-muted',
        'data-nv-workspace-empty': ''},
        tr('Noch kein Entwicklungsordner eingebunden.')));
    } else {
      parts.push(el('div', {class: 'nv-workspace-roots',
        'data-nv-workspace-roots': ''}, roots.map(function (row) {
          return workspaceRootRow(row, roots.length);
        })));
    }
    parts.push(setupField('nv-workspace-path', 'Ordner hinzufügen', input));
    parts.push(el('div', {class: 'nv-setup-actions'},
      add, browse, scan));
    parts.push(errorNode);
    if (workspaceMissingPath) {
      var create = el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-workspace-create': '',
        on: {click: function () { workspaceCreateMissing(); }}},
        tr('Ordner anlegen und hinzufügen'));
      create.disabled = workspaceBusy;
      parts.push(create);
    }
    if (workspaceBrowserOpen) parts.push(renderWorkspaceBrowser());
    panel.replaceChildren(el('div', {class: 'nv-workspace',
      'data-nv-workspace': ''}, parts));
  }

  async function loadRoots() {
    if (NV.stale(token) || rootsLoading) return;
    rootsLoading = true;
    try {
      var payload = await api('/api/roots');
      if (NV.stale(token)) return;
      if (Array.isArray(payload)) roots = payload;
      else if (payload && Array.isArray(payload.roots)) roots = payload.roots;
      else roots = [];
      rootsError = '';
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      rootsError = tr('Entwicklungsordner konnten nicht geladen werden.');
    } finally {
      rootsLoading = false;
      if (!NV.stale(token) && selected === 'workspace') {
        renderWorkspacePanel();
      } else if (!NV.stale(token) && selected === 'finish') {
        /* GH-378: Die Ordnerauswahl im Erstprojekt-Formular wartet auf die
           Root-Liste; nach dem Nachladen die Karte neu zeichnen. */
        renderFinishPanel();
      }
    }
  }

  /* GH-338: Die effektiven Pfade des Setups sind schreibfrei. Ein Fehler
     blockiert den Schritt nicht; die Meldung ersetzt nur die Werte. */
  async function loadSetupPaths() {
    if (NV.stale(token) || setupPathsLoading) return;
    setupPathsLoading = true;
    try {
      var payload = await api('/api/paths');
      if (NV.stale(token)) return;
      var paths = payload && payload.paths;
      if (paths && typeof paths === 'object') {
        setupPaths = paths;
        setupPathsError = '';
      } else {
        setupPaths = null;
        setupPathsError = tr('Installationspfade konnten nicht geladen werden.');
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      setupPaths = null;
      setupPathsError = tr('Installationspfade konnten nicht geladen werden.');
    } finally {
      setupPathsLoading = false;
      if (!NV.stale(token) && selected === 'workspace') {
        renderWorkspacePanel();
      }
    }
  }

  async function workspaceAction(action, path) {
    if (workspaceBusy || NV.stale(token)) return;
    var target = String(path == null ? rootDraft : path).trim();
    if (action === 'add' && !target) {
      workspaceError = tr(NV_WORKSPACE_ERRORS.path_required, {path: target});
      if (selected === 'workspace') renderWorkspacePanel();
      return;
    }
    workspaceBusy = true;
    workspaceError = '';
    if (selected === 'workspace') renderWorkspacePanel();
    try {
      var body = {action: action};
      if (action !== 'scan') body.path = target;
      var answer = await api('/api/roots', body);
      if (NV.stale(token)) return;
      if (!answer || answer.ok === false) {
        workspaceError = nvSetupErrorMessage(answer, null,
          NV_WORKSPACE_ERRORS, {path: target});
        var info = nvSetupErrorInfo(answer, null);
        workspaceMissingPath = action === 'add'
          && info.code === 'path_not_found' ? target : '';
      } else {
        if (action === 'add') rootDraft = '';
        workspaceMissingPath = '';
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      var thrown = nvSetupErrorInfo(null, error);
      workspaceError = nvSetupErrorMessage(null, error, NV_WORKSPACE_ERRORS,
        {path: target});
      workspaceMissingPath = action === 'add'
        && thrown.code === 'path_not_found' ? target : '';
    } finally {
      workspaceBusy = false;
      if (!NV.stale(token)) {
        await loadRoots();
        await syncOnce();
      }
    }
  }

  /* GH-316: Fehlenden Pfad zuerst über ``/api/fs`` anlegen, dann als Root
     eintragen. Die Dateien im Ordner bleiben unberührt. */
  async function workspaceCreateMissing() {
    if (workspaceBusy || NV.stale(token)) return;
    var target = String(workspaceMissingPath || '').trim();
    if (!target) return;
    workspaceBusy = true;
    workspaceError = '';
    if (selected === 'workspace') renderWorkspacePanel();
    try {
      var answer = await api('/api/fs', {action: 'mkdir', path: target});
      if (NV.stale(token)) return;
      if (!answer || answer.ok === false) {
        workspaceError = nvSetupErrorMessage(answer, null, NV_FS_ERRORS,
          {path: target});
        workspaceMissingPath = '';
        return;
      }
      var added = await api('/api/roots', {action: 'add', path: target});
      if (NV.stale(token)) return;
      if (!added || added.ok === false) {
        workspaceError = nvSetupErrorMessage(added, null,
          NV_WORKSPACE_ERRORS, {path: target});
      } else {
        workspaceMissingPath = '';
        rootDraft = '';
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      workspaceError = nvSetupErrorMessage(null, error, NV_FS_ERRORS,
        {path: target});
    } finally {
      workspaceBusy = false;
      if (!NV.stale(token)) {
        await loadRoots();
        await syncOnce();
      }
    }
  }

  /* ---------- GH-292: Erstes Projekt ---------- */
  function projectNameError(value) {
    var name = String(value == null ? '' : value).trim();
    if (!name) return 'Name fehlt.';
    if (!/^[a-z0-9][a-z0-9-]*$/.test(name)) {
      return 'Nur a–z, 0–9 und - erlaubt.';
    }
    return '';
  }

  function projectGuideTitle(step) {
    var raw = String((step && step.title) || (step && step.id) || '');
    if (!raw) return tr('Schritt');
    var title = tr(raw);
    if (step && step.required === false) {
      return tr('{{title}} (optional)', {title: title});
    }
    return title;
  }

  function projectGuideStepField(step) {
    var id = String((step && step.id) || '');
    var textId = 'nv-project-guide-' + id;
    var field = el('textarea', {id: textId, rows: '4',
      'data-nv-project-guide-field': id,
      'aria-label': projectGuideTitle(step)});
    field.value = String((projectGuide.answers && projectGuide.answers[id]) || '');
    field.addEventListener('input', function () {
      projectGuide.answers[id] = field.value;
    });
    var nodes = [
      el('label', {for: textId}, projectGuideTitle(step)),
      el('p', {class: 'nv-muted nv-project-guide-question'},
        tr(String((step && step.question) || '')))
    ];
    if (step && step.help) {
      nodes.push(el('p', {class: 'nv-muted nv-project-guide-help'},
        tr(String((step && step.help) || ''))));
    }
    nodes.push(field);
    return el('div', {class: 'nv-setup-field nv-project-guide-step'}, nodes);
  }

  /* GH-317: Der Leitfaden ersetzt nach dem Anlegen das Formular, bleibt aber
     optional. Speichern füllt SPEC.md, Überspringen schreibt nichts. */
  function renderProjectGuidePanel() {
    var status = el('p', {class: 'nv-setup-inline-error nv-project-guide-status',
      'data-nv-project-guide-status': '', role: 'status',
      'aria-live': 'polite'});
    var statusText = projectGuideError;
    if (!statusText && projectGuideBusy) {
      statusText = tr('Projektleitfaden wird gespeichert …');
    }
    if (statusText) setTx(status, statusText);

    var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-project-guide-save': '',
      on: {click: function () { saveProjectGuide(); }}},
      tr('Leitfaden speichern'));
    save.disabled = !!(projectGuideBusy || !projectGuide.steps.length);
    var skip = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-project-guide-skip': '',
      on: {click: function () { skipProjectGuide(); }}},
      tr('Ohne Leitfaden weiter'));
    skip.disabled = !!projectGuideBusy;

    var parts = [
      el('h2', {}, tr('Projektleitfaden')),
      el('p', {}, tr('Beschreibe dein Projekt jetzt. Der Leitfaden ist optional; du kannst ihn überspringen.')),
      el('p', {class: 'nv-muted'},
        tr('Deine Antworten füllen SPEC.md und fehlende Projektdateien.'))
    ];
    projectGuide.steps.forEach(function (step) {
      parts.push(projectGuideStepField(step));
    });
    parts.push(el('div', {class: 'nv-setup-actions'}, save, skip));
    parts.push(status);
    return el('div', {class: 'nv-first-project',
      'data-nv-first-project': ''},
      el('section', {class: 'nv-project-guide',
        'data-nv-project-guide': ''}, parts));
  }

  function projectGuideTrackedKey(tracked) {
    if (!tracked || typeof tracked !== 'object') return '';
    return String(tracked.name || '') + '|' + String(tracked.updated || '');
  }

  function hasProjectName(name) {
    return projects.some(function (row) {
      return String((row && row.name) || '') === name;
    });
  }

  function maybeRestoreProjectGuide() {
    if (projectGuide || projectGuideBusy) return;
    var tracked = state && state.project_guide;
    if (!tracked || typeof tracked !== 'object') return;
    if (String(tracked.state || '') !== 'open') return;
    var name = String(tracked.name || '');
    if (!name || !hasProjectName(name)) return;
    var key = projectGuideTrackedKey(tracked);
    if (projectGuideRestoreKey === key) return;
    projectGuideRestoreKey = key;
    loadProjectGuide(name);
  }

  async function loadProjectGuide(name) {
    projectGuideBusy = true;
    projectGuideError = '';
    try {
      var data = await api('/api/guide?name=' + encodeURIComponent(name));
      if (NV.stale(token)) return;
      var steps = data && Array.isArray(data.steps) ? data.steps : [];
      var answers = {};
      steps.forEach(function (step) {
        var id = String((step && step.id) || '');
        if (id) answers[id] = String((step && step.value) || '');
      });
      projectGuide = {name: name, steps: steps, answers: answers};
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      projectGuide = {name: name, steps: [], answers: {}};
      projectGuideError = tr(
        'Projektleitfaden konnte nicht geladen werden: {{message}}',
        {message: nvSetupErrorMessage(null, error, null, {})});
    } finally {
      projectGuideBusy = false;
      if (!NV.stale(token) && selected === 'finish') renderFinishPanel();
    }
  }

  async function saveProjectGuide() {
    if (projectGuideBusy || !projectGuide || NV.stale(token)) return;
    var name = projectGuide.name;
    var answers = {};
    projectGuide.steps.forEach(function (step) {
      var id = String((step && step.id) || '');
      if (id) answers[id] = String(projectGuide.answers[id] || '');
    });
    projectGuideBusy = true;
    projectGuideError = '';
    if (selected === 'finish') renderFinishPanel();
    var saved = false;
    try {
      var answer = await api('/api/guide',
        {name: name, action: 'save', answers: answers});
      if (NV.stale(token)) return;
      if (answer && answer.ok === false) {
        projectGuideError = tr(
          'Projektleitfaden konnte nicht gespeichert werden: {{message}}',
          {message: nvSetupErrorMessage(answer, null, null, {})});
      } else {
        saved = true;
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      projectGuideError = tr(
        'Projektleitfaden konnte nicht gespeichert werden: {{message}}',
        {message: nvSetupErrorMessage(null, error, null, {})});
    } finally {
      projectGuideBusy = false;
      if (!NV.stale(token)) {
        if (saved) {
          projectGuide = null;
          await syncOnce();
          await loadMeta();
          /* GH-341: Der Leitfaden bleibt im Abschlussschritt; kein Wechsel
             mehr zu einem eigenen Paket-Schritt. */
          if (!NV.stale(token) && selected === 'finish') renderFinishPanel();
        } else if (selected === 'finish') {
          renderFinishPanel();
        }
      }
    }
  }

  async function skipProjectGuide() {
    if (projectGuideBusy || NV.stale(token)) return;
    var name = projectGuide && projectGuide.name
      ? String(projectGuide.name) : '';
    projectGuideBusy = true;
    projectGuideError = '';
    if (selected === 'finish') renderFinishPanel();
    try {
      if (name) {
        var answer = await api('/api/setup',
          {action: 'project_guide', name: name, state: 'skipped'});
        if (NV.stale(token)) return;
        if (answer && answer.ok === false) {
          projectGuideError = tr('Die Aktion ist fehlgeschlagen: {{message}}',
            {message: nvSetupErrorMessage(answer, null, null, {})});
          return;
        }
        if (answer && Array.isArray(answer.steps)) state = answer;
      }
      projectGuide = null;
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      projectGuideError = tr('Die Aktion ist fehlgeschlagen: {{message}}',
        {message: nvSetupErrorMessage(null, error, null, {})});
    } finally {
      projectGuideBusy = false;
      if (!NV.stale(token)) {
        if (!projectGuide) {
          if (selected === 'finish') renderFinishPanel();
          await syncOnce();
        }
        if (selected === 'finish') renderFinishPanel();
      }
    }
  }

  function renderProjectFormCard() {
    ensureSelectedProject();
    if (!Array.isArray(roots) && !rootsLoading && !rootsError) {
      /* GH-378: Ordnerauswahl braucht die Root-Liste; beim Rendern
         nachladen, falls sie noch nicht geladen ist. */
      loadRoots();
    }
    if (types.indexOf(projectTypeDraft) === -1) {
      projectTypeDraft = types.indexOf('generic') !== -1
        ? 'generic' : (types[0] || 'generic');
    }
    var nameInput = el('input', {id: 'nv-project-name', type: 'text',
      'data-nv-project-name': '', autocomplete: 'off',
      value: projectNameDraft, 'aria-invalid': 'false',
      placeholder: tr('projektname (a-z, 0-9, -)'),
      'aria-describedby': 'nv-project-name-error'});
    var nameError = el('p', {class: 'nv-setup-inline-error',
      id: 'nv-project-name-error', 'data-nv-project-error': '',
      'data-nv-project-name-error': '', role: 'status',
      'aria-live': 'polite'});
    var typeSelect = el('select', {id: 'nv-project-type',
      'data-nv-project-type': '',
      'aria-describedby': 'nv-project-type-description',
      on: {change: function () {
        projectTypeDraft = typeSelect.value;
        setTx(typeDescription, nvSetupTypeDescription(projectTypeDraft));
      }}});
    types.forEach(function (type) {
      typeSelect.append(el('option', {value: type},
        type + ' — ' + String(nvSetupTypeDescription(type))));
    });
    typeSelect.value = projectTypeDraft;
    var typeDescription = el('p', {class: 'nv-setup-type-description',
      id: 'nv-project-type-description',
      'data-nv-project-type-description': ''},
      nvSetupTypeDescription(projectTypeDraft));
    var create = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-project-create': '',
      on: {click: function () { createProject(); }}},
      tr('Projekt anlegen'));
    create.disabled = !!(projectBusy || !types.length);

    function applyNameError() {
      var key = projectNameError(nameInput.value);
      setTx(nameError, key ? tr(key) : '');
      nameInput.setAttribute('aria-invalid', key ? 'true' : 'false');
      return key;
    }

    nameInput.addEventListener('input', function () {
      projectNameDraft = nameInput.value;
      projectError = '';
      if (projectNameTouched || String(projectNameDraft).trim() !== '') {
        applyNameError();
      }
    });
    nameInput.addEventListener('blur', function () {
      projectNameTouched = true;
      applyNameError();
    });
    if (projectError) {
      setTx(nameError, projectError);
      nameInput.setAttribute('aria-invalid', 'true');
    } else if (projectNameTouched) {
      applyNameError();
    }

    /* GH-378: ohne ladbare Root-Liste entfällt die Auswahl; der Server
       nimmt dann den effektiven Standardordner. GH-453: bevorzugt wird der
       letzte Entwicklungsordner (``preferred``), nicht der Vibe-Workspace. */
    var folderSelect = null;
    var workspaceWarning = null;
    if (Array.isArray(roots) && roots.length) {
      workspaceWarning = el('p', {class: 'nv-form-warning nv-workspace-warning',
        'data-nv-workspace-warning': '', hidden: '', role: 'note'},
        tr('Der Vibe-Workspace ist für die Laufzeitdaten von Vibe vorgesehen. Wähle einen eigenen Entwicklungsordner, damit Laufzeitdaten und Projektquellen getrennt bleiben.'));
      folderSelect = el('select', {id: 'nv-project-folder',
        'data-nv-project-folder': '',
        on: {change: function () {
          projectFolderDraft = folderSelect.value;
          syncWorkspaceWarning();
        }}});
      var folderPaths = [];
      var defaultFolder = '';
      var fixedFolder = '';
      roots.forEach(function (row) {
        var path = String((row && row.path) || '');
        if (!path) return;
        if (row.preferred && !defaultFolder) defaultFolder = path;
        if (row.fixed && !fixedFolder) fixedFolder = path;
        if (folderPaths.indexOf(path) === -1) {
          folderPaths.push(path);
          folderSelect.append(el('option', {
            value: path,
            'data-vibe-workspace': row.vibe_workspace ? 'true' : 'false'
          }, path));
        }
      });
      if (!folderPaths.length) {
        folderSelect = null;
        workspaceWarning = null;
      } else {
        if (folderPaths.indexOf(defaultFolder) === -1) defaultFolder = fixedFolder;
        if (folderPaths.indexOf(defaultFolder) === -1) defaultFolder = folderPaths[0];
        if (folderPaths.indexOf(projectFolderDraft) === -1) {
          projectFolderDraft = defaultFolder;
        }
        folderSelect.value = projectFolderDraft;
        var syncWorkspaceWarning = function () {
          var option = folderSelect.options[folderSelect.selectedIndex];
          var isWorkspace = !!(option &&
            option.getAttribute('data-vibe-workspace') === 'true');
          if (isWorkspace) workspaceWarning.removeAttribute('hidden');
          else workspaceWarning.setAttribute('hidden', '');
        };
        syncWorkspaceWarning();
      }
    }

    var parts = [el('h2', {}, tr('Erstes Projekt'))];
    if (metaError) parts.push(el('p', {class: 'nv-form-error',
      'data-nv-project-meta-error': ''}, metaError));
    if (!metaLoaded && metaLoading) {
      parts.push(el('p', {class: 'nv-muted', 'data-nv-project-loading': ''},
        tr('Lade Projekte …')));
    }
    parts.push(setupField('nv-project-name', 'Name', nameInput, nameError));
    parts.push(setupField('nv-project-type', 'Typ', typeSelect,
      null, typeDescription));
    if (folderSelect) {
      parts.push(setupField('nv-project-folder', 'Projektordner', folderSelect));
      parts.push(workspaceWarning);
    }
    parts.push(el('div', {class: 'nv-setup-actions'}, create));
    return el('div', {class: 'nv-first-project',
      'data-nv-first-project': ''}, parts);
  }

  function projectCard() {
    return projectGuide ? renderProjectGuidePanel() : renderProjectFormCard();
  }

  async function createProject() {
    if (projectBusy || NV.stale(token)) return;
    var value = String(projectNameDraft || '').trim();
    projectNameTouched = true;
    var key = projectNameError(value);
    if (key) {
      projectError = tr(key);
      if (selected === 'finish') renderFinishPanel();
      return;
    }
    projectError = '';
    projectBusy = true;
    if (selected === 'finish') renderFinishPanel();
    try {
      var payload = {name: value, type: projectTypeDraft || 'generic'};
      if (Array.isArray(roots) && roots.length && projectFolderDraft) {
        payload.folder = projectFolderDraft;
      }
      var answer = await api('/api/new', payload);
      if (NV.stale(token)) return;
      if (answer && answer.ok) {
        /* GH-317: Im Assistenten bleiben und den optionalen Leitfaden direkt
           im Projekt-Schritt anbieten, statt in die Projektansicht zu springen. */
        projectError = '';
        projectGuide = null;
        projectGuideError = '';
        projectNameDraft = '';
        projectNameTouched = false;
        projectFolderDraft = '';
        /* GH-455: Offenen Leitfaden serverseitig merken, damit ein Neuladen
           denselben Leitfaden im Abschlussschritt wiederherstellen kann. */
        try {
          var tracked = await api('/api/setup',
            {action: 'project_guide', name: value, state: 'open'});
          if (NV.stale(token)) return;
          if (tracked && tracked.ok !== false && tracked.project_guide) {
            projectGuideRestoreKey = projectGuideTrackedKey(
              tracked.project_guide);
          }
        } catch (error) {
          if (NV.stale(token)) return;
        }
        await syncOnce();
        await loadMeta();
        /* GH-317: Erst nach dem Neuladen der Projektliste setzen; syncOnce()/
           loadMeta() rufen ensureSelectedProject() mit der alten Liste auf und
           würden die Auswahl sonst auf das erste vorhandene Projekt zurücksetzen. */
        selectedProject = value;
        await loadProjectGuide(value);
        return;
      }
      projectError = nvSetupErrorMessage(answer, null, NV_PROJECT_ERRORS, {});
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      projectError = nvSetupErrorMessage(null, error, NV_PROJECT_ERRORS, {});
    } finally {
      projectBusy = false;
      if (!NV.stale(token) && selected === 'finish') renderFinishPanel();
    }
  }

  /* ---------- GH-292: Erstes Arbeitspaket ---------- */
  function packageValues() {
    return {
      title: String(packageDraft.title || '').trim(),
      goal: String(packageDraft.goal || '').trim(),
      criteria: String(packageDraft.criteria || '')
    };
  }

  function packageCriteriaLines(text) {
    return String(text || '').split(/\r?\n/).map(function (line) {
      return line.trim();
    }).filter(function (line) { return !!line; });
  }

  function packageValidate() {
    var values = packageValues();
    return {
      title: values.title ? '' : 'Titel fehlt.',
      goal: values.goal ? '' : 'Ziel fehlt.',
      criteria: packageCriteriaLines(values.criteria).length
        ? '' : 'Mindestens ein Akzeptanzkriterium fehlt.'
    };
  }

  function packageErrorNode(key, field) {
    var attrs = {class: 'nv-setup-inline-error',
      id: 'nv-package-' + field + '-error', role: 'status',
      'aria-live': 'polite'};
    attrs['data-nv-package-' + field + '-error'] = '';
    var node = el('p', attrs);
    if (packageErrors[key]) setTx(node, tr(packageErrors[key]));
    return node;
  }

  function applyPackageError(key, node, input) {
    var message = packageErrors[key] ? tr(packageErrors[key]) : '';
    setTx(node, message);
    input.setAttribute('aria-invalid', message ? 'true' : 'false');
  }

  function packageTicketId(answer) {
    if (!answer || typeof answer !== 'object') return '';
    var direct = answer.id || answer.ticket_id
      || (answer.ticket && answer.ticket.id) || '';
    if (direct) return String(direct);
    var match = String(answer.message || '').match(/^([A-Za-z0-9][\w.-]*)\s/);
    return match ? match[1] : '';
  }

  function renderPackageCard() {
    var projectName = selectedProjectName();
    var projectSelect = el('select', {id: 'nv-package-project',
      'data-nv-package-project': '',
      on: {change: function () {
        selectedProject = projectSelect.value;
        if (selected === 'finish') renderFinishPanel();
      }}});
    projects.forEach(function (row) {
      var name = String((row && row.name) || '');
      projectSelect.append(el('option', {value: name}, name));
    });
    projectSelect.value = projectName;
    projectSelect.disabled = !projects.length || !!packageResult;

    var titleInput = el('input', {id: 'nv-package-title', type: 'text',
      'data-nv-package-title': '', value: packageDraft.title,
      'aria-describedby': 'nv-package-title-error'});
    var goalInput = el('textarea', {id: 'nv-package-goal',
      'data-nv-package-goal': '', value: packageDraft.goal,
      'aria-describedby': 'nv-package-goal-error'});
    var criteriaInput = el('textarea', {id: 'nv-package-criteria',
      'data-nv-package-criteria': '', value: packageDraft.criteria,
      'aria-describedby': 'nv-package-criteria-error nv-package-criteria-hint'});
    titleInput.disabled = !!packageResult;
    goalInput.disabled = !!packageResult;
    criteriaInput.disabled = !!packageResult;
    var titleError = packageErrorNode('title', 'title');
    var goalError = packageErrorNode('goal', 'goal');
    var criteriaError = packageErrorNode('criteria', 'criteria');
    [['title', titleInput], ['goal', goalInput],
      ['criteria', criteriaInput]].forEach(function (pair) {
      var key = pair[0];
      var input = pair[1];
      input.setAttribute('aria-invalid',
        packageErrors[key] ? 'true' : 'false');
      input.addEventListener('input', function () {
        packageDraft[key] = input.value;
        var check = packageValidate();
        packageErrors[key] = check[key];
        if (key === 'title') applyPackageError(key, titleError, titleInput);
        if (key === 'goal') applyPackageError(key, goalError, goalInput);
        if (key === 'criteria') {
          applyPackageError(key, criteriaError, criteriaInput);
        }
        if (packageServerError) {
          packageServerError = '';
          if (serverError) {
            serverError.textContent = '';
            serverError.setAttribute('hidden', '');
          }
        }
      });
    });

    var serverError = el('p', {class: 'nv-form-error',
      id: 'nv-package-error', 'data-nv-package-error': '',
      role: 'alert', 'aria-live': 'assertive'}, packageServerError);
    if (!packageServerError) serverError.setAttribute('hidden', '');
    var hint = el('p', {class: 'nv-muted nv-setup-hint',
      id: 'nv-package-criteria-hint',
      'data-nv-package-criteria-hint': ''},
      tr('Ein Akzeptanzkriterium pro Zeile.'));
    var template = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-package-template': '',
      on: {click: function () { applyPackageTemplate(projectName); }}},
      tr('Vorlage einsetzen'));
    template.disabled = packageBusy || !!packageResult;
    var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-package-save': '',
      on: {click: function () { savePackage(projectName); }}},
      tr('Arbeitspaket anlegen'));
    save.disabled = !!(packageBusy || !projects.length || packageResult);

    var parts = [el('h2', {}, tr('Erstes Arbeitspaket'))];
    if (metaError) parts.push(el('p', {class: 'nv-form-error',
      'data-nv-package-meta-error': ''}, metaError));
    if (!projects.length) {
      parts.push(el('p', {class: 'nv-muted', 'data-nv-package-no-project': ''},
        tr('Noch kein Projekt vorhanden.')));
    }
    parts.push(setupField('nv-package-project', 'Projekt', projectSelect));
    parts.push(el('div', {class: 'nv-setup-actions'}, template));
    parts.push(setupField('nv-package-title', 'Titel', titleInput, titleError));
    parts.push(setupField('nv-package-goal', 'Ziel', goalInput, goalError));
    parts.push(setupField('nv-package-criteria', 'Akzeptanzkriterien',
      criteriaInput, criteriaError, hint));
    parts.push(el('div', {class: 'nv-setup-actions'}, save));
    if (packageResult) {
      parts.push(el('p', {class: 'nv-opencode-result',
        'data-nv-package-result': ''}, packageResult));
    }
    parts.push(serverError);
    return el('div', {class: 'nv-first-package',
      'data-nv-first-package': ''}, parts);
  }

  function applyPackageTemplate(projectName) {
    if (packageResult) return;
    var record = null;
    for (var index = 0; index < projects.length; index += 1) {
      if (String((projects[index] && projects[index].name) || '')
          === projectName) {
        record = projects[index];
        break;
      }
    }
    var template = nvSetupPackageTemplate(record && record.type);
    packageDraft = {title: template.title, goal: template.goal,
      criteria: template.criteria};
    packageErrors = {title: '', goal: '', criteria: ''};
    packageServerError = '';
    if (selected === 'finish') renderFinishPanel();
  }

  async function savePackage(projectName) {
    if (packageBusy || packageResult || NV.stale(token)) return;
    var values = packageValues();
    packageErrors = packageValidate();
    var first = packageErrors.title || packageErrors.goal
      || packageErrors.criteria;
    if (first) {
      packageServerError = tr(first);
      if (selected === 'finish') renderFinishPanel();
      return;
    }
    if (!projectName) {
      packageServerError = tr('Projekt fehlt.');
      if (selected === 'finish') renderFinishPanel();
      return;
    }
    var lines = packageCriteriaLines(values.criteria);
    var description = values.goal
      + '\n\n## Akzeptanzkriterien\n\n' + lines.map(function (line) {
        return '- [ ] ' + line;
      }).join('\n');
    packageBusy = true;
    packageServerError = '';
    if (selected === 'finish') renderFinishPanel();
    var saved = false;
    try {
      var answer = await api('/api/ticket', {
        name: projectName,
        action: 'add',
        title: values.title,
        description: description,
        type: 'task',
        state: 'open'
      });
      if (NV.stale(token)) return;
      if (answer && answer.ok) {
        var id = packageTicketId(answer);
        packageResult = id
          ? tr('Arbeitspaket {{id}} angelegt.', {id: id})
          : tr('Arbeitspaket angelegt.');
        /* Nach dem Erfolg bleibt nur das Ergebnis stehen: Entwurf und
           Fehler werden geleert, das Formular bleibt gesperrt, damit ein
           zweiter Auslöser kein Duplikat anlegt. */
        packageDraft = {title: '', goal: '', criteria: ''};
        packageErrors = {title: '', goal: '', criteria: ''};
        packageServerError = '';
        saved = true;
      } else {
        packageServerError = nvSetupErrorMessage(answer, null, null, {});
      }
    } catch (error) {
      if (NV.stale(token) || (error && error.status === 403)) return;
      packageServerError = nvSetupErrorMessage(null, error, null, {});
    } finally {
      packageBusy = false;
      if (!NV.stale(token)) {
        if (selected === 'finish') renderFinishPanel();
        if (saved) await syncOnce();
      }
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
    panel.replaceChildren.apply(panel, parts);
  }

  /* ---------- GH-341: Abschlussschritt mit vier optionalen Tutorials ----- */
  function hasOwnProject() {
    return projects.some(function (row) {
      var name = String((row && row.name) || '');
      return !(window.NV && NV.demo && NV.demo.isProject(name));
    });
  }

  function ownProjectName() {
    for (var index = 0; index < projects.length; index += 1) {
      var name = String((projects[index] && projects[index].name) || '');
      if (name && !(window.NV && NV.demo && NV.demo.isProject(name))) {
        return name;
      }
    }
    return '';
  }

  function finishOptionButton(topic, labelKey) {
    var label = tr(labelKey);
    var node = el('button', {class: 'nv-btn nv-finish-option', type: 'button'},
      label);
    node.setAttribute('data-nv-finish-' + topic, '');
    node.addEventListener('click', function () {
      if (node.disabled) return;
      if (window.NV && NV.tutorial && typeof NV.tutorial.start === 'function') {
        NV.tutorial.start(topic, {project: ownProjectName()});
      }
    });
    return node;
  }

  function openDemoTour() {
    if (!(window.NV && NV.demo && typeof NV.demo.open === 'function')) return;
    var opened = NV.demo.open();
    if (!opened || typeof opened.then !== 'function') return;
    opened.then(function (result) {
      if (!result || result.ok === false) return;
      if (window.NV && NV.demo && typeof NV.demo.start === 'function') {
        NV.demo.start();
      }
    });
  }

  function renderFinishDemo() {
    var button = el('button', {class: 'nv-btn nv-secondary', type: 'button',
      'data-nv-demo-open': '', on: {click: openDemoTour}}, tr('Demo ansehen'));
    return el('div', {class: 'nv-finish-demo', 'data-nv-finish-demo': ''},
      el('p', {class: 'nv-muted nv-finish-demo-text',
        'data-nv-finish-demo-text': ''},
        tr('Die Demo zeigt Vibe mit einem schreibgeschützten Beispielprojekt. Der Knopf öffnet das Demo-Projekt und startet direkt die geführte Tour.')),
      button);
  }

  /* GH-408: Offene Pflichtschritte nennen Name, aktuelle Meldung und einen
     direkten Sprung in den jeweiligen Schritt. Die Ableitung entspricht
     ``_render_state`` in vibe_setup.py (nicht done/skipped). */
  function renderFinishMissing() {
    if (!state || !Array.isArray(state.steps)) return null;
    var required = ['systemcheck', 'opencode', 'vibe_agent', 'security',
      'workspace'];
    var missing = [];
    required.forEach(function (id) {
      var step = stepEntry(id);
      var stepState = String(step.state || 'open');
      if (stepState !== 'done' && stepState !== 'skipped') missing.push(step);
    });
    if (!missing.length) return null;
    return el('section', {class: 'nv-finish-missing',
      'data-nv-finish-missing': ''},
      el('h3', {}, tr('Was noch fehlt')),
      el('ul', {class: 'nv-finish-missing-list'},
        missing.map(function (step) {
          var stepId = String(step.id || '');
          return el('li', {class: 'nv-finish-missing-row',
            'data-nv-finish-missing-step': stepId},
            el('span', {class: 'nv-finish-missing-name'},
              nvSetupStepName(stepId)),
            ': ',
            el('span', {class: 'nv-finish-missing-message'},
              nvSetupMessage(step)),
            el('button', {class: 'nv-btn nv-secondary', type: 'button',
              'data-nv-finish-open-step': stepId,
              on: {click: function () {
                selectStep(stepId, false, true);
              }}}, tr('Schritt öffnen')));
        })));
  }

  function renderFinishSandboxUnavailable() {
    if (!state || !Array.isArray(state.steps)) return null;
    var security = stepEntry('security');
    var params = security && security.params && typeof security.params === 'object'
      ? security.params : {};
    if (params.available !== false) return null;
    return el('div', {class: 'nv-opencode-banner nv-finish-sandbox-unavailable',
      'data-state': 'warn', 'data-nv-finish-sandbox-unavailable': ''},
      el('p', {class: 'nv-opencode-guide-title'}, tr('Sandbox nicht verfügbar')),
      el('p', {}, tr('Auf diesem System ist keine Sandbox verfügbar; Agenten laufen ohne Schreibgrenze – unabhängig von der Zustimmung.')),
      el('button', {class: 'nv-btn nv-secondary', type: 'button',
        'data-nv-finish-sandbox-open': '',
        on: {click: function () { selectStep('security', false, true); }}},
        tr('Schritt öffnen')));
  }

  function renderFinishPanel() {
    if (!state || !Array.isArray(state.steps)) {
      panel.replaceChildren(el('div', {class: 'nv-setup-finish',
        'data-nv-finish-loading': ''},
        el('h2', {}, tr('Fertig')),
        el('p', {class: 'nv-muted', role: 'status'},
          tr('Lade Einrichtung …'))));
      return;
    }
    ensureSelectedProject();
    maybeRestoreProjectGuide();
    var entry = stepEntry('finish');
    var project = finishOptionButton('project', 'Erstes Projekt');
    var workpackage = finishOptionButton('package', 'Erstes Arbeitspaket');
    var agents = finishOptionButton('agents', 'Erste Agenten');
    var team = finishOptionButton('team', 'Erstes Team');
    var own = hasOwnProject();
    workpackage.disabled = !own;
    if (!own) {
      /* Der Sperrhinweis steht in title und aria-label, damit er auch ohne
         sichtbaren Zusatztext zugänglich ist (GH-341). */
      setAttrTx(workpackage, 'title', 'Zuerst ein Projekt anlegen.');
      setAttrTx(workpackage, 'aria-label', 'Zuerst ein Projekt anlegen.');
    }
    var options = el('div', {class: 'nv-finish-options',
      'data-nv-finish-options': ''},
      project, workpackage, agents, team);
    var parts = [
      el('h2', {}, tr('Fertig')),
      el('p', {class: 'nv-setup-state'},
        el('span', {class: 'nv-pill nv-setup-pill',
          'data-state': String(entry.state || 'open')},
          nvSetupStateLabel(entry.state))),
      el('p', {class: 'nv-setup-message',
        'data-nv-finish-message': ''}, nvSetupMessage(entry)),
      renderFinishSandboxUnavailable(),
      renderFinishMissing(),
      el('p', {class: 'nv-muted nv-setup-hint',
        'data-nv-finish-hint': ''},
        tr('Starte eine der geführten Touren oder lege direkt los.')),
      options,
      renderFinishDemo(),
      projectCard()
    ];
    if (own) {
      parts.push(renderPackageCard());
    } else {
      parts.push(el('p', {class: 'nv-muted nv-finish-package-hint',
        'data-nv-first-package-hint': ''},
        tr('Zuerst ein Projekt anlegen.')));
    }
    panel.replaceChildren(el('div', {class: 'nv-setup-finish',
      'data-nv-finish': ''}, parts));
  }

  async function refreshProjects() {
    /* GH-341: Der Abschluss entscheidet über die Arbeitspaket-Option. Ein
       frisches loadMeta() liest die Projektliste neu; refresh()/selectStep
       laden die Metadaten ohnehin schon. */
    await loadMeta();
  }

  function updatePanel() {
    if (selected === 'opencode') renderOpenCodePanel();
    else if (selected === 'vibe_agent') renderVibeAgentPanel();
    else if (selected === 'systemcheck') renderSystemcheckPanel();
    else if (selected === 'security') renderSecurityPanel();
    else if (selected === 'workspace') renderWorkspacePanel();
    else if (selected === 'finish') renderFinishPanel();
    else renderGenericPanel();
    /* GH-297: Nur die tatsächlich gerenderte Karte pollt; ein Schrittwechsel
       entfernt sie und beendet den Timer. */
    syncGuidePolling();
  }

  function renderData(payload) {
    state = payload && typeof payload === 'object' ? payload : {};
    if (Array.isArray(state.steps)) {
      loadedState = true;
      setTx(progress, nvSetupProgress(state, false));
    } else if (!loadedState) {
      setTx(progress, tr('Lade Einrichtung …'));
    }
    updateTabs();
    updatePanel();
  }

  function selectStep(id, focus, updateHash) {
    if (NV_SETUP_STEPS.indexOf(id) === -1) return;
    /* GH-297: Ein Schrittwechsel verlässt die Karte; eine verbleibende
       Fehlerzeile gilt nur für die zuletzt geprüfte Karte. */
    if (id !== selected) guideRemaining = {provider: '', packages: ''};
    selected = id;
    if (id !== 'opencode') {
      keyDraft = '';
      providerSearchDraft = '';
      providerCustomDraft = '';
      installConsentOpen = false;
      installLocalConsentOpen = false;
      testConsentOpen = false;
      testConsentModel = '';
      opencodeModelsOpen = false;
    }
    NV_SETUP_STEPS.forEach(function (other) {
      var on = other === id;
      tabs[other].setAttribute('aria-selected', on ? 'true' : 'false');
      tabs[other].setAttribute('tabindex', on ? '0' : '-1');
    });
    panel.setAttribute('aria-labelledby', 'nv-setup-tab-' + id);
    updatePanel();
    if (id === 'opencode') loadOpenCode();
    if (id === 'vibe_agent') loadVibeAgent();
    if (id === 'systemcheck') loadSystemcheck();
    if (id === 'security') loadSecurity();
    if (id === 'workspace') loadRoots();
    if (id === 'workspace') loadSetupPaths();
    if (id === 'finish') refreshProjects();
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
  async function runSyncCycle() {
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
        if (!NV.stale(token)) {
          NV.notify(tr('Einrichtung konnte nicht geladen werden.'),
            {kind: 'error'});
        }
      }
    }
  }

  /* Ein während eines laufenden Syncs ausgelöster Aufruf wird nicht
     verworfen, sondern als genau ein Nachlauf gemerkt. Aufrufer, die das
     zurückgegebene Versprechen abwarten, warten damit auch auf den
     Nachlauf und sehen den frischen Zustand. */
  function syncOnce() {
    if (NV.stale(token)) return Promise.resolve();
    if (loading) {
      syncPending = true;
      return syncPromise || Promise.resolve();
    }
    loading = true;
    syncPending = false;
    updating.hidden = false;
    syncPromise = (async function () {
      try {
        do {
          syncPending = false;
          await runSyncCycle();
        } while (syncPending && !NV.stale(token));
      } finally {
        loading = false;
        syncPending = false;
        syncPromise = null;
        if (!NV.stale(token)) updating.hidden = true;
      }
    })();
    return syncPromise;
  }

  function refresh() {
    /* Der OpenCode-Zustand wird bei jedem Assistenten-Laden geholt, nicht nur
       auf dem OpenCode-Tab, damit der Schritt beim direkten Einstieg vollständig
       ist. */
    var mountedGuide = guideMountedNow();
    var tasks = [loadOpenCode(), loadMeta(), loadGuides().then(function () {
      if (NV.stale(token)) return;
      /* GH-297: Nach der Rückkehr in den Tab (visibilitychange -> refresh)
         die Fehlerzeile am frischen Rückkehrzustand nachziehen, damit eine
         extern behobene Ursache nicht als verbleibender Fehler stehen bleibt. */
      refreshGuideRemaining(mountedGuide);
      renderCurrentGuideHost();
    })];
    if (selected === 'systemcheck') {
      /* GH-369: loadSystemcheck() und syncOnce() lösen serverseitig je einen
         frischen Doctor-Lauf aus; seriell statt parallel. */
      tasks.push(loadSystemcheck().then(function () { return syncOnce(); }));
    } else {
      tasks.push(syncOnce());
    }
    if (selected === 'vibe_agent') tasks.push(loadVibeAgent());
    if (selected === 'security') tasks.push(loadSecurity());
    if (selected === 'workspace') tasks.push(loadRoots());
    if (selected === 'workspace') tasks.push(loadSetupPaths());
    return Promise.all(tasks);
  }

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
      'OpenCode ist installiert, aber noch kein Modellanbieter verbunden.': 'OpenCode is installed, but no model provider is connected yet.',
      'OpenCode ist nicht installiert.': 'OpenCode is not installed.',
      'OpenCode konnte nicht geprüft werden: {{message}}': 'OpenCode could not be checked: {{message}}',
      'Alle benötigten Werkzeuge sind vorhanden.': 'All required tools are available.',
      'Fehlende Prüfungen: {{tools}}.': 'Missing checks: {{tools}}.',
      'Fehlende Prüfungen: {{tools}}. Eine frische Neuprüfung war nicht möglich; starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.': 'Missing checks: {{tools}}. A fresh re-check was not possible; restart the dashboard (vibe ui stop and vibe ui start) and check again.',
      'Starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.': 'Restart the dashboard (vibe ui stop and vibe ui start) and check again.',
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
      'Verbinde im OpenCode-Schritt einen Anbieter oder wähle ein nutzbares Free-Modell.': 'Connect a provider or choose a usable free model in the OpenCode step.',
      'Installiere OpenCode und prüfe diesen Schritt erneut.': 'Install OpenCode and check this step again.',
      'OpenCode konnte nicht geprüft werden.': 'OpenCode could not be checked.',
      'Installiere bubblewrap, damit Agenten in der Sandbox laufen.': 'Install bubblewrap so agents can run in the sandbox.',
      'Binde den Ordner mit deinen Projekten ein.': 'Connect the folder with your projects.',
      'Lege ein Projekt an oder öffne ein vorhandenes.': 'Create a project or open an existing one.',
      'Starte das erste Arbeitspaket.': 'Start the first work package.',
      'OpenCode einrichten': 'Set up OpenCode',
      'Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.': 'Vibe plans, starts, and verifies work. OpenCode does the programming work: a program that drives AI models. Currently Vibe supports only OpenCode.',
      'Aktiver Harness: {{harness}}': 'Active harness: {{harness}}',
      'Voraussetzung: OpenCode ist installiert (npm install -g @opencode/cli).': 'Prerequisite: OpenCode is installed (npm install -g @opencode/cli).',
      'Voraussetzung: Modell-Provider oder OAuth-Anmeldung (vibe models).': 'Prerequisite: Model provider or OAuth sign-in (vibe models).',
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
      'Lokal installieren (nach ~/.local)': 'Install locally (to ~/.local)',
      'Lokale Installation starten?': 'Start local installation?',
      'Vibe installiert OpenCode mit npm im Nutzerverzeichnis ~/.local. Dafür sind keine Systemrechte nötig.': 'Vibe installs OpenCode with npm in the user directory ~/.local. This needs no system permissions.',
      'Zustimmen und lokal installieren': 'Agree and install locally',
      'Lokale Installation abgeschlossen.': 'Local installation completed.',
      'npm läuft. Die Installation kann 1–3 Minuten dauern.': 'npm is running. The installation may take 1–3 minutes.',
      'Abbrechen': 'Cancel',
      'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.': 'npm is not available. Install OpenCode as a system package through your system package manager.',
      'Zum Handbuch: OpenCode installieren': 'Handbook: install OpenCode',
      'Neu prüfen': 'Check again',
      'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.': 'OpenCode does not respond. Vibe therefore does not use it.',
      'OpenCode meldet eine nur angenommene Version. Vibe nutzt sie mit Hinweis; Weiter bleibt erlaubt.': 'OpenCode reports an assumed version. Vibe uses it with a notice; Continue remains allowed.',
      'Weiter': 'Continue',
      'Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.': 'Ready: OpenCode {{version}} with {{provider}} and model {{model}}.',
      'Noch kein Modellanbieter verbunden.': 'No model provider is connected yet.',
      'Eigener Anbieter (API-Schlüssel)': 'Own provider (API key)',
      'Öffne die OpenCode-Konsole und lege dort ein Konto an.': 'Open the OpenCode console and create an account there.',
      'Öffne die OpenAI Platform und lege dort ein Konto an.': 'Open the OpenAI platform and create an account there.',
      'Öffne die Anthropic Console und lege dort ein Konto an.': 'Open the Anthropic Console and create an account there.',
      'Öffne Google AI Studio und lege dort ein Konto an.': 'Open Google AI Studio and create an account there.',
      'Öffne OpenRouter und lege dort ein Konto an.': 'Open OpenRouter and create an account there.',
      'Öffne die Dokumentation von {{provider}} und lege dort ein Konto an.': 'Open the {{provider}} documentation and create an account there.',
      '{{provider}} ist bereits über OpenCode angemeldet. Ein eigener API-Schlüssel ist optional, aber robuster.': '{{provider}} is already connected through OpenCode. Your own API key is optional but more robust.',
      'Erzeuge im Anbieterkonto einen API-Schlüssel für Vibe.': 'Create an API key for Vibe in the provider account.',
      'Trage den Schlüssel unten ein und speichere ihn im verschlüsselten Tresor.': 'Enter the key below and save it in the encrypted vault.',
      'Anbieter einrichten: {{provider}}': 'Set up provider: {{provider}}',
      'Konto und API-Schlüssel bei {{provider}}': 'Account and API key at {{provider}}',
      'Weitere Anbieter fügst du genauso hinzu. Gespeicherte Schlüssel bleiben unter „Vorhandene Schlüssel“ wählbar.': 'Add further providers the same way. Saved keys remain selectable under "Existing keys".',
      'Über OpenCode angemeldet': 'Connected through OpenCode',
      'Tresorschlüssel fehlt': 'Vault key missing',
      'Vibe speichert API-Schlüssel nur im verschlüsselten Tresor. Lege zuerst den Tresorschlüssel an; bis dahin bleibt das Speichern von Schlüsseln gesperrt.': 'Vibe stores API keys only in the encrypted vault. Create the vault key first; until then, saving keys stays disabled.',
      'Anbieter suchen': 'Search providers',
      'Dokumentation': 'Documentation',
      'Kein Anbieter gefunden.': 'No provider found.',
      'Anbieter-ID': 'Provider ID',
      'Anbieter-ID eingeben, die OpenCode kennt.': 'Enter a provider ID that OpenCode knows.',
      'Verbunden': 'Connected',
      'API-Schlüssel': 'API key',
      'Speichern': 'Save',
      'Schlüssel speichern': 'Save key',
      'Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.': 'The key is only stored in the encrypted vault and never displayed.',
      'Ich habe noch keinen Schlüssel': 'I do not have a key yet',
      'Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein.': 'You need an account and an API key with the provider. Create the account, generate a key, and enter it above.',
      'Vorhandene Schlüssel': 'Existing keys',
      'Auswählen': 'Select',
      'Ausgewählt': 'Selected',
      'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.': 'A key for the encrypted vault is missing. Vibe uses the OS keyring or the VIBE_KEYS_VAULT_KEY environment variable.',
      'Tresorschlüssel anlegen': 'Create vault key',
      'Tresorschlüssel angelegt.': 'Vault key created.',
      'Tresorschlüssel ist bereits verfügbar.': 'Vault key is already available.',
      'Der Tresorschlüssel konnte nicht angelegt werden.': 'The vault key could not be created.',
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
      'Wird ausgeführt …': 'Working …',
      'Modelle werden geladen …': 'Loading models …',
      'Das hier gewählte Modell wird zum Standardmodell für die Rollenagenten coder und reviewer und für das Standardteam. So arbeiten Umsetzung und Prüfung von Anfang an mit demselben Modell. Pflicht: Wähle das Modell hier, bevor du im nächsten Schritt den Vibe-Agenten anlegst.': 'The model chosen here becomes the standard model for the coder and reviewer role agents and the default team. That way implementation and review start with the same model. Mandatory: choose the model here before you create the vibe agent in the next step.',
      'Wähle zuerst ein Modell und klicke dann auf „Vibe-Agent anlegen“. Als zentraler Agent plant, koordiniert und prüft er alle Projekte und kann ohne Modell nicht arbeiten. Sein Modell gilt als Standard, solange ein Projekt oder Team nichts anderes vorgibt.': 'First choose a model, then create the vibe agent. As the central agent it plans, coordinates, and checks all projects and cannot work without a model. Its model is the default unless a project or team overrides it.',
      'Schlüssel gespeichert.': 'Key saved.',
      'Schlüssel ausgewählt.': 'Key selected.',
      'OpenCode hat den Schlüssel nicht übernommen.': 'OpenCode did not register the key.',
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
      'Alles Wichtige ist bereit': 'Everything important is ready',
      'Hinweis': 'Hint',
      '1 Punkt braucht Aufmerksamkeit': '1 point needs attention',
      '{{n}} Punkte brauchen Aufmerksamkeit': '{{n}} points need attention',
      'Erneut prüfen': 'Check again',
      'Eine frische Neuprüfung war nicht möglich. Das Dashboard muss neu gestartet werden: vibe ui stop und vibe ui start.': 'A fresh re-check was not possible. The dashboard must be restarted: vibe ui stop and vibe ui start.',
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
      'Sandbox verfügbar (bubblewrap ist installiert).': 'Sandbox available (bubblewrap is installed).',
      'Sandbox für alle Projekte einschalten': 'Enable the sandbox for all projects',
      'Mehr über die Sandbox': 'More about the sandbox',
      'Die Sandbox ist eine Schreibgrenze, keine vollständige Isolation. Sie begrenzt, wo der Agent schreiben darf; Lesen ist nicht eingeschränkt, und Netzwerk bleibt erlaubt. Der .vibe-Ordner des Projekts bleibt schreibgeschützt.': 'The sandbox is a write boundary, not full isolation. It limits where the agent may write; reading is not restricted, and network remains allowed. The project\'s .vibe folder stays read-only.',
      'Schalte die Sandbox pro Projekt in den Einstellungen mit „Einschalten“ oder über den Schalter für alle Projekte ein; wenn ein Build Caches braucht, trage sie als Sandbox-Werkzeuge in den Projekt-Einstellungen oder in der Konfiguration ein.': 'Enable the sandbox per project in the settings with \'Turn on\' or via the all-projects switch; if a build needs caches, add them as sandbox tools in the project settings or in the configuration.',
      'Zustimmung erforderlich, um fortzufahren.': 'Consent is required to continue.',
      'Projekt': 'Project',
      'Projekt auswählen': 'Choose project',
      'Sandbox ist für dieses Projekt eingeschaltet.': 'The sandbox is enabled for this project.',
      'Sandbox ist für dieses Projekt ausgeschaltet.': 'The sandbox is disabled for this project.',
      'Prüfen': 'Check',
      'Einschalten': 'Turn on',
      'Ausschalten': 'Turn off',
      'Auf diesem System ist keine Sandbox verfügbar.': 'No sandbox is available on this system.',
      'Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker werden nicht als Sandbox verwendet.': 'Vibe uses bubblewrap as its only sandbox; Podman and Docker are not used as a sandbox.',
      'Unter Windows kannst du Vibe in WSL betreiben und dort bubblewrap installieren; auf macOS gibt es derzeit keine Sandbox.': 'On Windows you can run Vibe in WSL and install bubblewrap there; on macOS there is currently no sandbox.',
      'Bubblewrap ist die einzige Sandbox in Vibe; Podman und Docker werden nicht als Sandbox verwendet.': 'Bubblewrap is the only sandbox in Vibe; Podman and Docker are not used as a sandbox.',
      'Dieses Konto hat keine Adminrechte (sudo). Der Befehl braucht Administratorrechte; bitte eine Administratorin oder einen Administrator ausführen lassen.': 'This account has no admin rights (sudo). The command requires administrator rights; have an administrator run it.',
      'Der Befehl braucht Administratorrechte (sudo).': 'The command requires administrator rights (sudo).',
      'Ohne Adminrechte ohne Sandbox weiterfahren': 'Continue without admin rights and without a sandbox',
      'Ohne Sandbox laufen Agenten ohne Schreibgrenze: Sie lesen und schreiben überall, wo dieses Konto Zugriff hat – nicht nur im Projektordner.': 'Without a sandbox, agents run without a write boundary: they read and write everywhere this account has access – not just in the project folder.',
      'Das gilt für diese Installation, solange bubblewrap fehlt, und nicht nur in einer Testumgebung. Eine weitere Sandbox-Option gibt es derzeit nicht.': 'This applies to this installation as long as bubblewrap is missing, and not just in a test environment. There is currently no other sandbox option.',
      'Mit dem Häkchen unten setzt du ohne Sandbox fort; das Warnsymbol ⚠ in der Kopfzeile bleibt, bis eine Sandbox aktiv ist.': 'The checkbox below continues without a sandbox; the warning symbol ⚠ in the header remains until a sandbox is active.',
      'Die Sandbox braucht das Paket bubblewrap und Adminrechte (sudo). Lass bubblewrap von einer Administratorin, einem Administrator oder eurer IT installieren oder bestätige den Betrieb ohne Sandbox.': 'The sandbox needs the bubblewrap package and admin rights (sudo). Have bubblewrap installed by an administrator or your IT team, or confirm operation without a sandbox.',
      'Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.': 'Sandbox not available: agents run without a write boundary; consent is saved.',
      'Voraussetzungen: Die Sandbox braucht bubblewrap und Adminrechte (sudo); ohne Administratorrechte ist sie nicht aktivierbar. Der Installationsbefehl braucht eine Administratorin, einen Administrator oder eure IT.': 'Prerequisites: The sandbox requires bubblewrap and admin rights (sudo); without administrator rights it cannot be activated. The install command requires an administrator or your IT team.',
      'Ohne Sandbox läuft der Agent ohne Schreibgrenze: Er darf überall schreiben, wo dieses Konto Zugriff hat – im Projektordner, in Home, in anderen Projekten und sogar in .vibe-Dateien. Damit entfallen der Schutz von .vibe und die Schreibgrenze für Läufe und die Paketprüfung. Lesen und Netzwerk sind auch mit Sandbox nicht eingeschränkt und bleiben erlaubt.': 'Without a sandbox, the agent runs without a write boundary: it may write anywhere this account has access – in the project folder, in home, in other projects and even in .vibe files. The .vibe protection and the write boundary for runs and package checks no longer apply. Reading and network are not restricted even with a sandbox and remain allowed.',
      'Es gibt keinen user-lokalen oder containerbasierten Fallback: Podman und Docker werden nicht als Sandbox verwendet.': 'There is no user-local or container-based fallback: Podman and Docker are not used as a sandbox.',
      'Sandbox nicht verfügbar': 'Sandbox not available',
      'Auf diesem System ist keine Sandbox verfügbar; Agenten laufen ohne Schreibgrenze – unabhängig von der Zustimmung.': 'No sandbox is available on this system; agents run without a write boundary – regardless of consent.',
      'Sandbox (bubblewrap) installieren': 'Install sandbox (bubblewrap)',
      'Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.': 'Install bubblewrap with the command for your distribution and then check again.',
      'Erkannte Distribution: {{distro}}': 'Detected distribution: {{distro}}',
      'Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.': 'I understand that agents run without a write boundary when no sandbox is active.',
      'Zustimmung gespeichert am {{date}}': 'Consent saved on {{date}}',
      'Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.': 'The sandbox ensures that the AI agent can only write inside your project folder. Reading and network remain allowed.',
      'Vibe sucht dort nach Git-Projekten. Es führt keine Befehle aus und löscht nichts. Entfernen aus der Liste löscht keine Dateien. Der Ordner enthält Ihre Projektordner als Unterordner; ist der Ordner selbst ein Repository, zählt er als Projekt.': 'Vibe looks there for Git projects. It runs no commands and deletes nothing. Removing a folder from the list does not delete any files. The folder contains your project folders as subfolders; if the folder itself is a repository, it counts as a project.',
      'Arbeitsbereich': 'Workspace',
      'Installationsort': 'Install location',
      'Logverzeichnis': 'Log directory',
      'Datenablage': 'Data location',
      'Lade Installationspfade …': 'Loading setup paths …',
      'Installationspfade konnten nicht geladen werden.': 'Setup paths could not be loaded.',
      'Ordner hinzufügen': 'Add folder',
      'Hinzufügen': 'Add',
      'Ordner entfernen': 'Remove folder',
      'Entfernen': 'Remove',
      'Standardordner': 'Default folder',
      '{{n}} Projekt': '{{n}} project',
      '{{n}} Projekte': '{{n}} projects',
      'Neu einlesen': 'Scan again',
      'Lade Entwicklungsordner …': 'Loading development folders …',
      'Entwicklungsordner konnten nicht geladen werden.': 'Development folders could not be loaded.',
      'Noch kein Entwicklungsordner eingebunden.': 'No development folder is connected yet.',
      'Pfad fehlt.': 'Path missing.',
      'Der Pfad {{path}} ist zu allgemein. Ein Entwicklungsordner enthält Ihre Projektordner als Unterordner; Systemordner und das Benutzerverzeichnis selbst sind zu breit. Beispiel: {{example}}': 'The path {{path}} is too broad. A development folder contains your project folders as subfolders; system folders and the home directory itself are too broad. For example: {{example}}',
      'Der Ordner existiert nicht: {{path}}': 'The folder does not exist: {{path}}',
      'Der Standardordner kann nicht entfernt werden.': 'The default folder cannot be removed.',
      'Durchsuchen': 'Browse',
      'Nach oben': 'Up',
      'Schließen': 'Close',
      'Diesen Ordner wählen': 'Choose this folder',
      'Ordner anlegen': 'Create folder',
      'Ordner anlegen und hinzufügen': 'Create folder and add',
      'Neuer Ordner': 'New folder',
      'Neuer Ordnername': 'New folder name',
      'Keine Unterordner.': 'No subfolders.',
      'Lade Ordner …': 'Loading folder …',
      'Ordner konnte nicht gelesen werden.': 'The folder could not be read.',
      'Der Pfad ist kein Ordner: {{path}}': 'The path is not a folder: {{path}}',
      'Der Ordner konnte nicht angelegt werden: {{path}}': 'The folder could not be created: {{path}}',
      'Der Name darf keine Schrägstriche enthalten.': 'The name must not contain slashes.',
      'Standardordner entfernen?': 'Remove default folder?',
      'Der Standardordner {{path}} wird aus der Konfiguration entfernt. {{next}} wird der neue Standardordner. Dateien und Ordner auf der Festplatte bleiben erhalten.': 'The default folder {{path}} is removed from the configuration. {{next}} becomes the new default folder. Files and folders on disk are kept.',
      'Der Standardordner {{path}} wird aus der Konfiguration entfernt. Dateien und Ordner auf der Festplatte bleiben erhalten.': 'The default folder {{path}} is removed from the configuration. Files and folders on disk are kept.',
      'Name': 'Name',
      'Typ': 'Type',
      'Projektordner': 'Project folder',
      'Der Vibe-Workspace ist für die Laufzeitdaten von Vibe vorgesehen. Wähle einen eigenen Entwicklungsordner, damit Laufzeitdaten und Projektquellen getrennt bleiben.': 'The Vibe workspace is reserved for Vibe runtime data. Choose a separate development folder so runtime data and project sources stay apart.',
      'projektname (a-z, 0-9, -)': 'project name (a-z, 0-9, -)',
      'Projekt anlegen': 'Create project',
      'Name fehlt.': 'Name missing.',
      'Nur a–z, 0–9 und - erlaubt.': 'Only a–z, 0–9 and - allowed.',
      'Unbekannter Projekttyp.': 'Unknown project type.',
      'Ein Projekt mit diesem Namen gibt es bereits.': 'A project with this name already exists.',
      'Der Ordner ist kein eingetragener Entwicklungsordner.': 'The folder is not a configured development folder.',
      'Lade Projekte …': 'Loading projects …',
      'Projekte konnten nicht geladen werden.': 'Projects could not be loaded.',
      'Projekttypen konnten nicht geladen werden.': 'Project types could not be loaded.',
      'Ein allgemeines Projekt ohne besondere Vorgaben.': 'A general project without special requirements.',
      'Eine Web-Oberfläche mit einem Server und statischen Dateien.': 'A web interface with a server and static files.',
      'Eine Android-App mit Gradle-Build und einem Testgerät.': 'An Android app with a Gradle build and a test device.',
      'Eine Anwendung im Container mit einem Dockerfile.': 'An application in a container with a Dockerfile.',
      'Eine OpenWrt-Firmware oder ein Router-Paket für eingebettete Geräte.': 'OpenWrt firmware or a router package for embedded devices.',
      'Ein Projekt vom Typ {{type}}.': 'A project of type {{type}}.',
      'Titel': 'Title',
      'Ziel': 'Goal',
      'Akzeptanzkriterien': 'Acceptance criteria',
      'Ein Akzeptanzkriterium pro Zeile.': 'One acceptance criterion per line.',
      'Vorlage einsetzen': 'Insert template',
      'Arbeitspaket anlegen': 'Create work package',
      'Titel fehlt.': 'Title missing.',
      'Ziel fehlt.': 'Goal missing.',
      'Mindestens ein Akzeptanzkriterium fehlt.': 'At least one acceptance criterion is missing.',
      'Projekt fehlt.': 'Project missing.',
      'Arbeitspaket {{id}} angelegt.': 'Work package {{id}} created.',
      'Arbeitspaket angelegt.': 'Work package created.',
      'Der Agent arbeitet in einem eigenen Arbeitsordner und Branch.': 'The agent works in its own working folder and branch.',
      'Die Prüfungen laufen automatisch gegen das Ergebnis.': 'The checks run automatically against the result.',
      'Am Ende wird zusammengeführt – per Merge oder Pull Request.': 'At the end it is merged – via merge or pull request.',
      'Verifikation ist nicht konfiguriert. Setze VERIFY_PACKAGE oder VERIFY_FULL in .vibe/project.env.': 'Verification is not configured. Set VERIFY_PACKAGE or VERIFY_FULL in .vibe/project.env.',
      'Zu den Einstellungen': 'Open settings',
      'Kein Projekt vorhanden.': 'No project available.',
      'Erste Schritte im Projekt': 'First steps in the project',
      'Das Projekt startet mit einem kleinen, sichtbaren Ergebnis.': 'The project starts with a small, visible result.',
      'Die wichtigsten Befehle sind in der README beschrieben.': 'The most important commands are described in the README.',
      'Die Prüfungen laufen ohne Fehler.': 'The checks run without errors.',
      'Die Änderung ist im Repository sichtbar.': 'The change is visible in the repository.',
      'Startseite prüfen': 'Check the home page',
      'Die Web-Oberfläche lädt zuverlässig und zeigt auf kleinen und großen Bildschirmen alle Inhalte.': 'The web interface loads reliably and shows all content on small and large screens.',
      'Die Startseite lädt ohne Serverfehler.': 'The home page loads without a server error.',
      'Die Seite ist bei 390 Pixel Breite ohne horizontales Scrollen nutzbar.': 'The page is usable at 390 pixels wide without horizontal scrolling.',
      'Die wichtigsten Bedienelemente sind per Tastatur erreichbar.': 'The most important controls are reachable by keyboard.',
      'App-Start prüfen': 'Check app start',
      'Die Android-App startet auf einem Testgerät, und die erste Ansicht lädt ohne Absturz.': 'The Android app starts on a test device, and the first view loads without a crash.',
      'Der Startbildschirm erscheint nach dem Start.': 'The start screen appears after launch.',
      'Die App stürzt beim Wechsel der Ansicht nicht ab.': 'The app does not crash when switching views.',
      'Der Build läuft ohne Fehler.': 'The build runs without errors.',
      'Container-Start prüfen': 'Check container start',
      'Der Container baut und startet, und die Anwendung antwortet auf die erste Anfrage.': 'The container builds and starts, and the application answers the first request.',
      'Das Image baut ohne Fehler.': 'The image builds without errors.',
      'Der Container startet und bleibt aktiv.': 'The container starts and stays active.',
      'Die Anwendung antwortet auf die Prüfanfrage.': 'The application answers the check request.',
      'Gerät nach dem Update prüfen': 'Check the device after the update',
      'Die Firmware startet auf dem Testgerät, und die Netzwerkverbindung steht.': 'The firmware starts on the test device, and the network connection works.',
      'Das Gerät startet nach dem Update ohne Fehlermeldung.': 'The device starts after the update without an error message.',
      'Die Netzwerkverbindung ist erreichbar.': 'The network connection is reachable.',
      'Die wichtigsten Einstellungen bleiben erhalten.': 'The most important settings are preserved.',
      'Was du tust': 'What you do',
      'Woran du es erkennst': 'How you can tell it worked',
      'Wenn es hakt': 'If something goes wrong',
      'Stand: {{date}}': 'As of: {{date}}',
      'Ich bin fertig, jetzt prüfen': 'I am done, check now',
      'Später fortsetzen': 'Continue later',
      'Fortsetzen': 'Resume',
      'Wartet auf eine Aktion außerhalb von Vibe.': 'Waiting for an action outside Vibe.',
      'Diese Anleitung ist übersprungen.': 'This guide is skipped.',
      'Weiterhin fehlende Pakete: {{keys}}.': 'Still missing packages: {{keys}}.',
      'Noch kein API-Schlüssel hinterlegt. Füge ihn oben ein.': 'No API key is stored yet. Enter it above.',
      'Die Prüfung ist noch nicht abgeschlossen.': 'The check is not complete yet.',
      'Seite öffnen': 'Open page',
      'Auf diesem System läuft die Installation im Container.': 'On this system the installation runs in a container.',
      'Anleitung': 'Guide',
      'Unbekannte Anleitung.': 'Unknown guide.',
      'Unbekannte Aktion.': 'Unknown action.',
      'Der Fortschritt wurde anderswo geändert. Lade die Seite neu.': 'The progress changed elsewhere. Reload the page.',
      'Projektleitfaden': 'Project guide',
      'Beschreibe dein Projekt jetzt. Der Leitfaden ist optional; du kannst ihn überspringen.': 'Describe your project now. The guide is optional; you can skip it.',
      'Deine Antworten füllen SPEC.md und fehlende Projektdateien.': 'Your answers fill SPEC.md and missing project files.',
      '{{title}} (optional)': '{{title}} (optional)',
      'Leitfaden speichern': 'Save guide',
      'Ohne Leitfaden weiter': 'Continue without guide',
      'Projektleitfaden wird gespeichert …': 'Saving project guide …',
      'Projektleitfaden konnte nicht geladen werden: {{message}}': 'Project guide could not be loaded: {{message}}',
      'Projektleitfaden konnte nicht gespeichert werden: {{message}}': 'Project guide could not be saved: {{message}}',
      'Fertig': 'Finish',
      'Lade Einrichtung …': 'Loading setup …',
      'wird aktualisiert …': 'updating …',
      'Erste Agenten': 'First agents',
      'Erstes Team': 'First team',
      'Zuerst ein Projekt anlegen.': 'Create a project first.',
      'Die Pflichtschritte sind erledigt. Die nächsten Schritte sind optional.': 'The required steps are done. The next steps are optional.',
      'Was noch fehlt': 'What is still missing',
      'Schritt öffnen': 'Open step',
      'Als wartend gespeichert – die Karte bleibt hier und lässt sich mit „Fortsetzen“ wieder öffnen.': 'Saved as waiting – the card stays here and can be reopened with “Resume”.',
      'Die laufende Prüfung endet gleich; „Später fortsetzen“ wird danach ausgeführt.': 'The running check finishes shortly; “Continue later” will be applied afterwards.',
      'Die laufende Prüfung endet gleich; „Fortsetzen“ wird danach ausgeführt.': 'The running check finishes shortly; “Resume” will be applied afterwards.',
      'Entscheidungshilfe': 'Decision aid',
      'Minimum: Du brauchst mindestens einen verbundenen Anbieter – per OAuth-Anmeldung, API-Schlüssel im Tresor oder – falls verfügbar – ein keyloses Free-Modell. Die Modellwahl ist optional.': 'Minimum: You need at least one connected provider – via OAuth sign-in, an API key in the vault or – if available – a keyless free model. Choosing a model is optional.',
      'Einsteiger: Die OAuth-Anmeldung funktioniert ohne Schlüsselkopieren.': 'Beginner path: OAuth sign-in works without copying a key.',
      'Keylos: Ein keyloses Free-Modell von OpenCode funktioniert ohne API-Key und ohne Schlüssel; wähle es unten aus, ohne ein Konto anzulegen.': 'Keyless: A keyless OpenCode free model works without an API key and without a key; choose it below without creating an account.',
      'Ohne keyloses Free-Modell brauchst du ein Provider-Konto und einen API-Schlüssel (oder eine OAuth-Anmeldung).': 'Without a keyless free model you need a provider account and an API key (or an OAuth sign-in).',
      'Nach der Installation wird geprüft, ob ein keyloses Free-Modell verfügbar ist; sonst brauchst du ein Provider-Konto und einen API-Schlüssel (oder OAuth).': 'After installation it is checked whether a keyless free model is available; otherwise you need a provider account and an API key (or OAuth).',
      'Kostenloses Modell ohne Schlüssel': 'Free model without key',
      'OpenCode bietet keylose Free-Modelle ohne API-Schlüssel. Wähle ein Modell, um es direkt zu verwenden.': 'OpenCode offers keyless free models without an API key. Choose a model to use it directly.',
      'Kostenloses Modell verwenden: {{model}}': 'Use free model: {{model}}',
      'Kosten: Vibe verursacht keine Anbieterkosten. Die Anbieter berechnen die Nutzung nach eigenen Preisen. Die Modelltabelle zeigt Preis und Datenbedingungen aus dem lokalen Katalog ohne Gewähr.': 'Costs: Vibe causes no provider costs. Providers charge for usage according to their own prices. The model table shows price and data terms from the local catalog without guarantee.',
      'Kostenlos und lokal: Ollama ist kostenlos und lokal. Es erfordert Installation und Start sowie die Einrichtung in OpenCode.': 'Free and local: Ollama is free and local. It requires installation and launch as well as setup in OpenCode.',
      'Dieser Schritt braucht trotzdem einen verbundenen Anbieter; Ollama ersetzt ihn nicht.': 'This step still needs a connected provider; Ollama does not replace it.',
      'Ollama-Dokumentation': 'Ollama documentation',
      'Starte eine der geführten Touren oder lege direkt los.': 'Start one of the guided tours or get started directly.',
      'Die Demo zeigt Vibe mit einem schreibgeschützten Beispielprojekt. Der Knopf öffnet das Demo-Projekt und startet direkt die geführte Tour.': 'The demo shows Vibe with a read-only sample project. The button opens the demo project and starts the guided tour right away.',
      'Tutorial schließen': 'Close tutorial',
      'Station {{n}} von {{total}}': 'Stop {{n}} of {{total}}',
      'Neues Projekt': 'New project',
      'Auf der Startseite legst du ein Projekt im Standardordner an. Name und Typ genügen für den Anfang.': 'Create a project in the default folder on the home page. A name and a type are enough to start.',
      'Projektname': 'Project name',
      'Der Name wird schon beim Tippen geprüft: Erlaubt sind a–z, 0–9 und -.': 'The name is checked while you type: a–z, 0–9 and - are allowed.',
      'Nach dem Anlegen öffnet sich die Projektansicht. Dort findest du Arbeitspakete, Ausgabe und Einstellungen.': 'After creation the project view opens. There you find work packages, output and settings.',
      'Ticketbrett': 'Ticket board',
      'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung.': 'The board shows work packages in draft, ready and in progress.',
      'Neues Arbeitspaket': 'New work package',
      'Mit „Neues Arbeitspaket“ legst du eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien an.': 'With “New work package” you create a scoped task with a goal and acceptance criteria.',
      'Nächster Schritt': 'Next step',
      'Sobald ein Paket bereit ist, kann ein Agent es im Run bearbeiten.': 'As soon as a package is ready, an agent can work on it in a run.',
      'Agentenliste': 'Agent list',
      'Hier siehst du die Agenten, die Vibe für Projekte und Teams einsetzen kann.': 'Here you see the agents Vibe can use for projects and teams.',
      'Neuer Agent': 'New agent',
      'Mit „Neuer Agent“ legst du einen Agenten mit Rolle und Anweisungen an.': 'With “New agent” you create an agent with a role and instructions.',
      'Teams': 'Teams',
      'Teams bündeln mehrere Agenten für ein Projekt.': 'Teams group several agents for a project.',
      'Neues Team': 'New team',
      'Mit „Neues Team“ stellst du eine Gruppe von Agenten zusammen.': 'With “New team” you assemble a group of agents.',
      'Vibe-Agent': 'Vibe agent',
      'Name des Vibe-Agenten': 'Vibe agent name',
      'Prompt für den Vibe-Agenten': 'Prompt for the vibe agent',
      'Vibe-Agent anlegen': 'Create vibe agent',
      'Modelle (optional)': 'Models (optional)',
      'Modell auswählen': 'Choose model',
      'Keine nutzbaren Modelle. Richte zuerst den OpenCode-Schritt ein – mindestens ein verbundener Anbieter.': 'No usable models. Set up the OpenCode step first – at least one connected provider.',
      'Zum OpenCode-Schritt': 'Go to the OpenCode step',
      'Der Vibe-Agent ist der zentrale Agent für alle Projekte. Modus, Rechte und Subagenten-Freigaben setzt Vibe automatisch.': 'The vibe agent is the central agent for all projects. Vibe sets mode, permissions and subagent grants automatically.',
      'Lade Vibe-Agent …': 'Loading vibe agent …',
      'Vibe-Agent konnte nicht geladen werden.': 'The vibe agent could not be loaded.',
      'Vibe-Agent „{{name}}“ ist eingerichtet.': 'Vibe agent “{{name}}” is set up.',
      'Noch kein Vibe-Agent eingerichtet.': 'No vibe agent is set up yet.',
      'Bitte zuerst ein Modell wählen.': 'Choose a model first.',
      'Der Vibe-Agent konnte nicht angelegt werden.': 'The vibe agent could not be created.',
      'Der Vibe-Agent ist eingerichtet.': 'The vibe agent is set up.',
      'Dem Vibe-Agenten fehlt noch ein Modell.': 'The vibe agent is missing a model.',
      'Wähle im Vibe-Agent-Schritt ein Modell.': 'Choose a model in the vibe agent step.',
      'Lege im Vibe-Agent-Schritt den zentralen Agenten an.': 'Create the central agent in the vibe agent step.',
      'Bereit: OpenCode {{version}} mit {{provider}}. Die Modellwahl ist optional.': 'Ready: OpenCode {{version}} with {{provider}}. Model selection is optional.',
      'Du bist der zentrale Vibe-Agent. Du planst Aufgaben, koordinierst Subagenten und prüfst Ergebnisse, bevor du sie meldest.': 'You are the central vibe agent. You plan tasks, coordinate subagents and review results before reporting them.',
      'Abgelehnt': 'Rejected',
      'Nicht geprüft': 'Not checked',
      'Erreichbar': 'Reachable',
      'Nicht erreichbar': 'Not reachable',
      'Modell prüfen': 'Check model',
      'Modell geprüft': 'Model checked',
      'Mitgliedschaft abgelaufen.': 'Membership expired.',
      'Mindestens ein verbundener Anbieter wurde noch nicht geprüft. Ob ein Modell wirklich antwortet, ist noch nicht sicher.': 'At least one connected provider has not been checked yet. Whether a model really responds is not yet certain.',
      'Wird geprüft …': 'Checking …',
      'Der API-Schlüssel wurde vom Anbieter abgelehnt. Prüfe den Schlüssel und versuche es erneut.': 'The provider rejected the API key. Check the key and try again.',
      'Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft).': 'The API key has not been checked yet (not checked).',
      'Prüfung läuft – das kann bis zu einer Minute dauern.': 'The check is running – this may take up to a minute.',
      'Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft). Grund: {{reason}}': 'The API key has not been checked yet (not checked). Reason: {{reason}}',
      'Synchronisierung mit OpenCode fehlgeschlagen.': 'Synchronization with OpenCode failed.',
      'Kein passendes Modell für die Prüfung gefunden.': 'No suitable model found for the check.',
      'Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.': 'The key check failed. Please try again.',
      'Die Prüfung des Schlüssels hat zu lange gedauert. Bitte versuche es erneut.': 'The key check took too long. Please try again.',
      'Der Prüfstatus konnte nicht geladen werden. Bitte versuche es erneut.': 'The check result could not be loaded. Please try again.',
      'Der Schlüssel wird geprüft …': 'Checking the key …',
      'Der Schlüssel wurde geprüft und ist gültig.': 'The key was checked and is valid.',
      'Der Schlüssel wurde abgelehnt.': 'The key was rejected.',
      'Der Schlüssel konnte nicht geprüft werden.': 'The key could not be checked.',
      'Der API-Schlüssel wurde abgelehnt. Prüfe den Schlüssel und versuche es erneut.': 'The API key was rejected. Check the key and try again.',
      'Der API-Schlüssel wurde noch nicht geprüft.': 'The API key has not been checked yet.',
      'Modell gespeichert: 1 Agent aktualisiert.': 'Model saved: 1 agent updated.',
      'Modell gespeichert: {{count}} Agenten aktualisiert.': 'Model saved: {{count}} agents updated.',
      'Noch abweichende Agenten: {{agents}}. Sie laufen weiter mit einem anderen Modell.': 'Agents still deviating: {{agents}}. They continue with a different model.',
      'Alle Agenten auf dieses Modell umstellen': 'Switch all agents to this model'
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
      'OpenCode ist installiert, aber noch kein Modellanbieter verbunden.': 'OpenCode ist installiert, aber noch kein Modellanbieter verbunden.',
      'OpenCode ist nicht installiert.': 'OpenCode ist nicht installiert.',
      'OpenCode konnte nicht geprüft werden: {{message}}': 'OpenCode konnte nicht geprüft werden: {{message}}',
      'Alle benötigten Werkzeuge sind vorhanden.': 'Alle benötigten Werkzeuge sind vorhanden.',
      'Fehlende Prüfungen: {{tools}}.': 'Fehlende Prüfungen: {{tools}}.',
      'Fehlende Prüfungen: {{tools}}. Eine frische Neuprüfung war nicht möglich; starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.': 'Fehlende Prüfungen: {{tools}}. Eine frische Neuprüfung war nicht möglich; starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.',
      'Starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.': 'Starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.',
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
      'Verbinde im OpenCode-Schritt einen Anbieter oder wähle ein nutzbares Free-Modell.': 'Verbinde im OpenCode-Schritt einen Anbieter oder wähle ein nutzbares Free-Modell.',
      'Installiere OpenCode und prüfe diesen Schritt erneut.': 'Installiere OpenCode und prüfe diesen Schritt erneut.',
      'OpenCode konnte nicht geprüft werden.': 'OpenCode konnte nicht geprüft werden.',
      'Installiere bubblewrap, damit Agenten in der Sandbox laufen.': 'Installiere bubblewrap, damit Agenten in der Sandbox laufen.',
      'Binde den Ordner mit deinen Projekten ein.': 'Binde den Ordner mit deinen Projekten ein.',
      'Lege ein Projekt an oder öffne ein vorhandenes.': 'Lege ein Projekt an oder öffne ein vorhandenes.',
      'Starte das erste Arbeitspaket.': 'Starte das erste Arbeitspaket.',
      'OpenCode einrichten': 'OpenCode einrichten',
      'Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.': 'Vibe plant, startet und prüft Arbeit. Die Programmierarbeit erledigt OpenCode, ein Programm, das KI-Modelle ansteuert. Aktuell unterstützt Vibe nur OpenCode.',
      'Aktiver Harness: {{harness}}': 'Aktiver Harness: {{harness}}',
      'Voraussetzung: OpenCode ist installiert (npm install -g @opencode/cli).': 'Voraussetzung: OpenCode ist installiert (npm install -g @opencode/cli).',
      'Voraussetzung: Modell-Provider oder OAuth-Anmeldung (vibe models).': 'Voraussetzung: Modell-Provider oder OAuth-Anmeldung (vibe models).',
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
      'Lokal installieren (nach ~/.local)': 'Lokal installieren (nach ~/.local)',
      'Lokale Installation starten?': 'Lokale Installation starten?',
      'Vibe installiert OpenCode mit npm im Nutzerverzeichnis ~/.local. Dafür sind keine Systemrechte nötig.': 'Vibe installiert OpenCode mit npm im Nutzerverzeichnis ~/.local. Dafür sind keine Systemrechte nötig.',
      'Zustimmen und lokal installieren': 'Zustimmen und lokal installieren',
      'Lokale Installation abgeschlossen.': 'Lokale Installation abgeschlossen.',
      'npm läuft. Die Installation kann 1–3 Minuten dauern.': 'npm läuft. Die Installation kann 1–3 Minuten dauern.',
      'Abbrechen': 'Abbrechen',
      'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.': 'npm ist nicht vorhanden. Installiere OpenCode als Systempaket über den Paketmanager deines Systems.',
      'Zum Handbuch: OpenCode installieren': 'Zum Handbuch: OpenCode installieren',
      'Neu prüfen': 'Neu prüfen',
      'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.': 'OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.',
      'OpenCode meldet eine nur angenommene Version. Vibe nutzt sie mit Hinweis; Weiter bleibt erlaubt.': 'OpenCode meldet eine nur angenommene Version. Vibe nutzt sie mit Hinweis; Weiter bleibt erlaubt.',
      'Weiter': 'Weiter',
      'Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.': 'Bereit: OpenCode {{version}} mit {{provider}} und Modell {{model}}.',
      'Noch kein Modellanbieter verbunden.': 'Noch kein Modellanbieter verbunden.',
      'Eigener Anbieter (API-Schlüssel)': 'Eigener Anbieter (API-Schlüssel)',
      'Öffne die OpenCode-Konsole und lege dort ein Konto an.': 'Öffne die OpenCode-Konsole und lege dort ein Konto an.',
      'Öffne die OpenAI Platform und lege dort ein Konto an.': 'Öffne die OpenAI Platform und lege dort ein Konto an.',
      'Öffne die Anthropic Console und lege dort ein Konto an.': 'Öffne die Anthropic Console und lege dort ein Konto an.',
      'Öffne Google AI Studio und lege dort ein Konto an.': 'Öffne Google AI Studio und lege dort ein Konto an.',
      'Öffne OpenRouter und lege dort ein Konto an.': 'Öffne OpenRouter und lege dort ein Konto an.',
      'Öffne die Dokumentation von {{provider}} und lege dort ein Konto an.': 'Öffne die Dokumentation von {{provider}} und lege dort ein Konto an.',
      '{{provider}} ist bereits über OpenCode angemeldet. Ein eigener API-Schlüssel ist optional, aber robuster.': '{{provider}} ist bereits über OpenCode angemeldet. Ein eigener API-Schlüssel ist optional, aber robuster.',
      'Erzeuge im Anbieterkonto einen API-Schlüssel für Vibe.': 'Erzeuge im Anbieterkonto einen API-Schlüssel für Vibe.',
      'Trage den Schlüssel unten ein und speichere ihn im verschlüsselten Tresor.': 'Trage den Schlüssel unten ein und speichere ihn im verschlüsselten Tresor.',
      'Anbieter einrichten: {{provider}}': 'Anbieter einrichten: {{provider}}',
      'Konto und API-Schlüssel bei {{provider}}': 'Konto und API-Schlüssel bei {{provider}}',
      'Weitere Anbieter fügst du genauso hinzu. Gespeicherte Schlüssel bleiben unter „Vorhandene Schlüssel“ wählbar.': 'Weitere Anbieter fügst du genauso hinzu. Gespeicherte Schlüssel bleiben unter „Vorhandene Schlüssel“ wählbar.',
      'Über OpenCode angemeldet': 'Über OpenCode angemeldet',
      'Tresorschlüssel fehlt': 'Tresorschlüssel fehlt',
      'Vibe speichert API-Schlüssel nur im verschlüsselten Tresor. Lege zuerst den Tresorschlüssel an; bis dahin bleibt das Speichern von Schlüsseln gesperrt.': 'Vibe speichert API-Schlüssel nur im verschlüsselten Tresor. Lege zuerst den Tresorschlüssel an; bis dahin bleibt das Speichern von Schlüsseln gesperrt.',
      'Anbieter suchen': 'Anbieter suchen',
      'Dokumentation': 'Dokumentation',
      'Kein Anbieter gefunden.': 'Kein Anbieter gefunden.',
      'Anbieter-ID': 'Anbieter-ID',
      'Anbieter-ID eingeben, die OpenCode kennt.': 'Anbieter-ID eingeben, die OpenCode kennt.',
      'Verbunden': 'Verbunden',
      'API-Schlüssel': 'API-Schlüssel',
      'Speichern': 'Speichern',
      'Schlüssel speichern': 'Schlüssel speichern',
      'Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.': 'Der Schlüssel wird nur im verschlüsselten Tresor gespeichert und nie angezeigt.',
      'Ich habe noch keinen Schlüssel': 'Ich habe noch keinen Schlüssel',
      'Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein.': 'Du brauchst ein Konto und einen API-Schlüssel beim Anbieter. Lege das Konto an, erzeuge einen Schlüssel und trage ihn oben ein.',
      'Vorhandene Schlüssel': 'Vorhandene Schlüssel',
      'Auswählen': 'Auswählen',
      'Ausgewählt': 'Ausgewählt',
      'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.': 'Für den verschlüsselten Tresor fehlt ein Schlüssel. Vibe nutzt den OS-Schlüsselbund oder die Umgebungsvariable VIBE_KEYS_VAULT_KEY.',
      'Tresorschlüssel anlegen': 'Tresorschlüssel anlegen',
      'Tresorschlüssel angelegt.': 'Tresorschlüssel angelegt.',
      'Tresorschlüssel ist bereits verfügbar.': 'Tresorschlüssel ist bereits verfügbar.',
      'Der Tresorschlüssel konnte nicht angelegt werden.': 'Der Tresorschlüssel konnte nicht angelegt werden.',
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
      'Wird ausgeführt …': 'Wird ausgeführt …',
      'Modelle werden geladen …': 'Modelle werden geladen …',
      'Das hier gewählte Modell wird zum Standardmodell für die Rollenagenten coder und reviewer und für das Standardteam. So arbeiten Umsetzung und Prüfung von Anfang an mit demselben Modell. Pflicht: Wähle das Modell hier, bevor du im nächsten Schritt den Vibe-Agenten anlegst.': 'Das hier gewählte Modell wird zum Standardmodell für die Rollenagenten coder und reviewer und für das Standardteam. So arbeiten Umsetzung und Prüfung von Anfang an mit demselben Modell. Pflicht: Wähle das Modell hier, bevor du im nächsten Schritt den Vibe-Agenten anlegst.',
      'Wähle zuerst ein Modell und klicke dann auf „Vibe-Agent anlegen“. Als zentraler Agent plant, koordiniert und prüft er alle Projekte und kann ohne Modell nicht arbeiten. Sein Modell gilt als Standard, solange ein Projekt oder Team nichts anderes vorgibt.': 'Wähle zuerst ein Modell und klicke dann auf „Vibe-Agent anlegen“. Als zentraler Agent plant, koordiniert und prüft er alle Projekte und kann ohne Modell nicht arbeiten. Sein Modell gilt als Standard, solange ein Projekt oder Team nichts anderes vorgibt.',
      'Schlüssel gespeichert.': 'Schlüssel gespeichert.',
      'Schlüssel ausgewählt.': 'Schlüssel ausgewählt.',
      'OpenCode hat den Schlüssel nicht übernommen.': 'OpenCode hat den Schlüssel nicht übernommen.',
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
      'Alles Wichtige ist bereit': 'Alles Wichtige ist bereit',
      'Hinweis': 'Hinweis',
      '1 Punkt braucht Aufmerksamkeit': '1 Punkt braucht Aufmerksamkeit',
      '{{n}} Punkte brauchen Aufmerksamkeit': '{{n}} Punkte brauchen Aufmerksamkeit',
      'Erneut prüfen': 'Erneut prüfen',
      'Eine frische Neuprüfung war nicht möglich. Das Dashboard muss neu gestartet werden: vibe ui stop und vibe ui start.': 'Eine frische Neuprüfung war nicht möglich. Das Dashboard muss neu gestartet werden: vibe ui stop und vibe ui start.',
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
      'Sandbox verfügbar (bubblewrap ist installiert).': 'Sandbox verfügbar (bubblewrap ist installiert).',
      'Sandbox für alle Projekte einschalten': 'Sandbox für alle Projekte einschalten',
      'Mehr über die Sandbox': 'Mehr über die Sandbox',
      'Die Sandbox ist eine Schreibgrenze, keine vollständige Isolation. Sie begrenzt, wo der Agent schreiben darf; Lesen ist nicht eingeschränkt, und Netzwerk bleibt erlaubt. Der .vibe-Ordner des Projekts bleibt schreibgeschützt.': 'Die Sandbox ist eine Schreibgrenze, keine vollständige Isolation. Sie begrenzt, wo der Agent schreiben darf; Lesen ist nicht eingeschränkt, und Netzwerk bleibt erlaubt. Der .vibe-Ordner des Projekts bleibt schreibgeschützt.',
      'Schalte die Sandbox pro Projekt in den Einstellungen mit „Einschalten“ oder über den Schalter für alle Projekte ein; wenn ein Build Caches braucht, trage sie als Sandbox-Werkzeuge in den Projekt-Einstellungen oder in der Konfiguration ein.': 'Schalte die Sandbox pro Projekt in den Einstellungen mit „Einschalten“ oder über den Schalter für alle Projekte ein; wenn ein Build Caches braucht, trage sie als Sandbox-Werkzeuge in den Projekt-Einstellungen oder in der Konfiguration ein.',
      'Zustimmung erforderlich, um fortzufahren.': 'Zustimmung erforderlich, um fortzufahren.',
      'Projekt': 'Projekt',
      'Projekt auswählen': 'Projekt auswählen',
      'Sandbox ist für dieses Projekt eingeschaltet.': 'Sandbox ist für dieses Projekt eingeschaltet.',
      'Sandbox ist für dieses Projekt ausgeschaltet.': 'Sandbox ist für dieses Projekt ausgeschaltet.',
      'Prüfen': 'Prüfen',
      'Einschalten': 'Einschalten',
      'Ausschalten': 'Ausschalten',
      'Auf diesem System ist keine Sandbox verfügbar.': 'Auf diesem System ist keine Sandbox verfügbar.',
      'Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker werden nicht als Sandbox verwendet.': 'Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker werden nicht als Sandbox verwendet.',
      'Unter Windows kannst du Vibe in WSL betreiben und dort bubblewrap installieren; auf macOS gibt es derzeit keine Sandbox.': 'Unter Windows kannst du Vibe in WSL betreiben und dort bubblewrap installieren; auf macOS gibt es derzeit keine Sandbox.',
      'Bubblewrap ist die einzige Sandbox in Vibe; Podman und Docker werden nicht als Sandbox verwendet.': 'Bubblewrap ist die einzige Sandbox in Vibe; Podman und Docker werden nicht als Sandbox verwendet.',
      'Dieses Konto hat keine Adminrechte (sudo). Der Befehl braucht Administratorrechte; bitte eine Administratorin oder einen Administrator ausführen lassen.': 'Dieses Konto hat keine Adminrechte (sudo). Der Befehl braucht Administratorrechte; bitte eine Administratorin oder einen Administrator ausführen lassen.',
      'Der Befehl braucht Administratorrechte (sudo).': 'Der Befehl braucht Administratorrechte (sudo).',
      'Ohne Adminrechte ohne Sandbox weiterfahren': 'Ohne Adminrechte ohne Sandbox weiterfahren',
      'Ohne Sandbox laufen Agenten ohne Schreibgrenze: Sie lesen und schreiben überall, wo dieses Konto Zugriff hat – nicht nur im Projektordner.': 'Ohne Sandbox laufen Agenten ohne Schreibgrenze: Sie lesen und schreiben überall, wo dieses Konto Zugriff hat – nicht nur im Projektordner.',
      'Das gilt für diese Installation, solange bubblewrap fehlt, und nicht nur in einer Testumgebung. Eine weitere Sandbox-Option gibt es derzeit nicht.': 'Das gilt für diese Installation, solange bubblewrap fehlt, und nicht nur in einer Testumgebung. Eine weitere Sandbox-Option gibt es derzeit nicht.',
      'Mit dem Häkchen unten setzt du ohne Sandbox fort; das Warnsymbol ⚠ in der Kopfzeile bleibt, bis eine Sandbox aktiv ist.': 'Mit dem Häkchen unten setzt du ohne Sandbox fort; das Warnsymbol ⚠ in der Kopfzeile bleibt, bis eine Sandbox aktiv ist.',
      'Die Sandbox braucht das Paket bubblewrap und Adminrechte (sudo). Lass bubblewrap von einer Administratorin, einem Administrator oder eurer IT installieren oder bestätige den Betrieb ohne Sandbox.': 'Die Sandbox braucht das Paket bubblewrap und Adminrechte (sudo). Lass bubblewrap von einer Administratorin, einem Administrator oder eurer IT installieren oder bestätige den Betrieb ohne Sandbox.',
      'Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.': 'Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.',
      'Voraussetzungen: Die Sandbox braucht bubblewrap und Adminrechte (sudo); ohne Administratorrechte ist sie nicht aktivierbar. Der Installationsbefehl braucht eine Administratorin, einen Administrator oder eure IT.': 'Voraussetzungen: Die Sandbox braucht bubblewrap und Adminrechte (sudo); ohne Administratorrechte ist sie nicht aktivierbar. Der Installationsbefehl braucht eine Administratorin, einen Administrator oder eure IT.',
      'Ohne Sandbox läuft der Agent ohne Schreibgrenze: Er darf überall schreiben, wo dieses Konto Zugriff hat – im Projektordner, in Home, in anderen Projekten und sogar in .vibe-Dateien. Damit entfallen der Schutz von .vibe und die Schreibgrenze für Läufe und die Paketprüfung. Lesen und Netzwerk sind auch mit Sandbox nicht eingeschränkt und bleiben erlaubt.': 'Ohne Sandbox läuft der Agent ohne Schreibgrenze: Er darf überall schreiben, wo dieses Konto Zugriff hat – im Projektordner, in Home, in anderen Projekten und sogar in .vibe-Dateien. Damit entfallen der Schutz von .vibe und die Schreibgrenze für Läufe und die Paketprüfung. Lesen und Netzwerk sind auch mit Sandbox nicht eingeschränkt und bleiben erlaubt.',
      'Es gibt keinen user-lokalen oder containerbasierten Fallback: Podman und Docker werden nicht als Sandbox verwendet.': 'Es gibt keinen user-lokalen oder containerbasierten Fallback: Podman und Docker werden nicht als Sandbox verwendet.',
      'Sandbox nicht verfügbar': 'Sandbox nicht verfügbar',
      'Auf diesem System ist keine Sandbox verfügbar; Agenten laufen ohne Schreibgrenze – unabhängig von der Zustimmung.': 'Auf diesem System ist keine Sandbox verfügbar; Agenten laufen ohne Schreibgrenze – unabhängig von der Zustimmung.',
      'Sandbox (bubblewrap) installieren': 'Sandbox (bubblewrap) installieren',
      'Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.': 'Installiere bubblewrap mit dem Befehl für deine Distribution und prüfe danach erneut.',
      'Erkannte Distribution: {{distro}}': 'Erkannte Distribution: {{distro}}',
      'Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.': 'Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.',
      'Zustimmung gespeichert am {{date}}': 'Zustimmung gespeichert am {{date}}',
      'Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.': 'Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.',
      'Vibe sucht dort nach Git-Projekten. Es führt keine Befehle aus und löscht nichts. Entfernen aus der Liste löscht keine Dateien. Der Ordner enthält Ihre Projektordner als Unterordner; ist der Ordner selbst ein Repository, zählt er als Projekt.': 'Vibe sucht dort nach Git-Projekten. Es führt keine Befehle aus und löscht nichts. Entfernen aus der Liste löscht keine Dateien. Der Ordner enthält Ihre Projektordner als Unterordner; ist der Ordner selbst ein Repository, zählt er als Projekt.',
      'Arbeitsbereich': 'Arbeitsbereich',
      'Installationsort': 'Installationsort',
      'Logverzeichnis': 'Logverzeichnis',
      'Datenablage': 'Datenablage',
      'Lade Installationspfade …': 'Lade Installationspfade …',
      'Installationspfade konnten nicht geladen werden.': 'Installationspfade konnten nicht geladen werden.',
      'Ordner hinzufügen': 'Ordner hinzufügen',
      'Hinzufügen': 'Hinzufügen',
      'Ordner entfernen': 'Ordner entfernen',
      'Entfernen': 'Entfernen',
      'Standardordner': 'Standardordner',
      '{{n}} Projekt': '{{n}} Projekt',
      '{{n}} Projekte': '{{n}} Projekte',
      'Neu einlesen': 'Neu einlesen',
      'Lade Entwicklungsordner …': 'Lade Entwicklungsordner …',
      'Entwicklungsordner konnten nicht geladen werden.': 'Entwicklungsordner konnten nicht geladen werden.',
      'Noch kein Entwicklungsordner eingebunden.': 'Noch kein Entwicklungsordner eingebunden.',
      'Pfad fehlt.': 'Pfad fehlt.',
      'Der Pfad {{path}} ist zu allgemein. Ein Entwicklungsordner enthält Ihre Projektordner als Unterordner; Systemordner und das Benutzerverzeichnis selbst sind zu breit. Beispiel: {{example}}': 'Der Pfad {{path}} ist zu allgemein. Ein Entwicklungsordner enthält Ihre Projektordner als Unterordner; Systemordner und das Benutzerverzeichnis selbst sind zu breit. Beispiel: {{example}}',
      'Der Ordner existiert nicht: {{path}}': 'Der Ordner existiert nicht: {{path}}',
      'Der Standardordner kann nicht entfernt werden.': 'Der Standardordner kann nicht entfernt werden.',
      'Durchsuchen': 'Durchsuchen',
      'Nach oben': 'Nach oben',
      'Schließen': 'Schließen',
      'Diesen Ordner wählen': 'Diesen Ordner wählen',
      'Ordner anlegen': 'Ordner anlegen',
      'Ordner anlegen und hinzufügen': 'Ordner anlegen und hinzufügen',
      'Neuer Ordner': 'Neuer Ordner',
      'Neuer Ordnername': 'Neuer Ordnername',
      'Keine Unterordner.': 'Keine Unterordner.',
      'Lade Ordner …': 'Lade Ordner …',
      'Ordner konnte nicht gelesen werden.': 'Ordner konnte nicht gelesen werden.',
      'Der Pfad ist kein Ordner: {{path}}': 'Der Pfad ist kein Ordner: {{path}}',
      'Der Ordner konnte nicht angelegt werden: {{path}}': 'Der Ordner konnte nicht angelegt werden: {{path}}',
      'Der Name darf keine Schrägstriche enthalten.': 'Der Name darf keine Schrägstriche enthalten.',
      'Standardordner entfernen?': 'Standardordner entfernen?',
      'Der Standardordner {{path}} wird aus der Konfiguration entfernt. {{next}} wird der neue Standardordner. Dateien und Ordner auf der Festplatte bleiben erhalten.': 'Der Standardordner {{path}} wird aus der Konfiguration entfernt. {{next}} wird der neue Standardordner. Dateien und Ordner auf der Festplatte bleiben erhalten.',
      'Der Standardordner {{path}} wird aus der Konfiguration entfernt. Dateien und Ordner auf der Festplatte bleiben erhalten.': 'Der Standardordner {{path}} wird aus der Konfiguration entfernt. Dateien und Ordner auf der Festplatte bleiben erhalten.',
      'Name': 'Name',
      'Typ': 'Typ',
      'Projektordner': 'Projektordner',
      'Der Vibe-Workspace ist für die Laufzeitdaten von Vibe vorgesehen. Wähle einen eigenen Entwicklungsordner, damit Laufzeitdaten und Projektquellen getrennt bleiben.': 'Der Vibe-Workspace ist für die Laufzeitdaten von Vibe vorgesehen. Wähle einen eigenen Entwicklungsordner, damit Laufzeitdaten und Projektquellen getrennt bleiben.',
      'projektname (a-z, 0-9, -)': 'projektname (a-z, 0-9, -)',
      'Projekt anlegen': 'Projekt anlegen',
      'Name fehlt.': 'Name fehlt.',
      'Nur a–z, 0–9 und - erlaubt.': 'Nur a–z, 0–9 und - erlaubt.',
      'Unbekannter Projekttyp.': 'Unbekannter Projekttyp.',
      'Ein Projekt mit diesem Namen gibt es bereits.': 'Ein Projekt mit diesem Namen gibt es bereits.',
      'Der Ordner ist kein eingetragener Entwicklungsordner.': 'Der Ordner ist kein eingetragener Entwicklungsordner.',
      'Lade Projekte …': 'Lade Projekte …',
      'Projekte konnten nicht geladen werden.': 'Projekte konnten nicht geladen werden.',
      'Projekttypen konnten nicht geladen werden.': 'Projekttypen konnten nicht geladen werden.',
      'Ein allgemeines Projekt ohne besondere Vorgaben.': 'Ein allgemeines Projekt ohne besondere Vorgaben.',
      'Eine Web-Oberfläche mit einem Server und statischen Dateien.': 'Eine Web-Oberfläche mit einem Server und statischen Dateien.',
      'Eine Android-App mit Gradle-Build und einem Testgerät.': 'Eine Android-App mit Gradle-Build und einem Testgerät.',
      'Eine Anwendung im Container mit einem Dockerfile.': 'Eine Anwendung im Container mit einem Dockerfile.',
      'Eine OpenWrt-Firmware oder ein Router-Paket für eingebettete Geräte.': 'Eine OpenWrt-Firmware oder ein Router-Paket für eingebettete Geräte.',
      'Ein Projekt vom Typ {{type}}.': 'Ein Projekt vom Typ {{type}}.',
      'Titel': 'Titel',
      'Ziel': 'Ziel',
      'Akzeptanzkriterien': 'Akzeptanzkriterien',
      'Ein Akzeptanzkriterium pro Zeile.': 'Ein Akzeptanzkriterium pro Zeile.',
      'Vorlage einsetzen': 'Vorlage einsetzen',
      'Arbeitspaket anlegen': 'Arbeitspaket anlegen',
      'Titel fehlt.': 'Titel fehlt.',
      'Ziel fehlt.': 'Ziel fehlt.',
      'Mindestens ein Akzeptanzkriterium fehlt.': 'Mindestens ein Akzeptanzkriterium fehlt.',
      'Projekt fehlt.': 'Projekt fehlt.',
      'Arbeitspaket {{id}} angelegt.': 'Arbeitspaket {{id}} angelegt.',
      'Arbeitspaket angelegt.': 'Arbeitspaket angelegt.',
      'Der Agent arbeitet in einem eigenen Arbeitsordner und Branch.': 'Der Agent arbeitet in einem eigenen Arbeitsordner und Branch.',
      'Die Prüfungen laufen automatisch gegen das Ergebnis.': 'Die Prüfungen laufen automatisch gegen das Ergebnis.',
      'Am Ende wird zusammengeführt – per Merge oder Pull Request.': 'Am Ende wird zusammengeführt – per Merge oder Pull Request.',
      'Verifikation ist nicht konfiguriert. Setze VERIFY_PACKAGE oder VERIFY_FULL in .vibe/project.env.': 'Verifikation ist nicht konfiguriert. Setze VERIFY_PACKAGE oder VERIFY_FULL in .vibe/project.env.',
      'Zu den Einstellungen': 'Zu den Einstellungen',
      'Kein Projekt vorhanden.': 'Kein Projekt vorhanden.',
      'Erste Schritte im Projekt': 'Erste Schritte im Projekt',
      'Das Projekt startet mit einem kleinen, sichtbaren Ergebnis.': 'Das Projekt startet mit einem kleinen, sichtbaren Ergebnis.',
      'Die wichtigsten Befehle sind in der README beschrieben.': 'Die wichtigsten Befehle sind in der README beschrieben.',
      'Die Prüfungen laufen ohne Fehler.': 'Die Prüfungen laufen ohne Fehler.',
      'Die Änderung ist im Repository sichtbar.': 'Die Änderung ist im Repository sichtbar.',
      'Startseite prüfen': 'Startseite prüfen',
      'Die Web-Oberfläche lädt zuverlässig und zeigt auf kleinen und großen Bildschirmen alle Inhalte.': 'Die Web-Oberfläche lädt zuverlässig und zeigt auf kleinen und großen Bildschirmen alle Inhalte.',
      'Die Startseite lädt ohne Serverfehler.': 'Die Startseite lädt ohne Serverfehler.',
      'Die Seite ist bei 390 Pixel Breite ohne horizontales Scrollen nutzbar.': 'Die Seite ist bei 390 Pixel Breite ohne horizontales Scrollen nutzbar.',
      'Die wichtigsten Bedienelemente sind per Tastatur erreichbar.': 'Die wichtigsten Bedienelemente sind per Tastatur erreichbar.',
      'App-Start prüfen': 'App-Start prüfen',
      'Die Android-App startet auf einem Testgerät, und die erste Ansicht lädt ohne Absturz.': 'Die Android-App startet auf einem Testgerät, und die erste Ansicht lädt ohne Absturz.',
      'Der Startbildschirm erscheint nach dem Start.': 'Der Startbildschirm erscheint nach dem Start.',
      'Die App stürzt beim Wechsel der Ansicht nicht ab.': 'Die App stürzt beim Wechsel der Ansicht nicht ab.',
      'Der Build läuft ohne Fehler.': 'Der Build läuft ohne Fehler.',
      'Container-Start prüfen': 'Container-Start prüfen',
      'Der Container baut und startet, und die Anwendung antwortet auf die erste Anfrage.': 'Der Container baut und startet, und die Anwendung antwortet auf die erste Anfrage.',
      'Das Image baut ohne Fehler.': 'Das Image baut ohne Fehler.',
      'Der Container startet und bleibt aktiv.': 'Der Container startet und bleibt aktiv.',
      'Die Anwendung antwortet auf die Prüfanfrage.': 'Die Anwendung antwortet auf die Prüfanfrage.',
      'Gerät nach dem Update prüfen': 'Gerät nach dem Update prüfen',
      'Die Firmware startet auf dem Testgerät, und die Netzwerkverbindung steht.': 'Die Firmware startet auf dem Testgerät, und die Netzwerkverbindung steht.',
      'Das Gerät startet nach dem Update ohne Fehlermeldung.': 'Das Gerät startet nach dem Update ohne Fehlermeldung.',
      'Die Netzwerkverbindung ist erreichbar.': 'Die Netzwerkverbindung ist erreichbar.',
      'Die wichtigsten Einstellungen bleiben erhalten.': 'Die wichtigsten Einstellungen bleiben erhalten.',
      'Was du tust': 'Was du tust',
      'Woran du es erkennst': 'Woran du es erkennst',
      'Wenn es hakt': 'Wenn es hakt',
      'Stand: {{date}}': 'Stand: {{date}}',
      'Ich bin fertig, jetzt prüfen': 'Ich bin fertig, jetzt prüfen',
      'Später fortsetzen': 'Später fortsetzen',
      'Fortsetzen': 'Fortsetzen',
      'Wartet auf eine Aktion außerhalb von Vibe.': 'Wartet auf eine Aktion außerhalb von Vibe.',
      'Diese Anleitung ist übersprungen.': 'Diese Anleitung ist übersprungen.',
      'Weiterhin fehlende Pakete: {{keys}}.': 'Weiterhin fehlende Pakete: {{keys}}.',
      'Noch kein API-Schlüssel hinterlegt. Füge ihn oben ein.': 'Noch kein API-Schlüssel hinterlegt. Füge ihn oben ein.',
      'Die Prüfung ist noch nicht abgeschlossen.': 'Die Prüfung ist noch nicht abgeschlossen.',
      'Seite öffnen': 'Seite öffnen',
      'Auf diesem System läuft die Installation im Container.': 'Auf diesem System läuft die Installation im Container.',
      'Anleitung': 'Anleitung',
      'Unbekannte Anleitung.': 'Unbekannte Anleitung.',
      'Unbekannte Aktion.': 'Unbekannte Aktion.',
      'Der Fortschritt wurde anderswo geändert. Lade die Seite neu.': 'Der Fortschritt wurde anderswo geändert. Lade die Seite neu.',
      'Projektleitfaden': 'Projektleitfaden',
      'Beschreibe dein Projekt jetzt. Der Leitfaden ist optional; du kannst ihn überspringen.': 'Beschreibe dein Projekt jetzt. Der Leitfaden ist optional; du kannst ihn überspringen.',
      'Deine Antworten füllen SPEC.md und fehlende Projektdateien.': 'Deine Antworten füllen SPEC.md und fehlende Projektdateien.',
      '{{title}} (optional)': '{{title}} (optional)',
      'Leitfaden speichern': 'Leitfaden speichern',
      'Ohne Leitfaden weiter': 'Ohne Leitfaden weiter',
      'Projektleitfaden wird gespeichert …': 'Projektleitfaden wird gespeichert …',
      'Projektleitfaden konnte nicht geladen werden: {{message}}': 'Projektleitfaden konnte nicht geladen werden: {{message}}',
      'Projektleitfaden konnte nicht gespeichert werden: {{message}}': 'Projektleitfaden konnte nicht gespeichert werden: {{message}}',
      'Fertig': 'Fertig',
      'Lade Einrichtung …': 'Lade Einrichtung …',
      'wird aktualisiert …': 'wird aktualisiert …',
      'Erste Agenten': 'Erste Agenten',
      'Erstes Team': 'Erstes Team',
      'Zuerst ein Projekt anlegen.': 'Zuerst ein Projekt anlegen.',
      'Die Pflichtschritte sind erledigt. Die nächsten Schritte sind optional.': 'Die Pflichtschritte sind erledigt. Die nächsten Schritte sind optional.',
      'Was noch fehlt': 'Was noch fehlt',
      'Schritt öffnen': 'Schritt öffnen',
      'Als wartend gespeichert – die Karte bleibt hier und lässt sich mit „Fortsetzen“ wieder öffnen.': 'Als wartend gespeichert – die Karte bleibt hier und lässt sich mit „Fortsetzen“ wieder öffnen.',
      'Die laufende Prüfung endet gleich; „Später fortsetzen“ wird danach ausgeführt.': 'Die laufende Prüfung endet gleich; „Später fortsetzen“ wird danach ausgeführt.',
      'Die laufende Prüfung endet gleich; „Fortsetzen“ wird danach ausgeführt.': 'Die laufende Prüfung endet gleich; „Fortsetzen“ wird danach ausgeführt.',
      'Entscheidungshilfe': 'Entscheidungshilfe',
      'Minimum: Du brauchst mindestens einen verbundenen Anbieter – per OAuth-Anmeldung, API-Schlüssel im Tresor oder – falls verfügbar – ein keyloses Free-Modell. Die Modellwahl ist optional.': 'Minimum: Du brauchst mindestens einen verbundenen Anbieter – per OAuth-Anmeldung, API-Schlüssel im Tresor oder – falls verfügbar – ein keyloses Free-Modell. Die Modellwahl ist optional.',
      'Einsteiger: Die OAuth-Anmeldung funktioniert ohne Schlüsselkopieren.': 'Einsteiger: Die OAuth-Anmeldung funktioniert ohne Schlüsselkopieren.',
      'Keylos: Ein keyloses Free-Modell von OpenCode funktioniert ohne API-Key und ohne Schlüssel; wähle es unten aus, ohne ein Konto anzulegen.': 'Keylos: Ein keyloses Free-Modell von OpenCode funktioniert ohne API-Key und ohne Schlüssel; wähle es unten aus, ohne ein Konto anzulegen.',
      'Ohne keyloses Free-Modell brauchst du ein Provider-Konto und einen API-Schlüssel (oder eine OAuth-Anmeldung).': 'Ohne keyloses Free-Modell brauchst du ein Provider-Konto und einen API-Schlüssel (oder eine OAuth-Anmeldung).',
      'Nach der Installation wird geprüft, ob ein keyloses Free-Modell verfügbar ist; sonst brauchst du ein Provider-Konto und einen API-Schlüssel (oder OAuth).': 'Nach der Installation wird geprüft, ob ein keyloses Free-Modell verfügbar ist; sonst brauchst du ein Provider-Konto und einen API-Schlüssel (oder OAuth).',
      'Kostenloses Modell ohne Schlüssel': 'Kostenloses Modell ohne Schlüssel',
      'OpenCode bietet keylose Free-Modelle ohne API-Schlüssel. Wähle ein Modell, um es direkt zu verwenden.': 'OpenCode bietet keylose Free-Modelle ohne API-Schlüssel. Wähle ein Modell, um es direkt zu verwenden.',
      'Kostenloses Modell verwenden: {{model}}': 'Kostenloses Modell verwenden: {{model}}',
      'Kosten: Vibe verursacht keine Anbieterkosten. Die Anbieter berechnen die Nutzung nach eigenen Preisen. Die Modelltabelle zeigt Preis und Datenbedingungen aus dem lokalen Katalog ohne Gewähr.': 'Kosten: Vibe verursacht keine Anbieterkosten. Die Anbieter berechnen die Nutzung nach eigenen Preisen. Die Modelltabelle zeigt Preis und Datenbedingungen aus dem lokalen Katalog ohne Gewähr.',
      'Kostenlos und lokal: Ollama ist kostenlos und lokal. Es erfordert Installation und Start sowie die Einrichtung in OpenCode.': 'Kostenlos und lokal: Ollama ist kostenlos und lokal. Es erfordert Installation und Start sowie die Einrichtung in OpenCode.',
      'Dieser Schritt braucht trotzdem einen verbundenen Anbieter; Ollama ersetzt ihn nicht.': 'Dieser Schritt braucht trotzdem einen verbundenen Anbieter; Ollama ersetzt ihn nicht.',
      'Ollama-Dokumentation': 'Ollama-Dokumentation',
      'Starte eine der geführten Touren oder lege direkt los.': 'Starte eine der geführten Touren oder lege direkt los.',
      'Die Demo zeigt Vibe mit einem schreibgeschützten Beispielprojekt. Der Knopf öffnet das Demo-Projekt und startet direkt die geführte Tour.': 'Die Demo zeigt Vibe mit einem schreibgeschützten Beispielprojekt. Der Knopf öffnet das Demo-Projekt und startet direkt die geführte Tour.',
      'Tutorial schließen': 'Tutorial schließen',
      'Station {{n}} von {{total}}': 'Station {{n}} von {{total}}',
      'Neues Projekt': 'Neues Projekt',
      'Auf der Startseite legst du ein Projekt im Standardordner an. Name und Typ genügen für den Anfang.': 'Auf der Startseite legst du ein Projekt im Standardordner an. Name und Typ genügen für den Anfang.',
      'Projektname': 'Projektname',
      'Der Name wird schon beim Tippen geprüft: Erlaubt sind a–z, 0–9 und -.': 'Der Name wird schon beim Tippen geprüft: Erlaubt sind a–z, 0–9 und -.',
      'Nach dem Anlegen öffnet sich die Projektansicht. Dort findest du Arbeitspakete, Ausgabe und Einstellungen.': 'Nach dem Anlegen öffnet sich die Projektansicht. Dort findest du Arbeitspakete, Ausgabe und Einstellungen.',
      'Ticketbrett': 'Ticketbrett',
      'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung.': 'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung.',
      'Neues Arbeitspaket': 'Neues Arbeitspaket',
      'Mit „Neues Arbeitspaket“ legst du eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien an.': 'Mit „Neues Arbeitspaket“ legst du eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien an.',
      'Nächster Schritt': 'Nächster Schritt',
      'Sobald ein Paket bereit ist, kann ein Agent es im Run bearbeiten.': 'Sobald ein Paket bereit ist, kann ein Agent es im Run bearbeiten.',
      'Agentenliste': 'Agentenliste',
      'Hier siehst du die Agenten, die Vibe für Projekte und Teams einsetzen kann.': 'Hier siehst du die Agenten, die Vibe für Projekte und Teams einsetzen kann.',
      'Neuer Agent': 'Neuer Agent',
      'Mit „Neuer Agent“ legst du einen Agenten mit Rolle und Anweisungen an.': 'Mit „Neuer Agent“ legst du einen Agenten mit Rolle und Anweisungen an.',
      'Teams': 'Teams',
      'Teams bündeln mehrere Agenten für ein Projekt.': 'Teams bündeln mehrere Agenten für ein Projekt.',
      'Neues Team': 'Neues Team',
      'Mit „Neues Team“ stellst du eine Gruppe von Agenten zusammen.': 'Mit „Neues Team“ stellst du eine Gruppe von Agenten zusammen.',
      'Vibe-Agent': 'Vibe-Agent',
      'Name des Vibe-Agenten': 'Name des Vibe-Agenten',
      'Prompt für den Vibe-Agenten': 'Prompt für den Vibe-Agenten',
      'Vibe-Agent anlegen': 'Vibe-Agent anlegen',
      'Modelle (optional)': 'Modelle (optional)',
      'Modell auswählen': 'Modell auswählen',
      'Keine nutzbaren Modelle. Richte zuerst den OpenCode-Schritt ein – mindestens ein verbundener Anbieter.': 'Keine nutzbaren Modelle. Richte zuerst den OpenCode-Schritt ein – mindestens ein verbundener Anbieter.',
      'Zum OpenCode-Schritt': 'Zum OpenCode-Schritt',
      'Der Vibe-Agent ist der zentrale Agent für alle Projekte. Modus, Rechte und Subagenten-Freigaben setzt Vibe automatisch.': 'Der Vibe-Agent ist der zentrale Agent für alle Projekte. Modus, Rechte und Subagenten-Freigaben setzt Vibe automatisch.',
      'Lade Vibe-Agent …': 'Lade Vibe-Agent …',
      'Vibe-Agent konnte nicht geladen werden.': 'Vibe-Agent konnte nicht geladen werden.',
      'Vibe-Agent „{{name}}“ ist eingerichtet.': 'Vibe-Agent „{{name}}“ ist eingerichtet.',
      'Noch kein Vibe-Agent eingerichtet.': 'Noch kein Vibe-Agent eingerichtet.',
      'Bitte zuerst ein Modell wählen.': 'Bitte zuerst ein Modell wählen.',
      'Der Vibe-Agent konnte nicht angelegt werden.': 'Der Vibe-Agent konnte nicht angelegt werden.',
      'Der Vibe-Agent ist eingerichtet.': 'Der Vibe-Agent ist eingerichtet.',
      'Dem Vibe-Agenten fehlt noch ein Modell.': 'Dem Vibe-Agenten fehlt noch ein Modell.',
      'Wähle im Vibe-Agent-Schritt ein Modell.': 'Wähle im Vibe-Agent-Schritt ein Modell.',
      'Lege im Vibe-Agent-Schritt den zentralen Agenten an.': 'Lege im Vibe-Agent-Schritt den zentralen Agenten an.',
      'Bereit: OpenCode {{version}} mit {{provider}}. Die Modellwahl ist optional.': 'Bereit: OpenCode {{version}} mit {{provider}}. Die Modellwahl ist optional.',
      'Du bist der zentrale Vibe-Agent. Du planst Aufgaben, koordinierst Subagenten und prüfst Ergebnisse, bevor du sie meldest.': 'Du bist der zentrale Vibe-Agent. Du planst Aufgaben, koordinierst Subagenten und prüfst Ergebnisse, bevor du sie meldest.',
      'Abgelehnt': 'Abgelehnt',
      'Nicht geprüft': 'Nicht geprüft',
      'Erreichbar': 'Erreichbar',
      'Nicht erreichbar': 'Nicht erreichbar',
      'Modell prüfen': 'Modell prüfen',
      'Modell geprüft': 'Modell geprüft',
      'Mitgliedschaft abgelaufen.': 'Mitgliedschaft abgelaufen.',
      'Mindestens ein verbundener Anbieter wurde noch nicht geprüft. Ob ein Modell wirklich antwortet, ist noch nicht sicher.': 'Mindestens ein verbundener Anbieter wurde noch nicht geprüft. Ob ein Modell wirklich antwortet, ist noch nicht sicher.',
      'Wird geprüft …': 'Wird geprüft …',
      'Der API-Schlüssel wurde vom Anbieter abgelehnt. Prüfe den Schlüssel und versuche es erneut.': 'Der API-Schlüssel wurde vom Anbieter abgelehnt. Prüfe den Schlüssel und versuche es erneut.',
      'Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft).': 'Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft).',
      'Prüfung läuft – das kann bis zu einer Minute dauern.': 'Prüfung läuft – das kann bis zu einer Minute dauern.',
      'Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft). Grund: {{reason}}': 'Der API-Schlüssel wurde noch nicht geprüft (nicht geprüft). Grund: {{reason}}',
      'Synchronisierung mit OpenCode fehlgeschlagen.': 'Synchronisierung mit OpenCode fehlgeschlagen.',
      'Kein passendes Modell für die Prüfung gefunden.': 'Kein passendes Modell für die Prüfung gefunden.',
      'Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.': 'Die Prüfung des Schlüssels ist fehlgeschlagen. Bitte versuche es erneut.',
      'Die Prüfung des Schlüssels hat zu lange gedauert. Bitte versuche es erneut.': 'Die Prüfung des Schlüssels hat zu lange gedauert. Bitte versuche es erneut.',
      'Der Prüfstatus konnte nicht geladen werden. Bitte versuche es erneut.': 'Der Prüfstatus konnte nicht geladen werden. Bitte versuche es erneut.',
      'Der Schlüssel wird geprüft …': 'Der Schlüssel wird geprüft …',
      'Der Schlüssel wurde geprüft und ist gültig.': 'Der Schlüssel wurde geprüft und ist gültig.',
      'Der Schlüssel wurde abgelehnt.': 'Der Schlüssel wurde abgelehnt.',
      'Der Schlüssel konnte nicht geprüft werden.': 'Der Schlüssel konnte nicht geprüft werden.',
      'Der API-Schlüssel wurde abgelehnt. Prüfe den Schlüssel und versuche es erneut.': 'Der API-Schlüssel wurde abgelehnt. Prüfe den Schlüssel und versuche es erneut.',
      'Der API-Schlüssel wurde noch nicht geprüft.': 'Der API-Schlüssel wurde noch nicht geprüft.',
      'Modell gespeichert: 1 Agent aktualisiert.': 'Modell gespeichert: 1 Agent aktualisiert.',
      'Modell gespeichert: {{count}} Agenten aktualisiert.': 'Modell gespeichert: {{count}} Agenten aktualisiert.',
      'Noch abweichende Agenten: {{agents}}. Sie laufen weiter mit einem anderen Modell.': 'Noch abweichende Agenten: {{agents}}. Sie laufen weiter mit einem anderen Modell.',
      'Alle Agenten auf dieses Modell umstellen': 'Alle Agenten auf dieses Modell umstellen'
    }
  });
}
