/* Nova project actions — state changes, drag/drop, detail, resume and priority. */


function nvpStateToggle(name, token, card, state, label, hint) {
  return el('button', {class: 'nv-btn nv-ghost nv-compact', type: 'button',
    'data-nv-action': state === 'draft' ? 'ticket-draft' : 'ticket-ready',
    title: hint,
    on: {click: function () { nvpMoveTicketState(name, token, card, state); }}},
  label);
}

/* GH-133: Läufer-Badge bei einem Statuswechsel nachziehen. */
function nvpSyncRunningBadge(card, state) {
  var head = card.querySelector('.nv-ticket-head');
  var badge = card.querySelector('[data-nv-running-badge]');
  if (state === 'in-progress') {
    if (!badge && head) head.append(nvpRunningBadge());
  } else if (badge) {
    badge.remove();
  }
}

/* GH-133: Priorisierungs-Pfeile nur an priorisierbaren Karten, nicht an
   Läufern oder Entwürfen. */
function nvpSetPriorityControls(name, token, card, enabled) {
  var actions = card.querySelector('.nv-ticket-actions');
  if (!actions) return;
  actions.querySelectorAll(
    '[data-nv-action="priority-up"], [data-nv-action="priority-down"]')
    .forEach(function (button) { button.remove(); });
  if (!enabled) return;
  actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
    type: 'button', 'data-nv-action': 'priority-up', 'aria-label': tr('Nach oben'),
    on: {click: function () { nvpReorderCard(name, token, card, -1); }}}, '↑'));
  actions.append(el('button', {class: 'nv-btn nv-ghost nv-compact',
    type: 'button', 'data-nv-action': 'priority-down', 'aria-label': tr('Nach unten'),
    on: {click: function () { nvpReorderCard(name, token, card, 1); }}}, '↓'));
}

/* Kartenaktionen nach einem Statuswechsel lokal angleichen. */
function nvpSyncCardActions(name, token, card, state) {
  var actions = card.querySelector('.nv-ticket-actions');
  if (!actions) return;
  actions.querySelectorAll(
    '[data-nv-action="ticket-ready"], [data-nv-action="ticket-draft"], '
    + '[data-nv-action="ticket-resume"]')
    .forEach(function (button) { button.remove(); });
  /* GH-108: Entwurf/Bereit behalten ihren einen Umschalter; In Progress
     bietet beide Rückwege (Entwurf und Bereit) an. */
  var toggles = [];
  if (state === 'draft') {
    toggles.push(nvpStateToggle(name, token, card, 'open', tr('Freigeben'),
      tr('Gibt das Ticket für die Umsetzung frei')));
  } else if (state === 'open') {
    toggles.push(nvpStateToggle(name, token, card, 'draft',
      tr('Zurück in Planung'), tr('Zieht das Ticket zurück in die Planung')));
  } else if (state === 'in-progress') {
    toggles.push(nvpStateToggle(name, token, card, 'open', tr('Freigeben'),
      tr('Gibt das Ticket für die Umsetzung frei')));
    toggles.push(nvpStateToggle(name, token, card, 'draft',
      tr('Zurück in Planung'), tr('Zieht das Ticket zurück in die Planung')));
  }
  if (!toggles.length) return;
  var anchor = actions.querySelector('[data-nv-action="priority-up"]');
  toggles.forEach(function (toggle) {
    if (anchor) actions.insertBefore(toggle, anchor);
    else actions.append(toggle);
  });
}

/* Teilaktualisierung nach einem Statuswechsel: Zustand, Badge, Aktionen,
   Spalte und Filter werden nachgezogen; erledigte Karten wandern in das
   Erledigt-Raster. */
function nvpSyncCardState(name, token, card, state) {
  var surface = card.closest('[data-nv-board], [data-nv-work-list]');
  var board = card.closest('[data-nv-board]');
  var view = card.closest('[data-nv-work-view]');
  var doneGrid = view
    ? view.querySelector('[data-nv-work-done-cards]') : null;
  card.setAttribute('data-nv-state', state);
  if (state === 'done' && doneGrid) {
    card.removeAttribute('draggable');
    if (card.parentNode !== doneGrid) doneGrid.appendChild(card);
  } else if (board) {
    var box = board.querySelector(
      'article[data-nv-col="' + nvpColOfState(state) + '"] [data-nv-col-cards]');
    if (box && card.parentNode !== box) box.appendChild(card);
  }
  var badge = card.querySelector('[data-nv-state-badge]');
  var next = nvpStateBadge({state: state});
  if (badge && badge.parentNode) badge.parentNode.replaceChild(next, badge);
  nvpSyncRunningBadge(card, state);
  nvpSyncCardActions(name, token, card, state);
  /* GH-160: Entwürfe behalten keine Priorisierungsbedienung, bleiben aber
     ziehbar; Läufer verlieren beides. */
  nvpSetPriorityControls(name, token, card,
    state !== 'draft' && state !== 'in-progress');
  if (board) {
    if (nvpStateIsMovable(state)) card.setAttribute('draggable', 'true');
    else card.removeAttribute('draggable');
  }
  if (board) nvpRefreshColumns(board);
  if (surface && typeof surface.__nvApplyFilters === 'function') {
    surface.__nvApplyFilters();
  }
  /* GH-133: Die gemeinsame Ordnung liest den Zustand aus denselben
     Zeilenobjekten; deshalb vor dem Nachladen angleichen. */
  var workState = nvpWorkState(view);
  var ticketId = card.getAttribute('data-nv-ticket');
  if (workState && workState.rowById[ticketId]) {
    workState.rowById[ticketId].state = state;
  }
  if (view) nvpRefreshPriority(view);
}

/* Zustandswechsel über die Tastatur-Alternativen. */
function nvpMoveTicketState(name, token, card, state) {
  var board = card.closest('[data-nv-board]');
  var origin = {parent: card.parentNode, next: card.nextSibling};
  if (board) {
    var column = board.querySelector(
      'article[data-nv-col="' + nvpColOfState(state) + '"] [data-nv-col-cards]');
    if (column) column.appendChild(card);
    card.setAttribute('data-nv-state', state);
    nvpRefreshColumns(board);
  }
  api('/api/ticket', {name: name, action: 'state', id:
    card.getAttribute('data-nv-ticket'), state: state}).then(function (result) {
    if (NV.stale(token)) return;
    if (!result || result.ok === false) {
      if (board) {
        nvpRestoreCard(card, origin);
        nvpRefreshColumns(board);
      }
      NV.notify(bt(result && result.message) || tr('Statuswechsel fehlgeschlagen'),
        {kind: 'error'});
      return;
    }
    nvpSyncCardState(name, token, card, state);
  }).catch(function (error) {
    if (NV.stale(token)) return;
    if (board) {
      nvpRestoreCard(card, origin);
      nvpRefreshColumns(board);
    }
    NV.notify(tr('Statuswechsel fehlgeschlagen: ')
      + String(error && error.message || error), {kind: 'error'});
  });
}

