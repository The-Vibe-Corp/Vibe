/* Nova project list — ticket cards, work columns and card ordering helpers. */


/* ---------- Arbeit: Board, Liste, Kontext-Panel, Editor ---------- */

/* GH-257: Teamauswahl je Arbeitspaket. Die Namen stammen aus der
   Projektteam-Ansicht; das Projektteam ist immer eine gültige Option. */
function nvpTeamNames(info) {
  var names = [], seen = {};
  ((info && info.teams) || []).forEach(function (team) {
    var value = String(team && team.name || '');
    if (value && !seen[value]) { seen[value] = true; names.push(value); }
  });
  var fallback = String((info && (info.team || info.default_team)) || '');
  if (fallback && !seen[fallback]) { seen[fallback] = true; names.unshift(fallback); }
  return names;
}

function nvpTicketTeamValue(info, row) {
  var id = String(row && row.id || '');
  var current = String(row && row.team || '');
  if (!current) {
    ((info && info.tickets) || []).some(function (ticket) {
      if (String(ticket && ticket.id || '') !== id) return false;
      current = String(ticket.team || '');
      return true;
    });
  }
  if (!current) {
    current = String((info && (info.team || info.default_team)) || 'default');
  }
  return current;
}

function nvpSaveTicketTeam(name, token, row, id, value) {
  return api('/api/ticket', {action: 'team', name: name, id: id, team: value})
    .then(function (result) {
      if (NV.stale(token)) return;
      if (!result || result.ok === false) {
        NV.notify(bt(result && result.message) || tr('Speichern fehlgeschlagen'),
          {kind: 'error'});
        return;
      }
      row.team = value;
      toast(bt(result.message) || tr('Team gespeichert'));
    })
    .catch(function (error) {
      if (NV.stale(token)) return;
      NV.notify(tr('Speichern fehlgeschlagen: ')
        + String(error && error.message || error), {kind: 'error'});
    });
}

function nvpTicketTeamDropdown(name, token, row, info) {
  var id = String(row.id || '');
  var names = nvpTeamNames(info);
  var current = nvpTicketTeamValue(info, row);
  if (current && names.indexOf(current) < 0) names.unshift(current);
  var wrapper = el('div', {class: 'nv-ticket-team',
    'data-nv-ticket-team': '', 'data-nv-field': 'ticket-team',
    'data-nv-value': current, draggable: 'false'});
  var combo = NV.combobox(names, current, {
    field: 'ticket-team',
    placeholder: tr('Team suchen …'),
    onchange: function (value) {
      wrapper.setAttribute('data-nv-value', String(value));
      nvpSaveTicketTeam(name, token, row, id, value);
    }
  });
  wrapper.append(combo);
  /* Klick und Ziehen auf dem Dropdown dürfen weder die Detailseitenleiste
     öffnen noch das Board-DnD der Karte starten. */
  ['click', 'mousedown'].forEach(function (type) {
    wrapper.addEventListener(type, function (event) { event.stopPropagation(); });
  });
  return wrapper;
}

/* GH-275: Ein Projekt ist GitHub-verknüpft, wenn das Feature aktiv ist und
   ``view.data.github`` eine Verbindung mit Repository meldet. */
function nvpGithubRepo(view) {
  if (typeof NV === 'undefined' || typeof NV.feature !== 'function'
      || !NV.feature('github')) return '';
  var github = (view && view.data && view.data.github) || {};
  var enabled = github.enabled === true || github.enabled === 'true';
  var repo = String(github.repo || '').trim();
  if (!enabled || !repo) return '';
  var host = String(github.host || '').trim() || 'github.com';
  var scheme = String(github.scheme || '').trim() || 'https';
  return {repo: repo, host: host, scheme: scheme};
}

/* GH-275: Issue-Nummer einer Zeile: ``row.github`` als ganze Zahl oder eine
   Kennung der Form ``GH-<n>``. Andere Identifier bleiben ohne Link. */
function nvpGithubIssueNumber(row) {
  var value = row && row.github;
  if (typeof value === 'number' && isFinite(value)
      && Math.floor(value) === value) return value;
  if (typeof value === 'string' && /^\d+$/.test(value.trim())) {
    return parseInt(value.trim(), 10);
  }
  var match = /^GH-(\d+)$/.exec(String(row && row.id || ''));
  return match ? parseInt(match[1], 10) : null;
}

