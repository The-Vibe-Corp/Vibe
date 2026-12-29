/* Nova project verification section (GH-272).
 *
 * Zeigt die drei Shell-Prüf-Makros (VERIFY_QUICK, VERIFY_PACKAGE, VERIFY_FULL)
 * sowie VERIFY_TESTS (durch Leerzeichen getrennte Testverzeichnisse bzw.
 * Spezifikationen, kein Shell-Befehl) als kompakte Zeilen mit Status. Der
 * Editor liegt im gemeinsamen Bearbeitungs-Aside: mehrzeiliger
 * Monospace-Editor, Statusanzeige, Speichern / Abbrechen / Zurücksetzen sowie
 * eine KI-Hilfe für die Shell-Stufen, deren Vorschlag erst nach
 * ausdrücklicher Übernahme gespeichert wird.
 */
'use strict';

var NVP_VERIFY_META = {
  quick: {title: 'Quick-Prüfung', env: 'VERIFY_QUICK',
    desc: 'Sekunden bis wenige Minuten: Lint, Format, Typprüfung, Unit-Tests.'},
  package: {title: 'Paketprüfung', env: 'VERIFY_PACKAGE',
    desc: 'Quick plus das Lieferergebnis bauen und auf Gültigkeit prüfen.'},
  full: {title: 'Vollprüfung', env: 'VERIFY_FULL',
    desc: 'Package plus Integration, E2E, Sicherheits-Audit und Coverage.'},
  tests: {title: 'Testverzeichnisse', env: 'VERIFY_TESTS',
    desc: 'Durch Leerzeichen getrennte Testverzeichnisse bzw. Spezifikationen '
      + 'für die Vollprüfung; kein Shell-Befehl.'}
};

var NVP_VERIFY_ORDER = ['quick', 'package', 'full', 'tests'];

function nvpVerifyStatus(value) {
  var text = String(value == null ? '' : value).trim();
  if (!text) return 'missing';
  if (text.indexOf('TODO') >= 0) return 'todo';
  return 'valid';
}

function nvpVerifyStatusLabel(status) {
  if (status === 'valid') return tr('gültig');
  if (status === 'todo') return tr('TODO-Platzhalter');
  return tr('fehlt');
}

function nvpVerifyProblem(value, key) {
  var text = String(value == null ? '' : value).trim();
  if (key === 'tests') {
    if (!text) return tr('Die Testangabe darf nicht leer sein.');
    if (text.indexOf('TODO') >= 0) {
      return tr('Die Testangabe enthält noch einen TODO-Platzhalter.');
    }
    return '';
  }
  if (!text) return tr('Der Prüfbefehl darf nicht leer sein.');
  if (text.indexOf('TODO') >= 0) {
    return tr('Dieser Befehl prüft nichts (Platzhalter). Bitte einen echten Test- oder Build-Befehl eintragen.');
  }
  return '';
}

/* Wechselt in die Einstellungen, holt den Verifikationsbereich nach vorn und
   öffnet den Editor der gewünschten Stufe (ohne Angabe: Quick-Prüfung). Die
   Sektion entsteht erst nach dem asynchronen Laden der Projektdaten; deshalb
   wird begrenzt auf ihr Erscheinen gewartet, statt einen festen Zeitpunkt
   anzunehmen. */
var nvpVerifyGotoPending = '';

function nvpVerifyGotoFor(key) {
  var requested = String(key || 'quick');
  if (requested !== 'quick' && requested !== 'package'
    && requested !== 'full' && requested !== 'tests') {
    requested = 'quick';
  }
  if (nvpVerifyGotoPending) {
    nvpVerifyGotoPending = requested;
    return;
  }
  nvpVerifyGotoPending = requested;
  var tab = document.querySelector("[data-nv-ptab='settings']");
  if (tab) tab.click();
  var deadline = Date.now() + 10000;

  function visibleSection() {
    var section = document.querySelector("[data-nv-psection='verification']");
    if (!section || !section.getClientRects().length) return null;
    return section;
  }

  function step() {
    var section = visibleSection();
    if (!section) {
      if (Date.now() >= deadline) { nvpVerifyGotoPending = ''; return; }
      window.setTimeout(step, 50);
      return;
    }
    var target = nvpVerifyGotoPending || requested;
    nvpVerifyGotoPending = '';
    if (typeof section.scrollIntoView === 'function') {
      section.scrollIntoView({block: 'start'});
    }
    var edit = section.querySelector(
      "[data-nv-action='verify-edit'][data-nv-verify-script='" + target + "']");
    if (!edit && target === 'quick') {
      edit = section.querySelector("[data-nv-action='verify-edit']");
    }
    if (edit && typeof edit.click === 'function') edit.click();
  }

  window.setTimeout(step, 0);
}