/* Board-only Drag & Drop mit Geist, Einfügemarke, Hervorhebung und Rollback. */
function nvpWireBoardDnD(board, name, token) {
  var drag = null;

  function clearDrag() {
    if (!drag) return;
    if (drag.ghost) drag.ghost.remove();
    if (drag.marker) drag.marker.remove();
    if (drag.column) drag.column.classList.remove('nv-drop-target');
    if (drag.card) drag.card.classList.remove('nv-dragging');
    drag = null;
  }

  function dropIndex(box, clientY) {
    var cards = nvpCardChildren(box);
    for (var index = 0; index < cards.length; index += 1) {
      var box2 = cards[index].getBoundingClientRect();
      /* Drag-Ereignisse liefern ganzzahlige Koordinaten; die Kartenmitte
         kann einen Bruchteil tragen. Ein Treffer auf der gerundeten Mitte
         zählt deshalb als „dahinter“ statt knapp davor. */
      if (Number(clientY) < box2.top + box2.height / 2 - 0.5) return index;
    }
    return cards.length;
  }

  function insertCard(box, card, index) {
    var cards = nvpCardChildren(box).filter(function (node) {
      return node !== card;
    });
    if (index >= cards.length) box.appendChild(card);
    else box.insertBefore(card, cards[index]);
  }

  board.addEventListener('dragstart', function (event) {
    var card = event.target.closest
      && event.target.closest('article[data-nv-ticket]');
    if (!card || !board.contains(card)) return;
    /* GH-160: Draft und Ready sind Ziehquellen; nur Läufer bleiben gesperrt. */
    var raw = card.getAttribute('data-nv-state') || '';
    if (raw === 'in-progress') {
      event.preventDefault();
      clearDrag();
      return;
    }
    clearDrag();
    var column = card.closest('article[data-nv-col]');
    var rect = card.getBoundingClientRect();
    /* Der Geist ist ein eigener div-Knoten: ein Klon der Karte würde als
       zweites article[data-nv-ticket] die Karten-Lokatoren verfälschen. */
    var ghost = el('div', {'data-nv-board-ghost': '', 'aria-hidden': 'true',
      class: 'nv-drag-ghost'},
    String(card.querySelector('.nv-ticket-title')
      ? card.querySelector('.nv-ticket-title').textContent : ''));
    ghost.style.cssText = 'position:fixed;z-index:9999;pointer-events:none;'
      + 'opacity:.92;width:' + rect.width + 'px;left:' + rect.left + 'px;'
      + 'top:' + rect.top + 'px;background:var(--nv-surface);'
      + 'border:1px solid var(--nv-border);border-radius:var(--nv-radius);'
      + 'padding:var(--nv-space-3);box-shadow:var(--nv-shadow);';
    document.body.append(ghost);
    card.classList.add('nv-dragging');
    drag = {
      card: card, id: card.getAttribute('data-nv-ticket'),
      sourceCol: column ? column.getAttribute('data-nv-col') : '',
      ghost: ghost, marker: null, column: null, dropIndex: 0
    };
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'move';
      try { event.dataTransfer.setData('text/plain', drag.id); } catch (e) { /* noop */ }
      try { event.dataTransfer.setDragImage(ghost, 16, 16); } catch (e) { /* noop */ }
    }
  });

  board.addEventListener('drag', function (event) {
    if (!drag || !drag.ghost) return;
    drag.ghost.style.left = (Number(event.clientX || 0) + 12) + 'px';
    drag.ghost.style.top = (Number(event.clientY || 0) + 12) + 'px';
  });

  board.addEventListener('dragover', function (event) {
    if (!drag) return;
    var column = event.target.closest
      && event.target.closest('article[data-nv-col]');
    if (!column || !board.contains(column)) return;
    var targetCol = column.getAttribute('data-nv-col');
    /* GH-160: Draft und Ready sind Quelle und Ziel; die Running-Spalte ist
       nie Ziel, und ein Läufer ist bereits am dragstart gesperrt. */
    var allowed = (drag.sourceCol === 'draft' || drag.sourceCol === 'ready')
      && (targetCol === 'draft' || targetCol === 'ready');
    if (!allowed) {
      if (drag.marker) drag.marker.remove();
      drag.marker = null;
      if (drag.column) drag.column.classList.remove('nv-drop-target');
      drag.column = null;
      return;
    }
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
    if (drag.column && drag.column !== column) {
      drag.column.classList.remove('nv-drop-target');
    }
    drag.column = column;
    column.classList.add('nv-drop-target');
    var box = column.querySelector('[data-nv-col-cards]');
    if (!box) return;
    if (!drag.marker) {
      drag.marker = el('div', {class: 'nv-drop-marker',
        'data-nv-drop-marker': '', 'aria-hidden': 'true'});
    }
    drag.dropIndex = dropIndex(box, event.clientY);
    var cards = nvpCardChildren(box);
    if (drag.dropIndex >= cards.length) box.append(drag.marker);
    else box.insertBefore(drag.marker, cards[drag.dropIndex]);
  });

  board.addEventListener('drop', function (event) {
    if (!drag) return;
    var card = drag.card;
    var sourceCol = drag.sourceCol;
    var column = drag.column;
    var index = drag.dropIndex;
    var targetCol = column ? column.getAttribute('data-nv-col') : '';
    var box = column ? column.querySelector('[data-nv-col-cards]') : null;
    var target = event.target.closest
      && event.target.closest('article[data-nv-col]');
    if (target && target.getAttribute('data-nv-col') === targetCol) {
      index = dropIndex(box, event.clientY);
    }
    clearDrag();
    if (!column || !box || !card) return;
    event.preventDefault();

    if (sourceCol === targetCol) {
      var siblings = nvpCardChildren(box);
      var from = siblings.indexOf(card);
      if (from >= 0 && index > from) index -= 1;
      var origin = {parent: box, next: card.nextSibling};
      insertCard(box, card, index);
      nvpRefreshColumns(board);
      nvpPersistOrder(name, token, board, function () {
        nvpRestoreCard(card, origin);
        nvpRefreshColumns(board);
      });
      return;
    }

    var originCross = {parent: card.parentNode, next: card.nextSibling};
    insertCard(box, card, index);
    var nextState = targetCol === 'draft' ? 'draft' : 'open';
    card.setAttribute('data-nv-state', nextState);
    nvpRefreshColumns(board);
    api('/api/ticket', {name: name, action: 'state',
      id: card.getAttribute('data-nv-ticket'), state: nextState})
      .then(function (result) {
        if (NV.stale(token)) return;
        if (!result || result.ok === false) {
          nvpRestoreCard(card, originCross);
          nvpRefreshColumns(board);
          NV.notify(bt(result && result.message)
            || tr('Statuswechsel fehlgeschlagen'), {kind: 'error'});
          return;
        }
        nvpSyncCardState(name, token, card, nextState);
      }).catch(function (error) {
        if (NV.stale(token)) return;
        nvpRestoreCard(card, originCross);
        nvpRefreshColumns(board);
        NV.notify(tr('Statuswechsel fehlgeschlagen: ')
          + String(error && error.message || error), {kind: 'error'});
      });
  });

  board.addEventListener('dragend', clearDrag);
}

/* GH-293: Klartext-Ergebnis je Arbeitspaket. Die Karte lädt Ergebnis und
   Kosten getrennt; ein Fehler einer Quelle lässt die anderen Blöcke stehen. */
var NVP_RESULT_POLL_MS = 3000;

function nvpResultLocale() {
  try {
    if (window.VIBE_I18N && typeof VIBE_I18N.locale === 'function') {
      return VIBE_I18N.locale();
    }
  } catch (error) { /* Rückfall unten */ }
  return 'de-DE';
}

function nvpResultLanguage() {
  try {
    if (window.VIBE_I18N && typeof VIBE_I18N.current === 'function') {
      return VIBE_I18N.current();
    }
  } catch (error) { /* Rückfall unten */ }
  return 'de';
}

function nvpResultDate(value) {
  if (!value) return tr('unbekannt');
  var date = new Date(String(value));
  if (!isFinite(date.getTime())) return tr('unbekannt');
  try {
    return new Intl.DateTimeFormat(nvpResultLocale(), {
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit'
    }).format(date);
  } catch (error) {
    return String(value);
  }
}

function nvpResultMoney(value, currency) {
  var code = String(currency || 'EUR');
  try {
    return new Intl.NumberFormat(nvpResultLocale(), {
      style: 'currency', currency: code,
      minimumFractionDigits: 4, maximumFractionDigits: 4
    }).format(Number(value) || 0);
  } catch (error) {
    return (Number(value) || 0).toFixed(4);
  }
}

function nvpResultState(value) {
  var raw = nvpRawState({state: value});
  if (raw) return raw;
  var text = String(value || '');
  if (/^(draft|open|in-progress|blocked|waiting-merge|done)$/.test(text)) {
    return text;
  }
  return '';
}

function nvpResultStateText(state, hasPr) {
  if (state === 'draft') return tr('Entwurf – noch nicht freigegeben');
  if (state === 'open') return tr('Bereit – kann umgesetzt werden');
  if (state === 'in-progress') {
    return tr('In Arbeit – ein Agent bearbeitet das Paket');
  }
  if (state === 'blocked') return tr('Blockiert – Umsetzung gestoppt');
  if (state === 'waiting-merge') {
    return hasPr
      ? tr('Wartet auf Freigabe (Pull Request offen)')
      : tr('Wartet auf Freigabe (Zusammenführung offen)');
  }
  if (state === 'done') return tr('Erledigt – Änderung übernommen');
  return tr('unbekannt');
}

function nvpResultSourceLimit(source) {
  if (source === 'ticket') return tr('Grenzen: Angaben stammen aus dem Ticket.');
  if (source === 'worktree') {
    return tr('Grenzen: Angaben stammen aus dem Arbeitsordner.');
  }
  if (source === 'commit') return tr('Grenzen: Angaben stammen aus einem Commit.');
  return tr('Grenzen: Keine Quelle belegbar.');
}

function nvpResultHttpUrl(value) {
  var url = String(value || '').trim();
  return /^https?:\/\//i.test(url) ? url : '';
}

/* Lokale Kopierhilfe für die Ergebnis-Karte; unabhängig von Modul-Helfern
   anderer Ansichten. */
function nvpResultCopyText(text) {
  var value = String(text == null ? '' : text);
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      var result = navigator.clipboard.writeText(value);
      if (result && typeof result.catch === 'function') {
        result.catch(function () { nvpResultCopyFallback(value); });
      }
      return;
    }
  } catch (error) { /* ältere Browser: execCommand-Fallback */ }
  nvpResultCopyFallback(value);
}