function nvpGithubIssueLink(row, target) {
  var repo = typeof target === 'string' ? target : String((target && target.repo) || '');
  if (!repo) return null;
  var number = nvpGithubIssueNumber(row);
  if (number == null) return null;
  var host = String((target && target.host) || '').trim() || 'github.com';
  var scheme = String((target && target.scheme) || '').trim() || 'https';
  var anchor = el('a', {class: 'nv-ticket-gh', 'data-nv-ticket-gh': '',
    href: scheme + '://' + host + '/' + repo + '/issues/' + number,
    target: '_blank', rel: 'noopener noreferrer'}, '↗');
  /* GH-275: Label über den i18n-Schlüssel mit Platzhalter setzen, damit die
     Übersetzungsbox (Key + Variablen) beim Sprachwechsel erhalten bleibt. */
  setAttrTxVars(anchor, 'aria-label', 'GitHub-Issue öffnen #{{number}}',
    {number: number});
  setAttrTxVars(anchor, 'title', 'GitHub-Issue öffnen #{{number}}',
    {number: number});
  /* Der Link gehört zur Karte, darf aber nicht die Detailseitenleiste öffnen. */
  anchor.addEventListener('click', function (event) {
    event.stopPropagation();
  });
  return anchor;
}

/* Eine Karte für Board und mobile Liste. Titel zuerst, Status-Badge nur bei
   Bedarf, danach die Aktionen. Die Karte trägt den Rohzustand als
   data-nv-state, damit Filter und Spaltenzuordnung eindeutig sind. */
