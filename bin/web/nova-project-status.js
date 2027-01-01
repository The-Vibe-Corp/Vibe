/* Nova project status — filters, guide, team and project setting sections. */


/* Live-Suche, Typ-Chips, Zustands-Chips und „Erledigte anzeigen“ teilen eine
   Sichtbarkeitsfunktion. Zustands-Chips bilden die Board-Spalten ab; der
   Erledigt-Schalter steuert die Sichtbarkeit des Rasters unterhalb. */
function nvpWireWorkFilters(panel, toggle, doneCount, surface) {
  var search = panel.querySelector('input[data-nv-work-search]');
  if (!search) return;
  var hideDone = true;
  var kind = 'all';
  var state = 'all';
  var kindChips = panel.querySelectorAll('button[data-nv-work-kind]');
  var stateChips = panel.querySelectorAll('button[data-nv-work-state]');

  function cardState(card) {
    var raw = String(card.getAttribute('data-nv-state') || '');
    return raw === 'erledigt' ? 'done' : raw;
  }
  function chipOf(raw) {
    if (raw === 'draft') return 'draft';
    if (raw === 'in-progress') return 'running';
    if (raw === 'done') return 'done';
    return 'ready';
  }
  function cardText(card) {
    var indexed = String(card.getAttribute('data-nv-search-text') || '');
    if (indexed) return indexed;
    var id = card.getAttribute('data-nv-ticket')
      || card.getAttribute('data-nv-feedback-item') || '';
    var title = nvpText(card.querySelector('.nv-ticket-title, .nv-feedback-title'));
    var desc = nvpText(card.querySelector('.nv-ticket-desc, .nv-feedback-desc'));
    return (id + ' ' + title + ' ' + desc).toLowerCase();
  }
  function apply() {
    var query = String(search.value || '').trim().toLowerCase();
    panel.querySelectorAll('[data-nv-ticket], [data-nv-feedback-item]').forEach(function (card) {
      var raw = cardState(card);
      var matches = !query || cardText(card).indexOf(query) >= 0;
      var matchesKind = kind === 'all' || card.getAttribute('data-nv-kind') === kind;
      var matchesState = state === 'all' || chipOf(raw) === state;
      var hiddenDone = hideDone && raw === 'done';
      var hide = !matches || !matchesKind || !matchesState || hiddenDone;
      if (hide) card.setAttribute('hidden', '');
      else card.removeAttribute('hidden');
    });
    toggle.setAttribute('aria-pressed', hideDone ? 'true' : 'false');
    setTx(toggle, hideDone
      ? tr('Erledigte anzeigen') + ' (' + String(doneCount) + ')'
      : tr('Erledigte ausblenden'));
    kindChips.forEach(function (chip) {
      chip.setAttribute('aria-pressed',
        chip.getAttribute('data-nv-work-kind') === kind ? 'true' : 'false');
    });
    stateChips.forEach(function (chip) {
      chip.setAttribute('aria-pressed',
        chip.getAttribute('data-nv-work-state') === state ? 'true' : 'false');
    });
    var doneGrid = panel.querySelector('[data-nv-work-done-grid]');
    if (doneGrid) {
      var visibleDone = Array.prototype.slice.call(
        doneGrid.querySelectorAll('[data-nv-ticket]')).filter(function (card) {
          return !card.hasAttribute('hidden');
        }).length;
      if (hideDone || !visibleDone) doneGrid.setAttribute('hidden', '');
      else doneGrid.removeAttribute('hidden');
    }
    if (surface) nvpRefreshColumns(surface);
  }
  if (surface) surface.__nvApplyFilters = apply;
  search.addEventListener('input', apply);
  toggle.addEventListener('click', function () { hideDone = !hideDone; apply(); });
  kindChips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      kind = chip.getAttribute('data-nv-work-kind') || 'all';
      apply();
    });
  });
  stateChips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      var next = chip.getAttribute('data-nv-work-state') || 'all';
      state = state === next ? 'all' : next;
      apply();
    });
  });
  apply();
}

/* ---------- Überblick: autonomer Modus als große Karte ---------- */

function nvpAutonomousCard(name, token, autonomous) {
  var on = !!(autonomous && autonomous.enabled);
  var input = el('input', {type: 'checkbox', 'data-nv-autonomous': '',
    'aria-label': tr('Autonomer Modus')});
  input.checked = on;
  var state = el('span', {class: 'nv-pill ' + (on ? 'nv-ok' : 'nv-warn'),
    'data-nv-autonomous-state': ''}, on ? tr('aktiv') : tr('inaktiv'));
  input.addEventListener('change', function () {
    var next = !!input.checked;
    setTx(state, next ? tr('aktiv') : tr('inaktiv'));
    state.classList.toggle('nv-ok', next);
    state.classList.toggle('nv-warn', !next);
    nvpPost(name, '/api/autonomous', {action: next ? 'on' : 'off'},
      'Autonomer Modus', token);
  });
  return el('section', {class: 'nv-card nv-autonomous-card',
    'data-nv-autonomous-card': '',
    style: 'padding:var(--nv-space-5, 24px);border:2px solid var(--nv-primary, #2b6cb0);'
      + 'display:flex;flex-wrap:wrap;align-items:center;gap:var(--nv-space-4, 16px);'},
    el('div', {style: 'flex:1 1 24rem;min-width:0;'},
      el('h3', {style: 'margin:0 0 8px;font-size:1.35rem;'}, tr('Autonomer Modus')),
      el('p', {class: 'nv-muted', style: 'margin:0;'},
        tr('Im autonomen Modus sind Rückfragen nicht möglich; der Agent entscheidet offene Punkte selbst'))),
    state,
    el('div', {class: 'nv-row nv-autonomous', 'data-nv-autonomous-row': ''},
      el('small', {class: 'nv-muted'},
        tr('Im autonomen Modus sind Rückfragen nicht möglich; der Agent entscheidet offene Punkte selbst')),
      input));
}

/* ---------- Beschreibung: Leitfaden mit Schrittübersicht ---------- */

/* Schrittüberschriften sind übersetzbare Quelltexte. Der Backend-Titel
   „Produktziel“ erscheint im Deutschen als „Projektziel“. */
