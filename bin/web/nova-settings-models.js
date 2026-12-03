/* Nova settings models — model and profile sections. */


function fillModels(section, agentsData) {
  var data = agentsData;
  var filterKey = 'nv-models-configured-filter';
  function readFilter() {
    try {
      return window.localStorage.getItem(filterKey) === 'on';
    } catch (failure) {
      return false;
    }
  }
  function writeFilter(enabled) {
    try {
      window.localStorage.setItem(filterKey, enabled ? 'on' : 'off');
    } catch (failure) {
      /* Ohne localStorage bleibt der Filter nur für diese Ansicht aktiv. */
    }
  }
  var filterConfigured = readFilter();
  var holder = el('div', {class: 'nv-table-wrap'});
  var stand = el('div', {class: 'nv-muted', 'data-nv-models-stand': ''});
  var configuredBox = el('input', {type: 'checkbox',
    checked: filterConfigured,
    'data-nv-models-filter': 'configured',
    'aria-label': tr('Nur konfigurierte Modelle'),
    on: {change: function () {
      filterConfigured = this.checked;
      writeFilter(filterConfigured);
      applyFilter();
    }}});
  var toolbar = el('div', {class: 'nv-models-toolbar'},
    el('label', {class: 'nv-muted'},
      configuredBox, ' ' + tr('Nur konfigurierte Modelle')));
  var quickBar = null;
  var quickUnsubscribe = null;

  /* GH-131: Die Schnellfilter stehen als erste Zeile der Werkzeugleiste und
     damit vor der Tabelle. Die Achsen entstehen bei jedem Neuzeichnen aus den
     aktuell verfügbaren Modellen und ihren Modelldetails; alle Leisten teilen
     den Filterzustand. */
  function mountQuickFilters() {
    if (quickUnsubscribe) quickUnsubscribe();
    var next = NV.quickFilters.bar(data.model_details || {},
      data.models || []);
    if (quickBar && quickBar.parentNode === toolbar) {
      toolbar.replaceChild(next, quickBar);
    } else {
      toolbar.insertBefore(next, toolbar.firstChild);
    }
    quickBar = next;
    quickUnsubscribe = NV.quickFilters.subscribe(applyFilter, next);
  }
  var details = el('details', {class: 'nv-card', 'data-nv-models': ''},
    el('summary', {}, tr('Modellliste')), toolbar, holder);
  var refresh = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'models-refresh', on: {click: async function () {
      try {
        var answer = await api('/api/agents', {action: 'refresh_models'}) || {};
        var errors = (answer.errors || []).map(function (error) {
          return String(error);
        });
        if (answer.ok === false) {
          var failure = nvBackend(answer.message) || tr('Aktualisierung fehlgeschlagen');
          if (errors.length && failure.indexOf(errors[0]) < 0) {
            failure += ' — ' + errors.join(' · ');
          }
          toast(failure);
          return;
        }
        data = answer.models != null ? answer : data;
        details.open = true;
        draw();
        var total = (data.models || []).length;
        var incomplete = (answer.info_unvollstaendig || []).length;
        var summary = answer.message
          ? nvBackend(answer.message)
          : (incomplete
            ? tr('Modelle aktualisiert') + ' — ' + incomplete + '/' + total
              + ' ' + tr('unvollständig')
            : tr('Modelle aktualisiert'));
        if (errors.length && summary.indexOf(errors[0]) < 0) {
          summary += ' — ' + errors.join(' · ');
        }
        toast(summary);
      } catch (failure) {
        toast(tr('Aktualisierung fehlgeschlagen: ')
          + String(failure && failure.message || failure));
      }
    }}}, tr('Aktualisieren'));

  function applyFilter() {
    var models = data.model_details || {};
    Array.prototype.forEach.call(
      holder.querySelectorAll('tr[data-nv-model]'), function (row) {
        var id = row.getAttribute('data-nv-model') || '';
        var hide = filterConfigured
          && !row.hasAttribute('data-nv-configured');
        /* GH-131: Bestandsfilter und Schnellfilter wirken als UND. */
        if (!hide) hide = !NV.quickFilters.matches(id, models[id] || {});
        row.style.display = hide ? 'none' : '';
      });
  }

  function modelDetail(id) {
    var model = (data.model_details || {})[id] || {};
    var price = model.preis || {};
    var source = model.quelldaten || {};
    var facts = Object.keys(model.fakten || {}).map(function (key) {
      return nvAssert(key, model.fakten[key]);
    });
    var assessments = Object.keys(model.einschaetzungen || {}).map(function (key) {
      return nvAssert(key, model.einschaetzungen[key]);
    });
    function line(label, value) {
      return value ? el('p', {}, el('b', {}, tr(label) + ': '), nvText(value))
        : null;
    }
    var content = el('div', {class: 'nv-stack', 'data-nv-model-detail': ''},
      el('p', {}, el('b', {}, tr('Anbieter') + ': '),
        nvText(model.anbieter || tr('unbekannt'))),
      line('Kontext', model.kontext),
      line('Max. Ausgabe', model.max_output),
      model.bild != null ? el('p', {}, el('b', {}, tr('Bild-Eingabe') + ': '),
        nvText(model.bild ? tr('ja') : tr('nein'))) : null,
      line('Veröffentlicht', model.veroeffentlicht),
      line('Aktualisiert', model.aktualisiert),
      el('p', {}, el('b', {}, tr('Preis') + ': '),
        nvText(price.text || tr('unbekannt'))),
      el('p', {}, el('b', {}, tr('Status') + ': '),
        nvText(model.status || tr('unbekannt'))),
      model.hinweis ? el('p', {class: 'nv-note', 'data-nv-model-hinweis': ''},
        nvText(model.hinweis)) : null,
      el('div', {}, el('b', {}, tr('Fakten')), ...facts,
        facts.length ? null : el('div', {class: 'nv-muted'}, tr('keine Angaben'))),
      el('div', {}, el('b', {}, tr('Einschätzungen')), ...assessments,
        assessments.length ? null : el('div', {class: 'nv-muted'}, tr('keine Angaben'))),
      el('p', {class: 'nv-muted'}, tr('Preisquelle') + ': '
        + nvText(price.quelle || tr('unbekannt'))),
      source.name ? el('p', {class: 'nv-muted', 'data-nv-model-source': ''},
        tr('Quelldaten') + ': ' + nvText(source.name)
        + (source.datum ? ' (' + nvText(source.datum) + ')' : '')) : null);
    var foot = nvActions();
    foot.append(el('button', {class: 'nv-btn', type: 'button',
      on: {click: function () { NV.editView.close(); }}}, tr('Schließen')));
    NV.editView.open({title: id, content: content, footer: foot});
  }

  function draw() {
    mountQuickFilters();
    var ids = (data.models || []).slice();
    var configured = {};
    (data.configured_models || []).forEach(function (id) {
      configured[id] = true;
    });
    var incomplete = {};
    (data.info_unvollstaendig || []).forEach(function (id) {
      incomplete[id] = true;
    });
    var source = data.models_stand || '';
    stand.replaceChildren(document.createTextNode(
      String(tr('Letzte Aktualisierung')) + ': ' + (source || '—')));
    if (!ids.length) {
      details.open = true;
      holder.replaceChildren(el('div', {class: 'nv-empty',
        'data-nv-models-empty': ''},
        tr('Keine Modelle vorhanden. Mit „Aktualisieren“ werden die Modelle des Harness geladen.'),
        data.models_error ? el('div', {'data-nv-models-error': ''},
          nvText(data.models_error)) : null));
      return;
    }
    var table = el('table', {class: 'nv-table', 'data-nv-models-table': ''},
      el('tr', {}, el('th', {}, tr('Modell')), el('th', {}, tr('Anbieter')),
        el('th', {}, tr('Preis')), el('th', {}, tr('Quelle')),
        el('th', {}, tr('Status'))));
    ids.forEach(function (id) {
      var model = (data.model_details || {})[id] || {};
      var isConfigured = configured[id] === true;
      var rowClass = 'nv-clickable' + (isConfigured ? ' nv-configured' : '');
      var attrs = {'data-nv-model': id, class: rowClass,
        title: model.hinweis || '',
        on: {click: function () { modelDetail(id); }}};
      if (isConfigured) attrs['data-nv-configured'] = '';
      var status = model.status || tr('unbekannt');
      if (incomplete[id] && model.hinweis) status = tr('unvollständig');
      table.append(el('tr', attrs,
        el('td', {}, el('b', {}, id)),
        el('td', {}, nvText(model.anbieter || tr('unbekannt'))),
        el('td', {}, nvText((model.preis || {}).text || tr('unbekannt'))),
        el('td', {}, nvText((model.preis || {}).quelle || tr('unbekannt'))),
        el('td', {}, nvText(status))));
    });
    holder.replaceChildren(table);
    applyFilter();
  }
  draw();

  var head = nvActions();
  head.append(refresh);
  section.append(head, stand, details);
}

