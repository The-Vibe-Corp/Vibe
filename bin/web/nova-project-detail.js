/* Nova project detail — rights, sandbox and AGENTS.md sections. */


function nvpRightsSection(name, token, data) {
  var path = el('input', {type: 'text', 'data-nv-field': 'path',
    placeholder: tr('Verzeichnis'), 'aria-label': tr('Verzeichnis')});
  var list = el('div', {class: 'nv-list',
    style: 'display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));'
      + 'gap:var(--nv-space-2, 8px);'});
  function addRow(dir) {
    var row = el('div', {class: 'nv-row nv-right-row'}, el('code', {}, String(dir)));
    row.append(nvpButton(tr('Löschen'), 'rights-remove', function () {
      nvpPost(name, '/api/rights', {action: 'remove', path: String(dir)},
        'Gelöscht', token).then(function (result) {
          if (!NV.stale(token) || !result || result.ok === false) return;
          row.remove();
        });
    }));
    list.append(row);
  }
  (data.write_dirs || []).forEach(addRow);
  var error = nvpErrorBox();
  var add = nvpButton(tr('Hinzufügen'), 'rights-add', function () {
    var value = String(path.value || '').trim();
    if (!value) return;
    nvpPost(name, '/api/rights', {action: 'add', path: value},
      'Gespeichert', token).then(function (result) {
        if (!NV.stale(token) || !result || result.ok === false) return;
        path.value = '';
        addRow(value);
      });
  }, 'nv-primary');
  return nvpSection('writeaccess', tr('Schreibrechte'), [
    list, nvpLabel(tr('Verzeichnis'), path), el('div', {class: 'nv-row'}, add), error
  ]);
}

function nvpSandboxSection(name, token, sandbox) {
  var info = sandbox || {};
  var enabled = !!info.enabled;
  var toggle = nvpButton(enabled ? tr('Ausschalten') : tr('Einschalten'),
    'sandbox-toggle', function () {
      nvpPost(name, '/api/sandbox', {action: enabled ? 'off' : 'on'},
        'Gespeichert', token).then(function () { if (!NV.stale(token)) NV.render(); });
    }, 'nv-primary');
  var check = nvpButton(tr('Prüfen'), 'sandbox-check', function () {
    nvpPost(name, '/api/sandbox', {action: 'check'}, 'Geprüft', token);
  });
  var writeDirs = (info.write_dirs || []).join(', ') || '-';
  var tools = (info.tools || []).join(', ') || '-';
  var stateLabel = info.state === 'unavailable' ? tr('nicht verfügbar')
    : info.state === 'active' ? tr('aktiv')
    : info.state === 'inactive' ? tr('inaktiv')
    : enabled ? tr('aktiv') : tr('inaktiv');
  return nvpSection('sandbox', tr('Sandbox'), [
    el('p', {}, tr('Die Sandbox grenzt die Arbeit des Agenten ein: '
      + 'Lesen und Arbeiten bleiben im Projekt, nach außen wirkt sie nur '
      + 'über ausdrücklich freigegebene Wege.')),
    el('ul', {},
      el('li', {}, tr('Erlaubt: Lesen im Projekt und Schreiben in freigegebenen Verzeichnissen.')),
      el('li', {}, tr('Verboten: Zugriffe außerhalb des Projekts und ungewollte Netzwerkzugriffe.')),
      el('li', {}, tr('Schreibverzeichnisse: {{dirs}}', {dirs: writeDirs})),
      el('li', {}, tr('Werkzeuge: {{tools}}', {tools: tools}))),
    el('p', {class: 'nv-muted'}, String(info.error || '')
      || tr('Sandbox-Status') + ': ' + stateLabel),
    el('div', {class: 'nv-row'}, toggle, check)
  ]);
}

/* AGENTS.md als erste Sektion: einklappbarer, standardmäßig offener Editor
   mit genau einem Textfeld für den vollständigen Dateiinhalt. Sicherungen
   werden mit Zeitstempel ausgewählt und vor der Wiederherstellung benannt.
   Es gibt keinen schreibgeschützten Sonderbereich mehr; vorhandener
   Dateiinhalt bleibt normal editierbar und wird unverändert zurückgeschrieben. */
function nvpAgentsFileText(file) {
  /* Der Server liefert den vollständigen Dateiinhalt als ``text``. */
  return file && typeof file.text === 'string' ? file.text : '';
}

