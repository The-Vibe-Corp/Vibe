/* Nova settings MCP — MCP, harness and translation sections. */


/* ------------------------------------------------------------------------- */
/* 9. MCP-Server                                                              */
/* ------------------------------------------------------------------------- */

function nvParsePairs(text) {
  var pairs = {};
  String(text || '').split(/\r?\n/).forEach(function (line) {
    var at = line.indexOf('=');
    if (at < 1) return;
    pairs[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  });
  return pairs;
}

async function fillMcp(section, token) {
  var data;
  try { data = await api('/api/mcp') || {}; }
  catch (error) { data = {}; }
  if (NV.stale(token)) return;
  var servers = Array.isArray(data.servers) ? data.servers : [];
  var list = el('div', {class: 'nv-stack'});
  var scopeFilter = el('select', {'data-nv-mcp-scope-filter': '',
    'aria-label': tr('Geltungsbereich')});
  scopeFilter.append(el('option', {value: ''}, tr('Alle Bereiche')),
    el('option', {value: 'global'}, tr('Global')));
  (data.projects || []).forEach(function (project) {
    scopeFilter.append(el('option', {value: project}, project));
  });
  var searchWrap = NV.search({placeholder: tr('MCP-Server suchen …'),
    oninput: applyFilter});
  searchWrap.querySelector('[data-nv-search-input]').setAttribute('data-nv-mcp-search', '');
  var add = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'mcp-add', on: {click: function () { openForm(null); }}},
    tr('Hinzufügen'));
  var head = nvActions();
  head.append(add);
  section.append(
    el('p', {class: 'nv-term-hint'}, tr('Begriffshilfe: '),
      NV.termOnce('mcp')),
    head,
    el('div', {class: 'nv-filter-bar'}, searchWrap, scopeFilter), list);
  scopeFilter.addEventListener('change', applyFilter);

  function applyFilter() {
    var term = String(searchWrap.querySelector('[data-nv-search-input]').value || '')
      .toLowerCase();
    var scope = scopeFilter.value;
    list.querySelectorAll('[data-nv-mcp-server]').forEach(function (card) {
      var name = card.getAttribute('data-nv-mcp-server') || '';
      var cardScope = card.getAttribute('data-nv-mcp-scope') || '';
      card.hidden = name.toLowerCase().indexOf(term) < 0
        || (!!scope && scope !== cardScope);
    });
  }

  function entryFromForm(fields) {
    var entry = {type: fields.type.value,
      enabled: fields.enabled.checked};
    if (fields.type.value === 'local') {
      entry.command = String(fields.command.value || '').split(/\r?\n/)
        .map(function (line) { return line.trim(); }).filter(Boolean);
      if (fields.cwd.value) entry.cwd = String(fields.cwd.value).trim();
    } else {
      entry.url = String(fields.url.value || '').trim();
      entry.headers = nvParsePairs(fields.headers.value);
      if (fields.noauth.checked) entry.oauth = false;
    }
    if (fields.type.value === 'local') {
      var env = nvParsePairs(fields.env.value);
      if (Object.keys(env).length) entry.environment = env;
    }
    var timeout = Number(fields.timeout.value || 0);
    if (timeout > 0) entry.timeout = Math.round(timeout);
    return entry;
  }

  function testEntry(fields, result, name) {
    result.hidden = false;
    result.replaceChildren(el('span', {class: 'nv-muted'},
      String(tr('Verbindungstest läuft')) + ' …'));
    api('/api/mcp', {action: 'test', scope: fields.scope.value,
      name: name, entry: entryFromForm(fields)}).then(function (answer) {
      var report = answer && answer.result || {};
      var ok = !!report.ok;
      result.replaceChildren(
        el('b', {class: ok ? 'nv-ok' : 'nv-bad'},
          ok ? tr('Test bestanden') : tr('Test fehlgeschlagen')),
        el('div', {}, nvText(report.error || report.hint
          || nvBackend(answer && answer.message) || tr('Test beendet'))));
    }).catch(function (failure) {
      result.replaceChildren(el('b', {class: 'nv-bad'}, tr('Test fehlgeschlagen')),
        el('div', {}, String(failure && failure.message || failure)));
    });
  }

  function openForm(server, detail) {
    var isNew = !server;
    var fields = {
      name: el('input', {type: 'text', 'data-nv-mcp-name': '',
        value: isNew ? '' : server.name}),
      scope: el('select', {'data-nv-mcp-scope': '',
        'aria-label': tr('Geltungsbereich')}),
      type: el('select', {'data-nv-mcp-type': '', 'aria-label': tr('Typ')}),
      command: el('textarea', {'data-nv-mcp-command': '', rows: '5'}),
      env: el('textarea', {'data-nv-mcp-env': '', rows: '4'}),
      cwd: el('input', {type: 'text', 'data-nv-mcp-cwd': ''}),
      url: el('input', {type: 'text', 'data-nv-mcp-url': ''}),
      headers: el('textarea', {'data-nv-mcp-headers': '', rows: '4'}),
      noauth: el('input', {type: 'checkbox', 'data-nv-mcp-noauth': ''}),
      enabled: el('input', {type: 'checkbox', 'data-nv-mcp-enabled': '',
        checked: true}),
      timeout: el('input', {type: 'number', min: '1', 'data-nv-mcp-timeout': ''})
    };
    [['global', tr('Global')]].concat((data.projects || []).map(function (project) {
      return [project, project];
    })).forEach(function (option) {
      fields.scope.append(el('option', {value: option[0]}, option[1]));
    });
    fields.scope.value = isNew ? 'global' : server.scope;
    [['local', tr('Lokal')], ['remote', tr('Extern')]].forEach(function (option) {
      fields.type.append(el('option', {value: option[0]}, option[1]));
    });
    fields.type.value = 'local';
    var entry = (detail && detail.entry) || {};
    if (entry.type === 'remote') fields.type.value = 'remote';
    fields.command.value = (entry.command || []).join('\n');
    fields.env.value = Object.keys(entry.environment || {}).map(function (key) {
      return key + '=' + entry.environment[key];
    }).join('\n');
    fields.cwd.value = String(entry.cwd || '');
    fields.url.value = String(entry.url || '');
    fields.headers.value = Object.keys(entry.headers || {}).map(function (key) {
      return key + '=' + entry.headers[key];
    }).join('\n');
    fields.noauth.checked = entry.oauth === false;
    fields.enabled.checked = entry.enabled !== false;
    fields.timeout.value = String(entry.timeout || '');

    var result = el('div', {class: 'nv-note', 'data-nv-mcp-result': '', hidden: ''});
    var error = settingsErrorBox();
    var foot = nvActions();
    foot.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'mcp-save', on: {click: async function () {
        settingsError(error, '');
        fields.name.value = String(fields.name.value || '').trim();
        if (!fields.name.value) {
          settingsError(error, tr('Bitte einen Namen eingeben.'));
          return;
        }
        try {
          var answer = await api('/api/mcp', {
            action: 'save', scope: fields.scope.value,
            name: fields.name.value, entry: entryFromForm(fields),
            create: isNew, old_name: isNew ? null : server.name,
            expected: isNew ? null : (detail && detail.digest) || null
          });
          if (answer && answer.ok === false) {
            settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
            return;
          }
          NV.editView.close();
          toast(nvBackend(answer.message) || tr('MCP-Server gespeichert'));
          data = await api('/api/mcp') || data;
          servers = Array.isArray(data.servers) ? data.servers : [];
          drawServers();
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('MCP-Server speichern')),
      el('button', {class: 'nv-btn', type: 'button',
        'data-nv-action': 'mcp-test',
        on: {click: function () {
          testEntry(fields, result, fields.name.value);
        }}}, tr('Verbindung testen')),
      el('button', {class: 'nv-btn', type: 'button',
        on: {click: function () { NV.editView.close(); }}}, tr('Abbrechen')));

    NV.editView.open({title: isNew ? tr('MCP-Server hinzufügen')
      : tr('MCP-Server bearbeiten') + ': ' + server.name,
      content: el('div', {class: 'nv-stack'},
        el('p', {class: 'nv-muted'},
          tr('Maskierte Werte bleiben unverändert, wenn sie nicht neu eingegeben werden.')),
        nvField(tr('Name'), fields.name),
        nvField(tr('Geltungsbereich'), fields.scope),
        nvField(tr('Typ'), fields.type),
        nvField(tr('Befehl (ein Argument je Zeile)'), fields.command),
        nvField(tr('Umgebungsvariablen'), fields.env),
        nvField(tr('Arbeitsordner'), fields.cwd),
        nvField(tr('URL'), fields.url),
        nvField(tr('Header'), fields.headers),
        el('label', {class: 'nv-switch-row'}, fields.noauth,
          el('span', {}, tr('OAuth ausschalten'))),
        el('label', {class: 'nv-switch-row'}, fields.enabled,
          el('span', {}, tr('Aktiv'))),
        nvField(tr('Zeitüberschreitung (ms)'), fields.timeout),
        result, error),
      footer: foot});
  }

  async function openEdit(server) {
    try {
      var detail = await api('/api/mcp_entry?scope=' + encodeURIComponent(server.scope)
        + '&name=' + encodeURIComponent(server.name));
      openForm(server, detail || {});
    } catch (failure) {
      NV.notify(tr('Eintrag konnte nicht geladen werden: ')
        + String(failure && failure.message || failure), {kind: 'error'});
    }
  }

  function drawServers() {
    list.replaceChildren();
    if (!servers.length) {
      list.append(el('p', {class: 'nv-empty'}, tr('Keine MCP-Server konfiguriert.')));
    }
    servers.forEach(function (server) {
      if (server.error) {
        list.append(el('div', {class: 'nv-note'},
          nvText(server.scope) + ': ' + nvText(server.error)));
        return;
      }
      var name = nvText(server.name);
      var active = server.enabled !== false;
      var state = NV.stateBadge({on: active});
      state.setAttribute('data-nv-mcp-state', '');
      var toggle = el('button', {class: 'nv-btn', type: 'button',
        'data-nv-action': 'mcp-toggle', on: {click: async function () {
          try {
            var answer = await api('/api/mcp', {action: 'toggle',
              scope: server.scope, name: name});
            if (answer && answer.ok === false) {
              NV.notify(nvBackend(answer.message) || tr('Aktion fehlgeschlagen'),
                {kind: 'error'});
              return;
            }
            if (typeof (answer && answer.enabled) === 'boolean') {
              active = answer.enabled;
            } else {
              var fresh = await api('/api/mcp') || {};
              data = fresh;
              servers = Array.isArray(fresh.servers) ? fresh.servers : [];
              var found = servers.find(function (item) {
                return item && item.scope === server.scope
                  && item.name === name;
              });
              if (found) active = found.enabled !== false;
            }
            server.enabled = active;
            var badge = NV.stateBadge({on: active});
            badge.setAttribute('data-nv-mcp-state', '');
            state.replaceWith(badge);
            state = badge;
            toggle.textContent = String(tr(active ? 'Deaktivieren' : 'Aktivieren'));
            toast(nvBackend(answer && answer.message) || tr('MCP-Server geändert'));
          } catch (failure) {
            NV.notify(tr('Aktion fehlgeschlagen: ')
              + String(failure && failure.message || failure), {kind: 'error'});
          }
        }}}, tr(active ? 'Deaktivieren' : 'Aktivieren'));
      var result = el('div', {class: 'nv-note', 'data-nv-mcp-result': '', hidden: ''});
      list.append(el('article', {class: 'nv-card', 'data-nv-mcp-server': name,
        'data-nv-mcp-scope': nvText(server.scope)},
        el('div', {class: 'nv-row'}, el('h3', {}, name),
          el('span', {class: 'nv-kind-badge'}, nvText(server.scope)), state,
          el('span', {class: 'nv-muted'}, nvText(server.target))),
        el('div', {class: 'nv-row'}, toggle,
          el('button', {class: 'nv-btn', type: 'button',
            'data-nv-action': 'mcp-test', on: {click: async function () {
              result.hidden = false;
              try {
                var answer = await api('/api/mcp', {action: 'test',
                  scope: server.scope, name: name});
                var report = answer && answer.result || {};
                result.replaceChildren(
                  el('b', {class: report.ok ? 'nv-ok' : 'nv-bad'},
                    report.ok ? tr('Test bestanden') : tr('Test fehlgeschlagen')),
                  el('div', {}, nvText(report.error || report.hint
                    || nvBackend(answer && answer.message) || tr('Test beendet'))));
              } catch (failure) {
                result.replaceChildren(el('b', {class: 'nv-bad'},
                  tr('Test fehlgeschlagen')),
                  el('div', {}, String(failure && failure.message || failure)));
              }
            }}}, tr('Verbindung testen')),
          el('button', {class: 'nv-btn', type: 'button',
            'data-nv-action': 'mcp-edit',
            on: {click: function () { openEdit(server); }}}, tr('Bearbeiten')),
          el('button', {class: 'nv-btn', type: 'button',
            'data-nv-action': 'mcp-delete', on: {click: function () {
              NV.confirmView({title: tr('MCP-Server löschen?'),
                message: name, danger: true, onConfirm: async function () {
                  try {
                    var answer = await api('/api/mcp', {action: 'delete',
                      scope: server.scope, name: name});
                    if (answer && answer.ok === false) {
                      NV.notify(nvBackend(answer.message) || tr('Aktion fehlgeschlagen'),
                        {kind: 'error'});
                      return;
                    }
                    data = await api('/api/mcp') || data;
                    servers = Array.isArray(data.servers) ? data.servers : [];
                    drawServers();
                    toast(nvBackend(answer.message) || tr('MCP-Server gelöscht'));
                  } catch (failure) {
                    NV.notify(tr('Aktion fehlgeschlagen: ')
                      + String(failure && failure.message || failure), {kind: 'error'});
                  }
                }});
            }}}, tr('Löschen'))),
        result));
    });
    applyFilter();
  }
  drawServers();
}

