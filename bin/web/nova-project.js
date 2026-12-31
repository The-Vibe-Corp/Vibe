/* Nova project view entry (GH-149).
 *
 * The former 145 KB nova-project.js is split into real ES modules. This entry
 * imports them in their original order and then registers the project view and
 * its translations, after all helper definitions have executed.
 */
import './nova-project-core.js';
import './nova-project-list.js';
import './nova-project-actions.js';
import './nova-project-status.js';
import './nova-project-detail.js';
import './nova-project-verify.js';



/* ---------- Ansicht ---------- */

NV.views.project = async function project(context, token) {
  var name = String(context.name || '');
  var enc = encodeURIComponent(name);
  /* GH-295: Der Name genügt, um das Demo-Projekt zu erkennen. Der
     Schreibschutz greift damit schon, bevor die Projektdaten geladen sind. */
  var isDemo = !!(window.NV && NV.demo && NV.demo.isProject(name));
  var tabs = ['overview', 'work', 'output', 'assistant', 'settings'];
  var active = tabs.indexOf(context.tab) >= 0 ? context.tab : 'overview';
  /* Ein Laufzustands-Poll rendert dieselbe Ansicht ohne DOM-Lücke: die alte
     Ansicht bleibt stehen, bis die neue vollständig aufgebaut ist. */
  var soft = !!(context && context.soft);

  /* Held und Tab-Gerüst stehen synchron — Navigation und Titel hängen nicht
     von der Netzwerkantwort ab. */
  var pill = el('span', {class: 'nv-pill nv-run', 'data-nv-run-state': '',
    'data-state': 'stopped'}, tr(window.NV_EVAL_STATE_LABELS.stopped));
  /* Leere Pillen bleiben im DOM (die Hooks werden gezählt), sind aber bis zum
     Vorliegen eines echten Werts ausgeblendet — sonst stehen graue Striche. */
  var branch = el('span', {class: 'nv-pill nv-branch', 'data-nv-branch': '', hidden: ''}, '');
  var typeBadge = el('span', {class: 'nv-pill nv-type', 'data-nv-project-type': '', hidden: ''}, '');
  var stopButton = el('button', {class: 'nv-btn', type: 'button', hidden: '',
    'data-nv-action': 'stop', on: {click: function () {
      nvpPost(name, '/api/stop', {}, 'Gestoppt', token)
        .then(function () { if (!NV.stale(token)) NV.render(); });
    }}}, tr('Stoppen'));

  /* GH-108: Die Arbeitsaktionen ziehen in den Held um; sie brauchen die
     Ticketlisten für Kennungsvorschläge, die erst nach dem Laden gefüllt
     werden. Die Variablen stehen deshalb schon vor dem synchronen Aufbau. */
  var tickets = [];
  var feedback = [];
  /* GH-320: Der Pause-Knopf ist ein Umschalter. Der lokale Zustand merkt sich
     die zuletzt bekannte Pause-Anforderung; nach einer erfolgreichen Antwort
     wird er aus ``pause_after`` übernommen. */
  var pauseActive = false;
  var pauseButton = nvpButton(tr('Pause anfordern'), 'pause', function () {
    var action = pauseActive ? 'off' : 'request';
    nvpPost(name, '/api/pause', {action: action}, 'Pause', token)
      .then(function (result) {
        if (NV.stale(token) || !result || result.ok === false) return;
        var active = typeof result.pause_after === 'boolean'
          ? result.pause_after : !pauseActive;
        nvpSyncPauseBadge(active);
      });
  });
  pauseButton.setAttribute('aria-pressed', 'false');
  pauseButton.setAttribute('data-state', 'inactive');
  setAttrTx(pauseButton, 'title', 'Fordert eine Pause nach dem aktuellen Arbeitspaket an; die Pause greift erst beim nächsten Lauf');
  var runButton = nvpButton(tr('Arbeit starten'), 'run', function () {
    if (runButton.disabled) return;
    api('/api/run', {name: name}).then(function (result) {
      if (NV.stale(token)) return;
      var failure = result && result.ok === false ? (result.error || {}) : {};
      if (failure.code === 'sandbox_not_startable') {
        nvpOpenSandboxErrorDialog(name, token,
          String(result.message || failure.message || ''));
        return;
      }
      if (failure.code === 'vibe_agent_missing') {
        nvpOpenVibeAgentMissingDialog(
          String(result.message || failure.message || ''));
        return;
      }
      if (result && result.ok === false) {
        NV.notify(bt(result.message) || failure.message || tr('Aktion fehlgeschlagen'),
          {kind: 'error'});
        return;
      }
      toast(bt(result && result.message) || tr('Gestartet'));
      NV.render();
    }).catch(function (error) {
      if (NV.stale(token)) return;
      NV.notify(tr('Aktion fehlgeschlagen: ')
        + String(error && error.message || error), {kind: 'error'});
      NV.render();
    });
  }, 'nv-primary');
  /* Solange der Laufzustand unbekannt ist, bleibt der Knopf gesperrt: ein
     schneller Klick darf keinen zweiten Lauf starten. */
  runButton.setAttribute('data-nv-run-start', '');
  runButton.disabled = true;
  setAttrTx(runButton, 'title', 'Ein Lauf ist bereits aktiv');
  var moreActions = el('details', {class: 'nv-more-actions',
    'data-nv-more-actions': ''},
  el('summary', {class: 'nv-btn nv-secondary nv-compact nv-more-summary'},
    tr('Weitere Aktionen')),
  el('div', {class: 'nv-more-menu'},
    nvpButton(tr('Prüfen'), 'verify', function () {
      nvpPost(name, '/api/verify', {mode: 'quick'}, 'Prüfung gestartet', token)
        .then(function (result) {
          if (NV.stale(token) || !result || result.ok === false) return;
          NV.navigate('#/project/' + enc + '/output');
        });
    }),
    el('button', {class: 'nv-btn', type: 'button', 'data-nv-verify': 'full',
      on: {click: function () {
        nvpPost(name, '/api/verify', {mode: 'full'}, 'Vollprüfung gestartet', token)
          .then(function (result) {
            if (NV.stale(token) || !result || result.ok === false) return;
            NV.navigate('#/project/' + enc + '/output');
          });
      }}}, tr('Vollprüfung'))));

  var heroRow;
  var heroActions;
  var hero = el('section', {class: 'nv-card nv-hero', 'data-nv-hero': ''},
    heroRow = el('div', {class: 'nv-row'},
      el('h2', {class: 'nv-page-title', 'data-nv-project-title': ''}, name),
      pill, branch, typeBadge),
    el('p', {class: 'nv-term-hint'}, tr('Begriffshilfe: '),
      NV.termOnce('worktree')),
    /* GH-142: Die Kopf-Aktionen bleiben in einer Zeile, stehen aber nach
       Zweck gruppiert: Laufsteuerung, Prüfmenü und Anlegen. Die Wrapper
       tragen weiterhin dieselben Hooks und dieselbe Reihenfolge. */
    heroActions = el('div', {class: 'nv-row nv-hero-actions'},
      el('div', {class: 'nv-hero-action-group', 'data-nv-hero-group': 'run'},
        runButton,
        pauseButton,
        stopButton),
      el('div', {class: 'nv-hero-action-group', 'data-nv-hero-group': 'verify'},
        moreActions),
      el('div', {class: 'nv-hero-action-group', 'data-nv-hero-group': 'create'},
        nvpButton(tr('Paket anlegen'), 'new-package', function () {
          nvpOpenTicketForm(name, token, {mode: 'package', type: 'feature',
            rows: tickets});
        }, 'nv-primary'),
        nvpButton(tr('Bug melden'), 'new-bug', function () {
          nvpOpenTicketForm(name, token, {mode: 'bug', type: 'bug',
            rows: feedback});
        }),
        nvpButton(tr('Feedback geben'), 'new-feedback', function () {
          nvpOpenTicketForm(name, token, {mode: 'feedback', type: 'feedback',
            rows: feedback});
        }))));
  /* GH-294: Die Fehlerkarte des letzten Laufs sitzt im Held und bleibt dort
     auch beim Pollen sichtbar, bis der nächste Lauf einen anderen Zustand
     meldet. */
  var heroError = el('div', {class: 'nv-hero-error', 'data-nv-hero-error': ''});
  hero.append(heroError);

  /* GH-128: Der eine Issues-Sync steht in der Header-Aktionszeile und wird
     erst nach dem Laden sichtbar, wenn das Projekt den Sync per Opt-in
     aktiviert hat. Ohne das GitHub-Feature existiert der Knopf nicht. */
  var issuesSync = NV.feature('github')
    ? nvpButton(tr('Issues synchronisieren'), 'issues-sync', function () {
        nvpPost(name, '/api/github', {action: 'issues.sync'},
          'Issues synchronisieren', token).then(function (result) {
          if (NV.stale(token) || !result || result.ok === false) return;
          NV.render();
        });
      }, 'nv-primary')
    : null;
  var issuesGroup = null;
  if (issuesSync) {
    issuesSync.setAttribute('hidden', '');
    issuesGroup = el('div', {class: 'nv-hero-action-group',
      'data-nv-hero-group': 'issues', hidden: ''}, issuesSync);
    heroActions.append(issuesGroup);
  }

  /* GH-320: Badge und Knopfzustand hängen an derselben lokalen Pause. Das
     Label kommt aus dem Wörterbuch, damit ein Sprachwechsel es mitzieht. */
  function nvpSyncPauseBadge(active) {
    pauseActive = !!active;
    setTx(pauseButton, tr(pauseActive ? 'Pause aufheben' : 'Pause anfordern'));
    setAttrTx(pauseButton, 'title', pauseActive ? 'Pause aufheben'
      : 'Fordert eine Pause nach dem aktuellen Arbeitspaket an; die Pause greift erst beim nächsten Lauf');
    pauseButton.setAttribute('aria-pressed', pauseActive ? 'true' : 'false');
    pauseButton.setAttribute('data-state', pauseActive ? 'active' : 'inactive');
    var badge = hero.querySelector('[data-nv-pause-badge]');
    if (pauseActive && !badge) {
      heroRow.append(el('span', {class: 'nv-pill nv-warn', 'data-nv-pause-badge': ''},
        tr('Pause nach Paket aktiv')));
    } else if (!pauseActive && badge) {
      badge.remove();
    }
  }

  /* GH-294: Der Laufstatus nennt seine Fehlerklasse. Die Karte erklärt sie
     und führt mit einer Aktion in den passenden Schritt. */
  function nvpSyncHeroError(status) {
    var cls = String((status && status.error_class) || '');
    if (!cls || typeof NV.errorCard !== 'function' || !NV.ERROR_HELP[cls]) {
      heroError.replaceChildren();
      heroError.hidden = true;
      return;
    }
    var note = String((status && status.note) || '');
    var tail = String((status && status.log_tail) || '');
    heroError.hidden = false;
    heroError.replaceChildren(NV.errorCard(cls, {
      name: name,
      vars: NV.errorVars(cls, {error_detail: (status && status.error_detail) || ''}),
      raw: tail || note, original: note, note: note
    }));
  }

  var tabBar = el('div', {class: 'nv-tabs', role: 'tablist'});
  var panels = {};
  tabs.forEach(function (tab) {
    var selected = tab === active;
    tabBar.append(el('button', {class: 'nv-tab', type: 'button', role: 'tab',
      'data-nv-ptab': tab, 'aria-selected': selected ? 'true' : 'false',
      'aria-controls': 'nv-panel-' + tab,
      on: {click: function () {
        NV.navigate('#/project/' + enc + '/' + tab);
      }}}, tr(tab === 'overview' ? 'Überblick' : tab === 'work' ? 'Arbeit'
      : tab === 'output' ? 'Ausgabe' : tab === 'assistant' ? 'Beschreibung'
        : 'Projekt-Einstellungen')));
    var panel = el('section', {class: 'nv-card nv-ppanel', role: 'tabpanel',
      id: 'nv-panel-' + tab, 'data-nv-ppanel': tab});
    // Erst nach dem Laden aufdecken: so ist ein sichtbares Panel immer auch
    // bereits mit seinen echten Inhalten gefüllt (kein Leerzustand-Rennen).
    panel.setAttribute('hidden', '');
    panels[tab] = panel;
  });
  /* Lade-Platzhalter liegt außerhalb der Panels: so füllt er sofort die Fläche
     unter den Tabs, ohne das Versprechen zu brechen, dass ein sichtbares Panel
     auch schon seine echten Inhalte trägt. */
  var loading = el('div', {class: 'nv-loading', 'aria-hidden': 'true'},
    el('div', {class: 'nv-skeleton'}),
    el('div', {class: 'nv-skeleton nv-skeleton-short'}),
    el('div', {class: 'nv-skeleton'}));
  var demoMain = document.getElementById('nv-main');
  if (!soft) {
    demoMain.replaceChildren(hero, tabBar, loading,
      panels.overview, panels.work, panels.output, panels.assistant, panels.settings);
    /* GH-295: Held und Prüfmenü stehen synchron; die Sperre gilt deshalb
       sofort und nicht erst nach der Netzwerkantwort. */
    if (isDemo && window.NV && NV.demo) NV.demo.lock(demoMain);
  }

  /* Feature-Bereiche stehen mit ihren Hook-Karten sofort im DOM (auch bevor
     die API-Antworten da sind); nach dem Laden ersetzen die echten Karten
     diese Platzhalter. So bleibt die Struktur unabhängig von der Latenz. */
  var placeholders = [];
  function placeholder(node, parent) {
    parent.append(node);
    placeholders.push(node);
  }
  if (NV.feature('agentsfile')) placeholder(nvpAgentsFileSection(name, token, {}), panels.settings);
  placeholder(nvpBasicsSection(name, token, {}), panels.settings);
  placeholder(nvpSandboxSection(name, token, {}), panels.settings);
  placeholder(nvpTeamSection(name, token, {}), panels.settings);
  if (NV.feature('github')) placeholder(nvpGithubSection(name, token, {}), panels.settings);
  if (NV.feature('writeaccess')) placeholder(nvpRightsSection(name, token, {}), panels.settings);
  placeholder(nvpSessionLimitSection(name, token, {}), panels.settings);

  var view = {};
  try {
    /* GH-294: Der Laufzustand ist klein und unabhängig von den übrigen
       Ansichtsdaten. Die Fehlerkarte erscheint deshalb schon, sobald diese
       eine Antwort vorliegt, statt auf den langsamsten Detailaufruf zu warten. */
    var runStateRequest = api('/api/run-state?name=' + enc);
    runStateRequest.then(function (status) {
      if (NV.stale(token)) return;
      view.run = status || {};
      nvpSyncHeroError(view.run);
    }, function () { /* Der gemeinsame Aufruf unten meldet den Fehler. */ });
    var requests = [
      api('/api/project?name=' + enc),
      runStateRequest,
      api('/api/project-agents?name=' + enc),
      /* GH-226: Teamwahl und effektive Modelle des Projekts. */
      api('/api/project-team?name=' + enc),
      api('/api/guide?name=' + enc),
      api('/api/autonomous?name=' + enc),
      api('/api/sessions?name=' + enc),
      /* GH-56: Die Board-Reihenfolge hängt an der gespeicherten
         Priorisierung; deshalb wird sie unabhängig vom optionalen
         Priorisierungs-Feature immer geladen. */
      api('/api/priority?name=' + enc)
    ];
    if (NV.feature('agentsfile')) requests.push(api('/api/agents_file?name=' + enc));
    requests.push(api('/api/global_agents_file'));
    var results = await Promise.all(requests);
    if (NV.stale(token)) return;
    view.data = results[0] || {};
    view.run = results[1] || {};
    view.agents = results[2] || {};
    view.project_team = results[3] || {};
    view.guide = results[4] || {};
    view.autonomous = results[5] || {};
    view.sessions = results[6] || {};
    var cursor = 7;
    view.priority = results[cursor++] || {};
    if (NV.feature('agentsfile')) view.agents_file = results[cursor++];
    view.global_agents = results[cursor++];
  } catch (error) {
    if (NV.stale(token)) return;
    loading.remove();
    panels.overview.append(el('p', {class: 'nv-form-error', 'data-nv-form-error': ''},
      tr('Daten konnten nicht geladen werden: ') + String(error && error.message || error)));
    panels[active].removeAttribute('hidden');
    /* Im Soft-Fehlerfall bleibt das bisherige DOM samt Demo-Banner stehen;
       erst ein erfolgreicher Aufbau ersetzt es vollständig. */
    return;
  }

  loading.remove();
  /* GH-295: Banner und Sperren entstehen aus dem Projektnamen; die
     API-Antwort (``demo``) ist dafür nicht nötig, damit die Erklärung auch
     bei einem Ladefehler steht. */
  var demoBanner = null;
  if (isDemo) {
    demoBanner = NV.demo.banner(name, token);
    if (demoBanner && !soft) demoMain.insertBefore(demoBanner, demoMain.firstChild);
  } else if (window.NV && NV.demo && !soft) {
    NV.demo.release(demoMain);
  }
  var data = view.data;
  var running = !!(view.run && view.run.running) || !!data.running;
  var runState = running ? 'running' : String((view.run && view.run.state)
    || (data.run && data.run.state) || '');
  var runErrorClass = String((view.run && view.run.error_class)
    || (data.run && data.run.error_class) || '');
  if (!window.NV_EVAL_STATE_LABELS[runState]) {
    runState = 'stopped';
  }
  var runActive = running || runState === 'running' || runState === 'starting';
  pill.setAttribute('data-state', runActive ? 'running' : 'stopped');
  pill.textContent = String(tr(window.NV.runStateLabel(runState, runErrorClass)
    || window.NV_EVAL_STATE_LABELS.stopped));
  stopButton.hidden = !running;
  if (issuesSync) {
    var syncVisible = !!(data.github && data.github.issues_enabled);
    issuesSync.hidden = !syncVisible;
    if (issuesGroup) issuesGroup.hidden = !syncVisible;
  }
  var branchValue = String(data.branch || '').trim();
  if (branchValue && branchValue !== '-') {
    branch.textContent = branchValue;
    branch.removeAttribute('hidden');
  }
  var typeValue = String(data.type || '').trim();
  if (typeValue) {
    typeBadge.textContent = typeValue;
    typeBadge.removeAttribute('hidden');
  }
  nvpSyncPauseBadge(!!data.pause_after);
  runButton.disabled = running;
  setAttrTx(runButton, 'title', running
    ? 'Ein Lauf ist bereits aktiv' : 'Startet einen neuen Lauf am Projekt');
  var sessionsBusy = nvpSessionsBusy(view.sessions);
  nvpSyncHeroError(view.run);
  nvpStartRunPoll(name, token, pill, stopButton, runButton, sessionsBusy,
    nvpSyncHeroError);

  /* ---- Überblick: Autonom-Karte, Kacheln, Zustand, Sitzungen ---- */
  tickets = data.tickets || [];
  feedback = data.feedback || [];
  var allItems = tickets.concat(feedback.map(function (row) {
    return Object.assign({}, row, {__feedback: true});
  }));
  var doneTotal = nvpDoneCount(allItems);

  panels.overview.append(nvpAutonomousCard(name, token, view.autonomous));

  var tiles = el('div', {class: 'nv-tiles'});
  [
    ['open', nvpCount(allItems, 'offen'), tr('Offene Pakete'),
      tr('Bereite Arbeitspakete, Bugs und Feedback, die noch nicht begonnen wurden (ohne Entwürfe)')],
    ['progress', nvpCount(allItems, 'In Progress'), tr('In Progress'),
      tr('Arbeitspakete, Bugs und Feedback, an denen gerade gearbeitet wird')],
    ['blocked', nvpCount(allItems, 'BLOCKIERT'), tr('Blockiert'),
      tr('Arbeitspakete, Bugs und Feedback mit einer offenen Hürde')],
    ['waiting', nvpCount(allItems, 'WARTET AUF MERGE'), tr('Wartet auf Merge'),
      tr('Arbeitspakete, Bugs und Feedback, deren Merge noch aussteht')],
    ['done', nvpCount(allItems, 'erledigt'), tr('Erledigt'),
      tr('Erledigte Arbeitspakete, Bugs und Feedback mit Nachweis')],
    ['draft', nvpCount(allItems, 'Draft'), tr('Entwurf'),
      tr('Noch nicht freigegebene Arbeitspakete, Bugs und Feedback')]
  ].forEach(function (tile) {
    tiles.append(el('div', {class: 'nv-card nv-tile', 'data-nv-tile': tile[0],
      title: tile[3]},
      el('div', {class: 'nv-tile-num'}, String(tile[1])),
      el('div', {class: 'nv-tile-label'}, tile[2])));
  });
  panels.overview.append(tiles);

  /* Letztes Arbeitspaket aus der effektiven Reihenfolge: der letzte Eintrag
     aus ``order``+``standard`` mit Status „offen“; ohne solchen der letzte
     nicht erledigte Eintrag. Erledigte bleiben ausgeschlossen. */
  var priorityView = view.priority || {};
  var priorityEntries = [].concat(priorityView.order || [],
    priorityView.standard || []);
  var lastEntry = null;
  priorityEntries.forEach(function (entry) {
    if (!entry || !String(entry.id || '')) return;
    if (String(entry.status || '') === 'offen') lastEntry = entry;
  });
  if (!lastEntry) {
    priorityEntries.forEach(function (entry) {
      if (!entry || !String(entry.id || '')) return;
      if (String(entry.status || '') !== 'erledigt') lastEntry = entry;
    });
  }
  var lastId = String(lastEntry && lastEntry.id || '');
  /* Ein neu angelegter Eintrag (z. B. ein frischer Entwurf-Bug) trägt den
     jüngsten Zeitstempel und soll nach dem Anlegen sofort als letzter
     erscheinen, auch wenn die Auswahl oben offene Einträge bevorzugt.
     Bei gleichem Stand bleibt die Reihenfolge aus ``order``/``standard``. */
  var newestId = '';
  var newestTime = -Infinity;
  var newestTies = 0;
  var priorityIds = {};
  priorityEntries.forEach(function (entry) {
    var pid = String(entry && entry.id || '');
    if (pid) priorityIds[pid] = true;
  });
  allItems.forEach(function (item) {
    if (!item || nvpIsDone(item)) return;
    var itemId = String(item.id || '');
    if (!itemId) return;
    var stamp = Date.parse(String(item.updated || item.created || ''));
    if (isNaN(stamp)) return;
    if (stamp > newestTime) {
      newestTime = stamp;
      newestId = itemId;
      newestTies = 1;
    } else if (stamp === newestTime) {
      newestTies += 1;
    }
  });
  if (newestId && newestTies === 1 && priorityIds[newestId]) {
    lastId = newestId;
  }
  var lastRow = lastId ? allItems.filter(function (item) {
    return String(item && item.id || '') === lastId;
  })[0] : null;
  var lastMeta = lastEntry && String(lastEntry.id || '') === lastId
    ? lastEntry : null;
  var lastTitle = String((lastMeta && lastMeta.title)
    || (lastRow && lastRow.title) || lastId);
  var lastStatus = String((lastMeta && (lastMeta.status || lastMeta.state))
    || (lastRow && (lastRow.state || lastRow.status)) || '');
  var lastLabel = '';
  if (lastId) {
    var closedPending = Array.isArray(priorityView.closed_pending)
      ? priorityView.closed_pending.map(String) : [];
    var queueIds = (priorityView.queue || []).map(function (entry) {
      return String(typeof entry === 'string' ? entry : entry && entry.id || '');
    });
    if (closedPending.indexOf(lastId) >= 0 && lastStatus !== 'erledigt') {
      lastLabel = tr('Geschlossen');
    } else if (lastStatus === 'offen') {
      lastLabel = queueIds.indexOf(lastId) >= 0
        ? tr('Bereit') : tr('Abhängigkeitsblockiert');
    } else {
      lastLabel = nvpStateLabel(lastStatus);
    }
  }
  var lastText = lastId
    ? lastId + ' · ' + lastTitle + ' · ' + lastLabel
    : tr('Kein offenes Arbeitspaket');
  /* GH-272: Die fehlende Paketprüfung ist von hier aus erreichbar; der
     Knopf wechselt in die Einstellungen zum Verifikationsbereich. */
  var verifyInfo = data.verify_scripts || {};
  var verifyRow = el('div', {}, el('strong', {},
    NV.termOnce('verification', 'Prüfung'), ': '),
    String(verifyInfo.warning === false ? tr('Verfügbar') : tr('Nicht konfiguriert')));
  if (verifyInfo.warning !== false) {
    verifyRow.append(' ', el('button', {class: 'nv-btn nv-compact', type: 'button',
      'data-nv-action': 'verify-goto',
      on: {click: nvpVerifyGoto}}, tr('Prüfbefehle einrichten')));
  }
  /* GH-461: Commit-Felder strukturiert anzeigen; nur die Nachricht wird
     auf höchstens 60 sichtbare Zeichen gekürzt, Hash und relative Zeit
     bleiben vollständig. Die volle Nachricht steht im title. */
  function nvpTruncateCommitMessage(message, maxLength) {
    var text = String(message == null ? '' : message).trim();
    var limit = maxLength > 0 ? maxLength : 60;
    var chars = Array.from(text);
    if (chars.length <= limit) return text;
    var cut = chars.slice(0, Math.max(1, limit - 1)).join('');
    var lastSpace = cut.lastIndexOf(' ');
    if (lastSpace > 0) {
      var wordCut = cut.slice(0, lastSpace).replace(/\s+$/, '');
      if (wordCut) cut = wordCut;
    }
    cut = cut.replace(/\s+$/, '');
    return cut + '…';
  }
  var commitPayload = data.last_commit;
  var commitCode;
  if (commitPayload !== undefined && commitPayload !== null) {
    if (typeof commitPayload === 'object' && !Array.isArray(commitPayload)) {
      var commitHash = String(commitPayload.hash || '').trim();
      var commitMessage = String(commitPayload.message || '').trim();
      var commitRelative = String(commitPayload.relative || '').trim();
      if (!commitHash && !commitMessage && !commitRelative) {
        commitCode = el('code', {}, tr('Kein Commit vorhanden'));
      } else {
        var shownMessage = nvpTruncateCommitMessage(commitMessage, 60);
        var commitLine = [commitHash, shownMessage].filter(Boolean).join(' ');
        if (commitRelative) {
          commitLine = commitLine
            ? commitLine + ' (' + commitRelative + ')'
            : '(' + commitRelative + ')';
        }
        commitCode = el('code', commitMessage ? {title: commitMessage} : {},
          commitLine);
      }
    } else {
      commitCode = el('code', {}, tr('Kein Commit vorhanden'));
    }
  } else {
    commitCode = el('code', {},
      String(bt(data.last) || tr('Kein Commit vorhanden')));
  }
  panels.overview.append(el('section', {class: 'nv-card nv-kv', 'data-nv-state-card': ''},
    el('h3', {}, tr('Zustand')),
    el('div', {}, el('strong', {}, tr('Letztes Arbeitspaket') + ': '), lastText),
    el('div', {}, el('strong', {}, tr('Letzter Commit') + ': '), commitCode),
    verifyRow));

  var sessionBox = el('section', {class: 'nv-card nv-sessions-card'},
    el('h3', {}, tr('Sitzungen')),
    el('div', {'data-nv-sessions': ''}));
  var sessionList = sessionBox.querySelector('[data-nv-sessions]');

  function nvpPackageTitle(packageId) {
    var related = allItems.filter(function (item) {
      return String(item && item.id || '') === packageId;
    })[0];
    return String(related && related.title || '');
  }

  /* Eine Sitzungszeile bleibt kompakt: Agent, Zustand und relative Zeit
     tragen die Orientierung, die technische ID steht nachrangig und
     gekürzt darunter. Der Tooltip nennt die vollständige Session. */
  function nvpSessionLine(row) {
    var session = String(row.session || row.id || row.name || '');
    var sessionState = String(row.effective_state || row.state || '');
    var sessionLabel = window.NV.runStateLabel(sessionState, row.error_class)
      || String(row.effective_state_label || row.state_label || row.state
        || tr('unbekannt'));
    var resumeMode = String(row.resume_mode || '');
    var resumeUnavailable = resumeMode === 'unavailable'
      || !!view.sessions && view.sessions.resume_supported === false;
    var targetLabel = window.NV && NV.resumeTargetText
      ? NV.resumeTargetText(row.target_package) : '';
    var resumeLabel = resumeUnavailable ? tr('Fortsetzen')
      : resumeMode === 'resume' ? tr('Sitzung fortsetzen')
      : resumeMode === 'new' ? tr('Nächstes Paket starten')
      : tr('Fortsetzen');
    var resume = nvpButton(resumeLabel, 'session-resume', function () {
      if (resume.disabled) return;
      NV.resumeDialog({
        name: name,
        session: session,
        onConfirm: function (instruction) {
          var body = {action: 'continue', session: session};
          if (instruction) body.instruction = instruction;
          nvpPost(name, '/api/sessions', body, 'Sitzung fortgesetzt', token);
        }
      });
    }, 'nv-compact');
    if (resumeUnavailable) {
      resume.disabled = true;
      resume.setAttribute('title', tr('Fortsetzen ist mit dem gewählten Harness nicht möglich (z. B. Pi im Print-Modus).'));
    } else if (resumeMode === 'none') {
      resume.disabled = true;
      resume.setAttribute('title', tr('Kein offenes Arbeitspaket zum Fortsetzen'));
    } else if (resumeMode === 'resume') {
      resume.setAttribute('title', tr('Sitzung fortsetzen')
        + (targetLabel ? ' · ' + targetLabel : '')
        + ' · ' + tr('Sitzung') + ': ' + session);
    } else if (resumeMode === 'new') {
      resume.setAttribute('title', tr('Nächstes Paket starten')
        + (targetLabel ? ' · ' + targetLabel : '')
        + ' · ' + tr('Neue Sitzung'));
    } else {
      resume.setAttribute('title', tr('Setzt diese Sitzung fort'));
    }
    return el('div', {class: 'nv-row nv-session-row',
      style: 'display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr) '
        + 'minmax(0,1fr) auto;gap:var(--nv-space-2, 8px);'
        + 'align-items:center;width:100%;'},
      el('span', {class: 'nv-muted', style: 'min-width:0;'},
        String(row.agent || '-')),
      el('span', {class: 'nv-pill nv-session-state'}, tr(sessionLabel)),
      el('span', {class: 'nv-muted'}, nvpRelativeTime(row.last_seen)),
      el('span', {style: 'text-align:right;white-space:nowrap;'}, resume),
      el('code', {class: 'nv-session-id', title: session,
        style: 'grid-column:1/-1;font-size:.75rem;color:var(--nv-muted);'},
      nvpShortId(session, 12)));
  }

  /* GH-99: Sitzungen erscheinen im Kontext ihres Arbeitspakets. Zuerst
     entstehen Gruppen aus dem ``packages``-Feld mit der dauerhaft
     gespeicherten Zuordnung; danach werden die verbleibenden flachen Zeilen
     nach ``package_id`` in passende Gruppen einsortiert. Sitzungen ohne
     Zuordnung erscheinen in einer eigenen Gruppe „Ohne Arbeitspaket“. */
  var sessionGroups = [];
  var sessionPayload = view.sessions || {};
  var flatRows = sessionPayload.sessions || sessionPayload.entries || [];
  var flatById = {};
  flatRows.forEach(function (row) {
    var session = String(row && (row.session || row.id || row.name) || '');
    if (session && !flatById[session]) flatById[session] = row;
  });
  /* Das Backend darf in ``packages.sessions`` entweder vollständige Zeilen
     oder nur die Session-IDs liefern; beides wird auf eine Zeile abgebildet. */
  function nvpSessionRow(entry) {
    if (typeof entry === 'string') return flatById[entry] || {session: entry};
    return entry || {};
  }
  function nvpSessionId(row) {
    return String(row && (row.session || row.id || row.name) || '');
  }
  var seenSessions = {};
  if (Array.isArray(sessionPayload.packages) && sessionPayload.packages.length) {
    sessionPayload.packages.forEach(function (pkg) {
      var packageId = String(pkg && pkg.id || '');
      var packageRows = (pkg && pkg.sessions) || [];
      if (!packageId || !packageRows.length) return;
      var rows = packageRows.map(nvpSessionRow);
      rows.forEach(function (row) {
        var session = nvpSessionId(row);
        if (session) seenSessions[session] = true;
      });
      sessionGroups.push({
        package_id: packageId,
        title: String(pkg.title || '') || nvpPackageTitle(packageId),
        rows: rows
      });
    });
  }
  var byPackage = {};
  sessionGroups.forEach(function (group) {
    if (group.package_id && !byPackage[group.package_id]) {
      byPackage[group.package_id] = group;
    }
  });
  var unassignedGroup = null;
  flatRows.forEach(function (row) {
    var session = nvpSessionId(row);
    if (session && seenSessions[session]) return;
    if (session) seenSessions[session] = true;
    var packageId = String(row && row.package_id || '');
    var group;
    if (!packageId) {
      if (!unassignedGroup) {
        unassignedGroup = {
          package_id: '',
          unassigned: true,
          title: '',
          rows: []
        };
        sessionGroups.push(unassignedGroup);
      }
      group = unassignedGroup;
    } else {
      group = byPackage[packageId];
      if (!group) {
        group = {
          package_id: packageId,
          title: nvpPackageTitle(packageId),
          rows: []
        };
        byPackage[packageId] = group;
        sessionGroups.push(group);
      }
    }
    group.rows.push(row);
  });

  var hasSessionRows = sessionGroups.some(function (group) {
    return (group.rows || []).length > 0;
  });
  if (!hasSessionRows && !flatRows.length) {
    sessionList.append(el('p', {class: 'nv-muted'}, tr('Keine Sitzungen vorhanden')));
  }
  sessionGroups.forEach(function (group) {
    var packageText = group.unassigned
      ? tr('Ohne Arbeitspaket')
      : group.package_id + (group.title ? ' · ' + group.title : '');
    var groupRows = el('div', {class: 'nv-session-rows'});
    group.rows.forEach(function (row) { groupRows.append(nvpSessionLine(row)); });
    sessionList.append(el('div', {class: 'nv-session-group',
      'data-nv-session-group': group.unassigned ? 'unassigned' : group.package_id},
      el('div', {class: 'nv-session-group-head'},
        el('span', {'data-nv-session-attach': ''}, packageText)),
      groupRows));
  });
  panels.overview.append(sessionBox);

  /* ---- Arbeit: Filter (Schnellfilter über Suche) → Priorisierung → Board ---- */
  var hideDoneButton = el('button', {class: 'nv-btn nv-secondary nv-compact',
    type: 'button', 'data-nv-work-hide-done': '', 'aria-pressed': 'true'},
  tr('Erledigte anzeigen') + ' (' + String(doneTotal) + ')');
  var searchInput = el('input', {type: 'search', 'data-nv-work-search': '',
    placeholder: tr('Arbeitspakete suchen'),
    'aria-label': tr('Arbeitspakete suchen')});
  var kindChips = el('div', {class: 'nv-row', 'data-nv-work-kinds': ''});
  [['all', tr('Alle')], ['package', tr('Pakete')], ['bug', tr('Bugs')],
    ['feedback', tr('Feedback')]].forEach(function (def) {
      kindChips.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
        type: 'button', 'data-nv-work-kind': def[0],
        'aria-pressed': def[0] === 'all' ? 'true' : 'false'}, def[1]));
    });
  /* GH-56: Zustands-Chips decken alle Board-Zustände ab und sind mit Board
     und mobiler Liste identisch verdrahtet. */
  var stateChips = el('div', {class: 'nv-row nv-work-states',
    'data-nv-work-states': ''});
  [['draft', tr('Entwurf')], ['ready', tr('Bereit')],
    ['running', tr('In Progress')]]
    .forEach(function (def) {
      stateChips.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
        type: 'button', 'data-nv-work-state': def[0],
        'aria-pressed': 'false'}, def[1]));
    });
  /* GH-108: Schnellfilter stehen als eigene Zeile über der Suche; der
     Erledigt-Schalter sitzt direkt rechts neben dem Suchfeld. */
  var chipRow = el('div', {class: 'nv-row nv-work-chips'}, kindChips, stateChips);
  var searchRow = el('div', {class: 'nv-row nv-work-search-row'},
    NV.search({input: searchInput, placeholder: tr('Arbeitspakete suchen')}),
    hideDoneButton);
  panels.work.append(NV.filterBar(chipRow, searchRow));

  var workView = nvpWorkView(name, token, view, allItems);
  panels.work.append(workView);
  var surface = workView.querySelector('[data-nv-board], [data-nv-work-list]');

  var backToTop = el('button', {class: 'nv-btn nv-back-to-top', type: 'button',
    'data-nv-back-to-top': '', hidden: '', title: tr('Zurück zum Listenanfang')},
  '↑ ' + tr('Nach oben'));
  backToTop.style.cssText = 'position:fixed;right:24px;bottom:24px;z-index:60;';
  function nvpSyncBackToTop() {
    if (!document.contains(backToTop) || !document.contains(workView)) {
      window.removeEventListener('scroll', nvpSyncBackToTop);
      return;
    }
    var depth = Math.max(window.scrollY || 0,
      document.documentElement.scrollTop || 0);
    if (depth >= 600) backToTop.removeAttribute('hidden');
    else backToTop.setAttribute('hidden', '');
  }
  backToTop.addEventListener('click', function () {
    var top = workView.getBoundingClientRect().top
      + (window.scrollY || 0) - 16;
    window.scrollTo({top: Math.max(0, top), behavior: 'smooth'});
  });
  panels.work.append(backToTop);
  window.addEventListener('scroll', nvpSyncBackToTop, {passive: true});
  nvpWireWorkFilters(panels.work, hideDoneButton, doneTotal, surface);

  /* ---- Output: nur Container, Inhalt kommt aus B2 ---- */
  if (window.NV && NV.output && typeof NV.output.render === 'function') {
    try { NV.output.render(name, panels.output); }
    catch (e) {
      panels.output.append(el('p', {class: 'nv-muted'}, tr('Ausgabe nicht verfügbar')));
    }
  } else {
    panels.output.append(el('p', {class: 'nv-muted'},
      tr('Ausgabe wird gerade aufgebaut …')));
  }

  /* ---- Beschreibung ---- */
  panels.assistant.append(nvpAssistantPanel(name, token, view.guide));

  /* ---- Einstellungen: AGENTS.md → Basics → Sandbox → Team → GitHub →
     Schreibzugriff → Session-Limit → Fehlerbehebung (nur Android). ---- */
  placeholders.forEach(function (node) { node.remove(); });
  if (NV.feature('agentsfile')) {
    panels.settings.append(nvpAgentsFileSection(name, token, view));
  }
  panels.settings.append(nvpBasicsSection(name, token, data));
  panels.settings.append(nvpVerifySection(name, token, data.verify_scripts));
  panels.settings.append(nvpSandboxSection(name, token, data.sandbox));
  panels.settings.append(nvpTeamSection(name, token, view.project_team));
  if (NV.feature('github')) panels.settings.append(nvpGithubSection(name, token, data.github));
  if (NV.feature('writeaccess')) panels.settings.append(nvpRightsSection(name, token, data));
  panels.settings.append(nvpSessionLimitSection(name, token, view.sessions));
  var troubleshooting = nvpTroubleshootingSection(name, token, data);
  if (troubleshooting) panels.settings.append(troubleshooting);

  if (!NV.stale(token)) panels[active].removeAttribute('hidden');
  if (soft) {
    demoMain.replaceChildren(hero, tabBar, panels.overview, panels.work,
      panels.output, panels.assistant, panels.settings);
    if (demoBanner) demoMain.insertBefore(demoBanner, demoMain.firstChild);
    if (!isDemo && window.NV && NV.demo) NV.demo.release(demoMain);
  }
  nvpSetResumeBusy(running || sessionsBusy);
  nvpSyncBackToTop();
  /* GH-295: Nach dem Aufbau aller Panels sperren. So sind auch die erst
     später erzeugten Aktionsknöpfe (Boardkarten, Prüfmenü) erfasst. */
  if (isDemo && window.NV && NV.demo) NV.demo.lock(demoMain);
  NV.refreshBell();
};