function nvpGuideTitle(step) {
  var raw = String(step && step.title || '');
  var title = raw === 'Produktziel' ? tr('Projektziel')
    : (raw ? tr(raw) : tr('Schritt'));
  if (step && step.required === false) {
    return tr('{{title}} (optional)', {title: title});
  }
  return title;
}

/* GH-278: Ist der Support-Chat verfügbar, entwirft der Vibe-Agent den
   Leitfaden-Schritt sichtbar im Chat; sonst bleibt der bisherige Weg. */
function nvpGuideChatAvailable() {
  return !!(window.NV && NV.chat && typeof NV.chat.assist === 'function'
    && typeof NV.chat.available === 'function' && NV.chat.available());
}

function nvpGuideChatPrompt(name, step) {
  var title = nvpGuideTitle(step);
  return [
    tr('Entwirf den Abschnitt „{{title}}“ für die SPEC.md des Projekts {{project}}.',
      {title: title, project: name}),
    tr('Leitfrage: ') + tr(String((step && step.question) || '')),
    tr('Bisheriger Stand:'),
    String((step && step.value) || '') || tr('(noch leer)'),
    tr('Erfinde keine Tatsachen und keine Anforderungen. Markiere Unbelegtes ausdrücklich als "UNBEKANNT". Schreibe nur den Fließtext des Abschnitts, ohne Überschrift und ohne Codeblock.')
  ].join('\n');
}

function nvpGuideDraftInChat(name, step, stepBox) {
  NV.chat.assist({
    kind: 'guide',
    prompt: nvpGuideChatPrompt(name, step),
    apply: function (text) {
      var field = stepBox.querySelector('[data-nv-answer-field]');
      if (!field) return;
      field.value = String(text || '');
      field.focus();
    }
  });
}

function nvpAssistantPanel(name, token, guide) {
  var steps = (guide && guide.steps) || [];
  var statusById = {};
  steps.forEach(function (step) {
    statusById[String(step.id || '')] = String(step && step.status || '');
  });
  /* GH-292: Der Fortschritt zählt ausschließlich Pflichtschritte; optionale
     Schritte erscheinen weiter in der Liste, verändern die Zahl aber nicht.
     GH-417: Optionale Schritte werden zusätzlich als solche ausgewiesen. */
  var optionalSteps = steps.filter(function (step) { return step.required === false; });
  var requiredSteps = steps.filter(function (step) { return step.required !== false; });
  function filledCount() {
    return requiredSteps.filter(function (step) {
      return statusById[String(step.id || '')] === 'gefüllt';
    }).length;
  }
  function progressText(count) {
    if (optionalSteps.length) {
      return tr('{{n}}/{{total}} Pflichtschritte · {{optional}} optional',
        {n: count, total: requiredSteps.length, optional: optionalSteps.length});
    }
    return tr('{{n}}/{{total}} Pflichtschritte',
      {n: count, total: requiredSteps.length});
  }
  var progress = el('div', {class: 'nv-muted', 'data-nv-guide-progress': ''},
    progressText(filledCount()));
  var holder = el('div', {class: 'nv-card nv-assistant', 'data-nv-assistant': ''},
    el('div', {class: 'nv-row', style: 'justify-content:space-between;flex-wrap:wrap;'},
      el('h3', {}, tr('Projektleitfaden')),
      progress),
    steps.length ? el('p', {class: 'nv-muted', 'data-nv-guide-agent-hint': ''},
      tr('Mit Agent entwerfen benötigt ein eingerichtetes Modell in OpenCode.')) : null);
  var nav = el('nav', {'data-nv-guide-nav': '', 'aria-label': tr('Schrittübersicht'),
    style: 'display:flex;flex-wrap:wrap;gap:var(--nv-space-2, 8px);'});
  var content = el('div', {class: 'nv-guide-grid'});
  if (!steps.length) {
    content.append(el('p', {class: 'nv-muted'}, tr('Keine Schritte vorhanden')));
  }
  steps.forEach(function (step, index) {
    var id = String(step.id || '');
    var title = nvpGuideTitle(step);
    var optional = step.required === false;
    var sectionAttrs = {class: 'nv-guide-step',
      'data-nv-guide-step-id': id, id: 'nv-guide-' + id,
      style: 'scroll-margin-top: 96px;'};
    if (optional) sectionAttrs['data-nv-guide-step-optional'] = '';
    var stepBox = el('section', sectionAttrs,
      el('h4', {}, String(index + 1) + '. ' + title),
      el('p', {}, tr(String(step.question || ''))),
      el('p', {class: 'nv-muted'}, tr(String(step.help || ''))),
      el('textarea', {rows: '6', 'data-nv-answer-field': id,
        'aria-label': tr('Antwort')}, String(step.value || '')));
    var navAttrs = {class: 'nv-btn nv-ghost nv-compact', type: 'button',
      'data-nv-guide-step': id,
      'aria-label': tr('Zu Schritt {{n}}', {n: index + 1}),
      on: {click: function () {
        stepBox.scrollIntoView({behavior: 'smooth', block: 'start'});
      }}};
    if (optional) navAttrs['data-nv-guide-step-optional'] = '';
    nav.append(el('button', navAttrs, title));
    var buttons = [el('button', {class: 'nv-btn nv-secondary nv-compact', type: 'button',
      on: {click: function () {
        if (nvpGuideChatAvailable()) {
          nvpGuideDraftInChat(name, step, stepBox);
          return;
        }
        nvpGuideAction(name, token, {action: 'agent', step: id});
      }}}, tr('Mit Agent entwerfen'))];
    if (step.draft) {
      buttons.push(el('button', {class: 'nv-btn nv-compact', type: 'button',
        on: {click: function () { nvpGuideAction(name, token, {action: 'draft_apply', step: id}); }}},
        tr('Entwurf übernehmen')));
      buttons.push(el('button', {class: 'nv-btn nv-ghost nv-compact', type: 'button',
        on: {click: function () { nvpGuideAction(name, token, {action: 'draft_discard', step: id}); }}},
        tr('Entwurf verwerfen')));
    }
    buttons.push(el('button', {class: 'nv-btn nv-primary nv-compact', type: 'button',
      'data-nv-answer-save': '',
      on: {click: async function () {
        var answers = {};
        answers[id] = String(stepBox.querySelector('[data-nv-answer-field]').value || '');
        try {
          var result = await api('/api/guide', Object.assign(
            {name: name, action: 'save', answers: answers}));
          if (NV.stale(token)) return;
          if (result && result.ok === false) {
            NV.notify(bt(result.message) || tr('Speichern fehlgeschlagen'),
              {kind: 'error'});
            return;
          }
          toast(tr('Antwort gespeichert'));
          statusById[id] = answers[id].trim() ? 'gefüllt' : 'offen';
          setTx(progress, progressText(filledCount()));
        } catch (e) {
          NV.notify(tr('Speichern fehlgeschlagen: ') + String(e && e.message || e),
            {kind: 'error'});
        }
      }}}, tr('Antwort speichern')));
    stepBox.append(el('div', {class: 'nv-row nv-guide-actions'}, buttons));
    content.append(stepBox);
  });
  /* Desktop: Schritte links, Übersicht als rechte Spalte. Schmal: die Leiste
     bricht um und liegt als horizontale Leiste über/unter den Schritten. */
  holder.append(el('div', {
    style: 'display:flex;flex-wrap:wrap;gap:var(--nv-space-5, 24px);align-items:flex-start;'
  },
    el('div', {style: 'flex:1 1 32rem;min-width:0;'}, content),
    el('div', {style: 'flex:0 1 16rem;min-width:min(100%, 12rem);position:sticky;top:96px;'},
      el('h4', {}, tr('Schrittübersicht')), nav)));
  return holder;
}