function nvpTicketCard(name, token, row, rank, sessions, rows, sessionBusy,
    teamInfo, githubRepo, allRows) {
  var id = String(row.id || '');
  var kind = nvpRowKind(row);
  var raw = nvpRawState(row);
  var title = String(row.title || id);
  var description = String(row.description || '');
  var session = String((sessions || {})[id] || '');
  var card = el('article', {
    class: 'nv-card nv-ticket',
    'data-nv-kind': kind,
    'data-nv-state': raw,
    'data-nv-ticket': id,
    'data-nv-search-text': (id + ' ' + title + ' ' + description).toLowerCase(),
    title: title,
    style: 'border-left: 4px solid ' + nvpKindColor(kind) + '; cursor: pointer;'
  });
  if (row.__feedback) card.setAttribute('data-nv-feedback-item', id);
  if (session) card.setAttribute('data-nv-session', session);

  var actions = el('div', {class: 'nv-row nv-ticket-actions'});
  actions.addEventListener('click', function (event) { event.stopPropagation(); });
  actions.append(el('button', {class: 'nv-btn nv-secondary nv-compact',
    type: 'button', 'data-nv-action': 'ticket-details', on: {click: function () {
      nvpOpenTicketDetail(name, token, row, kind);
    }}}, tr('Details')));

  if (raw === 'in-progress' || raw === 'blocked' || raw === 'waiting-merge') {
    var resumeButton = el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-action': 'ticket-resume',
      title: session ? tr('Sitzung fortsetzen') : tr('Keine Sitzung zum Fortsetzen'),
      on: {click: function () {
        if (resumeButton.disabled) return;
        nvpResumeTicket(name, token, session);
      }}},
    tr('Fortsetzen'));
    /* GH-108: In Progress ist gesperrt, solange eine Sitzung dieses Projekts
       läuft; der Handler prüft zusätzlich, damit kein Doppelstart entsteht. */
    if (raw === 'in-progress' && sessionBusy) {
      resumeButton.disabled = true;
      setAttrTx(resumeButton, 'title', 'Eine Sitzung läuft bereits');
    }
    actions.append(resumeButton);
  }
  if (raw === 'draft') {
    actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-action': 'ticket-ready',
      title: tr('Gibt das Ticket für die Umsetzung frei'),
      on: {click: function () { nvpMoveTicketState(name, token, card, 'open'); }}},
    tr('Freigeben')));
  }
  if (raw === 'open') {
    actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-action': 'ticket-draft',
      title: tr('Zieht das Ticket zurück in die Planung'),
      on: {click: function () { nvpMoveTicketState(name, token, card, 'draft'); }}},
    tr('Zurück in Planung')));
  }
  /* GH-108: In Progress darf wieder nach Entwurf oder Bereit; beide Ziele
     stehen als eigene Knöpfe an der Karte. */
  if (raw === 'in-progress') {
    actions.append(nvpStateToggle(name, token, card, 'open', tr('Freigeben'),
      tr('Gibt das Ticket für die Umsetzung frei')));
    actions.append(nvpStateToggle(name, token, card, 'draft',
      tr('Zurück in Planung'), tr('Zieht das Ticket zurück in die Planung')));
  }
  /* Tastaturalternative zur vertikalen DnD-Reihenfolge. GH-133/GH-160:
     Läufer und Entwürfe sind von der Priorisierung ausgenommen und erhalten
     keine Pfeilknöpfe; Entwürfe bleiben dennoch per DnD umsortierbar. */
  if (raw !== 'draft' && raw !== 'in-progress') {
    actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-action': 'priority-up', 'aria-label': tr('Nach oben'),
      on: {click: function () { nvpReorderCard(name, token, card, -1); }}}, '↑'));
    actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-action': 'priority-down', 'aria-label': tr('Nach unten'),
      on: {click: function () { nvpReorderCard(name, token, card, 1); }}}, '↓'));
  }
  if (raw === 'done') {
    actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
      type: 'button', 'data-nv-action': 'ticket-copy', on: {click: function () {
        nvpOpenTicketForm(name, token, {
          mode: kind === 'bug' ? 'bug'
            : kind === 'feedback' ? 'feedback' : 'package',
          title: title, description: description, rows: rows,
          dependencies: row.dependencies || []
        });
      }}}, tr('Kopieren')));
  }

  var idSpan = el('span', {class: 'nv-ticket-id'}, id);
  var ghLink = nvpGithubIssueLink(row, githubRepo);
  if (ghLink) { idSpan.append(' ', ghLink); }
  var children = [
    el('div', {class: 'nv-ticket-head'},
      nvpKindBadge(kind),
      idSpan,
      rank ? el('span', {'data-nv-prio-badge': ''}, 'P' + String(rank)) : null,
      nvpStateBadge(row),
      raw === 'in-progress' ? nvpRunningBadge() : null,
      nvpBlockedBadge(row)),
    el('div', {class: 'nv-ticket-title'}, title),
    nvpDependencyList(row, allRows || rows)
  ];
  /* GH-257: Nur echte Arbeitspakete in Entwurf/Bereit erhalten die
     Teamauswahl; der Projektstandard ist die Vorauswahl. */
  var teamAvailable = !!(teamInfo && (teamInfo.per_workpackage === true)
    && nvpTeamNames(teamInfo).length
    && nvpRowKind(row) === 'package'
    && (raw === 'draft' || raw === 'open'));
  if (teamAvailable) {
    children.push(nvpTicketTeamDropdown(name, token, row, teamInfo));
  }
  children.push(actions);
  card.append.apply(card, children);
  card.addEventListener('click', function () {
    nvpOpenTicketDetail(name, token, row, kind);
  });
  return card;
}

/* Board mit drei Spalten (Entwurf, Bereit, In Umsetzung). Karten liegen genau
   einmal im DOM; die Spaltenzuordnung kommt aus dem Rohzustand. Erledigte
   Tickets liefert der Aufrufer nicht mehr an das Board (GH-82). */