function nvpVerifyGoto(key) {
  nvpVerifyGotoFor(key || 'quick');
}

function nvpVerifyGotoTests() {
  nvpVerifyGotoFor('tests');
}

/* Einfache zeilenweise Gegenüberstellung: was steht jetzt, was schlägt die
   KI vor. Keine automatische Bewertung und kein automatisches Speichern. */
function nvpVerifyDiff(current, proposed) {
  var box = el('pre', {class: 'nv-verify-diff'});
  String(current || '').split('\n').forEach(function (line) {
    box.append(el('div', {class: 'nv-diff-remove'}, '- ' + line));
  });
  String(proposed || '').split('\n').forEach(function (line) {
    box.append(el('div', {class: 'nv-diff-add'}, '+ ' + line));
  });
  return box;
}

/* GH-278: Sofern der Support-Chat verfügbar ist, läuft die KI-Hilfe sichtbar
   über den Chat; der bisherige Backend-Auftrag bleibt der Rückfallweg. */
function nvpVerifyChatAvailable() {
  return !!(window.NV && NV.chat && typeof NV.chat.assist === 'function'
    && typeof NV.chat.available === 'function' && NV.chat.available());
}

function nvpVerifyAiPrompt(name, key, info, task) {
  var meta = NVP_VERIFY_META[key];
  var type = String((info || {}).detected_type || 'generic');
  return [
    tr('Entwirf den Prüfbefehl {{env}} für das Projekt {{project}} (Typ: {{type}}).',
      {env: meta.env, project: name, type: type}),
    tr('Aufgabe: ') + (String(task || '').trim() || tr('Keine Aufgabe angegeben.')),
    tr('Gib ausschließlich den fertigen Shell-Befehl in einem Codeblock aus. Das Skript läuft im Projektwurzelverzeichnis und muss bei Fehlern mit einem Exit-Code ungleich 0 enden.'),
    tr('Höhere Stufen rufen die niedrigeren auf, statt Befehle zu duplizieren. Verwende keine Zugangsdaten, Tokens oder Kennwörter.')
  ].join('\n');
}