/* ------------------------------------------------------------------------- */
/* 10. Harness                                                                */
/* ------------------------------------------------------------------------- */

async function fillHarness(section, token) {
  var status;
  try { status = await api('/api/harness') || {}; }
  catch (error) { status = {}; }
  if (NV.stale(token)) return;

  var select = el('select', {'data-nv-field': 'harness',
    'aria-label': tr('Harness-Auswahl')});
  var error = settingsErrorBox();
  var statusBox = el('div', {class: 'nv-grid', 'data-nv-harness-status': ''});
  var installFeedback = el('div', {class: 'nv-note',
    'data-nv-harness-install-feedback': '', hidden: ''});

  function syncSelect(data) {
    var options = (data.harnesses || []).map(function (item) {
      var option = el('option', {value: nvText(item.harness)},
        nvText(item.name) + ' (' + nvText(item.harness) + ')'
        + (item.installed ? '' : String(tr(' (nicht installiert)'))));
      if (!item.installed) option.setAttribute('disabled', '');
      return option;
    });
    select.replaceChildren.apply(select, options);
    select.value = data.selected || select.value;
  }

  function installButton(id) {
    return el('button', {class: 'nv-btn nv-secondary', type: 'button',
      'data-nv-action': 'harness-install', 'data-nv-harness': nvText(id),
      on: {click: async function () {
        settingsError(error, '');
        try {
          var answer = await api('/api/harness', {action: 'install', harness: id});
          installFeedback.replaceChildren(el('span', {},
            nvBackend(answer && answer.message) || tr('Installation fehlgeschlagen')));
          installFeedback.hidden = false;
          if (answer && answer.ok && !NV.stale(token)) {
            draw(await api('/api/harness'));
          }
        } catch (failure) {
          installFeedback.replaceChildren(el('span', {},
            String(failure && failure.message || failure)));
          installFeedback.hidden = false;
        }
      }}}, tr('Installieren'));
  }

  function draw(data) {
    syncSelect(data);
    var nodes = [el('p', {}, String(tr('Aktiver Harness')) + ': '
      + nvText(data.selected))];
    (data.harnesses || []).forEach(function (item) {
      nodes.push(el('div', {class: 'nv-card'},
        el('h4', {}, nvText(item.name) + ' (' + nvText(item.harness) + ')'),
        el('span', {class: item.installed ? 'nv-ok' : 'nv-bad'},
          item.installed ? tr('Installiert') : tr('Nicht installiert')),
        item.installed ? null : installButton(item.harness),
        item.version ? el('span', {class: 'nv-muted'},
          String(tr('Version')) + ' ' + nvText(item.version)) : null,
        item.hint ? el('div', {class: 'nv-muted'}, nvText(item.hint)) : null,
        item.official ? el('div', {class: 'nv-muted'},
          String(tr('Offizielle Anleitung')) + ': ' + nvText(item.official)) : null,
        item.install_command && item.install_command.length
          ? el('div', {class: 'nv-muted'},
            String(tr('Einrichtungsplan')) + ': '
            + item.install_command.join(' ')) : null));
    });
    statusBox.replaceChildren.apply(statusBox, nodes);
  }
  draw(status);

  var foot = nvActions();
  foot.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'harness-use', on: {click: async function () {
      settingsError(error, '');
      try {
        var answer = await api('/api/harness',
          {action: 'use', harness: select.value});
        if (answer && answer.ok) toast(nvBackend(answer.message));
        else settingsError(error, nvBackend(answer && answer.message)
          || tr('Aktion fehlgeschlagen'));
        draw(await api('/api/harness'));
      } catch (failure) {
        settingsError(error, String(failure && failure.message || failure));
      }
    }}}, tr('Harness übernehmen')));
  section.append(nvField(tr('Harness-Auswahl'), select), foot,
    statusBox, error, installFeedback);
}

