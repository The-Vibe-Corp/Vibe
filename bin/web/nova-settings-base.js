/* Nova settings base — section constants, shared field helpers and settings view. */
/* GH-57 — Einstellungen: responsive Navigation, Bearbeitungsansicht und die
   zehn Sektionen des Vertrags docs/features/GH-57.md. DOM nur über el() und
   Textknoten, Zustände über [hidden]/[open], Hooks durchgehend data-nv-*.
   Lokale Aktionen zeichnen nur ihre eigene Sektion neu; NV.render() wird
   dafür nicht aufgerufen. */
'use strict';

var NV_SETTINGS_SECTIONS = [
  ['global-agents', 'Globale AGENTS.md', 'Regeln für alle Projekte und die Projektdateien verwalten.'],
  ['appearance', 'Darstellung', 'Farben, Sprache und Anzeige der Preise.'],
  ['access', 'Zugriffssicherheit', 'Anmeldung und Netzwerk des Dashboards.'],
  ['features', 'Funktionen', 'Technische Bereiche ein- oder ausblenden.'],
  ['gates', 'Schranken', 'Qualitäts-Schranken global und je Projekt setzen.'],
  ['models', 'Modelle', 'Modelle des aktiven Harness und ihre Details.'],
  ['profiles', 'Profile', 'Modellzuordnungen je Rolle verwalten und anwenden.'],
  ['teams', 'Teams', 'Agenten zu Teams kombinieren und Laufzeitmodelle festlegen.'],
  ['mcp', 'MCP-Server', 'Zusätzliche Werkzeuge für Agenten einrichten.'],
  ['harness', 'Harness', 'Installationsstatus und Auswahl des Agenten-Harness.']
];

/* Diese Sektionen gehören zu schaltbaren Funktionen. */
var NV_SETTINGS_FEATURED = {
  gates: true, models: true, profiles: true, teams: true, mcp: true,
  harness: true
};

var NV_SETTINGS_ACCENTS = [
  {id: 'blue', color: '#2457c5', name: 'Blau'},
  {id: 'teal', color: '#0f766e', name: 'Türkis'},
  {id: 'cyan', color: '#0e7490', name: 'Cyan'},
  {id: 'green', color: '#15803d', name: 'Grün'},
  {id: 'lime', color: '#4d7c0f', name: 'Limette'},
  {id: 'yellow', color: '#854d0e', name: 'Gelb'},
  {id: 'amber', color: '#b45309', name: 'Bernstein'},
  {id: 'orange', color: '#c2410c', name: 'Orange'},
  {id: 'red', color: '#b4232c', name: 'Rot'},
  {id: 'pink', color: '#be185d', name: 'Pink'},
  {id: 'violet', color: '#6d28d9', name: 'Violett'},
  {id: 'indigo', color: '#4338ca', name: 'Indigo'}
];

var NV_SETTINGS_FEATURE_GROUPS = [
  {title: 'Git & Code', ids: ['github', 'agentsfile', 'writeaccess']},
  {title: 'Modelle & Agenten-Extras', ids: ['models', 'profiles', 'teams', 'mcp', 'harness']},
  {title: 'Schranken & Steuerung', ids: ['gates', 'sandbox', 'priority']}
];

var NV_SETTINGS_FEATURE_HELP = {
  github: 'GitHub verbinden und Projekte von dort auschecken.',
  agentsfile: 'Die AGENTS.md eines Projekts bearbeiten.',
  writeaccess: 'Schreibrechte für jedes Projekt festlegen.',
  models: 'Modellkatalog und Modellauswahl anzeigen.',
  profiles: 'Gespeicherte Profile ansehen und übernehmen.',
  teams: 'Agenten zu Teams kombinieren und Laufzeitmodelle festlegen.',
  mcp: 'Zusätzliche MCP-Werkzeuge verwalten.',
  harness: 'Harness-Status und Auswahl anzeigen.',
  gates: 'Qualitäts-Schranken global und je Projekt setzen.',
  sandbox: 'Sandbox-Optionen für Projekte anzeigen.',
  priority: 'Arbeitspakete nach Wichtigkeit sortieren.'
};

var NV_SETTINGS_GATE_HELP = {
  repair_rounds: 'Wie oft ein Arbeitspaket nach Fehlern wiederholt wird, bevor es als beendet gilt.',
  assist_rounds: 'Nach wie vielen nachfolgenden Schritten ein menschlicher Eingriff wiederholt wird.',
  retries: 'Wie oft eine fehlgeschlagene Aktion automatisch wiederholt wird.',
  packages: 'Grenze, wie viele Arbeitspakete pro Lauf anstehen.',
  override: 'Ob der Agent bei Schrankenabbruch fragen (ask) oder abbrechen (off) darf.'
};

function settingsErrorBox() {
  return el('div', {class: 'nv-form-error', 'data-nv-form-error': '', hidden: ''});
}

function settingsError(box, message) {
  var text = String(message || '');
  box.textContent = text;
  if (text) { box.removeAttribute('hidden'); toast(bt(text)); }
  else box.setAttribute('hidden', '');
}

function nvText(value) { return String(value == null ? '' : value); }
function nvBackend(value) { return String(bt(value)); }
function nvField(label, control) {
  return el('label', {class: 'nv-field'}, el('span', {}, label), control);
}
function nvActions() { return el('div', {class: 'nv-form-actions'}); }
function nvFoot() {
  var foot = nvActions();
  Array.prototype.slice.call(arguments).forEach(function (child) {
    if (child) foot.append(child);
  });
  return foot;
}

/* Der Controller der jeweils aktiven Einstellungsansicht wird global
   vorgehalten, damit die Listener nur einmal registriert werden. */
window.addEventListener('nv:featureschange', function () {
  if (NV.settingsController) NV.settingsController.syncFeatures();
});
window.addEventListener('scroll', function () {
  if (NV.settingsController) NV.settingsController.syncScroll();
}, {passive: true});