function nvpGuideAction(name, token, body) {
  nvpPost(name, '/api/guide', body, 'Gespeichert', token).then(function () {
    if (!NV.stale(token)) NV.render();
  });
}

/* ---------- Projekteinstellungen ---------- */

/* GH-226 — Projektteam: Auswahl aus den globalen Teams, optional je
   Arbeitspaket, darunter eine lesende Modellübersicht. Die frühere
   Agenten-/Modellmatrix entfällt; Laufzeitmodelle kommen nur noch aus Teams. */
function nvpTeamSection(name, token, projectTeam) {
  var info = projectTeam || {};
  var error = nvpErrorBox();
  var body = el('div', {class: 'nv-stack', 'data-nv-project-team': ''});
  var section = nvpSection('team', tr('Team'), [body, error]);

  function teamNames() {
    var names = [], seen = {};
    (info.teams || []).forEach(function (team) {
      var value = String(team && team.name || '');
      if (value && !seen[value]) { seen[value] = true; names.push(value); }
    });
    var current = String(info.team || '');
    if (current && !seen[current]) names.unshift(current);
    if (!names.length) names.push('default');
    return names;
  }

  function refresh(next) {
    if (!next || next.ok === false) return;
    info = next;
    draw();
  }

  async function save(path, payload, successKey) {
    try {
      var result = await api(path, Object.assign({name: name}, payload));
      if (NV.stale(token)) return null;
      if (result && result.ok === false) {
        nvpShowError(error, bt(result.message) || tr('Aktion fehlgeschlagen'));
        return null;
      }
      nvpShowError(error, '');
      toast(bt(result && result.message) || tr(successKey));
      return result;
    } catch (failure) {
      if (!NV.stale(token)) {
        nvpShowError(error, String(failure && failure.message || failure));
      }
      return null;
    }
  }

  function draw() {
    body.replaceChildren();
    if (!info.teams && !info.team && !info.team_detail) {
      body.append(el('p', {class: 'nv-muted'}, tr('Teamdaten werden geladen …')));
      return;
    }
    var names = teamNames();
    var current = String(info.team || names[0] || 'default');
    var combo = NV.combobox(names, current, {
      field: 'team',
      placeholder: tr('Team suchen …'),
      onchange: function (value) {
        save('/api/project-team', {team: value}, 'Teamzuordnung gespeichert')
          .then(refresh);
      }
    });
    body.append(nvpLabel(tr('Team des Projekts'), combo));

    var perWorkpackage = !!info.per_workpackage;
    var toggle = el('input', {type: 'checkbox',
      'data-nv-project-team-per-workpackage': '',
      'aria-label': tr('Teamauswahl je Arbeitspaket')});
    toggle.checked = perWorkpackage;
    toggle.addEventListener('change', function () {
      save('/api/project-team', {per_workpackage: toggle.checked},
        'Teamauswahl gespeichert').then(refresh);
    });
    body.append(el('label', {class: 'nv-switch-row',
      'data-nv-project-team-switch': ''}, toggle,
    el('span', {class: 'nv-switch-text'},
      el('span', {}, tr('Teams pro Arbeitspaket')),
      el('small', {}, tr('Die Auswahl wird nur lokal gespeichert.')))));

    var detail = info.team_detail || {};
    body.append(el('h4', {}, tr('Agenten des Teams')));
    var agents = el('div', {class: 'nv-list',
      'data-nv-project-team-agents': ''});
    var rows = detail.agents || [];
    if (!rows.length) {
      agents.append(el('p', {class: 'nv-muted'}, tr('Keine Agenten im Team.')));
    }
    rows.forEach(function (agent) {
      var label = String(agent.name || '');
      var model = String(agent.effective_model || agent.default_model || '');
      var row = el('div', {class: 'nv-row nv-team-row',
        'data-nv-project-team-agent': label},
      el('span', {class: 'nv-team-name'}, label),
      el('span', {class: 'nv-muted'}, model || '-'));
      if (agent.overridden) {
        row.append(el('span', {class: 'nv-badge nv-primary'}, tr('überschrieben')));
      }
      agents.append(row);
    });
    var opencode = detail.opencode || {};
    ['general', 'explore'].forEach(function (role) {
      var entry = opencode[role] || {};
      if (!entry.enabled) return;
      agents.append(el('div', {class: 'nv-row nv-team-row',
        'data-nv-project-team-opencode': role},
      el('span', {class: 'nv-team-name'}, 'OpenCode ' + role),
      el('span', {class: 'nv-tag'}, tr('OpenCode')),
      el('span', {class: 'nv-muted'},
        String(entry.effective_model || entry.model || '-'))));
    });
    body.append(agents);
  }

  draw();
  return section;
}

