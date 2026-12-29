/* Nova teams view — globale Agenten-Teams (GH-226, GH-257).
 *
 * Ein Team ist eine benannte Auswahl globaler Agenten. Die Agentenansicht
 * zeigt alle Teams als Karten und öffnet Details im Kontext-Panel. Anlegen und
 * Bearbeiten laufen zweistufig in der Bearbeitungsansicht: erst Name und
 * Agenten (plus optionale opencode-Subagenten), dann optional je Agent ein
 * Modell. Leer heißt: Standardmodell des Agenten. Die Teams sind die einzige
 * Stelle, an der Laufzeitmodelle gewählt werden; Projekte übernehmen nur noch
 * Teamnamen.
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

function nvTeamErrorBox() {
  return el('div', {class: 'nv-form-error', 'data-nv-form-error': '', hidden: ''});
}

function nvTeamError(box, message) {
  var text = message == null ? '' : String(message);
  if (!box) return;
  box.textContent = text;
  if (text) {
    box.removeAttribute('hidden');
    NV.notify(bt(text), {kind: 'error'});
  } else {
    box.setAttribute('hidden', '');
  }
}

function nvTeamBackend(value) {
  return String(bt(value));
}

function nvTeamField(label, control) {
  return el('label', {class: 'nv-field'}, el('span', {}, label), control);
}

/* Die Ansicht hängt unter NV.views.agents (Tab „Teams“). Sie lädt die
   vollständige /api/teams-Ansicht und hält sie im lokalen Zustand; jede
   Speicher-/Löschantwort enthält denselben View bereits aktualisiert. */