function nvpResultCopyFallback(text) {
  try {
    var area = document.createElement('textarea');
    area.value = String(text == null ? '' : text);
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.append(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  } catch (ignored) { /* Kopieren bleibt optional */ }
}

function nvpResultText(value) {
  return String(value == null ? '' : value).trim();
}

/* Leere 200-Antworten (z. B. ``{}``) sind kein gültiger Ergebnisstand. Sie
   dürfen den zuletzt angezeigten Stand nicht überschreiben. */
function nvpResultUsable(data) {
  if (!data || typeof data !== 'object') return false;
  return ['id', 'state', 'updated', 'commit', 'test', 'pr_url',
    'blocked_reason', 'waiting_note', 'changes', 'criteria', 'acceptance',
    'summary', 'agent', 'run'].some(function (key) {
    return data[key] !== undefined && data[key] !== null;
  });
}

/* Inhaltsform der Ergebnis-Antwort: das GET liefert den Stand direkt, das
   POST-Ergebnis kapselt ihn unter ``result``. Beides wird gleich behandelt. */
function nvpResultPayload(answer) {
  if (answer && typeof answer === 'object' && answer.result
      && typeof answer.result === 'object') return answer.result;
  return answer;
}

function nvpResultCard(name, token, row) {
  var id = String(row && row.id || '');
  var record = row || {};
  var state = {result: null, costs: null};
  var draftStarting = false;
  var pollTimer = null;
  var readyDone = false;
  var resolveReady = null;
  var ready = new Promise(function (resolve) { resolveReady = resolve; });

  function finishReady() {
    if (readyDone) return;
    readyDone = true;
    if (resolveReady) resolveReady();
  }

  function block(hook, title) {
    var body = el('div', {class: 'nv-result-body'});
    var node = el('section', {class: 'nv-result-block',
      'data-nv-result-block': hook},
    el('h4', {class: 'nv-result-block-title'}, title), body);
    node.__resultBody = body;
    return node;
  }

  var statusBlock = block('status', tr('Status'));
  var changesBlock = block('changes', tr('Änderungen'));
  var criteriaBlock = block('criteria', tr('Akzeptanzkriterien'));
  var costBlock = block('cost', tr('Kosten'));
  var acceptanceBody = el('div', {class: 'nv-result-body'});
  var acceptanceNode = el('section', {class: 'nv-result-block nv-result-acceptance',
    'data-nv-result-acceptance': '', hidden: ''},
  el('h4', {class: 'nv-result-block-title'}, tr('Abnahme')),
  acceptanceBody);
  var summaryNode = el('div', {class: 'nv-result-summary',
    'data-nv-result-summary': ''});
  var draftNode = el('div', {class: 'nv-result-draft',
    'data-nv-result-draft': '', hidden: ''});
  var draftButton = el('button', {class: 'nv-btn nv-secondary nv-compact',
    type: 'button', 'data-nv-action': 'result-draft'}, tr('Zusammenfassung entwerfen'));
  var applyButton = el('button', {class: 'nv-btn nv-primary nv-compact',
    type: 'button', 'data-nv-action': 'result-apply'}, tr('Übernehmen'));
  var discardButton = el('button', {class: 'nv-btn nv-ghost nv-compact',
    type: 'button', 'data-nv-action': 'result-discard'}, tr('Verwerfen'));
  var actions = el('div', {class: 'nv-row nv-result-actions'},
    draftButton, applyButton, discardButton);

  var runErrorNode = el('div', {class: 'nv-result-run-error',
    'data-nv-result-run-error': '', hidden: ''});
  var card = el('section', {class: 'nv-card nv-result-card',
    'data-nv-result-card': ''},
  el('h3', {}, tr('Ergebnis')),
  runErrorNode,
  statusBlock, changesBlock, criteriaBlock, costBlock, acceptanceNode,
  summaryNode, draftNode, actions);

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(function () {
      if (!card.isConnected) { stopPolling(); return; }
      api('/api/result?name=' + encodeURIComponent(name)
        + '&id=' + encodeURIComponent(id)).then(function (answer) {
        if (NV.stale(token)) { stopPolling(); return; }
        var next = nvpResultPayload(answer) || null;
        var usable = nvpResultUsable(next);
        if (usable) state.result = next;
        var result = state.result || {};
        var draftText = nvpResultText(result.summary && result.summary.draft);
        var running = !!(result.agent && result.agent.running);
        if (usable && !running) draftStarting = false;
        drawAll();
        /* Unbrauchbare Antworten behalten den letzten Stand und ändern am
           Polling nichts; beendet wird erst bei Entwurf oder belegtem Ende. */
        if (draftText) { stopPolling(); return; }
        if (usable && !running) stopPolling();
      }).catch(function () { /* Der nächste Lauf versucht es erneut. */ });
    }, NVP_RESULT_POLL_MS);
  }

  function drawStatus() {
    var data = state.result || {};
    var changes = data.changes || {};
    var prUrl = nvpResultHttpUrl(
      data.pr_url || record.pr_url || changes.pr_url);
    var raw = nvpResultState(data.state || record.state);
    var nodes = [
      el('p', {class: 'nv-result-status-text'},
        nvpResultStateText(raw, !!prUrl))
    ];
    if (data.has_run === true) {
      nodes.push(el('p', {class: 'nv-result-hint'},
        tr('Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.')));
    }
    nodes.push(el('p', {class: 'nv-result-meta'},
      tr('Aktualisiert: {{date}}', {
        date: nvpResultDate(data.updated || record.updated)
      })));
    var reason = nvpResultText(data.blocked_reason != null
      ? data.blocked_reason : record.blocked_reason);
    if (raw === 'blocked') {
      nodes.push(el('p', {class: 'nv-result-note'},
        tr('Das Paket ist blockiert.')));
    }
    if (reason) {
      nodes.push(el('p', {class: 'nv-result-note'},
        tr('Grund: {{reason}}', {reason: reason})));
    }
    var waiting = nvpResultText(data.waiting_note != null
      ? data.waiting_note : record.waiting_note);
    if (waiting) {
      nodes.push(el('p', {class: 'nv-result-note'},
        tr('Hinweis: {{note}}', {note: waiting})));
    }
    statusBlock.__resultBody.replaceChildren.apply(
      statusBlock.__resultBody, nodes);
  }

  function drawChanges() {
    var data = state.result || {};
    var changes = data.changes || {};
    var commitsRaw = changes.commits != null
      ? changes.commits : record.commits;
    var commits = commitsRaw == null || commitsRaw === ''
      ? null : Number(commitsRaw);
    if (commits != null && !isFinite(commits)) commits = null;
    var files = Array.isArray(changes.files) && changes.files.length
      ? changes.files : (Array.isArray(record.files) ? record.files : []);
    files = files.map(function (file) { return String(file || ''); })
      .filter(function (file) { return !!file; });
    var totalRaw = changes.total_files != null
      ? changes.total_files : record.total_files;
    var total = totalRaw == null || totalRaw === ''
      ? (files.length || null) : Number(totalRaw);
    if (total != null && !isFinite(total)) total = null;
    var commit = nvpResultText(data.commit || record.commit || changes.commit);
    var prUrl = nvpResultHttpUrl(
      data.pr_url || record.pr_url || changes.pr_url);
    var nodes = [];
    if (commits == null && total == null) {
      nodes.push(el('p', {class: 'nv-result-line'}, tr('unbekannt')));
    }
    if (commits != null) {
      nodes.push(el('p', {class: 'nv-result-line'},
        tr(commits === 1 ? '{{n}} Commit' : '{{n}} Commits', {n: commits})));
    }
    if (total != null) {
      nodes.push(el('p', {class: 'nv-result-line'},
        tr(total === 1 ? '{{n}} Datei' : '{{n}} Dateien', {n: total})));
    }
    if (files.length) {
      var list = el('ul', {class: 'nv-result-files'});
      files.slice(0, 5).forEach(function (file) {
        list.append(el('li', {}, file));
      });
      nodes.push(list);
      if (total != null && total > 5) {
        nodes.push(el('p', {class: 'nv-result-meta'},
          tr('… und {{n}} weitere', {n: total - 5})));
      }
    }
    nodes.push(el('p', {class: 'nv-result-line'},
      commit ? tr('Commit {{hash}}', {hash: nvpShortId(commit, 10)})
        : tr('Commit: unbekannt')));
    if (prUrl) {
      nodes.push(el('p', {class: 'nv-result-line'},
        el('a', {class: 'nv-result-link', href: prUrl, target: '_blank',
          rel: 'noopener noreferrer'}, tr('Pull Request öffnen'))));
    } else {
      nodes.push(el('p', {class: 'nv-result-line'},
        data.github_configured === true
          ? tr('Pull Request: unbekannt')
          : tr('Pull Request: nicht konfiguriert (lokaler Merge)')));
    }
    changesBlock.__resultBody.replaceChildren.apply(
      changesBlock.__resultBody, nodes);
  }

  function criterionStatus(entry, raw) {
    var status = entry && entry.status;
    if (status === 'proven' || status === 'unverified' || status === 'open') {
      return status;
    }
    if (entry && entry.checked === true) return 'proven';
    return raw === 'done' ? 'unverified' : 'open';
  }

  function drawCriteria() {
    var data = state.result || {};
    var items = Array.isArray(data.criteria) ? data.criteria : [];
    var raw = nvpResultState(data.state || record.state);
    var nodes = [];
    var statuses = [];
    if (!items.length) {
      nodes.push(el('p', {class: 'nv-result-line'}, tr('unbekannt')));
    } else {
      items.forEach(function (entry) {
        var status = criterionStatus(entry, raw);
        statuses.push(status);
        var proven = status === 'proven';
        var label = proven ? tr('Nachgewiesen')
          : status === 'unverified' ? tr('Nicht einzeln geprüft')
            : tr('Offen');
        nodes.push(el('div', {class: 'nv-result-criterion',
          'data-nv-criterion-status': status},
        el('span', {class: 'nv-result-mark '
          + (proven ? 'is-ok' : 'is-neutral'), 'aria-hidden': 'true'},
        proven ? '✓' : '○'),
        el('span', {class: 'nv-result-criterion-text'},
          String(entry && entry.text || '')),
        el('span', {class: 'nv-result-criterion-label '
          + (proven ? 'is-ok' : 'is-neutral')}, label)));
      });
    }
    var command = nvpResultText(data.test || record.test);
    var allProven = !statuses.some(function (status) {
      return status !== 'proven';
    });
    /* Kein Erfolgstext ohne Nachweis; blockiert bleibt zuerst und immer
       blockiert (GH-493: erledigte Pakete mit nicht einzeln geprüften
       Kriterien werden nicht als Fehler dargestellt). */
    var outcome;
    if (raw === 'blocked') {
      outcome = tr('blockiert – nicht erledigt');
    } else if (!command) {
      outcome = tr('nicht belegt');
    } else if (raw === 'done') {
      outcome = allProven ? tr('Nachweis vorhanden')
        : tr('Nachweis vorhanden – Kriterien nicht einzeln geprüft');
    } else {
      outcome = tr('offen');
    }
    var source = nvpResultText(data.changes && data.changes.source)
      || 'unknown';
    nodes.push(el('p', {class: 'nv-result-evidence'},
      tr('Nachweis: {{command}}', {command: command || tr('unbekannt')}),
      ' · ', outcome));
    nodes.push(el('p', {class: 'nv-result-meta'},
      nvpResultSourceLimit(source)));
    nodes.push(el('p', {class: 'nv-result-meta'},
      tr('Automatische Auswertung der Ticket-Checkboxen; keine Einzelprüfung je Kriterium.')));
    criteriaBlock.__resultBody.replaceChildren.apply(
      criteriaBlock.__resultBody, nodes);
  }

  function drawCost() {
    var data = state.costs || {};
    var packages = Array.isArray(data.packages) ? data.packages : [];
    var packageRow = null;
    packages.forEach(function (item) {
      if (!packageRow && item && String(item.id) === id) packageRow = item;
    });
    if (!packageRow || data.available === false) {
      costBlock.__resultBody.replaceChildren(
        el('p', {class: 'nv-result-line'}, tr('unbekannt')));
      return;
    }
    var cost = packageRow.cost;
    var amount = cost == null || cost === '' || !isFinite(Number(cost))
      ? tr('unbekannt')
      : nvpResultMoney(cost, data.currency);
    var unit = nvpResultText(data.unit) || '1M';
    var nodes = [el('p', {class: 'nv-result-line'},
      tr('{{amount}} je {{unit}} Tokens', {amount: amount, unit: unit}))];
    var missing = (packageRow.models || []).some(function (model) {
      return String(model && model.price_source) === 'unbekannt';
    });
    if (missing) {
      nodes.push(el('p', {class: 'nv-result-hint'},
        tr('Preis unbekannt – in den Auswertungen hinterlegen.')));
    }
    costBlock.__resultBody.replaceChildren.apply(
      costBlock.__resultBody, nodes);
  }

  function drawSummaryDraft() {
    var data = (state.result && state.result.summary) || {};
    var applied = nvpResultText(data.applied);
    var draftText = nvpResultText(data.draft);
    var running = !!(state.result && state.result.agent
      && state.result.agent.running);
    summaryNode.replaceChildren(el('p',
      {class: applied ? '' : 'nv-muted'},
      applied || tr('Noch keine Zusammenfassung übernommen.')));
    if (draftText) {
      draftNode.hidden = false;
      draftNode.replaceChildren(
        el('div', {class: 'nv-result-summary-label'}, tr('Entwurf')),
        el('p', {class: 'nv-result-draft-text'}, draftText));
    } else if (running || draftStarting) {
      draftNode.hidden = false;
      draftNode.replaceChildren(el('p', {class: 'nv-muted'},
        tr('Entwurf wird erstellt …')));
    } else {
      draftNode.hidden = true;
      draftNode.replaceChildren();
    }
    applyButton.disabled = !draftText;
    discardButton.disabled = !draftText;
    draftButton.disabled = !!running || draftStarting;
  }

  /* GH-294: Der Laufzustand gehört zum letzten Lauf, nicht zum Paket. Die
     Überschrift macht diese Zuordnung sichtbar. */
  function drawResultRun() {
    var data = state.result || {};
    var run = data.run && typeof data.run === 'object' ? data.run : {};
    var cls = String(run.error_class || '');
    if (!cls || typeof NV.errorCard !== 'function' || !NV.ERROR_HELP[cls]) {
      runErrorNode.hidden = true;
      runErrorNode.replaceChildren();
      return;
    }
    var note = String(run.note || '');
    var tail = String(run.log_tail || '');
    runErrorNode.hidden = false;
    runErrorNode.replaceChildren(
      el('h4', {class: 'nv-result-run-title'}, tr('Letzter Lauf')),
      NV.errorCard(cls, {
        name: name,
        vars: NV.errorVars(cls, {error_detail: run.error_detail || ''}),
        raw: tail || note, original: note, note: note
      }));
  }

  /* GH-454: Kopierbarer Start-/Testbefehl samt URL-Vorschau für Web-Projekte,
     nur nach erfolgreichem Stand (Ticket erledigt/wartend oder Lauf fertig). */
  function drawAcceptance() {
    var data = state.result || {};
    var hint = data.acceptance;
    var raw = nvpResultState(data.state || record.state);
    var run = data.run && typeof data.run === 'object' ? data.run : {};
    var succeeded = raw === 'done' || raw === 'waiting-merge'
      || String(run.state || '') === 'finished';
    var isWeb = !!(hint && typeof hint === 'object'
      && String(hint.kind || '') === 'web');
    var start = isWeb ? nvpResultText(hint.start_command) : '';
    var test = isWeb ? nvpResultText(hint.test_command) : '';
    if (!succeeded || !isWeb || (!start && !test)) {
      acceptanceNode.hidden = true;
      acceptanceBody.replaceChildren();
      return;
    }
    var nodes = [];
    if (start) {
      nodes.push(el('div', {class: 'nv-result-command',
        'data-nv-result-start': ''},
      el('span', {class: 'nv-result-command-label'}, tr('Startbefehl')),
      el('div', {class: 'nv-result-command-row'},
        el('code', {}, start),
        el('button', {class: 'nv-btn nv-ghost nv-icon-btn nv-compact',
          type: 'button', 'data-nv-result-copy': 'start',
          'aria-label': tr('Kopieren'), title: tr('Kopieren'),
          on: {click: function () {
            nvpResultCopyText(start);
            toast(tr('Befehl kopiert.'));
          }}}, '\u29c9'))));
    }
    if (test) {
      nodes.push(el('div', {class: 'nv-result-command',
        'data-nv-result-test': ''},
      el('span', {class: 'nv-result-command-label'}, tr('Testbefehl')),
      el('div', {class: 'nv-result-command-row'},
        el('code', {}, test),
        el('button', {class: 'nv-btn nv-ghost nv-icon-btn nv-compact',
          type: 'button', 'data-nv-result-copy': 'test',
          'aria-label': tr('Kopieren'), title: tr('Kopieren'),
          on: {click: function () {
            nvpResultCopyText(test);
            toast(tr('Befehl kopiert.'));
          }}}, '\u29c9'))));
    }
    var url = nvpResultHttpUrl(hint.url);
    if (url) {
      nodes.push(el('div', {class: 'nv-result-command',
        'data-nv-result-url': ''},
      el('span', {class: 'nv-result-command-label'}, tr('Vorschau')),
      el('a', {class: 'nv-result-link', href: url, target: '_blank',
        rel: 'noopener noreferrer'}, url)));
    }
    acceptanceBody.replaceChildren.apply(acceptanceBody, nodes);
    acceptanceNode.hidden = false;
  }

  function drawAll() {
    drawStatus();
    drawChanges();
    drawCriteria();
    drawCost();
    drawAcceptance();
    drawSummaryDraft();
    drawResultRun();
  }

  function requestResult(body) {
    return api('/api/result', body).then(function (answer) {
      if (NV.stale(token)) return null;
      if (!answer || answer.ok === false) {
        drawSummaryDraft();
        NV.notify(bt(answer && answer.message) || tr('Aktion fehlgeschlagen'),
          {kind: 'error'});
        return null;
      }
      if (answer.result) {
        state.result = answer.result;
      }
      drawAll();
      return answer;
    }).catch(function (error) {
      if (!NV.stale(token)) {
        drawSummaryDraft();
        NV.notify(tr('Aktion fehlgeschlagen: ')
          + String(error && error.message || error), {kind: 'error'});
      }
      return null;
    });
  }

  draftButton.addEventListener('click', function () {
    if (draftButton.disabled || draftStarting) return;
    draftStarting = true;
    drawSummaryDraft();
    requestResult({name: name, id: id, action: 'agent',
      lang: nvpResultLanguage()}).then(function (answer) {
      if (!answer) {
        draftStarting = false;
        drawSummaryDraft();
        return;
      }
      toast(bt(answer.message) || tr('Der Entwurf wird erstellt.'));
      startPolling();
      drawSummaryDraft();
    });
  });

  applyButton.addEventListener('click', function () {
    if (applyButton.disabled) return;
    requestResult({name: name, id: id, action: 'draft_apply'})
      .then(function (answer) {
        if (answer) toast(bt(answer.message) || tr('Entwurf übernommen'));
      });
  });

  discardButton.addEventListener('click', function () {
    if (discardButton.disabled) return;
    requestResult({name: name, id: id, action: 'draft_discard'})
      .then(function (answer) {
        if (answer) toast(bt(answer.message) || tr('Entwurf verworfen'));
      });
  });

  applyButton.disabled = true;
  discardButton.disabled = true;
  drawAll();

  var resultRequest = api('/api/result?name=' + encodeURIComponent(name)
    + '&id=' + encodeURIComponent(id)).catch(function () { return null; });
  var costRequest = api('/api/costs?name=' + encodeURIComponent(name))
    .catch(function () { return null; });
  var guard = setTimeout(finishReady, 4000);
  Promise.allSettled([resultRequest, costRequest]).then(function (outcome) {
    clearTimeout(guard);
    state.result = outcome[0].status === 'fulfilled'
      && outcome[0].value ? nvpResultPayload(outcome[0].value) : null;
    state.costs = outcome[1].status === 'fulfilled'
      && outcome[1].value ? outcome[1].value : null;
    drawAll();
    finishReady();
    if (state.result && state.result.agent && state.result.agent.running) {
      startPolling();
    }
  });
  card.__nvReady = ready;
  return card;
}