window.NVP_TYPE_HELP = {
  generic: 'Allgemeines Projekt ohne besondere Werkzeuge.',
  android: 'Android-Projekt mit Emulator und Gradle-Werkzeugen.',
  docker: 'Docker-Projekt mit Container- und Compose-Werkzeugen.',
  web: 'Web-Projekt mit HTML-, JavaScript- und Node-Werkzeugen.',
  rebuild: 'Rebuild-Projekt mit Analyse-, Reverse-Engineering- und Parity-Werkzeugen.',
  swift: 'Swift-Projekt für Apple-Plattformen.',
  python: 'Python-Projekt mit virtueller Umgebung.',
  node: 'Node- und TypeScript-Projekt mit npm-Werkzeugen.',
  rust: 'Rust-Projekt mit Cargo-Werkzeugen.',
  go: 'Go-Projekt mit den Go-Werkzeugen.'
};

function nvpTypeHelpText(value) {
  var type = String(value || '');
  if (NVP_TYPE_HELP[type]) return tr(NVP_TYPE_HELP[type]);
  if (!type) return tr(NVP_TYPE_HELP.generic);
  return tr('Projekttyp {{type}} (ohne eigene Vorlage).', {type: type});
}

function nvpBasicsSection(name, token, data) {
  var type = String(data.type || '');
  var prepared = !!data.init;
  var typeSelect = el('select', {'data-nv-field': 'type', 'aria-label': tr('Typ')});
  function fillTypeOptions(values) {
    var list = [];
    (values || []).forEach(function (item) {
      var value = typeof item === 'string' ? item
        : String(item && (item.type || item.name) || '');
      if (value && list.indexOf(value) < 0) list.push(value);
    });
    if (!list.length) list = ['generic'];
    if (type && list.indexOf(type) < 0) list.push(type);
    var current = String(typeSelect.value || type || '');
    typeSelect.replaceChildren();
    list.forEach(function (value) {
      nvpOption(typeSelect, value, value === current);
    });
    if (current && list.indexOf(current) >= 0) typeSelect.value = current;
  }
  fillTypeOptions([]);
  if (type) {
    api('/api/types').then(function (serverTypes) {
      if (NV.stale(token)) return;
      var values = Array.isArray(serverTypes) ? serverTypes
        : (serverTypes && Array.isArray(serverTypes.types)
          ? serverTypes.types : []);
      fillTypeOptions(values);
    }).catch(function () { /* Rückfall ['generic'] bleibt. */ });
  }
  var typeHelp = el('small', {'data-nv-type-help': '', class: 'nv-muted'},
    nvpTypeHelpText(type));
  typeSelect.addEventListener('change', function () {
    setTx(typeHelp, nvpTypeHelpText(typeSelect.value));
    if (typeSelect.value !== type) confirmBox.removeAttribute('hidden');
    else confirmBox.setAttribute('hidden', '');
  });
  var error = nvpErrorBox();
  var confirmText = el('p', {class: 'nv-muted'}, '');
  var confirmBox = el('div', {class: 'nv-confirm', 'data-nv-type-confirm': '', hidden: ''},
    confirmText,
    el('div', {class: 'nv-row'},
      nvpButton(tr('Ja, Typ ändern'), 'type-confirm-yes', async function () {
        try {
          var result = await api('/api/init', {name: name, type: typeSelect.value});
          if (NV.stale(token)) return;
          if (result && result.ok === false) { nvpShowError(error, bt(result.message)); return; }
          toast(bt(result && result.message) || tr('Projekttyp gespeichert'));
          NV.render();
        } catch (e) {
          nvpShowError(error, tr('Speichern fehlgeschlagen: ') + String(e && e.message || e));
        }
      }, 'nv-primary'),
      nvpButton(tr('Abbrechen'), 'type-confirm-no', function () {
        typeSelect.value = type;
        setTx(typeHelp, nvpTypeHelpText(type));
        confirmBox.setAttribute('hidden', '');
      })));
  typeSelect.addEventListener('change', function () {
    setTx(confirmText, tr('Den Projekttyp wirklich auf {{type}} ändern? '
      + 'Bestehende Einstellungen bleiben erhalten.', {type: typeSelect.value}));
  });
  var init = prepared ? null : nvpButton(tr('Projekt vorbereiten'), 'init', function () {
    nvpPost(name, '/api/init', {type: typeSelect.value}, 'Vorbereitung gestartet', token)
      .then(function () { if (!NV.stale(token)) NV.render(); });
  }, 'nv-primary');
  return nvpSection('basics', tr('Grundlagen'), [
    el('dl', {class: 'nv-kv nv-kv-list'},
      el('div', {class: 'nv-kv-row'}, el('dt', {}, tr('Pfad')),
        el('dd', {}, el('code', {}, String(data.path || '')))),
      el('div', {class: 'nv-kv-row'}, el('dt', {}, tr('Typ')),
        el('dd', {}, String(type || '-'))),
      el('div', {class: 'nv-kv-row'}, el('dt', {}, '.vibe'),
        el('dd', {}, String(prepared ? tr('Vorhanden') : tr('Fehlt'))))),
    nvpLabel(tr('Typ'), typeSelect), typeHelp,
    init ? el('div', {class: 'nv-row'}, init) : null,
    confirmBox, error
  ]);
}

/* Session-Limit ist eine projektspezifische Einstellung und steht nicht mehr
   im Überblick. Der Wert gilt ausschließlich für dieses Projekt. */