/* ------------------------------------------------------------------------- */
/* 8. Profile                                                                 */
/* ------------------------------------------------------------------------- */

function standardProfiles(data) {
  var known = (data && data.standard_profiles)
    ? data.standard_profiles : ['default', 'free', 'mid', 'high'];
  return known.map(String);
}

function profileLabel(name) {
  return ({'default': 'Default', 'free': 'Kostenlos', 'mid': 'Mittel',
    'high': 'Hoch'})[String(name)] || String(name);
}

async function fillProfiles(section, agentsData, token) {
  var data = agentsData;
  var backups = [];
  var error = settingsErrorBox();
  var select = el('select', {'data-nv-profiles-select': '',
    'aria-label': tr('Profil')});
  var nameField = el('input', {type: 'text', 'data-nv-profile-name': '',
    placeholder: tr('Name des neuen Profils'), 'aria-label': tr('Name des neuen Profils')});
  var selectedBox = el('span', {'data-nv-profile-selected': ''});
  var standardBadge = el('span', {class: 'nv-badge',
    'data-nv-profile-standard': ''}, tr('Standardprofil'));
  var activeBadge = el('span', {class: 'nv-badge nv-primary',
    'data-nv-profile-active': ''}, tr('Aktiv'));
  var rolesBox = el('div', {class: 'nv-stack', 'data-nv-profile-roles': ''});
  var restoreSelect = el('select', {'data-nv-profile-restore-select': '',
    'aria-label': tr('Sicherung auswählen')});
  var deleteButton, draft = {}, saved = {}, selected = '';

  function profiles() { return data.profiles || {}; }
  function isStandard(name) { return standardProfiles(data).indexOf(name) >= 0; }
  function modelValues() {
    var out = [], seen = {};
    (data.models || []).forEach(function (value) {
      var text = String(value && value.id || value || '');
      if (text && !seen[text]) { seen[text] = true; out.push(text); }
    });
    return out;
  }
  function fallback(role) {
    return String(((data.default_models || {})[role])
      || ((data.vibe_agent || {}).model) || '');
  }
  function currentName() {
    return select.value || profiles().aktiv || 'default';
  }

  function redrawOptions() {
    var names = Object.keys(profiles().profile || {});
    standardProfiles(data).forEach(function (name) {
      if (names.indexOf(name) < 0) names.unshift(name);
    });
    if (!profiles().aktiv) names.sort();
    var wanted = names.indexOf(selected) >= 0 ? selected : (profiles().aktiv || 'default');
    selected = wanted;
    select.replaceChildren.apply(select, names.map(function (name) {
      return el('option', {value: name}, String(tr(profileLabel(name)))
        + (name === profiles().aktiv ? ' · ' + String(tr('Aktiv')) : ''));
    }));
    select.value = wanted;
  }

  function redrawRoles() {
    rolesBox.replaceChildren();
    var profile = (profiles().profile || {})[selected] || {};
    var roles = [];
    Object.keys(profiles().rollen || {}).forEach(function (role) {
      if (roles.indexOf(role) < 0) roles.push(role);
    });
    Object.keys(profiles().profile || {}).forEach(function (name) {
      Object.keys((profiles().profile || {})[name] || {}).forEach(function (role) {
        if (roles.indexOf(role) < 0) roles.push(role);
      });
    });
    roles.sort();
    /* Ohne konfigurierte Rollen bleibt die Zuordnung dennoch bedienbar. */
    if (!roles.length) roles.push('coder');

    if (selected === 'default') {
      roles.forEach(function (role) {
        rolesBox.append(el('div', {class: 'nv-row'},
          el('b', {}, role), el('span', {class: 'nv-muted'},
            '→ ' + (fallback(role) || String(tr('unbekannt'))))));
      });
      rolesBox.append(el('p', {class: 'nv-muted'},
        tr('Das Default-Profil spiegelt die Modelle der Agent-Einstellungen und ist nicht direkt editierbar.')));
      return;
    }
    roles.forEach(function (role) {
      var combo = NV.modelCombobox(modelValues(), saved[role] || '', {
        field: role, blank: tr('Default'),
        quickFilterDetails: data.model_details || data.info || {},
        resolveDefault: function () { return fallback(role); },
        onchange: function (value) { draft[role] = String(value || ''); }
      });
      combo.setAttribute('data-nv-profile-role', role);
      rolesBox.append(nvField(role, combo));
    });
    if (!roles.length) {
      rolesBox.append(el('p', {class: 'nv-muted'}, tr('Keine Rollen zugeordnet.')));
    }
  }

  function redraw() {
    redrawOptions();
    selectedBox.replaceChildren(document.createTextNode(
      String(tr('Profil')) + ': ' + selected));
    standardBadge.hidden = !isStandard(selected);
    activeBadge.hidden = selected !== profiles().aktiv;
    saved = Object.assign({}, (profiles().profile || {})[selected] || {});
    draft = Object.assign({}, saved);
    redrawRoles();
    deleteButton.disabled = isStandard(selected);
  }

  async function refreshData() {
    try { data = await api('/api/agents') || data; }
    catch (failure) { /* vorhandene Ansicht bleibt nutzbar */ }
    if (!NV.stale(token)) redraw();
  }

  select.addEventListener('change', function () {
    selected = select.value || currentName();
    redraw();
  });

  function showBackups(names) {
    restoreSelect.replaceChildren.apply(restoreSelect, names.map(function (name) {
      return el('option', {value: name}, name);
    }));
  }
  showBackups(backups);

  deleteButton = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'profile-delete', on: {click: function () {
      var name = currentName();
      NV.confirmView({title: tr('Profil löschen'),
        message: String(tr('Profil löschen?')) + ' ' + name,
        danger: true, onConfirm: async function () {
          try {
            var answer = await api('/api/profiles',
              {action: 'delete', name: name});
            if (answer && answer.ok === false) {
              settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
              return;
            }
            toast(nvBackend(answer.message) || tr('Profil gelöscht'));
            await refreshData();
          } catch (failure) {
            settingsError(error, String(failure && failure.message || failure));
          }
        }});
    }}}, tr('Löschen'));

  var foot = nvActions();
  foot.append(
    el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'profile-new', on: {click: async function () {
        var name = String(nameField.value || '').trim();
        nameField.value = '';
        if (!name) { settingsError(error, tr('Bitte einen Profilnamen eingeben.')); return; }
        try {
          var answer = await api('/api/profiles', {action: 'create', name: name});
          if (answer && answer.ok === false) {
            settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
            return;
          }
          selected = name;
          toast(nvBackend(answer.message) || tr('Profil angelegt'));
          await refreshData();
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('Neues Profil')),
    deleteButton,
    el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'profile-save', on: {click: async function () {
        settingsError(error, '');
        try {
          var answer = await api('/api/profiles', {action: 'save',
            data: {rollen: profiles().rollen || {},
              profile: {[selected]: Object.assign({}, draft)}}});
          if (answer && answer.ok === false) {
            settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
            return;
          }
          saved = Object.assign({}, draft);
          toast(nvBackend(answer.message) || tr('Profil gespeichert'));
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('Speichern')),
    el('button', {class: 'nv-btn', type: 'button',
      'data-nv-action': 'profile-cancel', on: {click: function () {
        draft = Object.assign({}, saved);
        redrawRoles();
      }}}, tr('Abbrechen')),
    el('button', {class: 'nv-btn', type: 'button',
      'data-nv-action': 'profile-backup', on: {click: async function () {
        try {
          var answer = await api('/api/profiles', {action: 'backup'});
          if (answer && answer.ok === false) {
            settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
            return;
          }
          if (answer && answer.backup && backups.indexOf(answer.backup) < 0) {
            backups.push(answer.backup);
          }
          showBackups(backups);
          toast(nvBackend(answer.message) || tr('Profile gesichert'));
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('Sichern')),
    restoreSelect,
    el('button', {class: 'nv-btn', type: 'button',
      'data-nv-action': 'profile-restore', on: {click: function () {
        var name = String(restoreSelect.value || '');
        if (!name) return;
        NV.confirmView({title: tr('Profile wiederherstellen'),
          message: tr('Die aktuelle Datei wird vorher gesichert. Fortfahren?'),
          danger: true, onConfirm: async function () {
            try {
              var answer = await api('/api/profiles',
                {action: 'restore', name: name, confirm: true});
              if (answer && answer.ok === false) {
                settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
                return;
              }
              if (answer && answer.profiles) data.profiles = answer.profiles;
              redraw();
              toast(nvBackend(answer.message) || tr('Profile wiederhergestellt'));
            } catch (failure) {
              settingsError(error, String(failure && failure.message || failure));
            }
          }});
      }}}, tr('Wiederherstellen')),
    el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'profile-apply', on: {click: function () {
        var roles = [];
        Object.keys(profiles().rollen || {}).forEach(function (agent) {
          var role = profiles().rollen[agent];
          if (role && roles.indexOf(role) < 0) roles.push(role);
        });
        Object.keys(draft).forEach(function (role) {
          if (roles.indexOf(role) < 0) roles.push(role);
        });
        var lines = roles.map(function (role) {
          return role + ' → ' + (draft[role] || fallback(role) || String(tr('unbekannt')));
        });
        var preview = el('div', {class: 'nv-stack'},
          el('p', {}, String(tr('Profil anwenden')) + ': ' + selected),
          el('p', {class: 'nv-muted'}, lines.join(' · ') || String(tr('keine Angaben'))));
        NV.context.open({title: tr('Profilvorschau'), content: preview,
          footer: nvFoot(
            el('button', {class: 'nv-btn nv-primary', type: 'button',
              on: {click: async function () {
                try {
                  var answer = await api('/api/profiles',
                    {action: 'use', profile: selected});
                  if (answer && answer.ok === false) {
                    settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
                    return;
                  }
                  data.profiles.aktiv = selected;
                  NV.context.close();
                  redraw();
                  toast(nvBackend(answer.message) || tr('Profil angewendet'));
                } catch (failure) {
                  settingsError(error, String(failure && failure.message || failure));
                }
              }}}, tr('Bestätigen')),
            el('button', {class: 'nv-btn', type: 'button',
              on: {click: function () { NV.context.close(); }}}, tr('Abbrechen')))});
      }}}, tr('Anwenden')));

  /* Ohne Nutzerprofile ist das Default-Profil nur eine lesende Spiegelung;
     dann startet die Auswahl beim ersten editierbaren Standardprofil. */
  var custom = Object.keys(profiles().profile || {}).some(function (name) {
    return standardProfiles(data).indexOf(name) < 0;
  });
  selected = !custom && isStandard(profiles().aktiv) && profiles().aktiv !== 'default'
    ? profiles().aktiv
    : (!custom ? 'free' : (profiles().aktiv || 'default'));
  redraw();
  section.append(nvField(tr('Profil auswählen'), select),
    el('div', {class: 'nv-row'}, selectedBox, standardBadge, activeBadge),
    nvField(tr('Name des neuen Profils'), nameField),
    rolesBox, foot, error);
  if (NV.stale(token)) return;
}

/* ES-module bridge: publish the former classic-script globals for other files. */
export { fillModels, standardProfiles, profileLabel, fillProfiles };
Object.assign(window, { fillModels, standardProfiles, profileLabel, fillProfiles });