function nvTeamsView(host, token) {
  var data = {teams: [], agents: [], models: [], default_team: 'default'};
  var searchQuery = '';
  var busy = false;

  var list = el('div', {class: 'nv-grid nv-team-cards', 'data-nv-team-list': ''});
  var searchInput = el('input', {'data-nv-team-search': '',
    placeholder: tr('Teams suchen …'), 'aria-label': tr('Teams suchen …')});
  var searchBox = NV.search({input: searchInput,
    placeholder: tr('Teams suchen …'), oninput: function (value) {
      searchQuery = String(value || '');
      renderList();
    }});
  var toolbar = el('div', {class: 'nv-toolbar nv-teams-toolbar'},
    el('h2', {class: 'nv-page-title'}, NV.termOnce('team', 'Teams')),
    el('div', {'data-nv-team-search-wrap': ''}, searchBox),
    el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'team-new', on: {click: function () { openEditor(null); }}},
    tr('Neues Team')));
  var view = el('div', {'data-nv-teams-view': ''}, toolbar, list);
  host.replaceChildren(view);
  list.append(el('p', {class: 'nv-muted'}, tr('Teams werden geladen …')));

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
      if (row && row.name) {
        map[String(row.name)] = String(row.model == null || row.model === '-'
          ? '' : row.model);
      }
    });
    teams().forEach(function (team) {
      (team.agents || []).forEach(function (agent) {
        if (agent && agent.name && agent.default_model) {
          map[String(agent.name)] = String(agent.default_model);
        }
      });
    });
    return map;
  }

  function teamAgent(name) {
    var wanted = String(name || '');
    var found = null;
    teams().some(function (team) {
      var hit = null;
      (team.agents || []).some(function (agent) {
        if (String(agent && agent.name || '') !== wanted) return false;
        hit = agent;
        return true;
      });
      if (!hit) return false;
      found = hit;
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

  function isDefaultTeam(team) {
    return !!team && (team.is_default === true
      || String(team.name || '') === defaultName());
  }

  function activeOpencodeRoles(team) {
    var roles = [];
    ['general', 'explore'].forEach(function (role) {
      var entry = ((team || {}).opencode || {})[role] || {};
      if (entry.enabled) roles.push(role);
    });
    return roles;
  }

  function applyAnswer(answer, successKey) {
    if (!answer) return false;
    if (answer.ok === false) {
      NV.notify(nvTeamBackend(answer.message) || tr('Aktion fehlgeschlagen'),
        {kind: 'error'});
      return false;
    }
    data = answer;
    renderList();
    toast(nvTeamBackend(answer.message) || tr(successKey));
    return true;
  }

  function renderList() {
    var needle = searchQuery.trim().toLowerCase();
    list.replaceChildren();
    var rows = teams().filter(function (team) {
      if (!needle) return true;
      return String(team && team.name || '').toLowerCase().indexOf(needle) >= 0;
    });
    if (!rows.length) {
      list.append(el('p', {class: 'nv-muted'},
        teams().length ? tr('Keine Teams gefunden') : tr('Keine Teams vorhanden')));
      return;
    }
    rows.forEach(function (team) { list.append(teamCard(team)); });
  }

  function actionButton(label, action, handler, extraClass, disabled) {
    var attrs = {class: 'nv-btn ' + (extraClass || ''), type: 'button',
      'data-nv-action': action, on: {click: handler}};
    if (disabled) attrs.disabled = '';
    return el('button', attrs, tr(label));
  }

  function teamCard(team) {
    var name = String(team.name || '');
    var isDefault = isDefaultTeam(team);
    var agents = team.agents || [];
    var members = agents.map(function (agent) {
      return String(agent && agent.name || '');
    }).filter(Boolean);
    var roles = activeOpencodeRoles(team);
    var card = el('article', {class: 'nv-card nv-team-card',
      'data-nv-team': name, 'data-nv-team-default': String(isDefault)},
    el('div', {class: 'nv-row nv-team-card-head'},
      el('h3', {}, name),
      isDefault ? el('span', {class: 'nv-badge'}, tr('Standard')) : null),
    el('p', {class: 'nv-muted', 'data-nv-team-members': ''},
      tr('Mitglieder') + ': '
        + (members.length ? members.join(', ') : tr('Keine Agenten im Team.'))),
    el('small', {class: 'nv-muted', 'data-nv-team-member-count': ''},
      String(members.length) + ' ' + tr('Agenten')),
    el('small', {class: 'nv-muted', 'data-nv-team-overridden': ''},
      String(Number(team.overridden_count) || 0) + ' ' + tr('überschrieben')),
    el('small', {class: 'nv-muted', 'data-nv-team-opencode': ''},
      roles.length ? tr('OpenCode-Agenten') + ': ' + roles.join(', ')
        : tr('Keine OpenCode-Agenten')),
    el('div', {class: 'nv-row nv-team-actions'},
      actionButton('Details', 'team-open', function () { openDetails(team); }),
      actionButton('Bearbeiten', 'team-edit', function () { openEditor(team); }),
      actionButton('Löschen', 'team-delete', function () { deleteTeam(team); },
        'nv-danger', isDefault)));
    return card;
  }

  function openDetails(team) {
    var name = String(team.name || '');
    var isDefault = isDefaultTeam(team);
    var content = el('div', {class: 'nv-stack', 'data-nv-team-detail': name});
    var members = team.agents || [];
    content.append(el('p', {class: 'nv-muted'}, tr('Mitglieder') + ': '
      + (members.length
        ? members.map(function (agent) { return String(agent.name || ''); })
          .filter(Boolean).join(', ')
        : tr('Keine Agenten im Team.'))));
    members.forEach(function (agent) {
      var row = el('div', {class: 'nv-row nv-team-member',
        'data-nv-team-member': String(agent.name || '')},
      el('b', {}, String(agent.name || '')),
      el('span', {class: 'nv-muted'}, tr('Effektives Modell: ')
        + String(agent.effective_model || agent.default_model || '-')));
      if (agent.overridden) {
        row.append(el('span', {class: 'nv-badge nv-primary',
          'data-nv-team-member-override': ''}, tr('überschrieben')));
      }
      if (agent.missing) {
        row.append(el('span', {class: 'nv-badge nv-warn'}, tr('fehlt')));
      }
      content.append(row);
    });
    if (opencodeSupported()) {
      ['general', 'explore'].forEach(function (role) {
        var entry = ((team.opencode || {})[role]) || {};
        content.append(el('div', {class: 'nv-row',
          'data-nv-team-opencode-row': role},
        el('b', {}, role === 'general'
          ? tr('General (OpenCode)') : tr('Explore (OpenCode)')),
        el('span', {class: 'nv-muted'}, entry.enabled
          ? tr('Aktiv') + ': ' + String(entry.effective_model || entry.model || '-')
          : tr('Inaktiv'))));
      });
    }
    var footer = el('div', {class: 'nv-form-actions'},
      actionButton('Bearbeiten', 'team-edit', function () {
        NV.context.close();
        openEditor(team);
      }),
      isDefault ? null : actionButton('Löschen', 'team-delete', function () {
        NV.context.close();
        deleteTeam(team);
      }, 'nv-danger'),
      actionButton('Schließen', 'team-detail-close', function () {
        NV.context.close();
      }));
    NV.context.open({title: tr('Team') + ': ' + name, content: content,
      footer: footer});
  }

  function deleteTeam(team) {
    var name = String(team.name || '');
    if (!name || isDefaultTeam(team)) return;
    NV.confirmView({title: tr('Team löschen'),
      message: tr('Team {{name}} löschen?', {name: name}),
      danger: true, onConfirm: async function () {
        try {
          var answer = await api('/api/teams', {action: 'delete', name: name});
          if (NV.stale(token)) return;
          applyAnswer(answer, 'Team gelöscht');
        } catch (failure) {
          NV.notify(tr('Löschen fehlgeschlagen: ')
            + String(failure && failure.message || failure), {kind: 'error'});
        }
      }});
  }

  function openEditor(team) {
    var isCreate = !team;
    var draft = team ? nvTeamCopy(team) : {
      name: '',
      agents: [],
      opencode: {
        general: {enabled: false, model: ''},
        explore: {enabled: false, model: ''}
      }
    };
    var step = 1;
    var errorBox = nvTeamErrorBox();
    var root = el('div', {class: 'nv-stack', 'data-nv-team-editor': ''});
    var nameInput = el('input', {type: 'text', 'data-nv-team-name': '',
      value: draft.name, placeholder: tr('Teamname'),
      'aria-label': tr('Teamname')});
    if (!isCreate) {
      nameInput.setAttribute('readonly', '');
      nameInput.setAttribute('aria-readonly', 'true');
    }
    nameInput.addEventListener('input', function () {
      draft.name = String(nameInput.value || '').trim();
    });

    function opencodeRow(role) {
      var entry = draft.opencode[role] || {enabled: false, model: ''};
      draft.opencode[role] = entry;
      var toggle = el('input', {type: 'checkbox',
        'data-nv-team-opencode-toggle': role, 'aria-label': role});
      toggle.checked = !!entry.enabled;
      var host = el('div', {'data-nv-team-opencode-model': role});

      function drawModel() {
        host.replaceChildren();
        host.hidden = !entry.enabled;
        if (!entry.enabled) return;
        var current = String(entry.model || vibeModel());
        var combo = NV.modelCombobox(
          modelValues([current, vibeModel()]), current, {
            field: role,
            onchange: function (value) { entry.model = String(value || ''); }
          });
        combo.setAttribute('data-nv-team-opencode-model-input', role);
        host.append(nvTeamField(tr('Modell für {{name}}', {name: role}), combo));
      }

      toggle.addEventListener('change', function () {
        entry.enabled = !!toggle.checked;
        if (entry.enabled && !entry.model) entry.model = vibeModel();
        drawModel();
      });
      drawModel();
      return el('div', {class: 'nv-stack', 'data-nv-team-opencode-row': role},
        el('label', {class: 'nv-switch-row'}, toggle,
          el('span', {class: 'nv-switch-text'},
            el('span', {}, role === 'general'
              ? tr('General (OpenCode)') : tr('Explore (OpenCode)')),
            el('small', {}, tr('OpenCode-Agent im Team aktivieren')))),
        host);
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
      box.append(nvTeamField(tr('Teamname'), nameInput),
        nvTeamField(tr('Agenten (mindestens einer)'), picker));
      if (opencodeSupported()) {
        box.append(el('h4', {}, tr('OpenCode-Agenten')));
        ['general', 'explore'].forEach(function (role) {
          box.append(opencodeRow(role));
        });
      }
      box.append(el('div', {class: 'nv-form-actions'},
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-team-next': '', on: {click: nextStep}}, tr('Weiter'))));
      return box;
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
        var effective = el('small', {class: 'nv-muted'},
          tr('Effektives Modell: ') + (agent.model || fallback || '-'));
        var combo = NV.modelCombobox(
          modelValues([agent.model, fallback]), agent.model, {
            field: 'agent-model',
            blank: tr('Agent-Standard ({{model}})',
              {model: fallback || tr('Standard')}),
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
        box.append(nvTeamField(agent.name, combo),
          el('div', {class: 'nv-row nv-team-model-state'}, marker, effective));
      });
      box.append(el('div', {class: 'nv-form-actions'},
        el('button', {class: 'nv-btn', type: 'button', 'data-nv-team-back': '',
          on: {click: function () { step = 1; render(); }}}, tr('Zurück')),
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-team-save': '', on: {click: saveTeam}}, tr('Team speichern'))));
      return box;
    }

    function validateName() {
      draft.name = String(nameInput.value || '').trim();
      if (!isCreate) return true;
      if (!draft.name) {
        nvTeamError(errorBox, tr('Bitte einen Teamnamen eingeben.'));
        return false;
      }
      if (draft.name === defaultName()) {
        nvTeamError(errorBox, tr('Das Standardteam existiert bereits.'));
        return false;
      }
      if (teamRow(draft.name)) {
        nvTeamError(errorBox, tr('Ein Team mit diesem Namen existiert bereits.'));
        return false;
      }
      return true;
    }

    function validateOpencode() {
      if (!opencodeSupported()) return true;
      var missing = null;
      ['general', 'explore'].forEach(function (role) {
        var entry = draft.opencode[role] || {};
        if (!entry.enabled) return;
        if (!String(entry.model || vibeModel()).trim()) missing = role;
      });
      if (missing) {
        nvTeamError(errorBox, tr('Modell für OpenCode-Agent {{name}} erforderlich.',
          {name: missing}));
        return false;
      }
      return true;
    }

    function nextStep() {
      nvTeamError(errorBox, '');
      if (!draft.agents.length) {
        nvTeamError(errorBox, tr('Bitte mindestens einen Agenten auswählen.'));
        return;
      }
      if (!validateName()) return;
      if (!validateOpencode()) return;
      step = 2;
      render();
    }

    async function saveTeam() {
      if (busy) return;
      nvTeamError(errorBox, '');
      if (!draft.agents.length) {
        nvTeamError(errorBox, tr('Bitte mindestens einen Agenten auswählen.'));
        return;
      }
      if (!validateName()) return;
      if (!validateOpencode()) return;
      var opencode = {};
      ['general', 'explore'].forEach(function (role) {
        var entry = draft.opencode[role] || {};
        var model = String(entry.model || (entry.enabled ? vibeModel() : ''));
        opencode[role] = {enabled: !!entry.enabled,
          model: entry.enabled ? model : String(entry.model || '')};
      });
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
        if (applyAnswer(answer, 'Team gespeichert')) NV.editView.close();
      } catch (failure) {
        nvTeamError(errorBox, String(failure && failure.message || failure));
      } finally {
        busy = false;
      }
    }

    function render() {
      root.replaceChildren();
      root.append(
        el('div', {class: 'nv-row nv-team-editor-head'},
          el('h3', {}, isCreate ? tr('Neues Team') : tr('Team bearbeiten')),
          isCreate ? null : el('span', {class: 'nv-badge'}, draft.name)),
        el('div', {class: 'nv-team-steps'},
          el('span', {class: step === 1 ? 'nv-badge nv-primary' : 'nv-badge'},
            tr('1. Agenten')),
          el('span', {class: step === 2 ? 'nv-badge nv-primary' : 'nv-badge'},
            tr('2. Modelle'))),
        step === 1 ? stepAgents() : stepModels(),
        errorBox);
    }

    render();
    NV.editView.open({title: isCreate ? tr('Neues Team') : tr('Team bearbeiten'),
      content: root,
      footer: el('div', {class: 'nv-form-actions'},
        el('button', {class: 'nv-btn', type: 'button',
          on: {click: function () { NV.editView.close(); }}}, tr('Abbrechen')))});
  }

  renderList();
  api('/api/teams').then(function (answer) {
    if (NV.stale(token)) return;
    if (!answer || answer.ok === false) {
      list.replaceChildren(el('p', {class: 'nv-form-error'},
        tr('Teams konnten nicht geladen werden: ')
          + nvTeamBackend(answer && answer.message)));
      return;
    }
    data = answer;
    renderList();
  }).catch(function (error) {
    if (NV.stale(token)) return;
    list.replaceChildren(el('p', {class: 'nv-form-error'},
      tr('Teams konnten nicht geladen werden: ')
        + String(error && error.message || error)));
  });
}

/* GH-257: neue Texte der Teamansicht (Schlüssel = deutscher Quelltext). */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Teams suchen …': 'Search teams …',
      'Neues Team': 'New team',
      'Teams werden geladen …': 'Teams are loading …',
      'Keine Teams vorhanden': 'No teams available',
      'Keine Teams gefunden': 'No teams found',
      'Mitglieder': 'Members',
      'Keine OpenCode-Agenten': 'No OpenCode agents',
      'Details': 'Details',
      'Team bearbeiten': 'Edit team',
      'Team speichern': 'Save team',
      'Teamname': 'Team name',
      'Bitte einen Teamnamen eingeben.': 'Please enter a team name.',
      'Das Standardteam existiert bereits.': 'The default team already exists.',
      'Ein Team mit diesem Namen existiert bereits.':
        'A team with this name already exists.',
      'fehlt': 'missing'
    },
    de: {
      'Teams suchen …': 'Teams suchen …',
      'Neues Team': 'Neues Team',
      'Teams werden geladen …': 'Teams werden geladen …',
      'Keine Teams vorhanden': 'Keine Teams vorhanden',
      'Keine Teams gefunden': 'Keine Teams gefunden',
      'Mitglieder': 'Mitglieder',
      'Keine OpenCode-Agenten': 'Keine OpenCode-Agenten',
      'Details': 'Details',
      'Team bearbeiten': 'Team bearbeiten',
      'Team speichern': 'Team speichern',
      'Teamname': 'Teamname',
      'Bitte einen Teamnamen eingeben.': 'Bitte einen Teamnamen eingeben.',
      'Das Standardteam existiert bereits.': 'Das Standardteam existiert bereits.',
      'Ein Team mit diesem Namen existiert bereits.':
        'Ein Team mit diesem Namen existiert bereits.',
      'fehlt': 'fehlt'
    }
  });
}

export { nvTeamCopy, nvTeamErrorBox, nvTeamError, nvTeamBackend, nvTeamField,
  nvTeamsView };
Object.assign(window, {nvTeamCopy, nvTeamErrorBox, nvTeamError, nvTeamBackend,
  nvTeamField, nvTeamsView});