function nvpSessionLimitSection(name, token, sessions) {
  var current = sessions && sessions.limit;
  var input = el('input', {type: 'number', min: '1', max: '100',
    'data-nv-session-limit': '',
    value: current == null ? '' : String(current),
    'aria-label': tr('Sitzungslimit für dieses Projekt')});
  var error = nvpErrorBox();
  var save = nvpButton(tr('Session-Grenze speichern'), 'session-limit-save', async function () {
    nvpShowError(error, '');
    var value = parseInt(String(input.value || '').trim(), 10);
    if (!isFinite(value) || value < 1 || value > 100) {
      nvpShowError(error, tr('Bitte ein Limit zwischen 1 und 100 angeben.'));
      return;
    }
    try {
      var result = await api('/api/sessions', {name: name, action: 'limit', limit: value});
      if (NV.stale(token)) return;
      if (result && result.ok === false) { nvpShowError(error, bt(result.message)); return; }
      toast(bt(result && result.message) || tr('Sitzungslimit gespeichert'));
    } catch (e) {
      nvpShowError(error, String(e && e.message || e));
    }
  }, 'nv-primary');
  return nvpSection('session-limit', tr('Sitzungslimit'), [
    el('p', {class: 'nv-muted'}, tr('gilt nur für dieses Projekt')),
    nvpLabel(tr('Sitzungslimit'), input),
    el('div', {class: 'nv-row'}, save), error
  ]);
}

/* Fehlerbehebung ist nur für Android-Projekte relevant. */
function nvpTroubleshootingSection(name, token, data) {
  if (String(data && data.type || '') !== 'android') return null;
  return nvpSection('troubleshooting', tr('Fehlerbehebung'), [
    el('details', {'data-nv-emulator': ''},
      el('summary', {}, tr('Emulator')),
      el('p', {class: 'nv-muted'},
        tr('nur nötig, wenn etwas nicht funktioniert')),
      el('div', {class: 'nv-row'},
        nvpButton(tr('Emulator starten'), 'emulator-start', function () {
          nvpPost(name, '/api/emu', {action: 'start'}, 'Emulator gestartet', token);
        }, 'nv-primary'),
        nvpButton(tr('Emulator stoppen'), 'emulator-stop', function () {
          nvpPost(name, '/api/emu', {action: 'stop'}, 'Emulator gestoppt', token);
        })))
  ]);
}

/* Git & GitHub: vollständige CLI-Parität als bewusste Aktionen. Die Payloads
   entsprechen eins zu eins der bisherigen Karte (githubBody); der
   Zugriff ist je Projekt und der Token wird nie in den DOM geschrieben.
   F34: fünf Blöcke Verbindung → Branches → Synchronisieren → Merge-Request
   → Issues. */