/* Details und Aktionen stehen im zentralen Kontext-Panel. Abgeschlossene
   Einträge behalten ihren Nachweis: kein Löschen, Bearbeiten bleibt gesperrt. */
function nvpOpenTicketDetail(name, token, row, kind) {
  var id = String(row.id || '');
  var title = String(row.title || id);
  var done = nvpIsDone(row);
  var error = nvpErrorBox();
  var depRoot = document.querySelector('[data-nv-work-view]');
  var depState = nvpWorkState(depRoot);
  var depRows = depState && depState.items && depState.items.length
    ? depState.items : [row];
  var body = el('div', {class: 'nv-stack', 'data-nv-ticket-detail': id},
    el('div', {class: 'nv-row'}, nvpKindBadge(kind),
      el('span', {class: 'nv-pill nv-state'}, nvpStateLabel(row.state)),
      nvpBlockedBadge(row)),
    el('h3', {}, title),
    el('p', {class: 'nv-muted'}, el('code', {}, id)),
    nvpDependencyList(row, depRows),
    nvpMarkdownBlock(row.description));
  var actions = el('div', {class: 'nv-row nv-ticket-detail-actions'});
  if (done) {
    actions.append(el('span', {class: 'nv-pill nv-warn', 'data-nv-done-notice': '',
      title: tr('Abgeschlossene Einträge bleiben als Nachweis erhalten')},
    tr('Abgeschlossene Einträge bleiben als Nachweis erhalten')));
    actions.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'ticket-reopen', on: {click: function () {
        var path = kind === 'package' ? '/api/ticket' : '/api/feedback';
        nvpPost(name, path, {action: 'reopen', id: id},
          'Ticket wieder geöffnet', token)
          .then(function (result) {
            if (NV.stale(token) || !result || result.ok === false) return;
            NV.context.close();
            NV.render();
          });
      }}}, tr('Ticket wieder öffnen')));
  } else {
    var rawState = nvpRawState(row);
    if (rawState === 'blocked' || rawState === 'waiting-merge') {
      actions.append(el('span', {class: 'nv-pill nv-warn',
        'data-nv-runner-state-notice': '',
        title: tr('Zustand wird vom Läufer gesetzt')},
      tr('Zustand wird vom Läufer gesetzt')));
      /* GH-180: Bei ausgeschaltetem Auto-Merge kann der Eigentümer ein
         wartendes Paket nach dem manuellen Merge hier abschließen. Der
         Läuferhinweis bleibt bestehen; nur Pakete im Rohzustand
         waiting-merge erhalten den Knopf. */
      if (kind === 'package' && rawState === 'waiting-merge') {
        actions.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-action': 'package-close', on: {click: function () {
            var question = tr('Paket {{id}} wirklich abschließen? Der Merge-Request muss bereits gemergt sein.', {id: id});
            if (!window.confirm(String(question))) return;
            nvpPost(name, '/api/package', {action: 'close', id: id}, 'Abgeschlossen', token)
              .then(function (result) {
                if (NV.stale(token)) return;
                if (!result || result.ok === false) {
                  nvpShowError(error, bt(result && result.message));
                  return;
                }
                NV.context.close();
                NV.render();
              });
          }}}, tr('Paket abschließen')));
      }
    } else {
      /* GH-108: Auch In Progress bietet hier die freigegebenen Zielzustände
         Entwurf/Bereit an; der Startwert ist der Rückweg nach Entwurf. */
      var stateSelect = el('select', {'data-nv-ticket-state-select': '',
        'aria-label': tr('Zustand')});
      stateSelect.append(el('option', {value: 'draft'}, tr('Entwurf')));
      stateSelect.append(el('option', {value: 'open'}, tr('Bereit')));
      stateSelect.value = rawState === 'open' ? 'open' : 'draft';
      actions.append(stateSelect);
      actions.append(el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-action': 'ticket-state-save', on: {click: function () {
          var path = kind === 'package' ? '/api/ticket' : '/api/feedback';
          var nextState = String(stateSelect.value || '');
          nvpPost(name, path, {action: 'state', id: id,
            state: nextState}, 'Gespeichert', token)
            .then(function (result) {
              if (NV.stale(token) || !result || result.ok === false) return;
              NV.context.close();
              var card = nvpFindCard(id);
              if (card) nvpSyncCardState(name, token, card, nextState);
            });
        }}}, tr('Zustand setzen')));
    }
    actions.append(el('button', {class: 'nv-btn nv-secondary', type: 'button',
      'data-nv-action': 'ticket-edit', on: {click: function () {
        nvpOpenTicketForm(name, token, {
          mode: kind, id: id, title: title,
          description: String(row.description || ''),
          state: nvpRawState(row),
          rows: depRows,
          dependencies: row.dependencies || []
        });
      }}}, tr('Bearbeiten')));
    actions.append(el('button', {class: 'nv-btn nv-danger', type: 'button',
      'data-nv-action': 'ticket-delete', on: {click: function () {
        if (!window.confirm(String(tr('wirklich löschen?')) + ' ' + id)) return;
        var path = kind === 'package' ? '/api/ticket' : '/api/feedback';
        nvpPost(name, path, {action: 'delete', id: id}, 'Gelöscht', token)
          .then(function (result) {
            if (NV.stale(token) || !result || result.ok === false) return;
            NV.context.close();
            NV.render();
          });
      }}}, tr('Löschen')));
  }
  /* GH-293: Die Ergebniskarte lädt selbst; das Panel öffnet erst mit ihrem
     ersten Stand, damit Klartext und Zahlen nicht kurz als leer erscheinen. */
  var resultCard = nvpResultCard(name, token, row);
  body.append(resultCard, actions, error);
  var open = function () {
    NV.context.open({title: title, content: body});
    /* GH-295: Die Ergebniskarte steht im Kontext-Panel außerhalb von
       ``main``. Der Schreibschutz wird deshalb am Detailinhalt selbst
       gesetzt, sobald das Panel ihn zeigt. */
    if (window.NV && NV.demo && NV.demo.isProject(name)) NV.demo.lock(body);
  };
  if (resultCard && resultCard.__nvReady) {
    resultCard.__nvReady.then(open, open);
  } else {
    open();
  }
}