/* ------------------------------------------------------------------------- */
/* Übersetzungen: Schlüssel sind die deutschen Quelltexte.                    */
/* ------------------------------------------------------------------------- */

var NV_SETTINGS_TEXTS = {
  'Einstellungsbereiche': 'Settings sections',
  'Regeln für alle Projekte und die Projektdateien verwalten.': 'Manage rules for all projects and the project files.',
  'Farben, Sprache und Anzeige der Preise.': 'Colours, language and price display.',
  'Anmeldung und Netzwerk des Dashboards.': 'Dashboard sign-in and network.',
  'Technische Bereiche ein- oder ausblenden.': 'Show or hide technical areas.',
  'Qualitäts-Schranken global und je Projekt setzen.': 'Set quality guards globally and per project.',
  'Modelle des aktiven Harness und ihre Details.': 'Models of the active harness and their details.',
  'Modellzuordnungen je Rolle verwalten und anwenden.': 'Manage and apply model assignments per role.',
  'Zusätzliche Werkzeuge für Agenten einrichten.': 'Set up additional tools for agents.',
  'Installationsstatus und Auswahl des Agenten-Harness.': 'Installation status and selection of the agent harness.',
  'Globale AGENTS.md': 'Global AGENTS.md',
  'Darstellung': 'Appearance',
  'Zugriffssicherheit': 'Access security',
  'Funktionen': 'Features',
  'Schranken': 'Guards',
  'Modelle': 'Models',
  'Profile': 'Profile',
  'MCP-Server': 'MCP servers',
  'Harness': 'Harness',
  'Einstellungen': 'Settings',
  'Speichern': 'Save',
  'MCP-Server speichern': 'Save MCP server',
  'AGENTS.md speichern': 'Save AGENTS.md',
  'Währung speichern': 'Save currency',
  'Zugriffssicherheit speichern': 'Save access security',
  'Schranken speichern': 'Save gates',
  'Erlaubt: ask oder off. Standard: {{default}}.': 'Allowed: ask or off. Default: {{default}}.',
  'Ganze Zahl ab 1. Standard: {{default}}.': 'Whole number from 1. Default: {{default}}.',
  'Quota für diese Schranke begrenzen — Werte nur setzen, die das Ziel wirklich schützen.':
    'Limit the quota for this guard — only set values that actually protect the target.',
  'Der Standard kommt vom Runner; global überschreibt den Standard, ein Projektwert überschreibt global. Ist das Projektfeld leer, gilt der globale Wert oder der Standard.':
    'Defaults come from the runner; global overrides the default, and a project value overrides global. If the project field is empty, the global value or the default applies.',
  'Abbrechen': 'Cancel',
  'Sichern': 'Back up',
  'Wiederherstellen': 'Restore',
  'Bearbeiten': 'Edit',
  'Aktiv': 'Active',
  'Inaktiv': 'Inactive',
  'Bestätigen': 'Confirm',
  'Bestätigung': 'Confirmation',
  'Aktion fehlgeschlagen': 'Action failed',
  'Speichern fehlgeschlagen': 'Saving failed',
  'Sichern fehlgeschlagen': 'Backup failed',
  'Vorhanden': 'Present',
  'Datei fehlt': 'File missing',
  'Vorlage anlegen': 'Create template',
  'Vorlage angelegt': 'Template created',
  'Bearbeitungsansicht': 'Edit view',
  'Bearbeitung schließen': 'Close editor',
  'Sicherung auswählen': 'Select backup',
  'Globale AGENTS.md bearbeiten': 'Edit global AGENTS.md',
  'AGENTS.md gespeichert': 'AGENTS.md saved',
  'AGENTS.md gesichert': 'AGENTS.md backed up',
  'AGENTS.md wiederherstellen': 'Restore AGENTS.md',
  'AGENTS.md wiederhergestellt': 'AGENTS.md restored',
  'Die aktuelle Datei wird vorher gesichert. Fortfahren?': 'The current file is backed up first. Continue?',
  'AGENTS.md von ': 'AGENTS.md of ',
  'Diese Regeln gelten für alle Projekte; projektbezogene AGENTS.md ergänzen sie.':
    'These rules apply to all projects; project-specific AGENTS.md files add to them.',
  'Hell': 'Light', 'Dunkel': 'Dark', 'System': 'System',
  'Akzent': 'Accent',
  'Blau': 'Blue', 'Türkis': 'Teal', 'Cyan': 'Cyan', 'Grün': 'Green',
  'Limette': 'Lime', 'Gelb': 'Yellow', 'Bernstein': 'Amber',
  'Orange': 'Orange', 'Rot': 'Red', 'Pink': 'Pink',
  'Violett': 'Violet', 'Indigo': 'Indigo',
  'Sprache': 'Language',
  'Sprache auswählen': 'Select language',
  'Währung': 'Currency',
  'Währung auswählen': 'Select currency',
  'USD je 1 EUR': 'USD per 1 EUR',
  'Bitte einen gültigen Umrechnungskurs eingeben.': 'Please enter a valid exchange rate.',
  'Währung gespeichert': 'Currency saved',
  'Preise bleiben in Euro je 1 Mio. Tokens gespeichert und werden nur für die Anzeige umgerechnet.':
    'Prices stay stored in euros per 1 million tokens and are converted for display only.',
  'Anmeldung': 'Sign-in',
  'Neues Passwort': 'New password',
  'neues Passwort (mind. 8 Zeichen)': 'new password (at least 8 characters)',
  'Passwort wiederholen': 'Repeat password',
  'Passwort setzen': 'Set password',
  'Passwort entfernen': 'Remove password',
  'Abmelden': 'Sign out',
  'Kennwort gesetzt': 'Password set',
  'Kennwort entfernt': 'Password removed',
  'Passwörter stimmen nicht überein': 'Passwords do not match',
  'Netzwerk (erweitert)': 'Network (advanced)',
  'Netzwerk-Hinweis': 'Network note',
  'Port': 'Port',
  'Bind-Adresse': 'Bind address',
  'IP-Allowlist': 'IP allowlist',
  'Bitte eine gültige Portnummer eingeben.': 'Please enter a valid port number.',
  'Zugriffssicherheit gespeichert': 'Access security saved',
  'Neustart': 'Restart',
  'Dashboard neu starten': 'Restart dashboard',
  'Neu starten': 'Restart',
  'Das Dashboard wird kurz unterbrochen. Laufende Agentenläufe bleiben erhalten.':
    'The dashboard will be briefly unavailable. Running agent sessions continue.',
  'Neustart fehlgeschlagen': 'Restart failed',
  'Dashboard neu gestartet': 'Dashboard restarted',
  'Der Dashboard-Neustart dauert zu lange.': 'The dashboard restart takes too long.',
  'Änderungen an Port, Bind-Adresse und Allowlist werden gespeichert und erst nach einem Neustart des Dashboards wirksam.':
    'Changes to port, bind address and allowlist are saved and take effect only after a dashboard restart.',
  'Ein neustartpflichtiger Wert wurde gespeichert.': 'A value requiring a restart was saved.',
  'Git & Code': 'Git & code',
  'Modelle & Agenten-Extras': 'Models & agent extras',
  'Schranken & Steuerung': 'Guards & control',
  'Technische Bereiche sind standardmäßig ausgeblendet.': 'Technical areas are hidden by default.',
  'GitHub verbinden und Projekte von dort auschecken.': 'Connect GitHub and check out projects from there.',
  'Die AGENTS.md eines Projekts bearbeiten.': 'Edit a project\'s AGENTS.md.',
  'Schreibrechte für jedes Projekt festlegen.': 'Set write permissions for each project.',
  'Modellkatalog und Modellauswahl anzeigen.': 'Show model catalogue and model selection.',
  'Gespeicherte Profile ansehen und übernehmen.': 'View and apply saved profiles.',
  'Zusätzliche MCP-Werkzeuge verwalten.': 'Manage additional MCP tools.',
  'Harness-Status und Auswahl anzeigen.': 'Show harness status and selection.',
  'Qualitäts-Schranken global und je Projekt setzen.': 'Set quality guards globally and per project.',
  'Arbeitspakete nach Wichtigkeit sortieren.': 'Sort work packages by priority.',
  'Schranke': 'Guard',
  'Wirkung': 'Effect',
  'Wert': 'Value',
  'Herkunft': 'Origin',
  'Globaler Wert': 'Global value',
  'Projektwert': 'Project value',
  'Wirksam': 'Effective',
  'Global': 'Global',
  'Projekt': 'Project',
  'Standard': 'Default',
  'Umgebung': 'Environment',
  'leer = globaler Wert': 'empty = global value',
  'Weicht ab': 'Differs',
  'Projektabweichungen zurücksetzen': 'Reset project overrides',
  'Gilt nur für ein ausgewähltes Projekt': 'Only applies to a selected project',
  'Schranken gespeichert': 'Guards saved',
  'Ein Projektwert überschreibt den globalen Wert; ohne Projektwert gilt der globale Wert oder der Standardwert.':
    'A project value overrides the global value; without one the global value or default applies.',
  'Wie oft ein Arbeitspaket nach Fehlern wiederholt wird, bevor es als beendet gilt.':
    'How often a work package is retried after errors before it is considered done.',
  'Nach wie vielen nachfolgenden Schritten ein menschlicher Eingriff wiederholt wird.':
    'After how many following steps a human intervention is repeated.',
  'Wie oft eine fehlgeschlagene Aktion automatisch wiederholt wird.':
    'How often a failed action is retried automatically.',
  'Grenze, wie viele Arbeitspakete pro Lauf anstehen.':
    'Limit of work packages queued per run.',
  'Ob der Agent bei Schrankenabbruch fragen (ask) oder abbrechen (off) darf.':
    'Whether the agent may ask (ask) or abort (off) on a guard stop.',
  'Modellliste': 'Model list',
  'Aktualisieren': 'Refresh',
  'Nur konfigurierte Modelle': 'Only configured models',
  'unvollständig': 'incomplete',
  'Aktualisierung fehlgeschlagen': 'Refresh failed',
  'Aktualisierung fehlgeschlagen: ': 'Refresh failed: ',
  'Modelle aktualisiert': 'Models updated',
  'Letzte Aktualisierung': 'Last updated',
  'Anbieter': 'Provider',
  'Preis': 'Price',
  'Quelle': 'Source',
  'Status': 'Status',
  'Fakten': 'Facts',
  'Einschätzungen': 'Assessments',
  'Preisquelle': 'Price source',
  'unbekannt': 'unknown',
  'keine Angaben': 'no data',
  'Keine Modelle vorhanden. Mit „Aktualisieren“ werden die Modelle des Harness geladen.':
    'No models available. Use "Refresh" to load the models of the harness.',
  'Schließen': 'Close',
  'Default': 'Default',
  'Profil': 'Profile',
  'Standardprofil': 'Standard profile',
  'Profil auswählen': 'Select profile',
  'Name des neuen Profils': 'Name of the new profile',
  'Bitte einen Profilnamen eingeben.': 'Please enter a profile name.',
  'Kostenlos': 'Free tier',
  'Mittel': 'Mid tier',
  'Hoch': 'High tier',
  'Profile': 'Profiles',
  'Neues Profil': 'New profile',
  'Profil löschen': 'Delete profile',
  'Profil löschen?': 'Delete profile?',
  'Profil gelöscht': 'Profile deleted',
  'Profil angelegt': 'Profile created',
  'Profil gespeichert': 'Profile saved',
  'Profile gesichert': 'Profiles backed up',
  'Profile wiederherstellen': 'Restore profiles',
  'Profile wiederhergestellt': 'Profiles restored',
  'Profil anwenden': 'Apply profile',
  'Profilvorschau': 'Profile preview',
  'Profil angewendet': 'Profile applied',
  'Das Default-Profil spiegelt die Modelle der Agent-Einstellungen und ist nicht direkt editierbar.':
    'The default profile mirrors the models of the agent settings and cannot be edited directly.',
  'Keine Rollen zugeordnet.': 'No roles assigned.',
  'Typ': 'Type',
  'Lokal': 'Local',
  'Extern': 'Remote',
  'Name': 'Name',
  'Befehl (ein Argument je Zeile)': 'Command (one argument per line)',
  'Umgebungsvariablen': 'Environment variables',
  'Arbeitsordner': 'Working directory',
  'URL': 'URL',
  'Header': 'Headers',
  'OAuth ausschalten': 'Disable OAuth',
  'Zeitüberschreitung (ms)': 'Timeout (ms)',
  'MCP-Server hinzufügen': 'Add MCP server',
  'MCP-Server bearbeiten': 'Edit MCP server',
  'Hinzufügen': 'Add',
  'Bitte einen Namen eingeben.': 'Please enter a name.',
  'MCP-Server gespeichert': 'MCP server saved',
  'MCP-Server geändert': 'MCP server changed',
  'MCP-Server gelöscht': 'MCP server deleted',
  'MCP-Server löschen?': 'Delete MCP server?',
  'MCP-Server suchen …': 'Search MCP servers …',
  'Alle Bereiche': 'All scopes',
  'Geltungsbereich': 'Scope',
  'Maskierte Werte bleiben unverändert, wenn sie nicht neu eingegeben werden.':
    'Masked values stay unchanged unless entered again.',
  'Verbindung testen': 'Test connection',
  'Verbindungstest läuft': 'Connection test running',
  'Test bestanden': 'Test passed',
  'Test fehlgeschlagen': 'Test failed',
  'Test beendet': 'Test finished',
  'Eintrag konnte nicht geladen werden: ': 'Entry could not be loaded: ',
  'Keine MCP-Server konfiguriert.': 'No MCP servers configured.',
  'Harness-Auswahl': 'Harness selection',
  'Harness übernehmen': 'Apply harness',
  'Aktiver Harness': 'Active harness',
  ' (nicht installiert)': ' (not installed)',
  'Installiert': 'Installed',
  'Nicht installiert': 'Not installed',
  'Installieren': 'Install',
  'Installation fehlgeschlagen': 'Installation failed',
  'Version': 'Version',
  'Offizielle Anleitung': 'Official guide',
  'Einrichtungsplan': 'Setup plan'
};

(function () {
  var en = {}, de = {};
  Object.keys(NV_SETTINGS_TEXTS).forEach(function (key) {
    en[key] = NV_SETTINGS_TEXTS[key];
    de[key] = key;
  });
  VIBE_I18N.extend({en: en, de: de});
})();

/* ES-module bridge: publish the shared script globals for other files. */
export { nvParsePairs, fillMcp, fillHarness, NV_SETTINGS_TEXTS };
Object.assign(window, { nvParsePairs, fillMcp, fillHarness, NV_SETTINGS_TEXTS });