/* Programmatische Sektionssprünge (Nav-Knopf, Anker) markieren ihr Ziel.
   Nachträglich nachladende Sektionen dürfen diese Markierung nicht
   überschreiben; erst eine echte Scroll-Bewegung hebt sie wieder auf. */
var nvNativeScrollIntoView = Element.prototype.scrollIntoView;
if (!nvNativeScrollIntoView.__nvSettingsMarker) {
  Element.prototype.scrollIntoView = function () {
    var result = nvNativeScrollIntoView.apply(this, arguments);
    if (NV.settingsController && this && this.getAttribute
        && this.hasAttribute('data-nv-ssection')) {
      NV.settingsController.pin(this.getAttribute('data-nv-ssection'));
    }
    return result;
  };
  Element.prototype.scrollIntoView.__nvSettingsMarker = true;
}

/* ------------------------------------------------------------------------- */
/* Ansicht                                                                    */
/* ------------------------------------------------------------------------- */

NV.views.settings = async function settings(context, token) {
  var main = document.getElementById('nv-main');
  var sections = {};
  var links = {};
  var loaded = {};
  var nav = el('nav', {class: 'nv-settings-nav', 'data-nv-settings-nav': '',
    'aria-label': tr('Einstellungsbereiche')});
  var content = el('div', {class: 'nv-settings-content'});

  function markSection(id) {
    Object.keys(links).forEach(function (key) {
      if (key === id) links[key].setAttribute('aria-current', 'true');
      else links[key].removeAttribute('aria-current');
    });
  }

  var pinned = null;
  var pinnedScrollY = 0;
  function pin(id) {
    pinned = id;
    pinnedScrollY = window.scrollY;
    markSection(id);
  }

  NV_SETTINGS_SECTIONS.forEach(function (entry) {
    var id = entry[0];
    var link = el('button', {class: 'nv-btn nv-ghost', type: 'button',
      'data-nv-ssection-link': id,
      on: {click: function () {
        if (document.contains(sections[id])) {
          sections[id].scrollIntoView({block: 'start'});
        } else {
          pin(id);
        }
      }}}, tr(entry[1]));
    links[id] = link;
    nav.append(link);
    var section = el('section', {class: 'nv-card', 'data-nv-ssection': id},
      el('h2', {}, tr(entry[1])),
      el('p', {class: 'nv-muted'}, tr(entry[2])));
    sections[id] = section;
    content.append(section);
  });
  markSection(NV_SETTINGS_SECTIONS[0][0]);

  main.replaceChildren(el('h2', {class: 'nv-page-title'}, tr('Einstellungen')),
    el('div', {class: 'nv-settings-layout', 'data-nv-settings-layout': ''},
      nav, content));

  /* Die globale AGENTS.md baut ihr Gerüst sofort auf; alle anderen Bereiche
     folgen nach dem zentralen Datenabruf. */
  fillGlobalAgents(sections['global-agents'], token);
  loaded['global-agents'] = true;
  fillAccess(sections.access, token);
  loaded.access = true;
  fillAppearance(sections.appearance, token);
  loaded.appearance = true;

  var agentsData = {};
  try { agentsData = await api('/api/agents') || {}; }
  catch (error) { agentsData = {}; }
  if (NV.stale(token)) return;

  var loaders = {
    'global-agents': function () { return fillGlobalAgents(sections['global-agents'], token); },
    'appearance': function () { return fillAppearance(sections.appearance, token); },
    'access': function () { fillAccess(sections.access, token); },
    'features': function () { fillFeatures(sections.features); },
    'gates': function () { return fillGates(sections.gates, token); },
    'models': function () { fillModels(sections.models, agentsData); },
    'profiles': function () { fillProfiles(sections.profiles, agentsData, token); },
    'teams': function () { return fillTeams(sections.teams, token); },
    'mcp': function () { return fillMcp(sections.mcp, token); },
    'harness': function () { return fillHarness(sections.harness, token); }
  };

  function load(id) {
    if (loaded[id] || !loaders[id] || !document.contains(sections[id])) return;
    loaded[id] = true;
    loaders[id]();
  }

  function syncFeatures() {
    /* Ein ausgeblendeter Bereich verkürzt die Seite; der Scrollstand bleibt
       erhalten, indem die Höhe des Inhalts beibehalten wird. */
    var scroll = window.scrollY;
    content.style.minHeight = '';
    var before = document.documentElement.scrollHeight;
    NV_SETTINGS_SECTIONS.forEach(function (entry) {
      var id = entry[0];
      var visible = !NV_SETTINGS_FEATURED[id] || NV.feature(id);
      sections[id].hidden = !visible;
      links[id].hidden = !visible;
      if (visible) load(id);
    });
    var gatesHost = sections.gates.querySelector('[data-nv-advanced-host]');
    if (gatesHost) {
      if (NV.feature('gates')) gatesHost.setAttribute('data-nv-advanced', 'gates');
      else gatesHost.removeAttribute('data-nv-advanced');
    }
    var after = document.documentElement.scrollHeight;
    if (after < before) {
      content.style.minHeight = (content.offsetHeight + before - after) + 'px';
    }
    window.scrollTo(0, scroll);
  }

  function syncScroll() {
    if (!document.contains(content)) return;
    if (pinned !== null) {
      if (Math.abs(window.scrollY - pinnedScrollY) <= 3) return;
      pinned = null;
    }
    var line = window.innerWidth < 1024 ? 150 : 190;
    var active = null;
    NV_SETTINGS_SECTIONS.forEach(function (entry) {
      var id = entry[0];
      if (sections[id].hidden) return;
      var box = sections[id].getBoundingClientRect();
      if (box.top <= line) active = id;
    });
    if (active) markSection(active);
  }

  NV.settingsController = {syncFeatures: syncFeatures, syncScroll: syncScroll,
    pin: pin};
  syncFeatures();
};

/* ------------------------------------------------------------------------- */
/* 1. Globale AGENTS.md                                                       */
/* ------------------------------------------------------------------------- */