function nvpResumeTicket(name, token, session) {
  if (!session) {
    NV.notify(tr('Keine Sitzung zum Fortsetzen'), {kind: 'warning'});
    return;
  }
  NV.resumeDialog({
    name: name,
    session: session,
    onConfirm: function (instruction) {
      var body = {name: name, action: 'continue', session: session};
      if (instruction) body.instruction = instruction;
      api('/api/sessions', body)
        .then(function (result) {
          if (NV.stale(token)) return;
          if (result && result.ok === false) {
            NV.notify(bt(result.message) || tr('Aktion fehlgeschlagen'),
              {kind: 'error'});
            return;
          }
          toast(bt(result && result.message) || tr('Sitzung fortgesetzt'));
        }).catch(function (error) {
          if (!NV.stale(token)) {
            NV.notify(tr('Aktion fehlgeschlagen: ')
              + String(error && error.message || error), {kind: 'error'});
          }
        });
    }
  });
}

/* Der Ticket-Editor nutzt die geteilte Bearbeitungsansicht (GH-57), erhält
   aber die breitere Vollhöhen-Variante und den Marker data-nv-ticket-editor. */
function nvpOpenTicketForm(name, token, options) {
  var opts = options || {};
  var mode = opts.mode || 'package';
  var editing = !!opts.id;
  var titleInput = el('input', {'data-nv-field': 'title', type: 'text',
    value: opts.title || '', 'aria-label': tr('Titel')});
  var descInput = el('textarea', {'data-nv-field': 'description', rows: '4',
    'aria-label': tr('Beschreibung')}, opts.description || '');
  var idInput = el('input', {'data-nv-field': 'id', type: 'text',
    value: opts.id || '', placeholder: tr('leer lassen = automatisch vergeben'),
    'aria-label': tr('Kennung')});
  if (editing) idInput.setAttribute('readonly', '');
  var idHint = el('small', {'data-nv-id-hint': '', class: 'nv-muted'},
    tr('Die Kennung wird automatisch vergeben, wenn das Feld leer bleibt — oder selbst benennen.'));
  if (!editing) {
    idInput.value = nvpSuggestId(opts.rows,
      mode === 'bug' ? 'B' : mode === 'feedback' ? 'F' : 'AP');
  }
  /* B1: Genau ein Typfeld (feature/bug/feedback); die frühere Kategorie ist
     entfallen. Der interne Typ task bleibt Speicher-kompatibel, wird aber
     nicht mehr angeboten. */
  var typeSelect = null;
  if (!editing) {
    var defaultType = opts.type
      || (mode === 'bug' ? 'bug' : mode === 'feedback' ? 'feedback' : 'feature');
    typeSelect = el('select', {'data-nv-field': 'ticket-type',
      'aria-label': tr('Ticket Type')});
    typeSelect.append(el('option', {value: 'feature'}, tr('Feature')));
    typeSelect.append(el('option', {value: 'bug'}, tr('Bug')));
    typeSelect.append(el('option', {value: 'feedback'}, tr('Feedback')));
    typeSelect.value = defaultType;
  }
  /* Neue Tickets starten immer als Entwurf; Übergänge laufen über das Board. */
  var stateSelect = null;
  if (!editing) {
    stateSelect = el('select', {'data-nv-field': 'state',
      'aria-label': tr('Zustand')});
    stateSelect.append(el('option', {value: 'draft'}, tr('Entwurf')));
    stateSelect.value = 'draft';
  }
  /* GH-405: Abhängigkeiten als Mehrfachauswahl bestehender Arbeitspakete.
     Nur Arbeitspakete pflegen sie; Bug und Feedback speichern über
     /api/feedback, das kein Abhängigkeitsfeld kennt. */
  var showDependencies = mode !== 'bug' && mode !== 'feedback';
  var depsBox = null;
  if (showDependencies) {
    var selectedDependencies = Array.isArray(opts.dependencies)
      ? opts.dependencies.map(function (dep) {
          return typeof dep === 'string' ? dep : String(dep && dep.id || '');
        }).filter(function (depId) { return !!depId; })
      : [];
    var depWorkRoot = document.querySelector('[data-nv-work-view]');
    var depWorkState = nvpWorkState(depWorkRoot);
    var depRows = nvpDependencyCandidates(
      (opts.rows || []).concat((depWorkState && depWorkState.items) || []),
      editing ? String(opts.id || '') : '');
    depsBox = el('div', {class: 'nv-ticket-deps-form',
      'data-nv-dependencies': ''});
    if (!depRows.length) {
      depsBox.append(el('span', {class: 'nv-muted'}, tr('Keine Abhängigkeiten')));
    } else {
      depRows.forEach(function (depRow) {
        var depId = String(depRow.id || '');
        var check = el('input', {type: 'checkbox', 'data-nv-dependency': '',
          checked: selectedDependencies.indexOf(depId) >= 0});
        check.setAttribute('value', depId);
        check.value = depId;
        depsBox.append(el('label', {class: 'nv-dep-option'},
          check, ' ' + depId + ' — ' + String(depRow.title || depId)));
      });
    }
  }
  var error = nvpErrorBox();

  var heading = mode === 'bug' ? tr('Neuer Bug')
    : mode === 'feedback' ? tr('Neues Feedback')
      : editing ? tr('Arbeitspaket bearbeiten') : tr('Neues Arbeitspaket');

  var form = el('form', {class: 'nv-card nv-ticket-form', 'data-nv-ticket-form': ''},
    el('h3', {}, heading),
    nvpLabel(tr('Kennung'), idInput),
    idHint,
    nvpLabel(tr('Titel'), titleInput),
    nvpLabel(tr('Beschreibung'), descInput),
    typeSelect ? nvpLabel(tr('Tickettyp'), typeSelect) : null,
    stateSelect ? nvpLabel(tr('Zustand'), stateSelect) : null,
    showDependencies ? el('div', {class: 'nv-field nv-dep-field'},
      el('span', {}, tr('Abhängigkeiten')), depsBox) : null,
    el('div', {class: 'nv-row'},
      el('button', {class: 'nv-btn nv-primary', type: 'button',
        'data-nv-action': 'ticket-save', on: {click: async function () {
          nvpShowError(error, '');
          var title = String(titleInput.value || '').trim();
          if (!title) { nvpShowError(error, tr('Titel fehlt')); return; }
          // Der Dienst schreibt beim Update „prefix + title“; ein Titel, den
          // der Nutzer mit der Kennung beginnt, würde die Kennung sonst
          // doppeln. Deshalb den redundanten Prefix entfernen.
          var cleanTitle = title;
          var ident = String(idInput.value || '');
          if (editing && ident && cleanTitle.indexOf(ident + ' ') === 0) {
            cleanTitle = cleanTitle.slice(ident.length + 1);
          }
          var body = {
            title: cleanTitle,
            description: String(descInput.value || '')
          };
          if (showDependencies) {
            var selectedDeps = [];
            depsBox.querySelectorAll("input[data-nv-dependency]").forEach(function (node) {
              if (node.checked) selectedDeps.push(String(node.value || ''));
            });
            body.dependencies = selectedDeps;
          }
          var selectedType = typeSelect ? String(typeSelect.value || 'feature') : '';
          var path = '/api/ticket';
          if (editing && (mode === 'bug' || mode === 'feedback')) {
            path = '/api/feedback';
          }
          if (editing) {
            body.action = 'update';
            body.id = String(idInput.value || '');
          } else {
            body.action = 'add';
            body.type = selectedType;
            body.id = String(idInput.value || '');
            /* GH-56/B1: Neue Tickets sind immer Entwürfe. */
            body.state = 'draft';
          }
          try {
            var result = await api(path, Object.assign({name: nvpCurrentName()}, body));
            if (NV.stale(token)) return;
            if (result && result.ok === false) {
              nvpShowError(error, bt(result.message));
              return;
            }
            toast(bt(result && result.message) || tr('Gespeichert'));
            NV.editView.close();
            NV.render();
          } catch (e) {
            nvpShowError(error, tr('Speichern fehlgeschlagen: ') + String(e && e.message || e));
          }
        }}}, tr('Paket speichern')),
      el('button', {class: 'nv-btn nv-ghost', type: 'button',
        'data-nv-action': 'ticket-cancel', on: {click: function () {
          NV.editView.close();
        }}}, tr('Abbrechen'))),
    error);
  /* GH-56: Der Editor öffnet sich über dem Detail-Panel. Dessen Scrim läge
     sonst über dem Formular und würde „Speichern" blockieren. */
  NV.context.close();
  NV.editView.open({
    title: heading,
    marker: 'data-nv-ticket-editor',
    content: el('div', {'data-nv-ticket-form-wrap': ''}, form)
  });
  titleInput.focus();
}