function nvpVerifyEditor(name, token, key, info) {
  var meta = NVP_VERIFY_META[key];
  var isTests = key === 'tests';
  var row = ((info || {}).scripts || {})[key] || {};
  var current = String(row.value || '');
  var suggestion = String(((info || {}).defaults || {})[key] || '');
  var initial = current || suggestion;

  var textarea = el('textarea', {rows: '8', 'data-nv-verify-editor': '',
    'aria-label': tr(meta.title), spellcheck: 'false'});
  textarea.value = initial;

  var editorStatus = el('span', {class: 'nv-pill',
    'data-nv-verify-editor-status': '', 'data-status': nvpVerifyStatus(initial)},
  nvpVerifyStatusLabel(nvpVerifyStatus(initial)));
  textarea.addEventListener('input', function () {
    var status = nvpVerifyStatus(textarea.value);
    editorStatus.setAttribute('data-status', status);
    editorStatus.textContent = nvpVerifyStatusLabel(status);
  });

  var hintText = '';
  if (isTests) {
    hintText = current
      ? tr('Durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen, z. B. tests/unit tests/browser.')
      : tr('Noch nicht gesetzt. Bitte durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen eingeben, z. B. tests/unit tests/browser.');
  } else if (!current && suggestion) {
    hintText = tr('Vorschlag aus dem Projekttyp übernommen; du kannst ihn bearbeiten oder verwerfen.');
  } else if (!initial && (info || {}).detected_source === 'unknown') {
    hintText = tr('Unbekannter Projekttyp: Es gibt keinen Vorschlag. Bitte den Befehl manuell eingeben.');
  } else if (!current) {
    hintText = tr('Noch nicht gesetzt.');
  }
  var hint = el('p', {class: 'nv-muted'}, hintText);

  var error = nvpErrorBox();
  error.setAttribute('data-nv-verify-error', '');

  var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'verify-save', on: {click: saveScript}},
    tr(isTests ? 'Testsuiten speichern' : 'Prüfbefehl speichern'));
  var reset = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'verify-reset', on: {click: function () {
      textarea.value = suggestion;
      textarea.dispatchEvent(new Event('input'));
    }}}, tr('Zurücksetzen'));
  var cancel = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'verify-cancel', on: {click: function () {
      stopPolling();
      NV.editView.close();
    }}}, tr('Abbrechen'));

  function saveScript() {
    var problem = nvpVerifyProblem(textarea.value, key);
    if (problem) { nvpShowError(error, problem); return; }
    save.setAttribute('disabled', '');
    api('/api/verify-scripts', {name: name, action: 'save', script: key,
      value: textarea.value}).then(function (result) {
      save.removeAttribute('disabled');
      if (!result || result.ok === false) {
        nvpShowError(error, (result && (result.message
          || (result.error && result.error.message))) || tr('Speichern fehlgeschlagen'));
        return;
      }
      stopPolling();
      NV.editView.close();
      content.remove();
      toast(tr('Prüfbefehl gespeichert'));
      var sectionEl = document.querySelector("[data-nv-psection='verification']");
      if (sectionEl && result.verify_scripts) {
        sectionEl.replaceWith(nvpVerifySection(name, token, result.verify_scripts));
      } else {
        NV.render();
      }
    }).catch(function (failure) {
      save.removeAttribute('disabled');
      nvpShowError(error, String(failure && failure.message || failure));
    });
  }

  /* ---- KI-Hilfe: Vorschlag anzeigen, nie automatisch speichern ---- */
  var aiText = el('input', {type: 'text', 'data-nv-verify-ai-text': '',
    placeholder: tr('z. B. Docker-Image bauen und Smoke-Tests ausführen'),
    'aria-label': tr('Aufgabe für die KI-Hilfe')});
  var aiStart = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'verify-ai-start', on: {click: startAi}}, tr('KI-Vorschlag'));
  var aiCancel = el('button', {class: 'nv-btn', type: 'button', hidden: '',
    'data-nv-action': 'verify-ai-cancel', on: {click: cancelAi}}, tr('KI abbrechen'));
  var preview = el('div', {'data-nv-verify-ai-preview': '', hidden: ''});
  var aiTimer = null;
  var aiJob = '';

  function stopPolling() {
    if (aiTimer) { clearInterval(aiTimer); aiTimer = null; }
  }

  function showAi(ai) {
    var state = String((ai && ai.state) || 'error');
    var script = String((ai && ai.script) || '');
    preview.removeAttribute('hidden');
    preview.setAttribute('data-state', state);
    var label = state === 'done' ? tr('fertig')
      : state === 'running' ? tr('läuft')
        : state === 'cancelled' ? tr('abgebrochen') : tr('Fehler');
    var parts = [
      el('div', {class: 'nv-row'}, el('strong', {}, tr('KI-Vorschlag')),
        el('span', {class: 'nv-pill', 'data-status': state}, label)),
      el('p', {class: 'nv-muted'}, String((ai && ai.message) || ''))
    ];
    if (script) {
      parts.push(nvpVerifyDiff(textarea.value, script));
      parts.push(el('div', {class: 'nv-row'},
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-action': 'verify-ai-apply', on: {click: function () {
            textarea.value = script;
            textarea.dispatchEvent(new Event('input'));
            preview.setAttribute('hidden', '');
          }}}, tr('In den Editor übernehmen'))));
    }
    preview.replaceChildren.apply(preview, parts);
    if (state !== 'running') {
      aiCancel.setAttribute('hidden', '');
      aiStart.removeAttribute('disabled');
    }
  }

  function pollAi() {
    if (!document.body.contains(textarea)) { stopPolling(); return; }
    api('/api/verify-scripts', {name: name, action: 'ai_status', job: aiJob})
      .then(function (result) {
        var ai = (result && result.ai) || {};
        showAi(ai);
        if (ai.state !== 'running') stopPolling();
      }).catch(function (failure) {
        stopPolling();
        showAi({state: 'error', message: String(failure && failure.message || failure)});
      });
  }

  function startAi() {
    if (nvpVerifyChatAvailable()) {
      var task = String(aiText.value || '').trim();
      preview.setAttribute('hidden', '');
      NV.chat.assist({
        kind: 'verify',
        prompt: nvpVerifyAiPrompt(name, key, info, task),
        apply: function (text) {
          textarea.value = String(text || '');
          textarea.dispatchEvent(new Event('input'));
          toast(tr('Vorschlag in den Editor übernommen.'));
        }
      });
      return;
    }
    stopPolling();
    aiStart.setAttribute('disabled', '');
    aiCancel.removeAttribute('hidden');
    preview.removeAttribute('hidden');
    preview.setAttribute('data-state', 'running');
    preview.replaceChildren(el('p', {class: 'nv-muted'},
      tr('Der Vibe-Agent erstellt einen Vorschlag …')));
    api('/api/verify-scripts', {name: name, action: 'ai_start', script: key,
      text: String(aiText.value || '')}).then(function (result) {
      if (!result || result.ok === false) {
        aiStart.removeAttribute('disabled');
        aiCancel.setAttribute('hidden', '');
        showAi({state: 'error', message: (result && result.message)
          || tr('Die KI-Hilfe konnte nicht gestartet werden.')});
        return;
      }
      aiJob = String(result.job || '');
      showAi(result.ai || {state: 'running'});
      aiTimer = setInterval(pollAi, 1000);
    }).catch(function (failure) {
      aiStart.removeAttribute('disabled');
      aiCancel.setAttribute('hidden', '');
      showAi({state: 'error', message: String(failure && failure.message || failure)});
    });
  }

  function cancelAi() {
    var job = aiJob;
    stopPolling();
    if (!job) { showAi({state: 'cancelled', message: tr('Abgebrochen.')}); return; }
    api('/api/verify-scripts', {name: name, action: 'ai_cancel', job: job})
      .then(function (result) { showAi((result && result.ai) || {state: 'cancelled'}); })
      .catch(function () { showAi({state: 'cancelled', message: tr('Abgebrochen.')}); });
  }

  var content = el('div', {'data-nv-verify-editor-body': ''},
    el('p', {class: 'nv-muted'}, tr(meta.desc)),
    nvpLabel(tr(meta.title), el('div', {}, textarea, el('div', {class: 'nv-row'},
      editorStatus))),
    hint,
    error,
    el('div', {class: 'nv-row nv-form-actions'}, save, reset, cancel));

  /* VERIFY_TESTS listet Testverzeichnisse/Spezifikationen, keine Shell-Befehle;
     die KI-Hilfe für Shell-Befehle entfällt deshalb in diesem Editor. */
  if (!isTests) {
    content.append(
      el('hr', {}),
      el('h4', {}, tr('KI-Hilfe')),
      el('p', {class: 'nv-muted'}, tr('Beschreibe die Aufgabe; der Vibe-Agent schlägt einen Befehl vor.')),
      nvpLabel(tr('Aufgabe'), aiText),
      el('div', {class: 'nv-row'}, aiStart, aiCancel),
      preview);
  }

  NV.editView.open({
    title: tr(meta.title) + ' · ' + meta.env,
    content: content
  });
}