function nvpWorkBoard(name, token, items, ranks, sessions, sessionBusy, teamInfo,
    githubRepo, allRows) {
  var columns = [
    ['draft', tr('Entwurf')],
    ['ready', tr('Bereit zur Implementierung')],
    ['running', tr('In Umsetzung')]
  ];
  var board = el('div', {class: 'nv-work-board', 'data-nv-board': ''});
  var boxes = {};
  columns.forEach(function (def) {
    var cards = el('div', {'data-nv-col-cards': ''});
    var count = el('span', {class: 'nv-pill', 'data-nv-col-count': ''}, '0');
    var empty = el('div', {class: 'nv-empty', 'data-nv-col-empty': ''},
      tr('Keine Tickets in dieser Spalte'));
    board.append(el('article', {class: 'nv-board-col', 'data-nv-col': def[0]},
      el('div', {'data-nv-col-head': ''},
        el('h3', {class: 'nv-col-title'}, def[1]), count),
      cards, empty));
    boxes[def[0]] = cards;
  });
  items.forEach(function (row) {
    var card = nvpTicketCard(name, token, row, ranks[String(row.id || '')],
      sessions, items, sessionBusy, teamInfo, githubRepo, allRows);
    /* GH-160: Draft- und Bereit-Karten sind Ziehquellen; Läufer bleiben
       unbeweglich. */
    if (nvpIsMovableRow(row)) card.setAttribute('draggable', 'true');
    boxes[nvpColOfState(nvpRawState(row))].append(card);
  });
  nvpWireBoardDnD(board, name, token);
  nvpRefreshColumns(board);
  return board;
}

/* Mobile Liste mit denselben Karten; Touch-Ziele kommen aus dem CSS. */
function nvpWorkList(name, token, items, ranks, sessions, sessionBusy, teamInfo,
    githubRepo, allRows) {
  var list = el('div', {class: 'nv-work-list', 'data-nv-work-list': ''});
  items.forEach(function (row) {
    list.append(nvpTicketCard(name, token, row,
      ranks[String(row.id || '')], sessions, items, sessionBusy, teamInfo,
      githubRepo, allRows));
  });
  if (!items.length) {
    list.append(el('p', {class: 'nv-muted'}, tr('Keine Einträge')));
  }
  return list;
}

/* GH-82: Erledigte Tickets stehen in einem eigenen responsiven Raster
   unterhalb des Boards bzw. der mobilen Liste. Die Karten bleiben dieselben
   data-*-Hooks, sind aber nicht ziehbar. */
function nvpWorkDoneGrid(name, token, items, ranks, sessions, rows, sessionBusy,
    teamInfo, githubRepo) {
  var cards = el('div', {class: 'nv-work-done-cards',
    'data-nv-work-done-cards': ''});
  items.forEach(function (row) {
    cards.append(nvpTicketCard(name, token, row,
      ranks[String(row.id || '')], sessions, rows, sessionBusy, teamInfo,
      githubRepo));
  });
  return el('section', {class: 'nv-work-done', 'data-nv-work-done-grid': ''},
    el('h3', {class: 'nv-done-title'}, tr('Abgeschlossen')), cards);
}

function nvpIsDoneRow(row) {
  return nvpRawState(row) === 'done';
}

/* Arbeitsfläche: Priorisierung zuerst, darunter Board (Desktop) oder Liste
   (Mobile) und danach das Raster der erledigten Tickets. Es wird genau eine
   der beiden Varianten gebaut, damit kein verborgenes Board im DOM
   zurückbleibt. */
function nvpWorkView(name, token, view, items) {
  var priorityView = (view && view.priority) || {};
  var ranks = nvpRankMap(priorityView.order || []);
  var sessions = nvpSessionMap(view);
  var sessionBusy = nvpSessionsBusy(view && view.sessions);
  var ordered = nvpOrderedItems(view, items);
  var doneItems = ordered.filter(nvpIsDoneRow);
  var openItems = ordered.filter(function (row) {
    return !nvpIsDoneRow(row);
  });
  var desktop = !!(window.matchMedia
    && window.matchMedia('(min-width: 769px)').matches);
  var teamInfo = (view && view.project_team) || {};
  var githubRepo = nvpGithubRepo(view);
  var surface = desktop
    ? nvpWorkBoard(name, token, openItems, ranks, sessions, sessionBusy, teamInfo,
      githubRepo, ordered)
    : nvpWorkList(name, token, openItems, ranks, sessions, sessionBusy, teamInfo,
      githubRepo, ordered);
  var children = [];
  var strip = null;
  /* GH-67: Die Priorisierungsleiste ist eine mobile Ansicht; auf Desktop
     belegt sie weder Platz noch DOM-Fläche. */
  if (!desktop) {
    strip = nvpPriorityStrip(name, token, view, items, surface);
    children.push(strip);
  }
  children.push(surface);
  children.push(nvpWorkDoneGrid(name, token, doneItems, ranks, sessions,
    ordered, sessionBusy, teamInfo, githubRepo));
  var root = el('div', {class: 'nv-work-view', 'data-nv-work-view': ''},
    children);
  /* GH-133: Eine gemeinsame Ordnung für Board/Liste und Leiste. Beide
     Ansichten lesen und schreiben denselben Zustand am Wurzelelement. */
  var state = {
    name: name, token: token, view: view, items: ordered,
    surface: surface, strip: strip, rowById: {}, ids: [], ranks: {}
  };
  ordered.forEach(function (row) {
    var id = String(row && row.id || '');
    if (id && !state.rowById[id]) state.rowById[id] = row;
  });
  root.__nvWork = state;
  nvpApplyPriority(root, priorityView);
  return root;
}