function nvpGithubSection(name, token, github) {
  var g = github || {};
  var host = String(g.host || '').trim() || 'github.com';
  var scheme = String(g.scheme || '').trim() || 'https';
  var error = nvpErrorBox();

  function post(body, onResult) {
    return api('/api/github', Object.assign({name: name}, body))
      .then(function (result) {
        if (NV.stale(token)) return result;
        if (result && result.ok === false) nvpShowError(error, bt(result.message));
        else nvpShowError(error, '');
        if (onResult) onResult(result);
        return result;
      })
      .catch(function (e) {
        if (!NV.stale(token)) nvpShowError(error, String(e && e.message || e));
        return null;
      });
  }

  var branchNames = [];
  (g.branches || []).forEach(function (branch) {
    var value = String(branch && branch.name || '');
    if (value && branchNames.indexOf(value) < 0) branchNames.push(value);
  });
  var currentBranch = String(g.branch || '');
  if (currentBranch && currentBranch !== '-' && branchNames.indexOf(currentBranch) < 0) {
    branchNames.unshift(currentBranch);
  }
  function branchSelect(hook, field, placeholder, selected) {
    var select = el('select', {['data-nv-' + hook]: '', 'data-nv-field': field,
      'aria-label': placeholder});
    select.append(el('option', {value: ''}, placeholder));
    branchNames.forEach(function (value) {
      select.append(el('option', {value: value}, value));
    });
    if (selected) select.value = selected;
    return select;
  }

  /* --- Block 1: Verbindung --- */
  var enabled = el('input', {type: 'checkbox', 'data-nv-field': 'github-enabled',
    'aria-label': tr('GitHub-Verknüpfung aktiv')});
  enabled.checked = !!g.enabled;
  var repo = el('input', {type: 'text', 'data-nv-field': 'repo',
    value: String(g.repo || ''), placeholder: 'owner/name',
    'aria-label': tr('Repository (owner/name)')});
  var label = el('input', {type: 'text', 'data-nv-field': 'label',
    value: String(g.label || ''), 'aria-label': tr('Label für vibe-Aufgaben')});
  var apiBase = el('input', {type: 'text', 'data-nv-field': 'api',
    value: String(g.api || ''), 'aria-label': tr('API-Adresse')});
  var base = el('input', {type: 'text', 'data-nv-field': 'base',
    value: String(g.base || ''), 'aria-label': tr('Basis-Branch (optional)')});
  var autoMerge = el('input', {type: 'checkbox', 'data-nv-field': 'github-auto-merge',
    'aria-label': tr('Auto-Merge aktivieren (Läufer mergt freigegebene Merge-Requests selbst)')});
  autoMerge.checked = !!g.auto_merge;
  var autoMergeRow = el('label', {class: 'nv-switch-row', 'data-nv-automerge-switch': ''},
    autoMerge,
    el('span', {class: 'nv-switch-text'},
      el('span', {}, tr('Merge-Requests automatisch mergen')),
      el('small', {}, tr('Merge-Requests automatisch mergen, wenn alle Schranken grün sind (sonst PR-only)'))));

  var connectionState = el('span', {class: 'nv-pill',
    'data-nv-github-connection-state': ''},
    g.repo ? tr('Verknüpft') : tr('Nicht verknüpft'));
  var tokenState = el('span', {class: 'nv-pill ' + (g.auth && g.auth.set ? 'nv-ok' : 'nv-warn'),
    'data-nv-github-token-state': ''},
  g.auth && g.auth.set ? tr('Token hinterlegt') : tr('Kein Token'));
  function syncToken(result) {
    var auth = result && (result.auth || (result.github && result.github.auth));
    if (!auth) return;
    var hasToken = !!auth.set;
    setTx(tokenState, hasToken ? tr('Token hinterlegt') : tr('Kein Token'));
    tokenState.classList.toggle('nv-ok', hasToken);
    tokenState.classList.toggle('nv-warn', !hasToken);
  }
  var authLine = el('div', {class: 'nv-muted', 'data-nv-github-auth': ''},
    g.auth && g.auth.set
      ? tr('GitHub-Zugang eingerichtet.') : tr('Kein Token hinterlegt.'));
  var tokenInput = el('input', {type: 'password', 'data-nv-field': 'github-token',
    placeholder: tr('GitHub-Token einfügen'), 'aria-label': tr('GitHub-Token einfügen')});
  var tokenSave = nvpButton(tr('Token speichern'), 'github-token-save', function () {
    var value = String(tokenInput.value || '').trim();
    if (!value) { nvpShowError(error, tr('Kein Token angegeben.')); return; }
    post({action: 'token.save', token: value}, function (result) {
      if (!result || result.ok === false) return;
      tokenInput.value = '';
      syncToken(result);
      setTx(authLine, tr('GitHub-Zugang eingerichtet.'));
      toast(bt(result.message) || tr('Token gespeichert'));
    });
  }, 'nv-primary');
  var tokenClear = nvpButton(tr('Token entfernen'), 'github-token-clear', function () {
    post({action: 'token.clear'}, function (result) {
      if (!result || result.ok === false) return;
      tokenInput.value = '';
      syncToken(result);
      setTx(authLine, tr('Kein Token hinterlegt.'));
      toast(bt(result.message) || tr('Token entfernt'));
    });
  });
  var connResult = el('div', {class: 'nv-muted', 'data-nv-github-connection': '', hidden: ''});
  var connect = nvpButton(tr('Verbindung prüfen'), 'github-connection', function () {
    post({action: 'connection'}, function (result) {
      if (!result) return;
      var view = result.connection || {};
      var ok = !!(result.ok && view.ok);
      connResult.setAttribute('data-nv-ok', ok ? 'true' : 'false');
      setTx(connResult, tr('Verbindung: ') + (ok ? tr('OK') : tr('FEHLER'))
        + ' — ' + String(result.message || view.message || ''));
      connResult.removeAttribute('hidden');
    });
  });
  var link = nvpButton(tr('Mit GitHub verknüpfen'), 'github-link', function () {
    var value = String(repo.value || '').trim();
    if (!value || value.indexOf('/') < 0) {
      nvpShowError(error, tr('Repository in der Form owner/name angeben'));
      return;
    }
    post({action: 'link', url: scheme + '://' + host + '/' + value + '.git'}, function (result) {
      if (result && result.ok !== false) {
        setTx(connectionState, tr('Verknüpft'));
        NV.render();
      }
    });
  });
  var unlink = nvpButton(tr('Verknüpfung lösen'), 'github-unlink', function () {
    post({action: 'unlink'}, function (result) {
      if (result && result.ok !== false) {
        setTx(connectionState, tr('Nicht verknüpft'));
        NV.render();
      }
    });
  });
  var packageBranchPattern = el('input', {type: 'text',
    'data-nv-field': 'package-branch-pattern',
    value: String(g.package_branch_pattern || 'feature/{owner}/{id}'),
    placeholder: 'feature/{owner}/{id}',
    'aria-label': tr('Branch-Muster fuer Pakete')});
  var packageBranchPatternHelp = el('small', {class: 'nv-muted'},
    tr('Erlaubte Platzhalter: {owner}, {id}, {slug}. Das Ergebnis muss ein gültiger Branch-Name sein (je Segment [a-z0-9-]).'));
  var gitName = el('input', {type: 'text', 'data-nv-field': 'git-name',
    value: String(g.git_name || ''), 'aria-label': tr('Git-Name')});
  var gitNameHelp = el('small', {class: 'nv-muted'},
    tr('Wird als Git-Autor- und Committer-Name geschrieben.'));
  var gitEmail = el('input', {type: 'text', 'data-nv-field': 'git-email',
    value: String(g.git_email || ''), 'aria-label': tr('Git-E-Mail')});
  var gitEmailHelp = el('small', {class: 'nv-muted'},
    tr('Wird als Git-Autor- und Committer-E-Mail geschrieben.'));
  var identityWrap = el('div', {'data-nv-github-branch-identity': ''},
    nvpLabel(tr('Branch-Muster fuer Pakete'), packageBranchPattern),
    packageBranchPatternHelp,
    nvpLabel(tr('Git-Name'), gitName), gitNameHelp,
    nvpLabel(tr('Git-E-Mail'), gitEmail), gitEmailHelp);
  function syncIdentityVisibility() {
    if (enabled.checked) identityWrap.removeAttribute('hidden');
    else identityWrap.setAttribute('hidden', '');
  }
  enabled.addEventListener('change', syncIdentityVisibility);
  syncIdentityVisibility();

  var save = nvpButton(tr('Einstellungen speichern'), 'github-settings-save', function () {
    var payload = {action: 'settings', enabled: enabled.checked, repo: repo.value.trim(),
      label: label.value.trim(), api: apiBase.value.trim(), base: base.value.trim(),
      auto_merge: autoMerge.checked, issues_enabled: issuesEnabled.checked,
      issues_in_progress: issuesInProgress.value.trim(),
      issues_ready: issuesReady.value.trim(),
      issues_assignee: issuesAssignee.value.trim()};
    if (enabled.checked) {
      payload.package_branch_pattern = packageBranchPattern.value.trim();
      var gitNameValue = gitName.value.trim();
      var gitEmailValue = gitEmail.value.trim();
      /* Nur eine vollständige Identität senden: eine halbe oder leere
         Angabe würde das Backend zu Recht ablehnen und auch das Speichern
         der übrigen Einstellungen blockieren. */
      if (gitNameValue && gitEmailValue) {
        payload.git_name = gitNameValue;
        payload.git_email = gitEmailValue;
      }
    }
    post(payload, function (result) {
      if (result && result.ok !== false) {
        setTx(connectionState, repo.value.trim() ? tr('Verknüpft') : tr('Nicht verknüpft'));
        toast(bt(result.message) || tr('Gespeichert'));
      }
    });
  }, 'nv-primary');

  /* --- Block 2: Branches --- */
  var branchRows = el('div', {class: 'nv-list'});
  (g.branches || []).forEach(function (branch) {
    var branchName = String(branch.name || '');
    branchRows.append(el('div', {class: 'nv-row',
      'data-nv-github-branch': branchName},
      el('span', {}, (branch.current ? '* ' : '') + branchName
        + ' (' + tr('Ahead/Behind') + ' ' + (branch.ahead || 0) + '/' + (branch.behind || 0) + ')'),
      nvpButton(tr('Auschecken'), 'github-checkout', function () {
        post({action: 'checkout', branch: branchName}, function (result) {
          if (result && result.ok !== false) NV.render();
        });
      })));
  });
  if (!(g.branches || []).length) {
    branchRows.append(el('p', {class: 'nv-muted'}, tr('Keine lokalen Branches erkannt.')));
  }
  var pushBranch = branchSelect('github-push-branch', 'github-push-branch',
    tr('Quell-Branch wählen'), currentBranch !== '-' ? currentBranch : '');
  var pushTarget = branchSelect('github-push-target', 'github-push-target',
    tr('Ziel-Branch wählen'), '');
  var sourceHelp = el('small', {'data-nv-github-help-source': '', class: 'nv-muted'},
    tr('Quell-Branch: der lokale Branch, dessen Stand übertragen wird'));
  var targetHelp = el('small', {'data-nv-github-help-target': '', class: 'nv-muted'},
    tr('Ziel-Branch: Remote-Branch, der den Stand erhält — leer lassen für denselben Namen'));

  /* --- Block 3: Synchronisieren --- */
  var pull = nvpButton(tr('Pull (aufholen, --ff-only)'), 'github-pull', function () {
    post({action: 'pull'}, function (result) {
      if (result && result.ok !== false) NV.render();
    });
  });
  var fetch = nvpButton(tr('Abrufen (fetch, kein Merge)'), 'github-fetch', function () {
    post({action: 'fetch'}, function (result) {
      if (result && result.ok !== false) NV.render();
    });
  });
  var push = nvpButton(tr('Push'), 'github-push', function () {
    post({action: 'push', branch: String(pushBranch.value || '').trim(),
      target: String(pushTarget.value || '').trim()}, function (result) {
      if (result && result.ok !== false) NV.render();
    });
  }, 'nv-primary');

  /* --- Block 5: Issues (Opt-in) --- */
  var issuesEnabled = el('input', {type: 'checkbox', 'data-nv-field': 'github-issues-enabled',
    'aria-label': tr('Issues-Sync aktivieren (GitHub als Quelle der Wahrheit)')});
  issuesEnabled.checked = !!g.issues_enabled;
  var issuesInProgress = el('input', {type: 'text', 'data-nv-field': 'issues_in_progress',
    value: String(g.issues_in_progress_label || ''), 'aria-label': tr('In-Progress-Label')});
  var issuesReady = el('input', {type: 'text', 'data-nv-field': 'issues_ready',
    value: String(g.issues_ready_label || ''), 'aria-label': tr('Ready-Label')});
  var issuesAssignee = el('input', {type: 'text', 'data-nv-field': 'issues_assignee',
    value: String(g.issues_assignee || ''), 'aria-label': tr('Assignee (leer = alle)')});

  /* --- Block 4: Merge-Request --- */
  var prConfirm = el('div', {class: 'nv-confirm', 'data-nv-github-pr-confirm': '', hidden: ''},
    el('p', {class: 'nv-muted'}, tr('Merge-Request wirklich stellen? Der aktuelle Branch wird nach origin gepusht und der Merge-Request über GitHub angelegt.')),
    nvpButton(tr('Ja, bestätigen'), 'github-pr-confirm', function () {
      post({action: 'pr', confirm: true}, function (result) {
        if (!result) return;
        prConfirm.setAttribute('hidden', '');
        prResult.setAttribute('data-nv-ok', result.ok !== false ? 'true' : 'false');
        setTx(prResult, String(bt(result.message) || tr('Kein Ergebnis zum Merge-Request')));
        prResult.removeAttribute('hidden');
      });
    }, 'nv-primary'));
  var prResult = el('div', {class: 'nv-muted', 'data-nv-github-pr-result': '', hidden: ''});
  var pr = nvpButton(tr('Merge-Request stellen'), 'github-pr', function () {
    prConfirm.removeAttribute('hidden');
    prResult.setAttribute('hidden', '');
  }, 'nv-primary');
  var prExplain = el('p', {class: 'nv-muted'},
    tr('Der aktuelle Branch {{source}} wird nach {{target}} übernommen.',
      {source: currentBranch || '-', target: base.value.trim() || currentBranch || '-'}));

  return nvpSection('github', tr('Git & GitHub'), [
    el('h4', {}, tr('Verbindung')),
    el('div', {class: 'nv-row'}, connectionState, tokenState),
    nvpLabel(tr('Repository (owner/name)'), repo),
    el('p', {class: 'nv-muted'}, tr('Status: ')
      + (g.repo ? tr('Verknüpft') : tr('Nicht verknüpft'))
      + (g.branch && g.branch !== '-' ? ' · ' + tr('Branch') + ': ' + currentBranch : '')),
    authLine,
    el('div', {class: 'nv-row'}, tokenInput, tokenSave, tokenClear),
    el('div', {class: 'nv-row'}, connect, link, unlink),
    connResult,
    nvpLabel(tr('GitHub-Verknüpfung aktiv'), enabled),
    nvpLabel(tr('Label für vibe-Aufgaben'), label),
    nvpLabel(tr('API-Adresse'), apiBase),
    nvpLabel(tr('Basis-Branch (optional)'), base),
    autoMergeRow,
    identityWrap,
    el('div', {class: 'nv-row'}, save),

    el('h4', {}, tr('Branches')),
    el('p', {class: 'nv-muted'}, tr('Aktueller Branch: ') + currentBranch),
    branchRows,
    nvpLabel(tr('Quell-Branch'), pushBranch), sourceHelp,
    nvpLabel(tr('Ziel-Branch'), pushTarget), targetHelp,

    el('h4', {}, tr('Synchronisieren')),
    el('div', {class: 'nv-row'}, pull, fetch, push),

    el('h4', {}, tr('Merge-Request')),
    prExplain,
    el('div', {class: 'nv-row'}, pr, prConfirm), prResult,

    el('h4', {}, tr('Issues als Arbeitspakete')),
    nvpLabel(tr('Issues-Sync aktivieren (GitHub als Quelle der Wahrheit)'), issuesEnabled),
    el('p', {class: 'nv-muted'}, tr('Der einheitliche Sync synchronisiert beidseitig: zieht offene Issues samt Text, pusht neue Tickets, schließt gelöschte Tickets best effort auf GitHub und setzt erledigte Tickets über geschlossene Issues zurück. Ready-Label → offen/lauffähig, ohne Label → Entwurf.')),
    nvpLabel(tr('In-Progress-Label'), issuesInProgress),
    nvpLabel(tr('Ready-Label'), issuesReady),
    nvpLabel(tr('Assignee (leer = alle)'), issuesAssignee),
    error
  ]);
}