function nvpAgentsFileSection(name, token, view) {
  var file = (view && view.agents_file) || {};
  var text = el('textarea', {rows: '14', 'data-nv-agents-text': '',
    'aria-label': tr('AGENTS.md')}, nvpAgentsFileText(file));
  var digest = String(file.digest || '');
  var error = nvpErrorBox();

  function adoptFile(fresh) {
    if (!fresh) return;
    digest = String(fresh.digest || digest);
    setTx(text, nvpAgentsFileText(fresh));
  }

  function backupLabel(entry) {
    if (entry && typeof entry === 'object') {
      return String(entry.name || entry.label || entry.timestamp
        || entry.ts || entry.time || tr('Sicherung'));
    }
    return String(entry || tr('Sicherung'));
  }
  var backupSelect = el('select', {'data-nv-agents-backup': '',
    'aria-label': tr('Sicherung auswählen')});
  function renderBackupOptions(entries) {
    backupSelect.replaceChildren();
    if (!entries || !entries.length) {
      backupSelect.append(el('option', {value: ''}, tr('Keine Sicherungen vorhanden')));
      return;
    }
    entries.forEach(function (entry) {
      var label = backupLabel(entry);
      backupSelect.append(el('option', {value: label}, label));
    });
  }
  renderBackupOptions(file.backups);
  function selectedBackup() {
    return String(backupSelect.value || '');
  }

  var restoreText = el('p', {class: 'nv-muted'}, '');
  var restoreConfirm = el('div', {class: 'nv-confirm',
    'data-nv-agents-restore-confirm': '', hidden: ''},
  restoreText,
  el('div', {class: 'nv-row'},
    nvpButton(tr('Ja, wiederherstellen'), 'agents-file-restore-confirm', async function () {
      nvpShowError(error, '');
      try {
        var result = await api('/api/agents_file', {
          name: name, action: 'restore', confirm: true,
          backup: selectedBackup()
        });
        if (NV.stale(token)) return;
        if (result && result.ok === false) { nvpShowError(error, bt(result.message)); return; }
        restoreConfirm.setAttribute('hidden', '');
        adoptFile(result && result.agents_file);
        if (result && result.agents_file) {
          renderBackupOptions(result.agents_file.backups);
        }
        toast(bt(result && result.message) || tr('Wiederhergestellt'));
      } catch (e) { nvpShowError(error, String(e && e.message || e)); }
    }, 'nv-primary'),
    nvpButton(tr('Abbrechen'), 'agents-file-restore-cancel', function () {
      restoreConfirm.setAttribute('hidden', '');
    })));

  var save = nvpButton(tr('Projekt-AGENTS.md speichern'), 'agents-file-save', async function () {
    nvpShowError(error, '');
    try {
      var result = await api('/api/agents_file', {
        name: name, action: 'save',
        text: String(text.value || ''),
        digest: digest
      });
      if (NV.stale(token)) return;
      if (result && result.ok === false) { nvpShowError(error, bt(result.message)); return; }
      if (result && result.agents_file) {
        digest = String(result.agents_file.digest || digest);
      }
      toast(bt(result && result.message) || tr('Gespeichert'));
    } catch (e) { nvpShowError(error, String(e && e.message || e)); }
  }, 'nv-primary');

  var create = file.exists ? null : nvpButton(tr('Vorlage anlegen'), 'agents-file-create', function () {
    nvpPost(name, '/api/agents_file', {action: 'create'}, 'Gespeichert', token)
      .then(function (result) {
        if (NV.stale(token) || !result || result.ok === false) return;
        adoptFile(result.agents_file);
        NV.render();
      });
  });
  var backup = nvpButton(tr('Sicherung anlegen'), 'agents-file-backup', function () {
    nvpPost(name, '/api/agents_file', {action: 'backup'}, 'Gesichert', token)
      .then(function (result) {
        if (NV.stale(token)) return;
        if (result && result.agents_file) {
          renderBackupOptions(result.agents_file.backups);
        }
      });
  });
  var restore = nvpButton(tr('Wiederherstellen'), 'agents-file-restore', function () {
    setTx(restoreText, tr('Sicherung „{{name}}“ wiederherstellen? '
      + 'Der aktuelle Stand wird zuvor gesichert.', {name: selectedBackup() || '-'}));
    restoreConfirm.removeAttribute('hidden');
  });

  var section = nvpSection('agentsfile', 'AGENTS.md', []);
  section.replaceChildren(el('details', {open: '', 'data-nv-agents-section': ''},
    el('summary', {}, tr('AGENTS.md bearbeiten')),
    el('p', {class: 'nv-muted'},
      tr('Der vollständige Inhalt der Datei. Speichern schreibt ihn unverändert zurück.')),
    nvpLabel(tr('AGENTS.md'), text),
    el('div', {class: 'nv-row nv-form-actions'}, save, create, backup, restore),
    nvpLabel(tr('Sicherung auswählen'), backupSelect),
    restoreConfirm,
    error));
  return section;
}

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpRightsSection, nvpSandboxSection, nvpAgentsFileText, nvpAgentsFileSection };
Object.assign(window, { nvpRightsSection, nvpSandboxSection, nvpAgentsFileText, nvpAgentsFileSection });
