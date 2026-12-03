/* Nova project list — ticket cards, work columns and card ordering helpers. */


/* ---------- Arbeit: Board, Liste, Kontext-Panel, Editor ---------- */

/* Eine Karte für Board und mobile Liste. Titel zuerst, Status-Badge nur bei
   Bedarf, danach die Aktionen. Die Karte trägt den Rohzustand als
   data-nv-state, damit Filter und Spaltenzuordnung eindeutig sind. */
function nvpTicketCard(name, token, row, rank, sessions, rows, sessionBusy) {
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
          title: title, description: description, rows: rows
        });
      }}}, tr('Kopieren')));
  }

  card.append(
    el('div', {class: 'nv-ticket-head'},
      nvpKindBadge(kind),
      el('span', {class: 'nv-ticket-id'}, id),
      rank ? el('span', {'data-nv-prio-badge': ''}, 'P' + String(rank)) : null,
      nvpStateBadge(row),
      raw === 'in-progress' ? nvpRunningBadge() : null),
    el('div', {class: 'nv-ticket-title'}, title),
    actions);
  card.addEventListener('click', function () {
    nvpOpenTicketDetail(name, token, row, kind);
  });
  return card;
}

/* Board mit drei Spalten (Entwurf, Bereit, In Umsetzung). Karten liegen genau
   einmal im DOM; die Spaltenzuordnung kommt aus dem Rohzustand. Erledigte
   Tickets liefert der Aufrufer nicht mehr an das Board (GH-82). */
function nvpWorkBoard(name, token, items, ranks, sessions, sessionBusy) {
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
      sessions, items, sessionBusy);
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
function nvpWorkList(name, token, items, ranks, sessions, sessionBusy) {
  var list = el('div', {class: 'nv-work-list', 'data-nv-work-list': ''});
  items.forEach(function (row) {
    list.append(nvpTicketCard(name, token, row,
      ranks[String(row.id || '')], sessions, items, sessionBusy));
  });
  if (!items.length) {
    list.append(el('p', {class: 'nv-muted'}, tr('Keine Einträge')));
  }
  return list;
}

/* GH-82: Erledigte Tickets stehen in einem eigenen responsiven Raster
   unterhalb des Boards bzw. der mobilen Liste. Die Karten bleiben dieselben
   data-*-Hooks, sind aber nicht ziehbar. */
function nvpWorkDoneGrid(name, token, items, ranks, sessions, rows, sessionBusy) {
  var cards = el('div', {class: 'nv-work-done-cards',
    'data-nv-work-done-cards': ''});
  items.forEach(function (row) {
    cards.append(nvpTicketCard(name, token, row,
      ranks[String(row.id || '')], sessions, rows, sessionBusy));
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
  var surface = desktop
    ? nvpWorkBoard(name, token, openItems, ranks, sessions, sessionBusy)
    : nvpWorkList(name, token, openItems, ranks, sessions, sessionBusy);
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
    ordered, sessionBusy));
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
        toast(bt(result.message) || tr('Speichern fehlgeschlagen'));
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
      toast(tr('Speichern fehlgeschlagen: ')
        + String(error && error.message || error));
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

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpTicketCard, nvpWorkBoard, nvpWorkList, nvpWorkDoneGrid, nvpIsDoneRow, nvpWorkView, nvpCardChildren, nvpRefreshColumns, nvpContentOrder, nvpOrderForSurface, nvpPersistOrder, nvpRestoreCard, nvpReorderCard, nvpFindCard };
Object.assign(window, { nvpTicketCard, nvpWorkBoard, nvpWorkList, nvpWorkDoneGrid, nvpIsDoneRow, nvpWorkView, nvpCardChildren, nvpRefreshColumns, nvpContentOrder, nvpOrderForSurface, nvpPersistOrder, nvpRestoreCard, nvpReorderCard, nvpFindCard });