/* GH-257: neue Texte der Projektteam-Einstellungen. */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      '{{n}}/{{total}} Pflichtschritte': '{{n}}/{{total}} required steps',
      '{{n}}/{{total}} Pflichtschritte · {{optional}} optional':
        '{{n}}/{{total}} required steps · {{optional}} optional',
      'Mit Agent entwerfen benötigt ein eingerichtetes Modell in OpenCode.':
        'Draft with agent requires a configured model in OpenCode.',
      'Teams pro Arbeitspaket': 'Teams per work package',
      'Entwirf den Abschnitt „{{title}}“ für die SPEC.md des Projekts {{project}}.':
        'Draft the “{{title}}” section for the SPEC.md of the project {{project}}.',
      'Leitfrage: ': 'Guiding question: ',
      'Bisheriger Stand:': 'Current state:',
      '(noch leer)': '(still empty)',
      'Erfinde keine Tatsachen und keine Anforderungen. Markiere Unbelegtes ausdrücklich als "UNBEKANNT". Schreibe nur den Fließtext des Abschnitts, ohne Überschrift und ohne Codeblock.':
        'Do not invent facts or requirements. Mark anything unproven explicitly as "UNKNOWN". Write only the body text of the section, without a heading and without a code block.'
    },
    de: {
      '{{n}}/{{total}} Pflichtschritte': '{{n}}/{{total}} Pflichtschritte',
      '{{n}}/{{total}} Pflichtschritte · {{optional}} optional':
        '{{n}}/{{total}} Pflichtschritte · {{optional}} optional',
      'Mit Agent entwerfen benötigt ein eingerichtetes Modell in OpenCode.':
        'Mit Agent entwerfen benötigt ein eingerichtetes Modell in OpenCode.',
      'Teams pro Arbeitspaket': 'Teams pro Arbeitspaket',
      'Entwirf den Abschnitt „{{title}}“ für die SPEC.md des Projekts {{project}}.':
        'Entwirf den Abschnitt „{{title}}“ für die SPEC.md des Projekts {{project}}.',
      'Leitfrage: ': 'Leitfrage: ',
      'Bisheriger Stand:': 'Bisheriger Stand:',
      '(noch leer)': '(noch leer)',
      'Erfinde keine Tatsachen und keine Anforderungen. Markiere Unbelegtes ausdrücklich als "UNBEKANNT". Schreibe nur den Fließtext des Abschnitts, ohne Überschrift und ohne Codeblock.':
        'Erfinde keine Tatsachen und keine Anforderungen. Markiere Unbelegtes ausdrücklich als "UNBEKANNT". Schreibe nur den Fließtext des Abschnitts, ohne Überschrift und ohne Codeblock.'
    }
  });
}

