/* Nova settings teams — globale Agenten-Teams (GH-226).
 *
 * Ein Team ist eine benannte Auswahl globaler Agenten. Die erste Stufe wählt
 * die Agenten (und bei opencode die festen Subagenten general/explore), die
 * zweite Stufe setzt optional je Agent ein Modell. Leer heißt: Standardmodell
 * des Agenten. Die Liste ist die einzige Stelle, an der Laufzeitmodelle
 * gewählt werden; die Projekte übernehmen nur noch Teamnamen.
 */
'use strict';

function nvTeamCopy(team) {
  var source = team || {};
  var agents = (source.agents || []).map(function (agent) {
    return {
      name: String(agent && agent.name || ''),
      model: String(agent && agent.model || '')
    };
  }).filter(function (agent) { return !!agent.name; });
  function entry(role) {
    var value = (source.opencode || {})[role] || {};
    return {enabled: !!value.enabled, model: String(value.model || '')};
  }
  return {
    name: String(source.name || ''),
    agents: agents,
    opencode: {general: entry('general'), explore: entry('explore')}
  };
}

async function fillTeams(section, token) {
  var data = {};
  try {
    data = await api('/api/teams') || {};
  } catch (error) {
    if (!NV.stale(token)) {
      section.append(el('p', {class: 'nv-form-error', 'data-nv-form-error': ''},
        tr('Teams konnten nicht geladen werden: ')
          + String(error && error.message || error)));
    }
    return;
  }
  if (NV.stale(token)) return;

  var error = settingsErrorBox();
  var list = el('div', {class: 'nv-team-list', 'data-nv-team-list': ''});
  var editor = el('div', {class: 'nv-team-editor', 'data-nv-team-editor': ''});
  var createName = el('input', {type: 'text', 'data-nv-team-name': '',
    placeholder: tr('Name des neuen Teams'),
    'aria-label': tr('Name des neuen Teams')});
  var createButton = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'team-create'}, tr('Team erstellen'));
  var deleteButton = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'team-delete'}, tr('Team löschen'));
  var currentName = '';
  var draft = null;
  var step = 1;
  var busy = false;

  function teams() {
    return Array.isArray(data.teams) ? data.teams : [];
  }

  function teamRow(name) {
    var wanted = String(name || '');
    var found = null;
    teams().some(function (team) {
      if (String(team && team.name || '') !== wanted) return false;
      found = team;
      return true;
    });
    return found;
  }

  function defaultName() {
    return String(data.default_team || 'default');
  }

  function agentNames() {
    return (data.agents || []).map(function (row) {
      return String(row && row.name || '');
    }).filter(function (name) { return !!name; });
  }

  function agentDefaults() {
    var map = {};
    (data.agents || []).forEach(function (row) {
      if (row && row.name) map[String(row.name)] = String(row.model == null || row.model === '-' ? '' : row.model);
    });
    var agents = (teamRow(currentName) || {}).agents || [];
    agents.forEach(function (agent) {
      if (agent && agent.name && agent.default_model) {
        map[String(agent.name)] = String(agent.default_model);
      }
    });
    return map;
  }

  function teamAgent(name) {
    var team = teamRow(currentName) || {};
    var found = null;
    (team.agents || []).some(function (agent) {
      if (String(agent && agent.name || '') !== String(name || '')) return false;
      found = agent;
      return true;
    });
    return found || {};
  }

  function modelValues(extra) {
    var out = [], seen = {};
    (data.models || []).concat(extra || []).forEach(function (value) {
      var id = String(value && value.id || value || '');
      if (id && !seen[id]) { seen[id] = true; out.push(id); }
    });
    return out;
  }

  function vibeModel() {
    return String((data.vibe_agent || {}).model || '');
  }

  function opencodeSupported() {
    return !!(data.opencode_supported || data.harness === 'opencode');
  }

  function applyAnswer(answer, successKey) {
    if (!answer) return false;
    if (answer.ok === false) {
      settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
      return false;
    }
    data = answer;
    settingsError(error, '');
    toast(nvBackend(answer.message) || tr(successKey));
    return true;
  }

  function pickTeam(name) {
    currentName = String(name || '');
    var team = teamRow(currentName);
    draft = team ? nvTeamCopy(team) : null;
    step = 1;
    render();
  }

  function render() {
    renderList();
    renderEditor();
    var team = teamRow(currentName);
    deleteButton.disabled = !currentName
      || currentName === defaultName() || !!(team && team.is_default);
  }

  function renderList() {
    list.replaceChildren();
    var rows = teams();
    if (!rows.length) {
      list.append(el('p', {class: 'nv-muted'}, tr('Keine Teams vorhanden')));
    }
    rows.forEach(function (team) {
      var name = String(team.name || '');
      var select = el('button', {class: 'nv-btn nv-ghost nv-team-select',
        type: 'button', 'data-nv-team-select': name,
        'aria-pressed': name === currentName ? 'true' : 'false'}, name);
      select.addEventListener('click', function () { pickTeam(name); });
      var members = (team.agents || []).map(function (agent) {
        return String(agent && agent.name || '')
          + (agent && agent.overridden ? '*' : '');
      }).filter(Boolean).join(', ');
      list.append(el('div', {class: 'nv-team-list-row', 'data-nv-team': name,
        'data-nv-team-default': String(!!team.is_default)},
      select,
      team.is_default ? el('span', {class: 'nv-badge'}, tr('Standard')) : null,
      el('small', {class: 'nv-muted'}, members || tr('Keine Agenten im Team.')),
      team.overridden_count
        ? el('small', {class: 'nv-muted'},
          String(team.overridden_count) + ' ' + tr('überschrieben'))
        : null));
    });
  }

  function renderEditor() {
    editor.replaceChildren();
    if (!draft) {
      editor.append(el('p', {class: 'nv-muted'},
        tr('Team auswählen oder erstellen.')));
      return;
    }
    editor.append(el('div', {class: 'nv-row nv-team-editor-head'},
      el('h3', {}, draft.name),
      draft.name === defaultName()
        ? el('span', {class: 'nv-badge'}, tr('Standard')) : null),
    el('div', {class: 'nv-team-steps'},
      el('span', {class: step === 1 ? 'nv-badge nv-primary' : 'nv-badge'},
        tr('1. Agenten')),
      el('span', {class: step === 2 ? 'nv-badge nv-primary' : 'nv-badge'},
        tr('2. Modelle'))));
    editor.append(step === 1 ? stepAgents() : stepModels());
  }

  function stepAgents() {
    var box = el('div', {class: 'nv-stack', 'data-nv-team-step': 'agents'});
    var picker = NV.agentPicker(agentNames(),
      draft.agents.map(function (agent) { return agent.name; }), {
        field: 'team-agents',
        placeholder: tr('Agenten suchen …'),
        onchange: function (names) {
          var previous = {};
          draft.agents.forEach(function (agent) {
            previous[agent.name] = agent.model;
          });
          draft.agents = names.map(function (name) {
            return {name: name, model: previous[name] || ''};
          });
        }
      });
    box.append(nvField(tr('Agenten (mindestens einer)'), picker));

    if (opencodeSupported()) {
      box.append(el('h4', {}, tr('OpenCode-Agenten')));
      ['general', 'explore'].forEach(function (role) {
        box.append(opencodeRow(role));
      });
    }

    box.append(el('div', {class: 'nv-form-actions'},
      el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-team-next': '',
        on: {click: function () { nextStep(); }}}, tr('Weiter'))));
    return box;
  }

  function opencodeRow(role) {
    var entry = draft.opencode[role] || {enabled: false, model: ''};
    var toggle = el('input', {type: 'checkbox',
      'data-nv-team-opencode-toggle': role, 'aria-label': role});
    toggle.checked = !!entry.enabled;
    var host = el('div', {'data-nv-team-opencode-model': role});
    var label = el('label', {class: 'nv-switch-row',
      'data-nv-team-opencode': role}, toggle,
    el('span', {class: 'nv-switch-text'},
      el('span', {}, role === 'general'
        ? tr('General (OpenCode)') : tr('Explore (OpenCode)')),
      el('small', {}, tr('OpenCode-Agent im Team aktivieren'))));

    function drawModel() {
      host.replaceChildren();
      host.hidden = !entry.enabled;
      if (!entry.enabled) return;
      var current = String(entry.model || vibeModel());
      var combo = NV.modelCombobox(modelValues([current, vibeModel()]), current, {
        field: role,
        quickFilterDetails: data.model_details || {},
        onchange: function (value) { entry.model = String(value || ''); }
      });
      combo.setAttribute('data-nv-team-opencode-model-input', role);
      host.append(nvField(tr('Modell für {{name}}', {name: role}), combo));
    }

    toggle.addEventListener('change', function () {
      entry.enabled = !!toggle.checked;
      if (entry.enabled && !entry.model) entry.model = vibeModel();
      drawModel();
    });
    drawModel();
    var wrap = el('div', {class: 'nv-stack', 'data-nv-team-opencode-row': role},
      label, host);
    return wrap;
  }

  function nextStep() {
    settingsError(error, '');
    if (!draft.agents.length) {
      settingsError(error, tr('Bitte mindestens einen Agenten auswählen.'));
      return;
    }
    if (opencodeSupported()) {
      var missing = null;
      ['general', 'explore'].forEach(function (role) {
        var entry = draft.opencode[role] || {};
        if (!entry.enabled) return;
        if (!String(entry.model || vibeModel()).trim()) missing = role;
      });
      if (missing) {
        settingsError(error, tr('Modell für OpenCode-Agent {{name}} erforderlich.',
          {name: missing}));
        return;
      }
    }
    step = 2;
    render();
  }

  function stepModels() {
    var box = el('div', {class: 'nv-stack', 'data-nv-team-step': 'models'});
    box.append(el('p', {class: 'nv-muted'},
      tr('Leer lassen, um das Standardmodell des Agenten zu verwenden.')));
    if (!draft.agents.length) {
      box.append(el('p', {class: 'nv-muted'}, tr('Keine Agenten im Team.')));
    }
    var defaults = agentDefaults();
    draft.agents.forEach(function (agent) {
      var row = teamAgent(agent.name);
      var fallback = String(row.default_model || defaults[agent.name] || '');
      var marker = el('span', {class: 'nv-badge nv-primary',
        'data-nv-team-override': agent.name}, tr('überschrieben'));
      if (!agent.model) marker.setAttribute('hidden', '');
      var combo = NV.modelCombobox(modelValues([agent.model, fallback]),
        agent.model, {
          field: 'agent-model',
          blank: tr('Agent-Standard ({{model}})',
            {model: fallback || tr('Standard')}),
          quickFilterDetails: data.model_details || {},
          resolveDefault: function () { return fallback; },
          onchange: function (value) {
            agent.model = String(value || '');
            if (agent.model) marker.removeAttribute('hidden');
            else marker.setAttribute('hidden', '');
            setTx(effective, tr('Effektives Modell: ')
              + (agent.model || fallback || '-'));
          }
        });
      combo.setAttribute('data-nv-team-agent-model', agent.name);
      var effective = el('small', {class: 'nv-muted'},
        tr('Effektives Modell: ') + (agent.model || fallback || '-'));
      box.append(nvField(agent.name, combo),
        el('div', {class: 'nv-row nv-team-model-state'}, marker, effective));
    });

    box.append(el('div', {class: 'nv-form-actions'},
      el('button', {class: 'nv-btn', type: 'button', 'data-nv-team-back': '',
        on: {click: function () { step = 1; render(); }}}, tr('Zurück')),
      el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-team-save': '',
        on: {click: function () { saveTeam(); }}}, tr('Speichern')),
      el('button', {class: 'nv-btn', type: 'button', 'data-nv-team-cancel': '',
        on: {click: function () { pickTeam(currentName); }}}, tr('Abbrechen'))));
    return box;
  }

  async function saveTeam() {
    if (busy || !draft) return;
    settingsError(error, '');
    if (!draft.agents.length) {
      settingsError(error, tr('Bitte mindestens einen Agenten auswählen.'));
      return;
    }
    var opencode = {};
    var missing = null;
    ['general', 'explore'].forEach(function (role) {
      var entry = draft.opencode[role] || {};
      var model = String(entry.model || (entry.enabled ? vibeModel() : ''));
      if (opencodeSupported() && entry.enabled && !model) missing = role;
      opencode[role] = {enabled: !!entry.enabled,
        model: entry.enabled ? model : String(entry.model || '')};
    });
    if (missing) {
      settingsError(error, tr('Modell für OpenCode-Agent {{name}} erforderlich.',
        {name: missing}));
      return;
    }
    busy = true;
    try {
      var answer = await api('/api/teams', {action: 'save', team: {
        name: draft.name,
        agents: draft.agents.map(function (agent) {
          return {name: agent.name, model: agent.model || ''};
        }),
        opencode: opencode
      }});
      if (NV.stale(token)) return;
      if (applyAnswer(answer, 'Team gespeichert')) {
        currentName = draft.name;
        var refreshed = teamRow(currentName);
        draft = refreshed ? nvTeamCopy(refreshed) : draft;
        step = 2;
        render();
      }
    } catch (failure) {
      settingsError(error, String(failure && failure.message || failure));
    } finally {
      busy = false;
    }
  }

  async function createTeam() {
    var name = String(createName.value || '').trim();
    if (!name) {
      settingsError(error, tr('Bitte einen Teamnamen eingeben.'));
      return;
    }
    try {
      var answer = await api('/api/teams', {action: 'create', name: name});
      if (NV.stale(token)) return;
      if (applyAnswer(answer, 'Team angelegt')) {
        createName.value = '';
        pickTeam(name);
      }
    } catch (failure) {
      settingsError(error, String(failure && failure.message || failure));
    }
  }

  function deleteTeam() {
    if (!currentName || currentName === defaultName()) return;
    var victim = currentName;
    NV.confirmView({title: tr('Team löschen'),
      message: tr('Team {{name}} löschen?', {name: victim}),
      danger: true, onConfirm: async function () {
        try {
          var answer = await api('/api/teams', {action: 'delete', name: victim});
          if (NV.stale(token)) return;
          if (applyAnswer(answer, 'Team gelöscht')) pickTeam(defaultName());
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }});
  }

  createButton.addEventListener('click', createTeam);
  deleteButton.addEventListener('click', deleteTeam);

  section.append(el('div', {class: 'nv-team-layout'},
    el('div', {class: 'nv-team-side'},
      list,
      nvField(tr('Name des neuen Teams'), createName),
      el('div', {class: 'nv-form-actions'}, createButton, deleteButton)),
    editor),
  error);

  var initial = defaultName();
  if (!teamRow(initial)) {
    initial = teams().length ? String(teams()[0].name || '') : '';
  }
  pickTeam(initial);
}

export { fillTeams };
Object.assign(window, { fillTeams });