/* Minimaler, sicherer Markdown-Renderer für die globale AGENTS.md-Vorschau.
   Er baut ausschließlich DOM-Knoten über el()/createTextNode; Server- und
   Nutzertext wird nie als HTML interpretiert. Abgedeckt sind Überschriften,
   Absätze, fett/kursiv, Inline-Code, Codeblöcke, Listen, Zitate und Links mit
   sicheren Schemata. */
function nvSafeHref(raw) {
  var href = String(raw == null ? '' : raw).trim();
  if (!href) return '';
  if (/^[a-z][a-z0-9+.-]*:/i.test(href)) {
    return /^(https?|mailto):/i.test(href) ? href : '';
  }
  if (/^\/\//.test(href)) return 'https:' + href;
  return href;
}

function nvInlineNodes(text) {
  var source = String(text == null ? '' : text);
  var nodes = [];
  var pattern = /`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*]+)\*|_([^_]+)_|\[([^\]]+)\]\(([^)\s]+)\)/g;
  var last = 0;
  var match;
  while ((match = pattern.exec(source))) {
    if (match.index > last) {
      nodes.push(document.createTextNode(source.slice(last, match.index)));
    }
    if (match[1] !== undefined) {
      nodes.push(el('code', {}, match[1]));
    } else if (match[2] !== undefined || match[3] !== undefined) {
      nodes.push(el('strong', {}, nvInlineNodes(
        match[2] !== undefined ? match[2] : match[3])));
    } else if (match[4] !== undefined || match[5] !== undefined) {
      nodes.push(el('em', {}, nvInlineNodes(
        match[4] !== undefined ? match[4] : match[5])));
    } else if (match[6] !== undefined) {
      var href = nvSafeHref(match[7]);
      var label = nvInlineNodes(match[6]);
      if (href) nodes.push(el('a', {href: href, rel: 'noopener noreferrer'}, label));
      else nodes.push.apply(nodes, label);
    }
    last = pattern.lastIndex;
  }
  if (last < source.length) {
    nodes.push(document.createTextNode(source.slice(last)));
  }
  return nodes;
}

function nvMarkdown(source) {
  var container = el('div', {class: 'nv-md'});
  var lines = String(source == null ? '' : source)
    .replace(/\r\n?/g, '\n').split('\n');
  var paragraph = [];
  var index = 0;

  function flushParagraph() {
    if (!paragraph.length) return;
    container.append(el('p', {}, nvInlineNodes(paragraph.join(' '))));
    paragraph.length = 0;
  }

  while (index < lines.length) {
    var line = lines[index];
    var fence = /^```\s*[\w+-]*\s*$/.exec(line);
    if (fence) {
      flushParagraph();
      index += 1;
      var code = [];
      while (index < lines.length && !/^```\s*$/.test(lines[index])) {
        code.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      container.append(el('div', {class: 'nv-md-code'},
        el('code', {}, code.join('\n'))));
      continue;
    }
    var heading = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (heading) {
      flushParagraph();
      container.append(el('h' + heading[1].length, {}, nvInlineNodes(heading[2])));
      index += 1;
      continue;
    }
    if (/^\s*$/.test(line)) {
      flushParagraph();
      index += 1;
      continue;
    }
    var bullet = /^\s*[-*+]\s+(.*)$/.exec(line);
    if (bullet) {
      flushParagraph();
      var unordered = el('ul', {});
      while (index < lines.length) {
        var item = /^\s*[-*+]\s+(.*)$/.exec(lines[index]);
        if (!item) break;
        unordered.append(el('li', {}, nvInlineNodes(item[1])));
        index += 1;
      }
      container.append(unordered);
      continue;
    }
    var ordered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (ordered) {
      flushParagraph();
      var list = el('ol', {});
      while (index < lines.length) {
        var entry = /^\s*\d+[.)]\s+(.*)$/.exec(lines[index]);
        if (!entry) break;
        list.append(el('li', {}, nvInlineNodes(entry[1])));
        index += 1;
      }
      container.append(list);
      continue;
    }
    var quote = /^\s*>\s?(.*)$/.exec(line);
    if (quote) {
      flushParagraph();
      var quoted = [];
      while (index < lines.length) {
        var quotedLine = /^\s*>\s?(.*)$/.exec(lines[index]);
        if (!quotedLine) break;
        quoted.push(quotedLine[1]);
        index += 1;
      }
      container.append(el('blockquote', {}, nvMarkdown(quoted.join('\n'))));
      continue;
    }
    paragraph.push(line.trim());
    index += 1;
  }
  flushParagraph();
  return container;
}

/* Baut die flache Sektion und hält Auswahl sowie Edit-View zusammen. Die
   Projektauswahl wird bewusst nicht gespeichert: jeder Aufbau startet mit der
   globalen AGENTS.md. */
async function fillGlobalAgents(section, token) {
  var globalView = {exists: false, digest: '', text: '', backups: []};
  var projects = [];
  var selected = '';
  var stateBox = el('div', {class: 'nv-row', 'data-nv-global-agents-state': ''});
  var projectSelect = el('select', {'data-nv-agents-project-select': '',
    'aria-label': tr('AGENTS.md auswählen')});
  var error = settingsErrorBox();
  section.append(el('small', {class: 'nv-note',
    'data-nv-global-agents-hint': ''},
    tr('Diese Regeln gelten für alle Projekte; projektbezogene AGENTS.md ergänzen sie.')),
    stateBox,
    nvField(tr('AGENTS.md auswählen'), projectSelect),
    error);

  function backupsOf(value) {
    var source = (value && value.backups) || [];
    return Array.isArray(source) ? source.map(String) : [];
  }

  function fileText(value) {
    /* Der Server liefert den vollständigen Dateiinhalt als ``text``. */
    return value && typeof value.text === 'string' ? value.text : '';
  }

  function drawProjects(keep) {
    var options = [el('option', {value: ''},
      tr('Globale AGENTS.md (alle Projekte)'))];
    projects.forEach(function (name) {
      options.push(el('option', {value: name}, name));
    });
    projectSelect.replaceChildren.apply(projectSelect, options);
    var wanted = keep && projects.indexOf(keep) >= 0 ? keep : '';
    projectSelect.value = wanted;
    selected = wanted;
  }

  function drawState() {
    var button;
    if (!selected && !globalView.exists) {
      button = el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-action': 'global-agents-create', on: {click: async function () {
          settingsError(error, '');
          try {
            var answer = await api('/api/global_agents_file', {action: 'create'});
            if (answer && answer.ok === false) {
              settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
              return;
            }
            globalView = await api('/api/global_agents_file') || {};
            drawState();
            openEditor();
            toast(nvBackend(answer.message) || tr('Vorlage angelegt'));
          } catch (failure) {
            settingsError(error, String(failure && failure.message || failure));
          }
        }}}, tr('Vorlage anlegen'));
    } else {
      button = el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-action': 'global-agents-edit',
        on: {click: function () { openEditor(); }}}, tr('Bearbeiten'));
    }
    var label = selected ? (tr('Projekt') + ': ' + selected)
      : (globalView.exists ? tr('Vorhanden') : tr('Datei fehlt'));
    stateBox.replaceChildren(el('span', {class: 'nv-muted'}, label), button);
  }

  async function openEditor() {
    var projectName = selected;
    var fileView = globalView;
    if (projectName) {
      try {
        fileView = await api('/api/agents_file?name='
          + encodeURIComponent(projectName)) || {};
      } catch (failure) {
        settingsError(error, String(failure && failure.message || failure));
        return;
      }
      if (NV.stale(token)) return;
    }
    var textarea = el('textarea', {'data-nv-agents-text': '', rows: '18'},
      fileText(fileView));
    var fileDigest = String(fileView.digest || '');
    var restoreSelect = el('select', {'data-nv-agents-backup-select': '',
      'aria-label': tr('Sicherung auswählen')});

    function showBackups(value) {
      restoreSelect.replaceChildren.apply(restoreSelect,
        backupsOf(value).map(function (name) {
          return el('option', {value: name}, name);
        }));
    }
    showBackups(fileView);

    function remember(next) {
      if (!next) return;
      fileDigest = String(next.digest || fileDigest);
      showBackups(next);
      if (!projectName) globalView = next;
    }

    var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'agents-save', on: {click: async function () {
        settingsError(error, '');
        try {
          var answer = projectName
            ? await api('/api/agents_file', {name: projectName, action: 'save',
                text: String(textarea.value || ''), digest: fileDigest})
            : await api('/api/global_agents_file', {action: 'save',
                text: String(textarea.value || ''), digest: fileDigest});
          if (answer && answer.ok === false) {
            settingsError(error, nvBackend(answer.message) || tr('Speichern fehlgeschlagen'));
            return;
          }
          remember(answer.agents_file || answer.view);
          if (answer.digest) fileDigest = String(answer.digest);
          toast(nvBackend(answer && answer.message) || tr('AGENTS.md gespeichert'));
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('Speichern'));

    var backup = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-action': 'agents-backup', on: {click: async function () {
        settingsError(error, '');
        try {
          var answer = projectName
            ? await api('/api/agents_file', {name: projectName, action: 'backup'})
            : await api('/api/global_agents_file', {action: 'backup'});
          if (answer && answer.ok === false) {
            settingsError(error, nvBackend(answer.message) || tr('Sichern fehlgeschlagen'));
            return;
          }
          remember(answer.agents_file || answer.view);
          toast(nvBackend(answer.message) || tr('AGENTS.md gesichert'));
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('Sichern'));

    var restore = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-action': 'agents-restore', on: {click: function () {
        var name = String(restoreSelect.value || '');
        if (!name) return;
        NV.confirmView({title: tr('AGENTS.md wiederherstellen'),
          message: tr('Die aktuelle Datei wird vorher gesichert. Fortfahren?'),
          danger: true,
          onConfirm: async function () {
            try {
              var answer = projectName
                ? await api('/api/agents_file', {name: projectName,
                    action: 'restore', backup: name, confirm: true})
                : await api('/api/global_agents_file', {action: 'restore',
                    name: name, confirm: true});
              if (answer && answer.ok === false) {
                settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
                return;
              }
              var fresh = answer.agents_file || answer.view
                || await api(projectName
                  ? '/api/agents_file?name=' + encodeURIComponent(projectName)
                  : '/api/global_agents_file') || {};
              remember(fresh);
              textarea.value = fileText(fresh);
              drawState();
              toast(nvBackend(answer.message) || tr('AGENTS.md wiederhergestellt'));
            } catch (failure) {
              settingsError(error, String(failure && failure.message || failure));
            }
          }});
      }}}, tr('Wiederherstellen'));

    var content = [textarea];
    if (projectName) {
      content.push(el('details', {'data-nv-agents-global-preview': ''},
        el('summary', {}, tr('Globale AGENTS.md anzeigen')),
        nvMarkdown(fileText(globalView))));
    }
    NV.editView.open({title: projectName
      ? tr('AGENTS.md von ') + projectName : tr('Globale AGENTS.md bearbeiten'),
      content: el('div', {class: 'nv-stack'}, content),
      footer: nvFoot(save, backup, restoreSelect, restore,
        el('button', {class: 'nv-btn', type: 'button',
          on: {click: function () { NV.editView.close(); }}}, tr('Abbrechen')))});
  }

  projectSelect.addEventListener('change', function () {
    selected = String(projectSelect.value || '');
    drawState();
  });

  /* Ein erneuter Aufruf von #/settings (auch dieselbe URL) kommt als
     popstate an, ohne dass der Browser neu lädt. Die Sektion beginnt dann
     wieder mit der globalen Auswahl und liest die Projektliste frisch ein. */
  function readProjects(keep) {
    return api('/api/projects').then(function (list) {
      if (NV.stale(token) || !document.contains(section)) return;
      projects = (Array.isArray(list) ? list : []).map(function (item) {
        return typeof item === 'string' ? item : (item && item.name || '');
      }).filter(Boolean);
      drawProjects(keep);
      drawState();
    }).catch(function () { /* die bisherige Liste bleibt bestehen */ });
  }

  function resetToGlobal() {
    if (!document.contains(section)) return;
    if (String(location.hash || '').indexOf('#/settings') !== 0) return;
    selected = '';
    projectSelect.value = '';
    drawState();
    api('/api/global_agents_file').then(function (fresh) {
      if (NV.stale(token) || !document.contains(section)) return;
      globalView = fresh || {exists: false};
      drawState();
    }).catch(function () { /* die globale Auswahl bleibt bestehen */ });
    readProjects('');
    /* Die Projekt-Erkennung des Servers ist kurz gecacht; ein zweiter Lauf
       nimmt gerade angelegte Projekte mit, ohne eine neue Auswahl zu
       verwerfen. */
    setTimeout(function () {
      if (document.contains(section)) readProjects(selected);
    }, 2200);
  }
  if (NV.settingsAgentsReset) {
    window.removeEventListener('popstate', NV.settingsAgentsReset);
  }
  NV.settingsAgentsReset = resetToGlobal;
  window.addEventListener('popstate', resetToGlobal);

  drawProjects();
  drawState();

  try {
    var answers = await Promise.all([
      api('/api/global_agents_file'), api('/api/projects')
    ]);
    globalView = answers[0] || {exists: false};
    projects = (Array.isArray(answers[1]) ? answers[1] : []).map(function (item) {
      return typeof item === 'string' ? item : (item && item.name || '');
    }).filter(Boolean);
  } catch (failure) {
    globalView = {exists: false};
  }
  if (NV.stale(token)) return;
  selected = '';
  drawProjects();
  drawState();
}

/* ------------------------------------------------------------------------- */
/* 2. Darstellung                                                             */
/* ------------------------------------------------------------------------- */

async function fillAppearance(section, token) {
  var themeSelect = el('select', {'data-nv-theme-select': '',
    'aria-label': tr('Darstellung')});
  [['light', 'Hell'], ['dark', 'Dunkel'], ['auto', 'System']].forEach(function (option) {
    themeSelect.append(el('option', {value: option[0]}, tr(option[1])));
  });
  themeSelect.value = NV.themePreference();
  themeSelect.addEventListener('change', function () { NV.setTheme(themeSelect.value); });
  section.append(nvField(tr('Darstellung'), themeSelect));

  var accentGrid = el('div', {class: 'nv-grid', 'data-nv-accents': ''});
  var accentButtons = [];
  var active = NV.accent();
  NV_SETTINGS_ACCENTS.forEach(function (accent) {
    var swatch = el('span', {class: 'nv-swatch', 'aria-hidden': 'true',
      style: 'display:inline-block;width:1.4rem;height:1.4rem;border-radius:0.35rem;'
        + 'background-color:' + accent.color + ';'});
    var button = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-accent': accent.id,
      'aria-pressed': String(accent.id === active),
      'aria-label': tr(accent.name),
      on: {click: function () {
        NV.setAccent(accent.id);
        accentButtons.forEach(function (other) {
          other.setAttribute('aria-pressed',
            String(other.getAttribute('data-nv-accent') === accent.id));
        });
      }}}, swatch, el('span', {}, tr(accent.name)));
    accentButtons.push(button);
    accentGrid.append(button);
  });
  section.append(el('h3', {}, tr('Akzent')), accentGrid);

  var engine = i18n();
  var langSelect = el('select', {'data-nv-language-select': '',
    'aria-label': tr('Sprache')});
  [['en', 'English'], ['de', 'Deutsch']].forEach(function (option) {
    langSelect.append(el('option', {value: option[0]}, option[1]));
  });
  langSelect.value = engine && typeof engine.current === 'function'
    ? engine.current() : 'en';
  langSelect.addEventListener('change', async function () {
    var next = langSelect.value;
    var previous = engine.current();
    if (next === previous) return;
    langSelect.disabled = true;
    try {
      var result = await api('/api/language', {language: next});
      if (!result.ok) throw new Error(errText(result, 400));
      engine.set(next);
      toast(bt(result.message) || tr('Sprache gespeichert'));
    } catch (error) {
      langSelect.value = previous;
      toast(tr('Sprache konnte nicht gespeichert werden: ')
        + String(error && error.message || error));
    } finally { langSelect.disabled = false; }
  });
  section.append(el('h3', {}, tr('Sprache')),
    el('p', {class: 'nv-muted'}, tr('ui.language.hint')),
    nvField(tr('Sprache auswählen'), langSelect));

  var currency = {currency: 'EUR', usd_rate: 1.0};
  try { currency = await api('/api/ui_settings') || currency; }
  catch (error) { /* Anzeige bleibt mit Voreinstellung bedienbar */ }
  if (NV.stale(token)) return;

  var currencySelect = el('select', {'data-nv-currency': '',
    'aria-label': tr('Währung')});
  [['EUR', 'EUR'], ['USD', 'USD']].forEach(function (option) {
    currencySelect.append(el('option', {value: option[0]}, option[1]));
  });
  currencySelect.value = currency.currency === 'USD' ? 'USD' : 'EUR';
  var rateInput = el('input', {type: 'number', min: '0.01', max: '100', step: '0.01',
    'data-nv-usd-rate': '', value: String(Number(currency.usd_rate) || 1),
    'aria-label': tr('USD je 1 EUR')});
  var rateRow = nvField(tr('USD je 1 EUR'), rateInput);
  rateRow.hidden = currencySelect.value !== 'USD';
  currencySelect.addEventListener('change', function () {
    rateRow.hidden = currencySelect.value !== 'USD';
  });
  var error = settingsErrorBox();
  var save = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'ui-settings-save', on: {click: async function () {
      settingsError(error, '');
      var rate = Number(String(rateInput.value || '').replace(',', '.'));
      if (currencySelect.value === 'USD'
          && (!isFinite(rate) || rate < 0.01 || rate > 100)) {
        settingsError(error, tr('Bitte einen gültigen Umrechnungskurs eingeben.'));
        return;
      }
      try {
        var answer = await api('/api/ui_settings', {
          currency: currencySelect.value,
          usd_rate: currencySelect.value === 'USD' ? rate : 1.0
        });
        toast(nvBackend(answer && answer.message) || tr('Währung gespeichert'));
      } catch (failure) {
        settingsError(error, String(failure && failure.message || failure));
      }
    }}}, tr('Speichern'));
  section.append(el('h3', {}, tr('Währung')),
    el('p', {class: 'nv-muted'},
      tr('Preise bleiben in Euro je 1 Mio. Tokens gespeichert und werden nur für die Anzeige umgerechnet.')),
    nvField(tr('Währung auswählen'), currencySelect), rateRow,
    nvFoot(save), error);
}

/* ------------------------------------------------------------------------- */
/* 3. Zugriff                                                                 */
/* ------------------------------------------------------------------------- */

function fillAccess(section, token) {
  var security = {port: '', bind: '', allowlist: [], password_set: false,
    restart_required: false};
  var error = settingsErrorBox();
  var portInput = el('input', {inputmode: 'numeric', 'data-nv-field': 'port',
    'aria-label': tr('Port')});
  var bindInput = el('input', {'data-nv-field': 'bind',
    'aria-label': tr('Bind-Adresse')});
  var allowInput = el('input', {'data-nv-field': 'allowlist',
    'aria-label': tr('IP-Allowlist')});
  var pending = el('p', {class: 'nv-note', 'data-nv-restart-pending': '', hidden: ''},
    tr('Ein neustartpflichtiger Wert wurde gespeichert.'));

  api('/api/security').then(function (answer) {
    if (!answer || NV.stale(token)) return;
    security = answer;
    portInput.placeholder = String(security.port || '');
    bindInput.placeholder = String(security.bind || '');
    allowInput.placeholder = (security.allowlist || []).join(', ');
    pending.hidden = !security.restart_required;
  }).catch(function () { /* Ansicht bleibt lesbar */ });

  var password = el('input', {type: 'password', 'data-nv-field': 'password',
    placeholder: tr('neues Passwort (mind. 8 Zeichen)'),
    'aria-label': tr('Neues Passwort')});
  var repeat = el('input', {type: 'password', 'data-nv-field': 'password-repeat',
    placeholder: tr('Passwort wiederholen'),
    'aria-label': tr('Passwort wiederholen')});

  var network = el('details', {class: 'nv-access-network nv-card',
    'data-nv-network-advanced': ''},
    el('summary', {}, tr('Netzwerk (erweitert)')),
    el('p', {class: 'nv-note'}, tr('Netzwerk-Hinweis')),
    nvField(tr('Port'), portInput),
    nvField(tr('Bind-Adresse'), bindInput),
    nvField(tr('IP-Allowlist'), allowInput),
    nvFoot(el('button', {class: 'nv-btn nv-secondary', type: 'button',
      'data-nv-action': 'security-save', on: {click: async function () {
        settingsError(error, '');
        var update = {action: 'save'};
        var rawPort = String(portInput.value || '').trim();
        if (rawPort) {
          if (!/^\d+$/.test(rawPort)) {
            settingsError(error, tr('Bitte eine gültige Portnummer eingeben.'));
            return;
          }
          update.port = Number(rawPort);
        }
        if (String(bindInput.value || '').trim()) {
          update.bind = String(bindInput.value).trim();
        }
        if (String(allowInput.value || '').trim()) {
          update.allowlist = String(allowInput.value).split(/[\s,]+/).filter(Boolean);
        }
        try {
          var answer = await api('/api/security', update);
          if (answer.ok) {
            portInput.value = ''; bindInput.value = ''; allowInput.value = '';
            var required = answer.security
              ? answer.security.restart_required : answer.restart_required;
            pending.hidden = !required;
            toast(bt(answer.message) || tr('Zugriffssicherheit gespeichert'));
          } else settingsError(error, bt(answer.message));
        } catch (failure) {
          settingsError(error, String(failure && failure.message || failure));
        }
      }}}, tr('Speichern'))));

  var restartFoot = nvActions();
  restartFoot.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'dashboard-restart', on: {click: function () {
      NV.confirmView({title: tr('Dashboard neu starten'),
        message: tr('Das Dashboard wird kurz unterbrochen. Laufende Agentenläufe bleiben erhalten.'),
        onConfirm: function () { restartDashboard(error); }});
    }}}, tr('Dashboard neu starten')));

  section.append(el('h3', {}, tr('Anmeldung')),
    nvField(tr('Neues Passwort'), password),
    nvField(tr('Passwort wiederholen'), repeat),
    nvFoot(
      el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-action': 'password-set', on: {click: async function () {
          settingsError(error, '');
          if (String(password.value || '') !== String(repeat.value || '')) {
            settingsError(error, tr('Passwörter stimmen nicht überein'));
            return;
          }
          try {
            var answer = await api('/api/security',
              {action: 'password', password: password.value});
            if (answer.ok) {
              password.value = ''; repeat.value = '';
              toast(bt(answer.message) || tr('Kennwort gesetzt'));
            } else settingsError(error, bt(answer.message));
          } catch (failure) {
            settingsError(error, String(failure && failure.message || failure));
          }
        }}}, tr('Passwort setzen')),
      el('button', {class: 'nv-btn', type: 'button',
        'data-nv-action': 'password-clear', on: {click: async function () {
          try {
            var answer = await api('/api/security',
              {action: 'password', clear: true});
            toast(bt(answer.message) || tr('Kennwort entfernt'));
          } catch (failure) {
            settingsError(error, String(failure && failure.message || failure));
          }
        }}}, tr('Passwort entfernen')),
      el('button', {class: 'nv-btn', type: 'button',
        'data-nv-action': 'logout',
        on: {click: function () { NV.logout(); }}}, tr('Abmelden'))),
    el('h3', {}, tr('Neustart')),
    el('p', {class: 'nv-note', 'data-nv-restart-note': ''},
      tr('Änderungen an Port, Bind-Adresse und Allowlist werden gespeichert und erst nach einem Neustart des Dashboards wirksam.')),
    pending, restartFoot, network, error);
}

async function restartDashboard(errorBox) {
  try {
    var answer = await api('/api/security', {action: 'restart'});
    if (answer && answer.ok === false) {
      settingsError(errorBox, nvBackend(answer.message) || tr('Neustart fehlgeschlagen'));
      return;
    }
    toast(nvBackend(answer && answer.message) || tr('Dashboard neu gestartet'));
    var host = answer && answer.bind && answer.bind !== '0.0.0.0'
      ? answer.bind : location.hostname;
    var origin = location.protocol + '//' + host + ':' + answer.port;
    var token = answer.token || NV.token();
    sessionStorage.setItem('nv-restarted', 'true');
    var deadline = Date.now() + 20000;
    while (Date.now() < deadline) {
      try {
        var health = await fetch(origin + '/api/health',
          {headers: {'X-Token': token}});
        if (health.ok) {
          location.href = origin + '/#t=' + encodeURIComponent(token);
          return;
        }
      } catch (wait) { /* der Server startet noch */ }
      await new Promise(function (resolve) { setTimeout(resolve, 300); });
    }
    settingsError(errorBox, tr('Der Dashboard-Neustart dauert zu lange.'));
  } catch (failure) {
    settingsError(errorBox, String(failure && failure.message || failure));
  }
}

/* ------------------------------------------------------------------------- */
/* 4. Funktionen                                                              */
/* ------------------------------------------------------------------------- */

function fillFeatures(section) {
  var groups = NV_SETTINGS_FEATURE_GROUPS.map(function (group) {
    var rows = group.ids.map(function (id) {
      var box = el('input', {type: 'checkbox', 'data-nv-feature': id,
        checked: NV.feature(id)});
      box.addEventListener('change', function () {
        NV.setFeature(id, box.checked, {source: 'settings'});
      });
      return el('label', {class: 'nv-switch-row'}, box,
        el('span', {class: 'nv-switch-text'},
          el('strong', {}, tr(id)),
          el('small', {}, tr(NV_SETTINGS_FEATURE_HELP[id] || id))));
    });
    return el('div', {class: 'nv-feature-group'},
      el('h3', {}, tr(group.title)), ...rows);
  });
  section.append(el('p', {class: 'nv-muted'},
    tr('Technische Bereiche sind standardmäßig ausgeblendet.')),
    el('div', {class: 'nv-feature-groups', 'data-nv-feature-groups': ''}, ...groups));
}

/* ------------------------------------------------------------------------- */
/* 5. Schranken                                                               */
/* ------------------------------------------------------------------------- */

function gateOriginText(origin) {
  var key = ({'Standard': 'Standard', 'global': 'Global',
    'projekt': 'Projekt', 'Umgebung': 'Umgebung'})[String(origin)]
    || String(origin || 'Standard');
  return String(tr(key));
}

async function fillGates(section, token) {
  var view = {gates: {}};
  var projects = [];
  try {
    var answers = await Promise.all([api('/api/gates'), api('/api/projects')]);
    view = answers[0] || {gates: {}};
    projects = (Array.isArray(answers[1]) ? answers[1] : []).map(function (item) {
      return typeof item === 'string' ? item : (item && item.name || '');
    }).filter(Boolean);
  } catch (error) { view = {gates: {}}; }
  if (NV.stale(token)) return;

  var select = el('select', {'data-nv-gates-project': '',
    'aria-label': tr('Projekt')});
  select.append(el('option', {value: 'global'}, tr('Global')));
  projects.forEach(function (name) {
    select.append(el('option', {value: name}, name));
  });
  select.value = 'global';

  var holder = el('div', {class: 'nv-table-wrap'});
  var error = settingsErrorBox();
  var reset = el('button', {class: 'nv-btn', type: 'button',
    'data-nv-action': 'gates-reset',
    title: tr('Gilt nur für ein ausgewähltes Projekt'),
    on: {click: function () {
      var cleared = {};
      Object.keys(view.gates || {}).forEach(function (key) { cleared[key] = ''; });
      send(cleared);
    }}}, tr('Projektabweichungen zurücksetzen'));
  var foot = nvActions();
  foot.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'gates-save', on: {click: function () { send(values()); }}},
    tr('Speichern')), reset);

  function values() {
    var result = {};
    holder.querySelectorAll('tr[data-nv-gate]').forEach(function (row) {
      var field = row.querySelector(select.value === 'global'
        ? '[data-nv-gate-value]' : '[data-nv-gate-override]');
      if (field) result[row.getAttribute('data-nv-gate')] = String(field.value || '');
    });
    return result;
  }

  function draw(data) {
    view = data || {gates: {}};
    var table = el('table', {class: 'nv-table', 'data-nv-gates-table': ''});
    if (select.value === 'global') {
      table.append(el('tr', {}, el('th', {}, tr('Schranke')),
        el('th', {}, tr('Wirkung')), el('th', {}, tr('Wert')),
        el('th', {}, tr('Herkunft'))));
    } else {
      table.append(el('tr', {}, el('th', {}, tr('Schranke')),
        el('th', {}, tr('Wirkung')), el('th', {}, tr('Globaler Wert')),
        el('th', {}, tr('Projektwert')), el('th', {}, tr('Wirksam')),
        el('th', {}, tr('Herkunft'))));
    }

    Object.keys(view.gates || {}).forEach(function (key) {
      var entry = view.gates[key] || {};
      var globalValue = nvText(entry.global == null || entry.global === ''
        ? entry.default : entry.global);
      var cells = [el('td', {}, el('b', {}, key)),
        el('td', {}, el('small', {class: 'nv-muted', 'data-nv-gate-help': ''},
          tr(NV_SETTINGS_GATE_HELP[key]
            || 'Quota für diese Schranke begrenzen — Werte nur setzen, die das Ziel wirklich schützen.')))];

      if (select.value === 'global') {
        var field = el('input', {'data-nv-gate-value': '', type: 'text',
          value: nvText(entry.value), placeholder: tr('Standard') + ': '
            + nvText(entry.default), 'aria-label': tr('Wert')});
        cells.push(el('td', {}, field));
      } else {
        var readonly = el('span', {'data-nv-gate-global': ''}, globalValue);
        var override = el('input', {'data-nv-gate-override': '', type: 'text',
          value: nvText(entry.override),
          placeholder: tr('leer = globaler Wert'), 'aria-label': tr('Projektwert')});
        var effective = el('span', {'data-nv-gate-effective': ''},
          nvText(entry.value));
        var origin = el('span', {class: 'nv-badge', 'data-nv-gate-origin': ''},
          gateOriginText(entry.origin));
        var overrideCell = el('td', {}, override);
        function syncOverrideBadge(typed) {
          var badge = overrideCell.querySelector('[data-nv-gate-override-badge]');
          if (badge) badge.remove();
          if (typed && typed !== globalValue) {
            overrideCell.append(el('span', {class: 'nv-badge',
              'data-nv-gate-override-badge': ''}, tr('Weicht ab')));
          }
        }
        override.addEventListener('input', function () {
          var typed = String(override.value || '').trim();
          effective.textContent = typed || globalValue;
          origin.textContent = gateOriginText(typed ? 'projekt'
            : (entry.global ? 'global' : 'Standard'));
          syncOverrideBadge(typed);
        });
        cells.push(el('td', {}, readonly), overrideCell,
          el('td', {}, effective),
          el('td', {}, origin));
        syncOverrideBadge(nvText(entry.override));
      }
      if (select.value === 'global') {
        cells.push(el('td', {}, el('span', {class: 'nv-badge',
          'data-nv-gate-origin': ''}, gateOriginText(entry.origin))));
      }
      table.append(el('tr', {'data-nv-gate': key}, ...cells));
    });
    holder.replaceChildren(table);
    reset.disabled = select.value === 'global';
  }

  async function send(payload) {
    settingsError(error, '');
    try {
      var answer = await api('/api/gates', {
        project: select.value === 'global' ? '' : select.value,
        values: payload
      });
      if (answer && answer.ok === false) {
        settingsError(error, nvBackend(answer.message) || tr('Aktion fehlgeschlagen'));
        return;
      }
      var fresh = await api(select.value === 'global'
        ? '/api/gates' : '/api/gates?name=' + encodeURIComponent(select.value));
      draw(fresh || answer);
      toast(nvBackend(answer && answer.message) || tr('Schranken gespeichert'));
    } catch (failure) {
      settingsError(error, String(failure && failure.message || failure));
    }
  }

  select.addEventListener('change', async function () {
    try {
      var fresh = await api(select.value === 'global'
        ? '/api/gates' : '/api/gates?name=' + encodeURIComponent(select.value));
      if (!NV.stale(token)) draw(fresh || {gates: {}});
    } catch (failure) {
      settingsError(error, String(failure && failure.message || failure));
    }
  });

  draw(view);
  /* Der Bestands-Hook data-nv-advanced wird nur bei aktivem Feature gesetzt,
     damit die Ansicht ohne Gates weiterhin frei davon bleibt. */
  var host = el('div', {class: 'nv-stack', 'data-nv-advanced-host': ''});
  if (NV.feature('gates')) host.setAttribute('data-nv-advanced', 'gates');
  host.append(el('p', {class: 'nv-muted', 'data-nv-gates-hint': ''},
    tr('Ein Projektwert überschreibt den globalen Wert; ohne Projektwert gilt der globale Wert oder der Standardwert.')),
    nvField(tr('Projekt'), select), holder, foot, error);
  section.append(host);
}

/* ------------------------------------------------------------------------- */
/* 7. Modelle                                                                 */
/* ------------------------------------------------------------------------- */

function nvMval(node) {
  if (node && typeof node === 'object') {
    return nvText(node.wert != null ? node.wert : (node.text != null ? node.text : tr('unbekannt')));
  }
  return String(tr('unbekannt'));
}

function nvMsrc(node) {
  if (!node || !node.quelle) return String(tr('unbekannt'));
  return nvText(node.quelle) + (node.datum ? ' (' + node.datum + ')' : '');
}

function nvAssert(label, node) {
  return el('div', {class: 'nv-muted'},
    el('b', {}, String(tr(label)) + ': '), nvMval(node),
    el('span', {class: 'nv-muted'}, ' — ' + nvMsrc(node)));
}

/* ES-module bridge: publish the shared script globals for other files. */
export { NV_SETTINGS_SECTIONS, NV_SETTINGS_FEATURED, NV_SETTINGS_ACCENTS, NV_SETTINGS_FEATURE_GROUPS, NV_SETTINGS_FEATURE_HELP, NV_SETTINGS_GATE_HELP, settingsErrorBox, settingsError, nvText, nvBackend, nvField, nvActions, nvFoot, nvNativeScrollIntoView, nvSafeHref, nvInlineNodes, nvMarkdown, fillGlobalAgents, fillAppearance, fillAccess, restartDashboard, fillFeatures, gateOriginText, fillGates, nvMval, nvMsrc, nvAssert };
Object.assign(window, { NV_SETTINGS_SECTIONS, NV_SETTINGS_FEATURED, NV_SETTINGS_ACCENTS, NV_SETTINGS_FEATURE_GROUPS, NV_SETTINGS_FEATURE_HELP, NV_SETTINGS_GATE_HELP, settingsErrorBox, settingsError, nvText, nvBackend, nvField, nvActions, nvFoot, nvNativeScrollIntoView, nvSafeHref, nvInlineNodes, nvMarkdown, fillGlobalAgents, fillAppearance, fillAccess, restartDashboard, fillFeatures, gateOriginText, fillGates, nvMval, nvMsrc, nvAssert });