function nvpCardChildren(box) {
  return Array.prototype.slice.call(box.children).filter(function (node) {
    return node.nodeType === 1 && node.hasAttribute('data-nv-ticket');
  });
}

/* Sichtbare Spaltenzähler und Leerhinweise nach jeder DOM-Änderung angleichen. */
function nvpRefreshColumns(root) {
  if (!root || !root.querySelectorAll) return;
  Array.prototype.slice.call(root.querySelectorAll('article[data-nv-col]'))
    .forEach(function (column) {
      var box = column.querySelector('[data-nv-col-cards]');
      if (!box) return;
      var visible = nvpCardChildren(box).filter(function (card) {
        return !card.hasAttribute('hidden');
      });
      var count = column.querySelector('[data-nv-col-count]');
      if (count) setTx(count, String(visible.length));
      var empty = column.querySelector('[data-nv-col-empty]');
      if (empty) {
        if (visible.length) empty.setAttribute('hidden', '');
        else empty.removeAttribute('hidden');
      }
    });
}

/* Projektreihenfolge = DOM-Reihenfolge der Karten (Board spaltenweise, Liste
   von oben nach unten). Speicherung über die bestehende Priorisierungs-API. */
function nvpContentOrder(root) {
  var ids = [];
  if (!root || !root.querySelectorAll) return ids;
  root.querySelectorAll('article[data-nv-ticket]').forEach(function (card) {
    var id = card.getAttribute('data-nv-ticket');
    if (id && ids.indexOf(id) < 0) ids.push(id);
  });
  return ids;
}

function nvpOrderForSurface(workRoot, surface) {
  var state = nvpWorkState(workRoot);
  if (!state || !state.ids || !state.ids.length) return nvpContentOrder(surface);
  function isMovable(id) {
    var row = state.rowById[id];
    return !!row && nvpIsMovableRow(row);
  }
  var boxes = [];
  if (surface && surface.hasAttribute('data-nv-board')) {
    /* GH-160: Draft und Ready speichern gemeinsam; die Draft-Spalte steht
       vor der Ready-Spalte. */
    ['draft', 'ready'].forEach(function (col) {
      var box = surface.querySelector(
        'article[data-nv-col="' + col + '"] [data-nv-col-cards]');
      if (box) boxes.push(box);
    });
  } else if (surface) {
    boxes.push(surface);
  }
  var newMovable = [];
  boxes.forEach(function (box) {
    nvpCardChildren(box).forEach(function (card) {
      var id = card.getAttribute('data-nv-ticket');
      if (id && isMovable(id) && newMovable.indexOf(id) < 0) {
        newMovable.push(id);
      }
    });
  });
  return nvpMergeMovableOrder(state.ids, newMovable, isMovable);
}

function nvpPersistOrder(name, token, root, rollback) {
  var workRoot = root && root.closest
    ? (root.closest('[data-nv-work-view]') || root) : root;
  var order = nvpOrderForSurface(workRoot, root);
  api('/api/priority', {name: name, action: 'set', order: order.join(' ')})
    .then(function (result) {
      if (NV.stale(token)) return;
      if (result && result.ok === false) {
        if (rollback) rollback();
        NV.notify(bt(result.message) || tr('Speichern fehlgeschlagen'),
          {kind: 'error'});
        return;
      }
      toast(tr('Reihenfolge gespeichert'));
      /* GH-133: Die Antwort trägt die frische Ansicht; beide Darstellungen
         übernehmen sie ohne Voll-Neurender. */
      if (result && result.priority) nvpApplyPriority(workRoot, result.priority);
      else nvpRefreshPriority(workRoot);
    }).catch(function (error) {
      if (NV.stale(token)) return;
      if (rollback) rollback();
      NV.notify(tr('Speichern fehlgeschlagen: ')
        + String(error && error.message || error), {kind: 'error'});
    });
}