function nvpVerifyRow(name, token, key, info) {
  var meta = NVP_VERIFY_META[key];
  var row = ((info || {}).scripts || {})[key] || {};
  var status = String(row.status || 'missing');
  var pill = el('span', {class: 'nv-pill', 'data-nv-verify-status': key,
    'data-status': status}, nvpVerifyStatusLabel(status));
  var edit = el('button', {class: 'nv-btn nv-compact', type: 'button',
    'data-nv-action': 'verify-edit', 'data-nv-verify-script': key,
    on: {click: function () { nvpVerifyEditor(name, token, key, info); }}},
  tr('Bearbeiten'));
  return el('div', {class: 'nv-row nv-verify-row', 'data-nv-verify-row': key,
    style: 'display:grid;grid-template-columns:minmax(0,1fr) auto;'
      + 'gap:var(--nv-space-2, 8px);align-items:start;'},
  el('div', {style: 'min-width:0;'},
    el('div', {class: 'nv-row'},
      el('strong', {}, tr(meta.title) + ' (' + meta.env + ')'), pill),
    el('div', {class: 'nv-muted'}, tr(meta.desc)),
    el('code', {class: 'nv-verify-value'},
      String(row.value || '') || tr('nicht gesetzt'))),
  edit);
}

function nvpVerifySection(name, token, data) {
  var info = data || {};
  var warning = info.warning !== false;
  var packageOk = info.package_ok === true;
  var testsOk = info.tests_ok === true;
  var detected = String(info.detected_type || 'generic');
  var source = String(info.detected_source || 'unknown');
  var typeChildren = source === 'unknown'
    ? [
      el('span', {class: 'nv-muted'},
        tr('Für den Typ {{type}} gibt es keine Prüf-Vorlage – bitte Befehle manuell eintragen.',
          {type: detected})),
      el('button', {class: 'nv-btn nv-compact', type: 'button',
        'data-nv-action': 'verify-goto',
        on: {click: function () { nvpVerifyGoto(); }}},
      tr('Zu den Prüfbefehlen'))
    ]
    : [el('span', {class: 'nv-muted'},
      tr('Erkannter Projekttyp: {{type}} ({{source}})', {
        type: detected,
        source: source === 'env' ? tr('aus den Einstellungen')
          : tr('aus Markerdatei {{marker}}', {marker: String(info.detected_marker || '-')})
      }))];
  var typeRow = el('div', {class: 'nv-row', 'data-nv-verify-type': ''},
    typeChildren);
  var placeholders = Array.isArray(info.placeholders) ? info.placeholders : [];
  var firstPlaceholder = placeholders.length ? String(placeholders[0]) : '';
  var placeholderAlert = el('div', {class: 'nv-callout',
    'data-nv-verify-placeholder-alert': '', hidden: ''});
  if (firstPlaceholder && NVP_VERIFY_META[firstPlaceholder]) {
    placeholderAlert.append(
      el('span', {}, tr('Dieser Befehl prüft nichts (Platzhalter). Bitte einen echten Test- oder Build-Befehl eintragen.')),
      el('button', {class: 'nv-btn nv-compact', type: 'button',
        'data-nv-action': 'verify-placeholder-goto',
        on: {click: function () { nvpVerifyGoto(firstPlaceholder); }}},
      tr('Zum Feld {{env}}', {env: NVP_VERIFY_META[firstPlaceholder].env})));
    placeholderAlert.removeAttribute('hidden');
  }
  var packageItem = el('div', {class: 'nv-row',
    'data-nv-verify-alert-item': 'package'},
  el('span', {}, tr('Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss einen echten Prüfbefehl enthalten.')),
  el('button', {class: 'nv-btn nv-compact', type: 'button',
    'data-nv-action': 'verify-goto', on: {click: function () { nvpVerifyGoto(); }}},
  tr('Zu den Prüfbefehlen')));
  if (packageOk) packageItem.setAttribute('hidden', '');
  var testsItem = el('div', {class: 'nv-row',
    'data-nv-verify-alert-item': 'tests'},
  el('span', {}, tr('Testkonfiguration fehlt: VERIFY_TESTS muss Testverzeichnisse oder Spezifikationen nennen (Pflichtangabe).')),
  el('button', {class: 'nv-btn nv-compact', type: 'button',
    'data-nv-action': 'verify-goto-tests', on: {click: nvpVerifyGotoTests}},
  tr('Tests einrichten')));
  if (testsOk) testsItem.setAttribute('hidden', '');
  var alertBox = el('div', {class: 'nv-callout', 'data-nv-verify-alert': '',
    hidden: ''},
  packageItem, testsItem);
  if (warning) alertBox.removeAttribute('hidden');
  var rows = NVP_VERIFY_ORDER.map(function (key) {
    return nvpVerifyRow(name, token, key, info);
  });
  var children = [
    el('p', {class: 'nv-muted'}, tr('Die drei Prüfstufen laufen im Projektordner und enden bei Fehlern mit einem Exit-Code ungleich 0. Höhere Stufen rufen die niedrigeren auf.')),
    typeRow,
    placeholderAlert,
    alertBox
  ];
  if (info.error) children.push(el('p', {class: 'nv-form-error'}, String(info.error)));
  children.push(el('div', {class: 'nv-list', style: 'display:grid;gap:var(--nv-space-2, 8px);'},
    rows));
  return nvpSection('verification', tr('Verifikation'), children);
}