/* Der Projektname steht im Hash; Formulare holen ihn bei Bedarf dort, damit
   sie auch nach einem Panel-Neuaufbau ohne übergebenen Kontext auskommen. */
function nvpCurrentName() {
  var match = (location.hash || '').match(/#\/?project\/([^/]+)/);
  if (!match) return '';
  try { return decodeURIComponent(match[1]); } catch (e) { return match[1]; }
}

/* Rangkarte aus einer Priorisierungsreihenfolge (Objekte mit id oder reine
   ID-Strings): einzige Quelle für Strip, Speichern und Karten-Badges.
   GH-160: Entwürfe tragen keinen Rang; ihre Einträge werden übersprungen,
   ohne die laufende Nummer der übrigen Tickets zu verschieben. */
function nvpRankMap(order) {
  var ranks = {};
  var rank = 0;
  (order || []).forEach(function (entry) {
    var id = typeof entry === 'string' ? entry : String(entry && entry.id || '');
    if (!id) return;
    var status = typeof entry === 'string'
      ? '' : String(entry && entry.status || '');
    if (status === 'Entwurf' || status === 'draft' || status === 'Draft') return;
    rank += 1;
    ranks[id] = rank;
  });
  return ranks;
}

/* Badges der Karten lokal nachziehen (ohne NV.render): vorhandenen Text
   aktualisieren, fehlende Badges ergänzen, nicht mehr priorisierte entfernen. */
function nvpUpdateCardBadges(list, ranks) {
  if (!list) return;
  Array.prototype.slice.call(list.querySelectorAll('.nv-ticket')).forEach(function (card) {
    var id = card.getAttribute('data-nv-ticket')
      || card.getAttribute('data-nv-feedback-item') || '';
    var rank = ranks[id];
    var badge = card.querySelector('[data-nv-prio-badge]');
    if (rank) {
      if (!badge) {
        badge = el('span', {'data-nv-prio-badge': ''});
        var idNode = card.querySelector('.nv-ticket-id');
        if (idNode && idNode.parentNode) idNode.parentNode.insertBefore(badge, idNode.nextSibling);
        else {
          var head = card.querySelector('.nv-ticket-head');
          if (head) head.append(badge);
        }
      }
      badge.textContent = 'P' + String(rank);
    } else if (badge) {
      badge.remove();
    }
  });
}

function nvpEntryId(entry) {
  return typeof entry === 'string' ? entry : String(entry && entry.id || '');
}

/* ---------- GH-133: eine gemeinsame Ordnung für Board/Liste und Leiste ---------- */

function nvpWorkState(root) {
  return root && root.__nvWork ? root.__nvWork : null;
}

/* Sichtbare Kennungen der gemeinsamen Ordnung: konfiguriert, dann Standard,
   dann Speicherreihenfolge. GH-160: Entwürfe gehören wie Bereit-Karten dazu;
   erledigte Karten nicht. Läufer bleiben als unbewegliche Anker enthalten. */
function nvpPriorityIds(priorityView, items) {
  var eligible = {};
  (items || []).forEach(function (row) {
    var id = String(row && row.id || '');
    var raw = nvpRawState(row);
    if (id && raw && raw !== 'done') eligible[id] = true;
  });
  var ids = [];
  function add(entry) {
    var id = nvpEntryId(entry);
    if (!id || !eligible[id] || ids.indexOf(id) >= 0) return;
    ids.push(id);
  }
  ((priorityView && priorityView.order) || []).forEach(add);
  ((priorityView && priorityView.standard) || []).forEach(add);
  (items || []).forEach(add);
  return ids;
}

/* Füllt die beweglichen Plätze von ``base`` mit ``newMovable``. Unbewegliche
   Einträge (Läufer) behalten exakt ihren Platz; so bleiben sie Anker. */
function nvpMergeMovableOrder(base, newMovable, isMovable) {
  var queue = (newMovable || []).slice();
  var out = [];
  (base || []).forEach(function (id) {
    if (isMovable(id)) {
      if (queue.length) out.push(queue.shift());
      return;
    }
    out.push(id);
  });
  queue.forEach(function (id) {
    if (out.indexOf(id) < 0) out.push(id);
  });
  (base || []).forEach(function (id) {
    if (isMovable(id) && out.indexOf(id) < 0) out.push(id);
  });
  return out;
}

/* Sortiert die Karten der Arbeitsfläche nach der gemeinsamen Ordnung. */
function nvpApplySurfaceOrder(state) {
  var surface = state && state.surface;
  if (!surface || !state.ids) return;
  var position = {};
  state.ids.forEach(function (id, index) { position[id] = index; });
  var boxes = [];
  if (surface.hasAttribute('data-nv-board')) {
    Array.prototype.slice.call(
      surface.querySelectorAll('[data-nv-col-cards]')).forEach(function (box) {
      boxes.push(box);
    });
  } else {
    boxes.push(surface);
  }
  boxes.forEach(function (box) {
    var cards = nvpCardChildren(box);
    cards.forEach(function (card, index) {
      var id = card.getAttribute('data-nv-ticket');
      card.__nvOrder = Object.prototype.hasOwnProperty.call(position, id)
        ? position[id] : Infinity;
      card.__nvIndex = index;
    });
    cards.sort(function (a, b) {
      if (a.__nvOrder !== b.__nvOrder) return a.__nvOrder - b.__nvOrder;
      return a.__nvIndex - b.__nvIndex;
    });
    cards.forEach(function (card) { box.appendChild(card); });
    cards.forEach(function (card) {
      delete card.__nvOrder;
      delete card.__nvIndex;
    });
  });
}

/* Übernimmt eine frische Priorisierungsansicht in beide Darstellungen. */
function nvpApplyPriority(root, priorityView) {
  var state = nvpWorkState(root);
  if (!state) return;
  if (!state.view) state.view = {};
  state.view.priority = priorityView || {};
  state.ranks = nvpRankMap(state.view.priority.order || []);
  state.ids = nvpPriorityIds(state.view.priority, state.items);
  if (state.strip && typeof state.strip.__nvApplyPriority === 'function') {
    state.strip.__nvApplyPriority(state.view.priority, state.ids, state.ranks);
  }
  nvpApplySurfaceOrder(state);
  nvpUpdateCardBadges(root, state.ranks);
}

function nvpRefreshPriority(root) {
  var state = nvpWorkState(root);
  if (!state) return Promise.resolve();
  return api('/api/priority?name=' + encodeURIComponent(state.name))
    .then(function (priority) {
      if (NV.stale(state.token)) return;
      if (priority && priority.ok !== false) nvpApplyPriority(root, priority);
    }).catch(function () {
      /* Der letzte bekannte Stand bleibt sichtbar. */
    });
}

/* Zählt konfigurierte Einträge, die zugleich in der Implementierungsansicht
   sichtbar sind (nicht geschlossen, kein Entwurf). */
function nvpPrioritizedCount(configured, eligible) {
  return (configured || []).reduce(function (n, entry) {
    var id = nvpEntryId(entry);
    return eligible[id] ? n + 1 : n;
  }, 0);
}

function nvpPriorityCountLabel(n) {
  return n === 1 ? tr('{{n}} priorisiertes Ticket', {n: n})
    : tr('{{n}} priorisierte Tickets', {n: n});
}

/* Die Priorisierungsleiste steht zwischen Filtern und Liste. Manuell
   priorisierte Einträge stehen zuerst, danach die Standardreihenfolge;
   erledigte Einträge und Entwürfe erscheinen nie. GH-115: sichtbar sind alle
   implementierbaren Zustände (in-progress, open, blocked, waiting-merge);
   die Reihenfolge innerhalb der Standardordnung trägt der Statusvorrang. */
function nvpPriorityStrip(name, token, view, items, cards) {
  var strip = el('div', {class: 'nv-priority-strip', 'data-nv-priority-strip': ''});
  var priority = (view && view.priority) || {};
  var configured = priority.order || [];
  var titles = {};
  var eligible = {};
  var rowById = {};
  (items || []).forEach(function (row) {
    var id = String(row && row.id || '');
    if (!id) return;
    rowById[id] = row;
    if (!nvpImplementationState(row)) return;
    eligible[id] = true;
    titles[id] = String(row && row.title || id);
  });
  function isMovable(id) {
    return !!rowById[id] && nvpIsMovableRow(rowById[id]);
  }
  function currentEligible() {
    var map = {};
    Object.keys(rowById).forEach(function (id) {
      if (nvpImplementationState(rowById[id])) map[id] = true;
    });
    return map;
  }
  function computeIds(source) {
    var result = [];
    function add(entry) {
      var id = nvpEntryId(entry);
      if (!id || result.indexOf(id) >= 0) return;
      var row = rowById[id];
      if (!row || !nvpImplementationState(row)) return;
      result.push(id);
      if (!titles[id]) titles[id] = String(entry && entry.title || id);
    }
    ((source && source.order) || []).forEach(add);
    ((source && source.standard) || []).forEach(add);
    (items || []).forEach(add);
    return result;
  }
  var ids = computeIds(priority);
  var ranks = nvpRankMap(configured);
  var count = el('div', {class: 'nv-muted', 'data-nv-prio-count': ''},
    nvpPriorityCountLabel(nvpPrioritizedCount(configured, eligible)));
  var rowsBox = el('div', {class: 'nv-priority-rows'});
  var marker = el('div', {'data-nv-drop-marker': '', 'aria-hidden': 'true',
    style: 'height:3px;border-radius:2px;background:var(--nv-primary, #2b6cb0);margin:2px 0;'});
  var dragId = null;
  var ghost = null;
  var markerIndex = -1;

  async function saveOrder(order) {
    try {
      var root = strip.closest('[data-nv-work-view]');
      var workState = nvpWorkState(root);
      /* GH-160: Die Leiste zeigt keine Entwürfe. Gespeichert wird trotzdem
         die gemeinsame Ordnung: nur die sichtbaren beweglichen Ready-Zeilen
         werden umgesetzt, Entwürfe und Läufer behalten ihren Ankerplatz. */
      var visible = {};
      ids.forEach(function (id) { visible[id] = true; });
      function stripMovable(id) {
        return !!visible[id] && isMovable(id);
      }
      var nextOrder = order;
      if (workState && workState.ids && workState.ids.length) {
        nextOrder = nvpMergeMovableOrder(
          workState.ids, order.filter(stripMovable), stripMovable);
      }
      var result = await api('/api/priority', {
        name: name, action: 'set', order: nextOrder.join(' ')
      });
      if (NV.stale(token)) return;
      if (result && result.ok === false) {
        NV.notify(bt(result.message) || tr('Speichern fehlgeschlagen'),
          {kind: 'error'});
        return;
      }
      toast(tr('Priorisierung gespeichert'));
      /* GH-133: Die frische API-Ansicht ist die gemeinsame Quelle; sie wird
         sofort auf Leiste, Arbeitsliste und Karten-Badges angewandt. */
      if (result && result.priority) nvpApplyPriority(root, result.priority);
      else nvpRefreshPriority(root);
    } catch (e) {
      NV.notify(tr('Speichern fehlgeschlagen: ') + String(e && e.message || e),
        {kind: 'error'});
    }
  }

  var reset = nvpButton(tr('Zurücksetzen'), 'priority-reset', async function () {
    try {
      var result = await api('/api/priority', {name: name, action: 'set', order: ''});
      if (NV.stale(token)) return;
      if (result && result.ok === false) {
        NV.notify(bt(result.message) || tr('Speichern fehlgeschlagen'),
          {kind: 'error'});
        return;
      }
      toast(tr('Priorisierung zurückgesetzt'));
      if (!NV.stale(token)) NV.render();
    } catch (e) {
      NV.notify(tr('Speichern fehlgeschlagen: ') + String(e && e.message || e),
        {kind: 'error'});
    }
  });
  reset.setAttribute('data-nv-priority-reset', '');

  function priorityRows() {
    return Array.prototype.slice.call(rowsBox.querySelectorAll('.nv-priority-row'));
  }
  function clearPreview() {
    if (ghost) { ghost.remove(); ghost = null; }
    marker.remove();
    priorityRows().forEach(function (row) {
      row.style.transform = '';
      row.style.opacity = '';
    });
    markerIndex = -1;
  }
  function targetIndex(clientY) {
    var rows = priorityRows();
    var boxTop = rowsBox.getBoundingClientRect().top;
    var y = Number(clientY) - boxTop;
    for (var index = 0; index < rows.length; index += 1) {
      var middle = rows[index].offsetTop - rowsBox.offsetTop
        + rows[index].offsetHeight / 2;
      /* Kleine Toleranz für Subpixel-/Scroll-Drift zwischen Zeilenmitte und
         Drop-Koordinate: ein Treffer knapp unter der Mitte bleibt „davor“. */
      if (y < middle + 4) return index;
    }
    return rows.length;
  }
  function showMarker(index) {
    if (index === markerIndex) return;
    markerIndex = index;
    var rows = priorityRows();
    var shift = ghost ? ghost.offsetHeight : 34;
    rows.forEach(function (row, rowIndex) {
      row.style.transform = rowIndex >= index
        ? 'translateY(' + shift + 'px)' : '';
    });
    if (index >= rows.length) rowsBox.append(marker);
    else rowsBox.insertBefore(marker, rows[index]);
  }

  strip.addEventListener('dragover', function (event) {
    if (!dragId) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
    showMarker(targetIndex(event.clientY));
  });
  strip.addEventListener('drop', function (event) {
    if (!dragId) return;
    event.preventDefault();
    var source = dragId;
    var insertAt = targetIndex(event.clientY);
    clearPreview();
    dragId = null;
    var next = ids.slice();
    var from = next.indexOf(source);
    if (from < 0) return;
    next.splice(from, 1);
    if (insertAt > from) insertAt -= 1;
    next.splice(insertAt, 0, source);
    /* GH-133: Läufer bleiben an ihrem kanonischen Platz (Anker). */
    ids = nvpMergeMovableOrder(ids, next.filter(isMovable), isMovable);
    draw();
    saveOrder(ids.slice());
  });

  function draw() {
    rowsBox.replaceChildren();
    if (!ids.length) {
      rowsBox.append(el('p', {class: 'nv-muted'}, tr('Keine offenen Einträge')));
      return;
    }
    function move(id, delta) {
      var from = ids.indexOf(id);
      if (from < 0) return;
      var target = -1;
      for (var index = from + delta;
           index >= 0 && index < ids.length; index += delta) {
        if (isMovable(ids[index])) { target = index; break; }
      }
      if (target < 0) return;
      var next = ids.slice();
      var tmp = next[from]; next[from] = next[target]; next[target] = tmp;
      ids = nvpMergeMovableOrder(ids, next.filter(isMovable), isMovable);
      draw();
      saveOrder(ids.slice());
    }
    ids.forEach(function (id, index) {
      var movable = isMovable(id);
      var handle;
      if (movable) {
        handle = el('button', {class: 'nv-btn nv-priority-drag', type: 'button',
          'data-nv-drag-handle': '', draggable: 'true',
          'aria-label': tr('Priorität ändern')});
      } else {
        /* GH-133: Läufer bleiben sichtbar, sind aber nicht ziehbar. */
        handle = el('span', {class: 'nv-priority-drag nv-priority-locked',
          'aria-hidden': 'true'});
      }
      var hasUp = false;
      for (var up = index - 1; up >= 0; up -= 1) {
        if (isMovable(ids[up])) { hasUp = true; break; }
      }
      var hasDown = false;
      for (var down = index + 1; down < ids.length; down += 1) {
        if (isMovable(ids[down])) { hasDown = true; break; }
      }
      var label = el('span', {class: 'nv-priority-label'},
        (ranks[id] ? 'P' + ranks[id] + ' ' : '') + id + ' ' + (titles[id] || ''));
      if (!movable) {
        var hint = tr('Läuft — Priorisierung gesperrt');
        label.setAttribute('title', hint);
        label.setAttribute('aria-label', hint);
      }
      var children = [handle, label];
      if (movable) {
        var upAttrs = {class: 'nv-btn nv-ghost nv-compact', type: 'button',
          'data-nv-action': 'priority-up', 'aria-label': tr('Nach oben'),
          on: {click: function () { move(id, -1); }}};
        var downAttrs = {class: 'nv-btn nv-ghost nv-compact', type: 'button',
          'data-nv-action': 'priority-down', 'aria-label': tr('Nach unten'),
          on: {click: function () { move(id, 1); }}};
        if (!hasUp) upAttrs.disabled = '';
        if (!hasDown) downAttrs.disabled = '';
        children.push(el('button', upAttrs, '↑'));
        children.push(el('button', downAttrs, '↓'));
      }
      var row = el('div', {class: 'nv-priority-row', 'data-nv-priority-id': id},
        children);
      if (movable) {
        handle.addEventListener('dragstart', function (event) {
          dragId = id;
          if (event.dataTransfer) {
            event.dataTransfer.effectAllowed = 'move';
            try { event.dataTransfer.setData('text/plain', id); } catch (e) { /* noop */ }
            try {
              var image = document.createElement('img');
              image.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
              event.dataTransfer.setDragImage(image, 0, 0);
            } catch (e) { /* noop */ }
          }
          ghost = row.cloneNode(true);
          ghost.setAttribute('data-nv-drag-ghost', '');
          ghost.removeAttribute('data-nv-priority-id');
          ghost.querySelectorAll('[data-nv-drag-handle], [data-nv-action]').forEach(function (node) {
            node.removeAttribute('data-nv-drag-handle');
            node.removeAttribute('data-nv-action');
          });
          ghost.style.cssText = 'position:fixed;z-index:9999;pointer-events:none;'
            + 'opacity:.92;box-shadow:var(--nv-shadow, 0 6px 18px rgba(0,0,0,.2));'
            + 'background:var(--nv-surface, #fff);padding:6px 10px;border-radius:8px;'
            + 'width:' + row.offsetWidth + 'px;';
          document.body.append(ghost);
          row.style.opacity = '0.35';
          markerIndex = -1;
        });
        handle.addEventListener('drag', function (event) {
          if (!ghost) return;
          ghost.style.left = (Number(event.clientX || 0) + 12) + 'px';
          ghost.style.top = (Number(event.clientY || 0) + 12) + 'px';
        });
        handle.addEventListener('dragend', function () {
          clearPreview();
          dragId = null;
        });
      }
      rowsBox.append(row);
    });
  }
  /* GH-133: Frische Priorisierungsansicht ohne Neuaufbau der Leiste. */
  strip.__nvApplyPriority = function (priorityView, nextIds, nextRanks) {
    priority = priorityView || {};
    configured = priority.order || [];
    ranks = nextRanks || nvpRankMap(configured);
    ids = (nextIds || computeIds(priority)).filter(function (id) {
      return !!rowById[id] && !!nvpImplementationState(rowById[id]);
    });
    setTx(count, nvpPriorityCountLabel(
      nvpPrioritizedCount(configured, currentEligible())));
    draw();
  };
  draw();
  strip.append(count, rowsBox, reset);
  return strip;
}

/* ES-module bridge: keep the former cross-file bare globals working. */
export { nvpStateToggle, nvpSyncRunningBadge, nvpSetPriorityControls, nvpSyncCardActions, nvpSyncCardState, nvpMoveTicketState, nvpWireBoardDnD, nvpOpenTicketDetail, nvpResumeTicket, nvpOpenTicketForm, nvpCurrentName, nvpRankMap, nvpUpdateCardBadges, nvpEntryId, nvpWorkState, nvpPriorityIds, nvpMergeMovableOrder, nvpApplySurfaceOrder, nvpApplyPriority, nvpRefreshPriority, nvpPrioritizedCount, nvpPriorityCountLabel, nvpPriorityStrip };
Object.assign(window, { nvpStateToggle, nvpSyncRunningBadge, nvpSetPriorityControls, nvpSyncCardActions, nvpSyncCardState, nvpMoveTicketState, nvpWireBoardDnD, nvpOpenTicketDetail, nvpResumeTicket, nvpOpenTicketForm, nvpCurrentName, nvpRankMap, nvpUpdateCardBadges, nvpEntryId, nvpWorkState, nvpPriorityIds, nvpMergeMovableOrder, nvpApplySurfaceOrder, nvpApplyPriority, nvpRefreshPriority, nvpPrioritizedCount, nvpPriorityCountLabel, nvpPriorityStrip });