function nvpRestoreCard(card, origin) {
  if (origin && origin.next && origin.next.parentNode === origin.parent) {
    origin.parent.insertBefore(card, origin.next);
  } else if (origin && origin.parent) {
    origin.parent.appendChild(card);
  }
}

/* Vertikale Tastatur-/Knopf-Reihenfolge; optimistisch mit Rollback. */
function nvpReorderCard(name, token, card, delta) {
  /* GH-160: Entwürfe dürfen umgeordnet werden, Läufer nicht. Entwürfe
     erhalten weiterhin keine Pfeilknöpfe. */
  var raw = card.getAttribute('data-nv-state') || '';
  if (raw === 'in-progress') return;
  var box = card.parentNode;
  var siblings = nvpCardChildren(box);
  var index = siblings.indexOf(card);
  var target = index + delta;
  if (index < 0 || target < 0 || target >= siblings.length) return;
  var root = card.closest('[data-nv-board], [data-nv-work-list]') || box;
  var origin = {parent: box, next: card.nextSibling};
  var anchor = siblings[target];
  if (delta < 0) box.insertBefore(card, anchor);
  else box.insertBefore(card, anchor.nextSibling);
  nvpRefreshColumns(root);
  nvpPersistOrder(name, token, root, function () {
    nvpRestoreCard(card, origin);
    nvpRefreshColumns(root);
  });
}

function nvpFindCard(id) {
  var cards = document.querySelectorAll('article[data-nv-ticket]');
  for (var index = 0; index < cards.length; index += 1) {
    if (cards[index].getAttribute('data-nv-ticket') === String(id)) {
      return cards[index];
    }
  }
  return null;
}

/* GH-257: Texte der Teamauswahl an Arbeitspaket-Karten. */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Team suchen …': 'Search teams …',
      'Team gespeichert': 'Team saved',
      'Speichern fehlgeschlagen': 'Saving failed',
      'Speichern fehlgeschlagen: ': 'Save failed: ',
      'GitHub-Issue öffnen #{{number}}': 'Open GitHub issue #{{number}}',
      'Abhängigkeiten': 'Dependencies',
      'Keine Abhängigkeiten': 'No dependencies',
      'Abhängigkeitsblockiert': 'Dependency-blocked',
      'erledigt': 'done'
    },
    de: {
      'Team suchen …': 'Team suchen …',
      'Team gespeichert': 'Team gespeichert',
      'Speichern fehlgeschlagen': 'Speichern fehlgeschlagen',
      'Speichern fehlgeschlagen: ': 'Speichern fehlgeschlagen: ',
      'GitHub-Issue öffnen #{{number}}': 'GitHub-Issue öffnen #{{number}}',
      'Abhängigkeiten': 'Abhängigkeiten',
      'Keine Abhängigkeiten': 'Keine Abhängigkeiten',
      'Abhängigkeitsblockiert': 'Abhängigkeitsblockiert',
      'erledigt': 'erledigt',
      'offen': 'offen'
    }
  });
}

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpTicketCard, nvpWorkBoard, nvpWorkList, nvpWorkDoneGrid, nvpIsDoneRow, nvpWorkView, nvpCardChildren, nvpRefreshColumns, nvpContentOrder, nvpOrderForSurface, nvpPersistOrder, nvpRestoreCard, nvpReorderCard, nvpFindCard };
Object.assign(window, { nvpTicketCard, nvpWorkBoard, nvpWorkList, nvpWorkDoneGrid, nvpIsDoneRow, nvpWorkView, nvpCardChildren, nvpRefreshColumns, nvpContentOrder, nvpOrderForSurface, nvpPersistOrder, nvpRestoreCard, nvpReorderCard, nvpFindCard });