/* GH-272: Texte dieses Bereichs (Schlüssel = deutscher Quelltext). */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Quick-Prüfung': 'Quick check',
      'Paketprüfung': 'Package check',
      'Vollprüfung': 'Full check',
      'Testverzeichnisse': 'Test suites',
      'Sekunden bis wenige Minuten: Lint, Format, Typprüfung, Unit-Tests.':
        'Seconds to a few minutes: lint, format, type checks, unit tests.',
      'Quick plus das Lieferergebnis bauen und auf Gültigkeit prüfen.':
        'Quick plus building the deliverable and checking its validity.',
      'Package plus Integration, E2E, Sicherheits-Audit und Coverage.':
        'Package plus integration, e2e, security audit and coverage.',
      'Durch Leerzeichen getrennte Testverzeichnisse bzw. Spezifikationen für die Vollprüfung; kein Shell-Befehl.':
        'Whitespace-separated test directories or specs for the full check; not a shell command.',
      'gültig': 'valid',
      'TODO-Platzhalter': 'TODO placeholder',
      'fehlt': 'missing',
      'Der Prüfbefehl darf nicht leer sein.': 'The check command must not be empty.',
      'Dieser Befehl prüft nichts (Platzhalter). Bitte einen echten Test- oder Build-Befehl eintragen.':
        'This command checks nothing (placeholder). Enter a real test or build command.',
      'Zum Feld {{env}}': 'Go to field {{env}}',
      'Die Testangabe darf nicht leer sein.': 'The test entry must not be empty.',
      'Die Testangabe enthält noch einen TODO-Platzhalter.':
        'The test entry still contains a TODO placeholder.',
      'Durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen, z. B. tests/unit tests/browser.':
        'Whitespace-separated test directories or specs, e.g. tests/unit tests/browser.',
      'Noch nicht gesetzt. Bitte durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen eingeben, z. B. tests/unit tests/browser.':
        'Not set yet. Enter whitespace-separated test directories or specs, e.g. tests/unit tests/browser.',
      'Vorschlag aus dem Projekttyp übernommen; du kannst ihn bearbeiten oder verwerfen.':
        'Suggestion from the project type adopted; you can edit or discard it.',
      'Unbekannter Projekttyp: Es gibt keinen Vorschlag. Bitte den Befehl manuell eingeben.':
        'Unknown project type: no suggestion available. Please enter the command manually.',
      'Noch nicht gesetzt.': 'Not set yet.',
      'Speichern': 'Save',
      'Testsuiten speichern': 'Save test suites',
      'Prüfbefehl speichern': 'Save check command',
      'Zurücksetzen': 'Reset',
      'Abbrechen': 'Cancel',
      'Speichern fehlgeschlagen': 'Saving failed',
      'Prüfbefehl gespeichert': 'Check command saved',
      'z. B. Docker-Image bauen und Smoke-Tests ausführen':
        'e.g. build the Docker image and run smoke tests',
      'Aufgabe für die KI-Hilfe': 'Task for the AI help',
      'KI-Vorschlag': 'AI suggestion',
      'KI abbrechen': 'Cancel AI',
      'fertig': 'done',
      'läuft': 'running',
      'abgebrochen': 'cancelled',
      'Fehler': 'Error',
      'In den Editor übernehmen': 'Apply to editor',
      'Der Vibe-Agent erstellt einen Vorschlag …':
        'The Vibe agent is drafting a suggestion …',
      'Die KI-Hilfe konnte nicht gestartet werden.':
        'The AI help could not be started.',
      'Abgebrochen.': 'Cancelled.',
      'KI-Hilfe': 'AI help',
      'Beschreibe die Aufgabe; der Vibe-Agent schlägt einen Befehl vor.':
        'Describe the task; the Vibe agent suggests a command.',
      'Aufgabe': 'Task',
      'Bearbeiten': 'Edit',
      'nicht gesetzt': 'not set',
      'Für den Typ {{type}} gibt es keine Prüf-Vorlage – bitte Befehle manuell eintragen.':
        'For type {{type}} there is no check template – please enter commands manually.',
      'Erkannter Projekttyp: {{type}} ({{source}})':
        'Detected project type: {{type}} ({{source}})',
      'aus den Einstellungen': 'from the settings',
      'aus Markerdatei {{marker}}': 'from marker file {{marker}}',
      'Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss einen echten Prüfbefehl enthalten.':
        'Package check missing: VERIFY_PACKAGE or VERIFY_FULL must contain a real check command.',
      'Testkonfiguration fehlt: VERIFY_TESTS muss Testverzeichnisse oder Spezifikationen nennen (Pflichtangabe).':
        'Test configuration missing: VERIFY_TESTS must name test directories or specs (mandatory).',
      'Zu den Prüfbefehlen': 'Go to check commands',
      'Tests einrichten': 'Set up tests',
      'Verifikation': 'Verification',
      'Die drei Prüfstufen laufen im Projektordner und enden bei Fehlern mit einem Exit-Code ungleich 0. Höhere Stufen rufen die niedrigeren auf.':
        'The three check levels run in the project root and exit non-zero on failure. Higher levels call the lower ones.',
      'Prüfbefehle einrichten': 'Set up check commands',
      'Entwirf den Prüfbefehl {{env}} für das Projekt {{project}} (Typ: {{type}}).':
        'Draft the check command {{env}} for the project {{project}} (type: {{type}}).',
      'Aufgabe: ': 'Task: ',
      'Keine Aufgabe angegeben.': 'No task provided.',
      'Gib ausschließlich den fertigen Shell-Befehl in einem Codeblock aus. Das Skript läuft im Projektwurzelverzeichnis und muss bei Fehlern mit einem Exit-Code ungleich 0 enden.':
        'Output only the finished shell command in a code block. The script runs in the project root and must exit non-zero on failure.',
      'Höhere Stufen rufen die niedrigeren auf, statt Befehle zu duplizieren. Verwende keine Zugangsdaten, Tokens oder Kennwörter.':
        'Higher levels call the lower ones instead of duplicating commands. Do not use credentials, tokens, or passwords.',
      'Vorschlag in den Editor übernommen.': 'Suggestion applied to the editor.'
    },
    de: {
      'Quick-Prüfung': 'Quick-Prüfung',
      'Paketprüfung': 'Paketprüfung',
      'Vollprüfung': 'Vollprüfung',
      'Testverzeichnisse': 'Testverzeichnisse',
      'Sekunden bis wenige Minuten: Lint, Format, Typprüfung, Unit-Tests.':
        'Sekunden bis wenige Minuten: Lint, Format, Typprüfung, Unit-Tests.',
      'Quick plus das Lieferergebnis bauen und auf Gültigkeit prüfen.':
        'Quick plus das Lieferergebnis bauen und auf Gültigkeit prüfen.',
      'Package plus Integration, E2E, Sicherheits-Audit und Coverage.':
        'Package plus Integration, E2E, Sicherheits-Audit und Coverage.',
      'Durch Leerzeichen getrennte Testverzeichnisse bzw. Spezifikationen für die Vollprüfung; kein Shell-Befehl.':
        'Durch Leerzeichen getrennte Testverzeichnisse bzw. Spezifikationen für die Vollprüfung; kein Shell-Befehl.',
      'gültig': 'gültig',
      'TODO-Platzhalter': 'TODO-Platzhalter',
      'fehlt': 'fehlt',
      'Der Prüfbefehl darf nicht leer sein.': 'Der Prüfbefehl darf nicht leer sein.',
      'Dieser Befehl prüft nichts (Platzhalter). Bitte einen echten Test- oder Build-Befehl eintragen.':
        'Dieser Befehl prüft nichts (Platzhalter). Bitte einen echten Test- oder Build-Befehl eintragen.',
      'Zum Feld {{env}}': 'Zum Feld {{env}}',
      'Die Testangabe darf nicht leer sein.': 'Die Testangabe darf nicht leer sein.',
      'Die Testangabe enthält noch einen TODO-Platzhalter.':
        'Die Testangabe enthält noch einen TODO-Platzhalter.',
      'Durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen, z. B. tests/unit tests/browser.':
        'Durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen, z. B. tests/unit tests/browser.',
      'Noch nicht gesetzt. Bitte durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen eingeben, z. B. tests/unit tests/browser.':
        'Noch nicht gesetzt. Bitte durch Leerzeichen getrennte Testverzeichnisse oder Spezifikationen eingeben, z. B. tests/unit tests/browser.',
      'Vorschlag aus dem Projekttyp übernommen; du kannst ihn bearbeiten oder verwerfen.':
        'Vorschlag aus dem Projekttyp übernommen; du kannst ihn bearbeiten oder verwerfen.',
      'Unbekannter Projekttyp: Es gibt keinen Vorschlag. Bitte den Befehl manuell eingeben.':
        'Unbekannter Projekttyp: Es gibt keinen Vorschlag. Bitte den Befehl manuell eingeben.',
      'Noch nicht gesetzt.': 'Noch nicht gesetzt.',
      'Speichern': 'Speichern',
      'Testsuiten speichern': 'Testsuiten speichern',
      'Prüfbefehl speichern': 'Prüfbefehl speichern',
      'Zurücksetzen': 'Zurücksetzen',
      'Abbrechen': 'Abbrechen',
      'Speichern fehlgeschlagen': 'Speichern fehlgeschlagen',
      'Prüfbefehl gespeichert': 'Prüfbefehl gespeichert',
      'z. B. Docker-Image bauen und Smoke-Tests ausführen':
        'z. B. Docker-Image bauen und Smoke-Tests ausführen',
      'Aufgabe für die KI-Hilfe': 'Aufgabe für die KI-Hilfe',
      'KI-Vorschlag': 'KI-Vorschlag',
      'KI abbrechen': 'KI abbrechen',
      'fertig': 'fertig',
      'läuft': 'läuft',
      'abgebrochen': 'abgebrochen',
      'Fehler': 'Fehler',
      'In den Editor übernehmen': 'In den Editor übernehmen',
      'Der Vibe-Agent erstellt einen Vorschlag …':
        'Der Vibe-Agent erstellt einen Vorschlag …',
      'Die KI-Hilfe konnte nicht gestartet werden.':
        'Die KI-Hilfe konnte nicht gestartet werden.',
      'Abgebrochen.': 'Abgebrochen.',
      'KI-Hilfe': 'KI-Hilfe',
      'Beschreibe die Aufgabe; der Vibe-Agent schlägt einen Befehl vor.':
        'Beschreibe die Aufgabe; der Vibe-Agent schlägt einen Befehl vor.',
      'Aufgabe': 'Aufgabe',
      'Bearbeiten': 'Bearbeiten',
      'nicht gesetzt': 'nicht gesetzt',
      'Für den Typ {{type}} gibt es keine Prüf-Vorlage – bitte Befehle manuell eintragen.':
        'Für den Typ {{type}} gibt es keine Prüf-Vorlage – bitte Befehle manuell eintragen.',
      'Erkannter Projekttyp: {{type}} ({{source}})':
        'Erkannter Projekttyp: {{type}} ({{source}})',
      'aus den Einstellungen': 'aus den Einstellungen',
      'aus Markerdatei {{marker}}': 'aus Markerdatei {{marker}}',
      'Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss einen echten Prüfbefehl enthalten.':
        'Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss einen echten Prüfbefehl enthalten.',
      'Testkonfiguration fehlt: VERIFY_TESTS muss Testverzeichnisse oder Spezifikationen nennen (Pflichtangabe).':
        'Testkonfiguration fehlt: VERIFY_TESTS muss Testverzeichnisse oder Spezifikationen nennen (Pflichtangabe).',
      'Zu den Prüfbefehlen': 'Zu den Prüfbefehlen',
      'Tests einrichten': 'Tests einrichten',
      'Verifikation': 'Verifikation',
      'Die drei Prüfstufen laufen im Projektordner und enden bei Fehlern mit einem Exit-Code ungleich 0. Höhere Stufen rufen die niedrigeren auf.':
        'Die drei Prüfstufen laufen im Projektordner und enden bei Fehlern mit einem Exit-Code ungleich 0. Höhere Stufen rufen die niedrigeren auf.',
      'Prüfbefehle einrichten': 'Prüfbefehle einrichten',
      'Entwirf den Prüfbefehl {{env}} für das Projekt {{project}} (Typ: {{type}}).':
        'Entwirf den Prüfbefehl {{env}} für das Projekt {{project}} (Typ: {{type}}).',
      'Aufgabe: ': 'Aufgabe: ',
      'Keine Aufgabe angegeben.': 'Keine Aufgabe angegeben.',
      'Gib ausschließlich den fertigen Shell-Befehl in einem Codeblock aus. Das Skript läuft im Projektwurzelverzeichnis und muss bei Fehlern mit einem Exit-Code ungleich 0 enden.':
        'Gib ausschließlich den fertigen Shell-Befehl in einem Codeblock aus. Das Skript läuft im Projektwurzelverzeichnis und muss bei Fehlern mit einem Exit-Code ungleich 0 enden.',
      'Höhere Stufen rufen die niedrigeren auf, statt Befehle zu duplizieren. Verwende keine Zugangsdaten, Tokens oder Kennwörter.':
        'Höhere Stufen rufen die niedrigeren auf, statt Befehle zu duplizieren. Verwende keine Zugangsdaten, Tokens oder Kennwörter.',
      'Vorschlag in den Editor übernommen.': 'Vorschlag in den Editor übernommen.'
    }
  });
}

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpVerifyStatus, nvpVerifyStatusLabel, nvpVerifySection,
  nvpVerifyEditor, nvpVerifyGoto, nvpVerifyGotoTests };
Object.assign(window, { nvpVerifyStatus, nvpVerifyStatusLabel, nvpVerifySection,
  nvpVerifyEditor, nvpVerifyGoto, nvpVerifyGotoTests });