/* F34 WP5: neue Texte dieser Ansicht (Schlüssel = deutscher Quelltext). */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      "Fordert eine Pause nach dem aktuellen Arbeitspaket an; die Pause greift erst beim nächsten Lauf": "Requests a pause after the current package; it takes effect on the next run",
      "Geschlossen": "Closed",
      "gerade eben": "just now",
      "vor {{n}} Min.": "{{n}} min ago",
      "vor {{n}} Std.": "{{n}} h ago",
      "vor {{n}} Tagen": "{{n}} days ago",
      "Paket": "Package",
      "Für diesen Eintrag liegt kein Nachweis vor.": "No proof is available for this entry.",
      "ohne Nachweis": "no proof",
      "Keine Beschreibung vorhanden.": "No description available.",
      "Abgeschlossene Einträge bleiben als Nachweis erhalten": "Completed entries are kept as evidence",
      "Abgeschlossen": "Completed",
      "Zustand wird vom Läufer gesetzt": "Status is set by the runner",
      "Paket abgeschlossen": "Package completed",
      "Keine offenen Einträge": "No open entries",
      "inaktiv": "inactive",
      "Projektziel": "Project goal",
      "Schritt": "Step",
      "von": "of",
      "Schrittübersicht": "Step overview",
      "Zu Schritt {{n}}": "Go to step {{n}}",
      "Ja, Typ ändern": "Yes, change type",
      "Projekttyp gespeichert": "Project type saved",
      "Den Projekttyp wirklich auf {{type}} ändern? ": "Really change the project type to {{type}}? ",
      "Sitzungslimit für dieses Projekt": "Session limit for this project",
      "Bitte ein Limit zwischen 1 und 100 angeben.": "Please enter a limit between 1 and 100.",
      "Sitzungslimit gespeichert": "Session limit saved",
      "gilt nur für dieses Projekt": "applies to this project only",
      "Fehlerbehebung": "Troubleshooting",
      "nur nötig, wenn etwas nicht funktioniert": "only needed when something does not work",
      "Auto-Merge aktivieren (Läufer mergt freigegebene Merge-Requests selbst)": "Enable auto-merge (runner merges approved merge requests itself)",
      "Verknüpft": "Linked",
      "Nicht verknüpft": "Not linked",
      "Token hinterlegt": "Token stored",
      "Kein Token": "No token",
      "GitHub-Zugang eingerichtet.": "GitHub access configured.",
      "Quell-Branch wählen": "Select source branch",
      "Ziel-Branch wählen": "Select target branch",
      "Der aktuelle Branch {{source}} wird nach {{target}} übernommen.": "The current branch {{source}} is transferred to {{target}}.",
      "Verbindung": "Connection",
      "Status: ": "Status: ",
      "Aktueller Branch: ": "Current branch: ",
      "Synchronisieren": "Synchronize",
      "Der einheitliche Sync synchronisiert beidseitig: zieht offene Issues samt Text, pusht neue Tickets, schließt gelöschte Tickets best effort auf GitHub und setzt erledigte Tickets über geschlossene Issues zurück. Ready-Label → offen/lauffähig, ohne Label → Entwurf.": "The unified sync synchronizes both ways: pulls open issues including their text, pushes new tickets, best-effort closes deleted tickets on GitHub, and marks tickets done via closed issues. Ready label → open/runnable, no label → draft.",
      "Zustand setzen": "Set state",
      "Die Sandbox grenzt die Arbeit des Agenten ein: ": "The sandbox confines the agent's work: ",
      "Sandbox nicht startbar": "Sandbox cannot start",
      "Sandbox für dieses Projekt deaktivieren": "Disable sandbox for this project",
      "Sandbox ausgeschaltet": "Sandbox disabled",
      "Vibe-Agent fehlt": "Vibe agent missing",
      "Agentenverwaltung öffnen": "Open agent management",
      "Erlaubt: Lesen im Projekt und Schreiben in freigegebenen Verzeichnissen.": "Allowed: reading in the project and writing in permitted directories.",
      "Verboten: Zugriffe außerhalb des Projekts und ungewollte Netzwerkzugriffe.": "Forbidden: access outside the project and unintended network access.",
      "Schreibverzeichnisse: {{dirs}}": "Write directories: {{dirs}}",
      "Werkzeuge: {{tools}}": "Tools: {{tools}}",
      "Sicherung": "Backup",
      "Gesichert": "Backed up",
      "Sicherung auswählen": "Select backup",
      "Keine Sicherungen vorhanden": "No backups available",
      "Sicherung „{{name}}“ wiederherstellen? ": "Restore backup '{{name}}'? ",
      "AGENTS.md bearbeiten": "Edit AGENTS.md",
      "Pakete, die noch nicht begonnen wurden": "Packages that have not been started",
      "Pakete, an denen gerade gearbeitet wird": "Packages currently in progress",
      "Pakete mit einer offenen Hürde": "Packages with an open blocker",
      "Fertige Pakete, deren Merge noch aussteht": "Finished packages whose merge is still pending",
      "Abgeschlossene Pakete mit Nachweis": "Completed packages with proof",
      "Noch nicht freigegebene Pakete": "Packages not yet approved",
      "Bereite Arbeitspakete, Bugs und Feedback, die noch nicht begonnen wurden (ohne Entwürfe)": "Ready work packages, bugs and feedback that have not been started yet (excluding drafts)",
      "Arbeitspakete, Bugs und Feedback, an denen gerade gearbeitet wird": "Work packages, bugs and feedback currently in progress",
      "Arbeitspakete, Bugs und Feedback mit einer offenen Hürde": "Work packages, bugs and feedback with an open blocker",
      "Arbeitspakete, Bugs und Feedback, deren Merge noch aussteht": "Work packages, bugs and feedback whose merge is still pending",
      "Erledigte Arbeitspakete, Bugs und Feedback mit Nachweis": "Completed work packages, bugs and feedback with proof",
      "Noch nicht freigegebene Arbeitspakete, Bugs und Feedback": "Work packages, bugs and feedback not yet approved",
      "Kein offenes Arbeitspaket": "No open work package",
      "Letztes Arbeitspaket": "Last work package",
      "Ohne Paket": "Without package",
      "Setzt diese Sitzung fort": "Resumes this session",
      "Alle": "All",
      "Bugs": "Bugs",
      "Zurück zum Listenanfang": "Back to the start of the list",
      "Details": "Details",
      "Schließen": "Close",
      "Bereit zum Merge": "Ready for Merge",
      "Sitzung fortsetzen": "Resume session",
      "Nächstes Paket starten": "Start next package",
      "Kein offenes Arbeitspaket zum Fortsetzen": "No open work package to resume",
      "Fortsetzen ist mit dem gewählten Harness nicht möglich (z. B. Pi im Print-Modus).": "Continuing is not possible with the selected harness (e.g. Pi in print mode).",
      "Neue Sitzung": "New session",
      "Keine Sitzung zum Fortsetzen": "No session to resume",
      "Reihenfolge gespeichert": "Order saved",
      "Statuswechsel fehlgeschlagen": "Status change failed",
      "Schließen fehlgeschlagen": "Close failed",
      "Ticket geschlossen": "Ticket closed",
      "Ticket {{id}} wirklich schließen?": "Really close ticket {{id}}?",
      "Keine Tickets in dieser Spalte": "No tickets in this column",
      "Allgemeines Projekt ohne besondere Werkzeuge.": "General project without special tools.",
      "Android-Projekt mit Emulator und Gradle-Werkzeugen.": "Android project with emulator and Gradle tools.",
      "Docker-Projekt mit Container- und Compose-Werkzeugen.": "Docker project with container and Compose tools.",
      "Web-Projekt mit HTML-, JavaScript- und Node-Werkzeugen.": "Web project with HTML, JavaScript and Node tools.",
      "Rebuild-Projekt mit Analyse-, Reverse-Engineering- und Parity-Werkzeugen.": "Rebuild project with analysis, reverse-engineering and parity tools.",
      "Projekttyp {{type}} (ohne eigene Vorlage).": "Project type {{type}} (no dedicated template).",
      "Swift-Projekt für Apple-Plattformen.": "Swift project for Apple platforms.",
      "Python-Projekt mit virtueller Umgebung.": "Python project with a virtual environment.",
      "Node- und TypeScript-Projekt mit npm-Werkzeugen.": "Node and TypeScript project with npm tools.",
      "Rust-Projekt mit Cargo-Werkzeugen.": "Rust project with Cargo tools.",
      "Go-Projekt mit den Go-Werkzeugen.": "Go project with the Go tools.",
      /* GH-67: Aktionen tragen keine Statuswörter im sichtbaren Text. */
      "Freigeben": "Release",
      "Gibt das Ticket für die Umsetzung frei": "Releases the ticket for implementation",
      "Zurück in Planung": "Back to planning",
      "Zieht das Ticket zurück in die Planung": "Moves the ticket back to planning",
      "Ticket Type": "Ticket Type",
      "Tickettyp": "Ticket type",
      "{{n}} priorisiertes Ticket": "{{n}} prioritized ticket",
      "{{n}} priorisierte Tickets": "{{n}} prioritized tickets",
      "Ticket abschließen": "Close ticket",
      "Schließt das Ticket dauerhaft und setzt es auf erledigt": "Permanently closes the ticket and marks it done",
      "Bereit zur Implementierung": "Ready for implementation",
      "In Umsetzung": "In progress",
      "Projekt-Einstellungen": "Project settings",
      "Projekt-AGENTS.md speichern": "Save project AGENTS.md",
      "Session-Grenze speichern": "Save session limit",
      "Paket speichern": "Save package"
    },
    de: {
      "Fordert eine Pause nach dem aktuellen Arbeitspaket an; die Pause greift erst beim nächsten Lauf": "Fordert eine Pause nach dem aktuellen Arbeitspaket an; die Pause greift erst beim nächsten Lauf",
      "Geschlossen": "Geschlossen",
      "gerade eben": "gerade eben",
      "vor {{n}} Min.": "vor {{n}} Min.",
      "vor {{n}} Std.": "vor {{n}} Std.",
      "vor {{n}} Tagen": "vor {{n}} Tagen",
      "Paket": "Paket",
      "Für diesen Eintrag liegt kein Nachweis vor.": "Für diesen Eintrag liegt kein Nachweis vor.",
      "ohne Nachweis": "ohne Nachweis",
      "Keine Beschreibung vorhanden.": "Keine Beschreibung vorhanden.",
      "Abgeschlossene Einträge bleiben als Nachweis erhalten": "Abgeschlossene Einträge bleiben als Nachweis erhalten",
      "Abgeschlossen": "Abgeschlossen",
      "Zustand wird vom Läufer gesetzt": "Zustand wird vom Läufer gesetzt",
      "Paket abgeschlossen": "Paket abgeschlossen",
      "Keine offenen Einträge": "Keine offenen Einträge",
      "inaktiv": "inaktiv",
      "Projektziel": "Projektziel",
      "Schritt": "Schritt",
      "von": "von",
      "Schrittübersicht": "Schrittübersicht",
      "Zu Schritt {{n}}": "Zu Schritt {{n}}",
      "Ja, Typ ändern": "Ja, Typ ändern",
      "Projekttyp gespeichert": "Projekttyp gespeichert",
      "Den Projekttyp wirklich auf {{type}} ändern? ": "Den Projekttyp wirklich auf {{type}} ändern? ",
      "Sitzungslimit für dieses Projekt": "Sitzungslimit für dieses Projekt",
      "Bitte ein Limit zwischen 1 und 100 angeben.": "Bitte ein Limit zwischen 1 und 100 angeben.",
      "Sitzungslimit gespeichert": "Sitzungslimit gespeichert",
      "gilt nur für dieses Projekt": "gilt nur für dieses Projekt",
      "Fehlerbehebung": "Fehlerbehebung",
      "nur nötig, wenn etwas nicht funktioniert": "nur nötig, wenn etwas nicht funktioniert",
      "Auto-Merge aktivieren (Läufer mergt freigegebene Merge-Requests selbst)": "Auto-Merge aktivieren (Läufer mergt freigegebene Merge-Requests selbst)",
      "Verknüpft": "Verknüpft",
      "Nicht verknüpft": "Nicht verknüpft",
      "Token hinterlegt": "Token hinterlegt",
      "Kein Token": "Kein Token",
      "GitHub-Zugang eingerichtet.": "GitHub-Zugang eingerichtet.",
      "Quell-Branch wählen": "Quell-Branch wählen",
      "Ziel-Branch wählen": "Ziel-Branch wählen",
      "Der aktuelle Branch {{source}} wird nach {{target}} übernommen.": "Der aktuelle Branch {{source}} wird nach {{target}} übernommen.",
      "Verbindung": "Verbindung",
      "Status: ": "Status: ",
      "Aktueller Branch: ": "Aktueller Branch: ",
      "Synchronisieren": "Synchronisieren",
      "Der einheitliche Sync synchronisiert beidseitig: zieht offene Issues samt Text, pusht neue Tickets, schließt gelöschte Tickets best effort auf GitHub und setzt erledigte Tickets über geschlossene Issues zurück. Ready-Label → offen/lauffähig, ohne Label → Entwurf.": "Der einheitliche Sync synchronisiert beidseitig: zieht offene Issues samt Text, pusht neue Tickets, schließt gelöschte Tickets best effort auf GitHub und setzt erledigte Tickets über geschlossene Issues zurück. Ready-Label → offen/lauffähig, ohne Label → Entwurf.",
      "Zustand setzen": "Zustand setzen",
      "Die Sandbox grenzt die Arbeit des Agenten ein: ": "Die Sandbox grenzt die Arbeit des Agenten ein: ",
      "Sandbox nicht startbar": "Sandbox nicht startbar",
      "Sandbox für dieses Projekt deaktivieren": "Sandbox für dieses Projekt deaktivieren",
      "Sandbox ausgeschaltet": "Sandbox ausgeschaltet",
      "Vibe-Agent fehlt": "Vibe-Agent fehlt",
      "Agentenverwaltung öffnen": "Agentenverwaltung öffnen",
      "Erlaubt: Lesen im Projekt und Schreiben in freigegebenen Verzeichnissen.": "Erlaubt: Lesen im Projekt und Schreiben in freigegebenen Verzeichnissen.",
      "Verboten: Zugriffe außerhalb des Projekts und ungewollte Netzwerkzugriffe.": "Verboten: Zugriffe außerhalb des Projekts und ungewollte Netzwerkzugriffe.",
      "Schreibverzeichnisse: {{dirs}}": "Schreibverzeichnisse: {{dirs}}",
      "Werkzeuge: {{tools}}": "Werkzeuge: {{tools}}",
      "Sicherung": "Sicherung",
      "Gesichert": "Gesichert",
      "Sicherung auswählen": "Sicherung auswählen",
      "Keine Sicherungen vorhanden": "Keine Sicherungen vorhanden",
      "Sicherung „{{name}}“ wiederherstellen? ": "Sicherung „{{name}}“ wiederherstellen? ",
      "AGENTS.md bearbeiten": "AGENTS.md bearbeiten",
      "Pakete, die noch nicht begonnen wurden": "Pakete, die noch nicht begonnen wurden",
      "Pakete, an denen gerade gearbeitet wird": "Pakete, an denen gerade gearbeitet wird",
      "Pakete mit einer offenen Hürde": "Pakete mit einer offenen Hürde",
      "Fertige Pakete, deren Merge noch aussteht": "Fertige Pakete, deren Merge noch aussteht",
      "Abgeschlossene Pakete mit Nachweis": "Abgeschlossene Pakete mit Nachweis",
      "Noch nicht freigegebene Pakete": "Noch nicht freigegebene Pakete",
      "Bereite Arbeitspakete, Bugs und Feedback, die noch nicht begonnen wurden (ohne Entwürfe)": "Bereite Arbeitspakete, Bugs und Feedback, die noch nicht begonnen wurden (ohne Entwürfe)",
      "Arbeitspakete, Bugs und Feedback, an denen gerade gearbeitet wird": "Arbeitspakete, Bugs und Feedback, an denen gerade gearbeitet wird",
      "Arbeitspakete, Bugs und Feedback mit einer offenen Hürde": "Arbeitspakete, Bugs und Feedback mit einer offenen Hürde",
      "Arbeitspakete, Bugs und Feedback, deren Merge noch aussteht": "Arbeitspakete, Bugs und Feedback, deren Merge noch aussteht",
      "Erledigte Arbeitspakete, Bugs und Feedback mit Nachweis": "Erledigte Arbeitspakete, Bugs und Feedback mit Nachweis",
      "Noch nicht freigegebene Arbeitspakete, Bugs und Feedback": "Noch nicht freigegebene Arbeitspakete, Bugs und Feedback",
      "Kein offenes Arbeitspaket": "Kein offenes Arbeitspaket",
      "Letztes Arbeitspaket": "Letztes Arbeitspaket",
      "Ohne Paket": "Ohne Paket",
      "Setzt diese Sitzung fort": "Setzt diese Sitzung fort",
      "Alle": "Alle",
      "Bugs": "Bugs",
      "Zurück zum Listenanfang": "Zurück zum Listenanfang",
      "Details": "Details",
      "Schließen": "Schließen",
      "Bereit zum Merge": "Bereit zum Merge",
      "Sitzung fortsetzen": "Sitzung fortsetzen",
      "Nächstes Paket starten": "Nächstes Paket starten",
      "Kein offenes Arbeitspaket zum Fortsetzen": "Kein offenes Arbeitspaket zum Fortsetzen",
      "Fortsetzen ist mit dem gewählten Harness nicht möglich (z. B. Pi im Print-Modus).": "Fortsetzen ist mit dem gewählten Harness nicht möglich (z. B. Pi im Print-Modus).",
      "Neue Sitzung": "Neue Sitzung",
      "Keine Sitzung zum Fortsetzen": "Keine Sitzung zum Fortsetzen",
      "Reihenfolge gespeichert": "Reihenfolge gespeichert",
      "Statuswechsel fehlgeschlagen": "Statuswechsel fehlgeschlagen",
      "Schließen fehlgeschlagen": "Schließen fehlgeschlagen",
      "Ticket geschlossen": "Ticket geschlossen",
      "Ticket {{id}} wirklich schließen?": "Ticket {{id}} wirklich schließen?",
      "Keine Tickets in dieser Spalte": "Keine Tickets in dieser Spalte",
      "Allgemeines Projekt ohne besondere Werkzeuge.": "Allgemeines Projekt ohne besondere Werkzeuge.",
      "Android-Projekt mit Emulator und Gradle-Werkzeugen.": "Android-Projekt mit Emulator und Gradle-Werkzeugen.",
      "Docker-Projekt mit Container- und Compose-Werkzeugen.": "Docker-Projekt mit Container- und Compose-Werkzeugen.",
      "Web-Projekt mit HTML-, JavaScript- und Node-Werkzeugen.": "Web-Projekt mit HTML-, JavaScript- und Node-Werkzeugen.",
      "Rebuild-Projekt mit Analyse-, Reverse-Engineering- und Parity-Werkzeugen.": "Rebuild-Projekt mit Analyse-, Reverse-Engineering- und Parity-Werkzeugen.",
      "Projekttyp {{type}} (ohne eigene Vorlage).": "Projekttyp {{type}} (ohne eigene Vorlage).",
      "Swift-Projekt für Apple-Plattformen.": "Swift-Projekt für Apple-Plattformen.",
      "Python-Projekt mit virtueller Umgebung.": "Python-Projekt mit virtueller Umgebung.",
      "Node- und TypeScript-Projekt mit npm-Werkzeugen.": "Node- und TypeScript-Projekt mit npm-Werkzeugen.",
      "Rust-Projekt mit Cargo-Werkzeugen.": "Rust-Projekt mit Cargo-Werkzeugen.",
      "Go-Projekt mit den Go-Werkzeugen.": "Go-Projekt mit den Go-Werkzeugen.",
      /* GH-67 */
      "Freigeben": "Freigeben",
      "Gibt das Ticket für die Umsetzung frei": "Gibt das Ticket für die Umsetzung frei",
      "Zurück in Planung": "Zurück in Planung",
      "Zieht das Ticket zurück in die Planung": "Zieht das Ticket zurück in die Planung",
      "Ticket Type": "Ticket-Typ",
      "Tickettyp": "Tickettyp",
      "{{n}} priorisiertes Ticket": "{{n}} priorisiertes Ticket",
      "{{n}} priorisierte Tickets": "{{n}} priorisierte Tickets",
      "Ticket abschließen": "Ticket abschließen",
      "Schließt das Ticket dauerhaft und setzt es auf erledigt": "Schließt das Ticket dauerhaft und setzt es auf erledigt",
      "Bereit zur Implementierung": "Bereit zur Implementierung",
      "In Umsetzung": "In Umsetzung",
      "Projekt-Einstellungen": "Projekt-Einstellungen",
      "Projekt-AGENTS.md speichern": "Projekt-AGENTS.md speichern",
      "Session-Grenze speichern": "Session-Grenze speichern",
      "Paket speichern": "Paket speichern"
    }
  });
}