/* GH-360: neue Texte der Paket-Branch- und Git-Identitaetsfelder. */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Branch-Muster fuer Pakete': 'Package branch pattern',
      'Git-Name': 'Git name',
      'Git-E-Mail': 'Git e-mail',
      'Erlaubte Platzhalter: {owner}, {id}, {slug}. Das Ergebnis muss ein gültiger Branch-Name sein (je Segment [a-z0-9-]).':
        'Allowed placeholders: {owner}, {id}, {slug}. The result must be a valid branch name (each segment [a-z0-9-]).',
      'Wird als Git-Autor- und Committer-Name geschrieben.':
        'Written to both the Git author and committer name.',
      'Wird als Git-Autor- und Committer-E-Mail geschrieben.':
        'Written to both the Git author and committer e-mail.'
    },
    de: {
      'Branch-Muster fuer Pakete': 'Branch-Muster fuer Pakete',
      'Git-Name': 'Git-Name',
      'Git-E-Mail': 'Git-E-Mail',
      'Erlaubte Platzhalter: {owner}, {id}, {slug}. Das Ergebnis muss ein gültiger Branch-Name sein (je Segment [a-z0-9-]).':
        'Erlaubte Platzhalter: {owner}, {id}, {slug}. Das Ergebnis muss ein gültiger Branch-Name sein (je Segment [a-z0-9-]).',
      'Wird als Git-Autor- und Committer-Name geschrieben.':
        'Wird als Git-Autor- und Committer-Name geschrieben.',
      'Wird als Git-Autor- und Committer-E-Mail geschrieben.':
        'Wird als Git-Autor- und Committer-E-Mail geschrieben.'
    }
  });
}

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpWireWorkFilters, nvpAutonomousCard, nvpGuideTitle, nvpAssistantPanel, nvpGuideAction, nvpTeamSection, nvpBasicsSection, nvpSessionLimitSection, nvpTroubleshootingSection, nvpGithubSection };
Object.assign(window, { nvpWireWorkFilters, nvpAutonomousCard, nvpGuideTitle, nvpAssistantPanel, nvpGuideAction, nvpTeamSection, nvpBasicsSection, nvpSessionLimitSection, nvpTroubleshootingSection, nvpGithubSection });
