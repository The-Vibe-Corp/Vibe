/* GH-295 — Lesbares Demo-Projekt ohne Modellzugang.
 *
 * Die Datei bündelt alles, was die Oberfläche für ON-7 braucht:
 * - Laden und Anlegen/Entfernen des Demo-Projekts über ``/api/demo``.
 * - Banner im Demo-Projekt mit Tour-Start und „Demo entfernen“.
 * - Fünfstationen-Tour über die echten Ansichten mit Begriffshilfe (ON-6).
 * - Schreibschutz: Aktionen, die einen Agenten starten oder Daten ändern,
 *   werden deaktiviert und mit einer Erklärung im ``title`` versehen.
 *
 * Die Tour liegt als Overlay direkt in ``body`` und überlebt damit jeden
 * ``NV.render``-Aufruf. Texte laufen vollständig über ``tr``; die
 * Übersetzungen stehen am Dateiende in einem gemeinsamen
 * ``VIBE_I18N.extend``-Block.
 */
'use strict';

var NV_DEMO_NAME = 'demo-vibe';
var NV_DEMO_AGENT_MESSAGE = 'In der Demo startet kein echter Lauf.';
var NV_DEMO_READ_ONLY_MESSAGE = 'Das Demo-Projekt ist schreibgeschützt.';
var NV_DEMO_TOUR_ASSISTANT_LOCKED = 'Der Assistent erscheint erst mit einem globalen Vibe-Agenten.';

var NV_DEMO_TOUR_STEPS = [
  {
    route: '#/home',
    title: 'Projektliste',
    text: 'Hier findest du alle Projekte. Das Demo-Projekt liegt im Runtime-Bereich und lässt sich jederzeit wieder entfernen.',
    term: 'work_package'
  },
  {
    route: '#/project/' + NV_DEMO_NAME + '/work',
    title: 'Ticketbrett',
    text: 'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung. Jedes Paket ist eine abgegrenzte Aufgabe.',
    term: 'agent'
  },
  {
    route: '#/project/' + NV_DEMO_NAME + '/output',
    title: 'Run-Ausgabe',
    text: 'Hier steht das Protokoll des letzten Laufs. Ein Run ist ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.',
    term: 'run'
  },
  {
    route: '#/project/' + NV_DEMO_NAME + '/work',
    title: 'Ergebniskarte',
    text: 'Die Ergebniskarte fasst Änderungen, Akzeptanzkriterien und den Nachweis zusammen. Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.',
    term: 'verification'
  },
  {
    route: '#/settings',
    title: 'Einstellungen',
    text: 'In den Einstellungen verwaltest du Anbieter, Modelle, MCP-Werkzeuge und die Sandbox.',
    term: 'provider'
  },
  {
    route: '#/settings',
    title: 'Vibe-Assistent',
    text: 'Der Vibe-Assistent ist ein schwebendes Chat-Fenster unten rechts. Er beantwortet Fragen zu Vibe und deinen Projekten und nutzt dafür den globalen Vibe-Agenten. Ohne einen globalen Vibe-Agenten bleibt der Einstieg verborgen.',
    term: 'assistant'
  }
];

var NV_DEMO_AGENT_SELECTORS = [
  '[data-nv-run-start]',
  '[data-nv-action="verify"]',
  '[data-nv-verify="full"]',
  '[data-nv-action="ticket-resume"]',
  '[data-nv-action="result-draft"]',
  '[data-nv-action="verify-ai-start"]',
  '[data-nv-action="session-resume"]'
];

var NV_DEMO_WRITE_SELECTORS = [
  '[data-nv-action="stop"]',
  '[data-nv-action="pause"]',
  '[data-nv-action="new-package"]',
  '[data-nv-action="new-bug"]',
  '[data-nv-action="new-feedback"]',
  '[data-nv-action="ticket-ready"]',
  '[data-nv-action="ticket-draft"]',
  '[data-nv-action="ticket-edit"]',
  '[data-nv-action="ticket-state-save"]',
  '[data-nv-action="ticket-delete"]',
  '[data-nv-action="ticket-save"]',
  '[data-nv-action="ticket-copy"]',
  '[data-nv-action="priority-up"]',
  '[data-nv-action="priority-down"]',
  '[data-nv-action="package-close"]',
  '[data-nv-action="result-apply"]',
  '[data-nv-action="result-discard"]',
  '[data-nv-action="verify-save"]',
  '[data-nv-action="verify-reset"]',
  '[data-nv-action="verify-ai-apply"]',
  '[data-nv-action="verify-edit"]',
  '[data-nv-action="init"]',
  '[data-nv-action="type-confirm-yes"]',
  '[data-nv-action="session-limit-save"]',
  '[data-nv-action="github-token-save"]',
  '[data-nv-action="github-token-clear"]',
  '[data-nv-action="github-link"]',
  '[data-nv-action="github-unlink"]',
  '[data-nv-action="github-settings-save"]',
  '[data-nv-action="github-checkout"]',
  '[data-nv-action="github-pull"]',
  '[data-nv-action="github-fetch"]',
  '[data-nv-action="github-push"]',
  '[data-nv-action="github-pr-confirm"]',
  '[data-nv-action="github-pr"]',
  '[data-nv-action="emulator-start"]',
  '[data-nv-action="emulator-stop"]'
];

var nvDemoState = {
  status: null,
  loading: null,
  tour: {
    active: false,
    step: 1,
    cancel: 0,
    visited: {},
    root: null,
    stepsBox: null,
    progress: null,
    prev: null,
    next: null,
    nodes: []
  }
};

/* ---------- Status und Projektaktionen ---------- */

function nvDemoLoadStatus(force) {
  if (!force && nvDemoState.status) return Promise.resolve(nvDemoState.status);
  if (!force && nvDemoState.loading) return nvDemoState.loading;
  nvDemoState.loading = api('/api/demo').then(function (data) {
    nvDemoState.loading = null;
    nvDemoState.status = data || {};
    return nvDemoState.status;
  }, function (error) {
    nvDemoState.loading = null;
    throw error;
  });
  return nvDemoState.loading;
}

function nvDemoStoreStatus(demo) {
  if (!demo || typeof demo !== 'object') return;
  nvDemoState.status = Object.assign({}, nvDemoState.status || {}, demo);
}

function nvDemoLanguageLabel(language) {
  return String(language) === 'de' ? tr('Deutsch') : tr('Englisch');
}

function nvDemoOpen() {
  return api('/api/demo', {action: 'create'}).then(function (result) {
    if (!result || result.ok === false) {
      NV.notify(bt(result && result.message) || tr('Demo konnte nicht angelegt werden'),
        {kind: 'error'});
      return result;
    }
    nvDemoStoreStatus(result.demo);
    NV.navigate('#/project/' + encodeURIComponent(NV_DEMO_NAME) + '/overview');
    if (location.hash === '#/project/' + encodeURIComponent(NV_DEMO_NAME) + '/overview') {
      NV.render();
    }
    return result;
  }, function (error) {
    NV.notify(tr('Demo konnte nicht angelegt werden: ')
      + String(error && error.message || error), {kind: 'error'});
    return null;
  });
}

function nvDemoRemove() {
  return api('/api/demo', {action: 'remove'}).then(function (result) {
    if (!result || result.ok === false) {
      NV.notify(bt(result && result.message) || tr('Demo konnte nicht entfernt werden'),
        {kind: 'error'});
      return result;
    }
    nvDemoStoreStatus(result.demo);
    nvDemoState.status = Object.assign({}, nvDemoState.status || {}, {exists: false});
    nvDemoTourClose();
    toast(tr('Demo entfernt'));
    NV.navigate('#/home');
    if (location.hash === '#/home') NV.render();
    return result;
  }, function (error) {
    NV.notify(tr('Demo konnte nicht entfernt werden: ')
      + String(error && error.message || error), {kind: 'error'});
    return null;
  });
}

function nvDemoIsProject(name) {
  return String(name) === NV_DEMO_NAME;
}

/* ---------- Banner im Demo-Projekt ---------- */

function nvDemoBanner(name, token) {
  if (!nvDemoIsProject(name)) return null;
  var languageNode = el('strong', {'data-nv-demo-language': ''},
    tr('wird geladen …'));
  var note = el('p', {class: 'nv-muted', 'data-nv-demo-language-note': ''},
    tr('Demo-Tickets und Beispiel-Log bleiben in der Sprache, in der sie angelegt wurden: {{language}}. Ein Sprachwechsel lädt nur Tour- und Oberflächentexte neu.',
      {language: tr('wird geladen …')}));
  var start = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-tour-start': '', on: {click: function () { nvDemoTourStart(); }}},
  tr('Tour starten'));
  var remove = el('button', {class: 'nv-btn nv-danger', type: 'button',
    'data-nv-action': 'demo-remove', on: {click: function () { nvDemoRemove(); }}},
  tr('Demo entfernen'));
  var banner = el('section', {class: 'nv-card nv-demo-banner',
    'data-nv-demo-banner': ''},
  el('div', {class: 'nv-demo-banner-head'},
    el('h3', {}, tr('Demo-Projekt')),
    el('span', {class: 'nv-pill'}, tr('schreibgeschützt'))),
  el('p', {}, tr('Dieses Projekt ist nur lesbar. Aktionen, die einen Agenten starten, sind deaktiviert und erklären warum.')),
  note,
  el('div', {class: 'nv-row nv-demo-banner-actions'}, start, remove));

  function update(status) {
    if (!status) return;
    var language = nvDemoLanguageLabel(status.language);
    setTx(languageNode, language);
    setTx(note, tr('Demo-Tickets und Beispiel-Log bleiben in der Sprache, in der sie angelegt wurden: {{language}}. Ein Sprachwechsel lädt nur Tour- und Oberflächentexte neu.',
      {language: language}));
  }

  update(nvDemoState.status);
  nvDemoLoadStatus().then(function (status) {
    if (NV.stale(token)) return;
    update(status);
  }, function () { /* Banner bleibt mit dem letzten Stand sichtbar. */ });
  return banner;
}

/* ---------- Schreibschutz ---------- */

function nvDemoLockButton(button, messageKey) {
  if (!button || !button.getAttribute) return;
  if (!button.disabled) button.disabled = true;
  var message = String(tr(messageKey));
  if (button.getAttribute('title') !== message) {
    setAttrTx(button, 'title', messageKey);
  }
  if (button.getAttribute('aria-disabled') !== 'true') {
    button.setAttribute('aria-disabled', 'true');
  }
  button.setAttribute('data-nv-demo-locked', '');
}

function nvDemoApplyLocks(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll('details[data-nv-more-actions]').forEach(function (node) {
    node.open = true;
  });
  NV_DEMO_AGENT_SELECTORS.forEach(function (selector) {
    root.querySelectorAll(selector).forEach(function (button) {
      nvDemoLockButton(button, NV_DEMO_AGENT_MESSAGE);
    });
  });
  NV_DEMO_WRITE_SELECTORS.forEach(function (selector) {
    root.querySelectorAll(selector).forEach(function (button) {
      nvDemoLockButton(button, NV_DEMO_READ_ONLY_MESSAGE);
    });
  });
  /* Leitfaden-Aktionen tragen keinen eigenen Hook. Der erste Knopf startet
     den Agenten, alle weiteren schreiben direkt in den Leitfaden. */
  root.querySelectorAll('section[data-nv-guide-step-id] .nv-guide-actions button')
    .forEach(function (button) {
      var parent = button.parentNode;
      var first = parent && parent.querySelector('button');
      nvDemoLockButton(button,
        first === button ? NV_DEMO_AGENT_MESSAGE : NV_DEMO_READ_ONLY_MESSAGE);
    });
}

function nvDemoLock(root) {
  if (!root || !root.querySelectorAll) return;
  root.__nvDemoLocked = true;
  nvDemoApplyLocks(root);
  if (root.__nvDemoObserver || typeof MutationObserver !== 'function') return;
  /* Polling und spätere Teil-Updates setzen ``disabled``/``title`` erneut.
     Der Beobachter stellt den Demo-Schreibschutz danach wieder her. */
  root.__nvDemoObserver = new MutationObserver(function () {
    if (!root.__nvDemoLocked) return;
    nvDemoApplyLocks(root);
  });
  root.__nvDemoObserver.observe(root, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['disabled', 'title']
  });
}

function nvDemoRelease(root) {
  if (!root) return;
  root.__nvDemoLocked = false;
  if (root.__nvDemoObserver) {
    root.__nvDemoObserver.disconnect();
    root.__nvDemoObserver = null;
  }
}

/* ---------- Tour ---------- */

/* Station 6 zeigt den echten Chat-Einstieg, ohne ein Chatfenster
   nachzubauen. Die Verfügbarkeit kann asynchron nach dem Seitenaufbau
   eintreffen; deshalb wird der Zustand bei jedem Reveal neu abgeleitet. */
function nvDemoTourAssistantAvailable() {
  return !!(window.NV && NV.chat && typeof NV.chat.available === 'function'
    && NV.chat.available());
}

function nvDemoTourAssistantSync(preview) {
  if (!preview) return;
  var available = nvDemoTourAssistantAvailable();
  preview.disabled = !available;
  if (available) {
    preview.removeAttribute('aria-disabled');
    setAttrTx(preview, 'title', 'Vibe-Assistent öffnen');
    setAttrTx(preview, 'aria-label', 'Vibe-Assistent öffnen');
  } else {
    preview.setAttribute('aria-disabled', 'true');
    setAttrTx(preview, 'title', NV_DEMO_TOUR_ASSISTANT_LOCKED);
    setAttrTx(preview, 'aria-label', NV_DEMO_TOUR_ASSISTANT_LOCKED);
  }
}

function nvDemoTourAssistantPreview() {
  var preview = el('button', {
    class: 'nv-chat-launcher nv-tour-assistant', type: 'button',
    'data-nv-tour-assistant': ''
  },
  el('span', {class: 'nv-chat-launcher-icon', 'aria-hidden': 'true'}, '💬'),
  el('span', {class: 'nv-chat-launcher-text'}, tr('Assistent')));
  preview.addEventListener('click', function () {
    if (!nvDemoTourAssistantAvailable()) return;
    if (window.NV && NV.chat && typeof NV.chat.open === 'function') {
      NV.chat.open();
    }
  });
  nvDemoTourAssistantSync(preview);
  return preview;
}

function nvDemoTourRoot() {
  var tour = nvDemoState.tour;
  if (tour.root && document.body.contains(tour.root)) return tour.root;
  var close = el('button', {class: 'nv-btn nv-ghost nv-compact', type: 'button',
    'data-nv-tour-close': '', 'aria-label': tr('Tour schließen'),
    title: tr('Tour schließen'), on: {click: function () { nvDemoTourClose(); }}},
  '×');
  var head = el('div', {class: 'nv-tour-head'},
    el('h3', {}, tr('Demo-Tour')), close);
  tour.progress = el('p', {class: 'nv-tour-progress', 'data-nv-tour-progress': ''});
  tour.stepsBox = el('div', {class: 'nv-tour-steps'});
  tour.prev = el('button', {class: 'nv-btn nv-secondary', type: 'button',
    'data-nv-tour-prev': '', on: {click: function () { nvDemoTourPrev(); }}},
  tr('Zurück'));
  tour.next = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-tour-next': '', on: {click: function () { nvDemoTourNext(); }}},
  tr('Weiter'));
  var actions = el('div', {class: 'nv-tour-actions'}, tour.prev, tour.next);
  tour.root = el('section', {class: 'nv-tour', 'data-nv-tour': '',
    role: 'dialog', 'aria-label': tr('Demo-Tour'), hidden: ''},
  head, tour.progress, tour.stepsBox, actions);
  document.body.append(tour.root);
  return tour.root;
}

function nvDemoTourBuild() {
  var tour = nvDemoState.tour;
  if (!tour.root || !tour.stepsBox) return;
  tour.stepsBox.replaceChildren();
  tour.nodes = [];
  NV_DEMO_TOUR_STEPS.forEach(function (definition, index) {
    var step = index + 1;
    var node = el('div', {class: 'nv-tour-step',
      'data-nv-tour-step': String(step), hidden: ''},
    el('h4', {}, String(step) + '. ' + tr(definition.title)),
    el('p', {}, tr(definition.text)),
    el('p', {class: 'nv-tour-term'}, NV.term(definition.term)));
    if (definition.term === 'assistant') {
      node.append(nvDemoTourAssistantPreview());
    }
    tour.stepsBox.append(node);
    tour.nodes.push(node);
  });
}

function nvDemoTourReveal(step) {
  var tour = nvDemoState.tour;
  tour.step = step;
  tour.nodes.forEach(function (node, index) {
    if (index + 1 === step) node.removeAttribute('hidden');
    else node.setAttribute('hidden', '');
  });
  var node = tour.nodes[step - 1];
  if (node) nvDemoTourAssistantSync(node.querySelector('[data-nv-tour-assistant]'));
  setTx(tour.progress, tr('Station {{n}} von {{total}}',
    {n: step, total: NV_DEMO_TOUR_STEPS.length}));
  if (tour.prev) tour.prev.disabled = step <= 1;
  if (tour.next) {
    var last = step >= NV_DEMO_TOUR_STEPS.length;
    tour.next.disabled = false;
    setTx(tour.next, last ? tr('Tour beenden') : tr('Weiter'));
  }
}

function nvDemoVisible(node) {
  return !!(node && (node.offsetWidth || node.offsetHeight
    || (node.getClientRects && node.getClientRects().length)));
}

function nvDemoDoneResultReady() {
  var card = document.querySelector('[data-nv-result-card]');
  if (!card || !nvDemoVisible(card)) return false;
  var summary = card.querySelector('[data-nv-result-summary]');
  var criteria = card.querySelector('[data-nv-result-block="criteria"]');
  return !!(summary && criteria
    && String(summary.textContent || '').trim()
    && String(criteria.textContent || '').trim());
}

/* Station 4 bleibt auf der Arbeitsansicht und öffnet die Ergebniskarte des
   fertigen Demo-Tickets. Erst wenn Karte, Zusammenfassung und Kriterien
   sichtbar sind, wird die Station eingeblendet. */
function nvDemoOpenDoneCard() {
  var panel = document.querySelector("section[data-nv-ppanel='work']");
  if (!panel || panel.hasAttribute('hidden')) return false;
  if (nvDemoDoneResultReady()) return true;
  var toggle = panel.querySelector('[data-nv-work-hide-done]');
  if (toggle && toggle.getAttribute('aria-pressed') === 'true') toggle.click();
  var card = panel.querySelector("article[data-nv-ticket][data-nv-state='done']");
  if (!card) return false;
  if (!card.__nvDemoDetailsClicked) {
    card.__nvDemoDetailsClicked = true;
    var details = card.querySelector("[data-nv-action='ticket-details']");
    if (details) details.click();
  }
  return nvDemoDoneResultReady();
}

function nvDemoStepReady(step) {
  if (step === 4) return nvDemoOpenDoneCard();
  var main = document.getElementById('nv-main');
  if (!main) return false;
  if (step === 1) {
    return main.getAttribute('data-nv-view') === 'home'
      && !!main.querySelector('[data-nv-projects]');
  }
  if (step === 2) {
    var work = document.querySelector("section[data-nv-ppanel='work']");
    return !!(work && !work.hasAttribute('hidden'));
  }
  if (step === 3) {
    var output = document.querySelector("section[data-nv-ppanel='output']");
    return !!(output && !output.hasAttribute('hidden'));
  }
  return main.getAttribute('data-nv-view') === 'settings';
}

function nvDemoTourNavigate(step, sequence, done) {
  var definition = NV_DEMO_TOUR_STEPS[step - 1];
  var route = definition.route;
  var started = Date.now();
  if (location.hash !== route) NV.navigate(route);
  var poll = function () {
    var tour = nvDemoState.tour;
    if (!tour.active || sequence !== tour.cancel) return;
    if (nvDemoStepReady(step)) {
      if (typeof done === 'function') done();
      return;
    }
    /* Nach 20 s wird die Station trotzdem gezeigt; die Navigation läuft im
       Hintergrund weiter. So bleibt die Tour auch bei einem langsamen
       Backend bedienbar. */
    if (Date.now() - started > 20000) {
      if (typeof done === 'function') done();
      return;
    }
    setTimeout(poll, 100);
  };
  setTimeout(poll, 60);
}

function nvDemoTourGo(step) {
  var tour = nvDemoState.tour;
  if (!tour.active) return;
  var total = NV_DEMO_TOUR_STEPS.length;
  step = Math.max(1, Math.min(total, Number(step) || 1));
  tour.step = step;
  var sequence = ++tour.cancel;
  if (tour.visited[step]) {
    nvDemoTourReveal(step);
    nvDemoTourNavigate(step, sequence);
    return;
  }
  tour.nodes.forEach(function (node) { node.setAttribute('hidden', ''); });
  nvDemoTourNavigate(step, sequence, function () {
    if (!tour.active || sequence !== tour.cancel) return;
    tour.visited[step] = true;
    nvDemoTourReveal(step);
  });
}

function nvDemoTourStart() {
  var tour = nvDemoState.tour;
  nvDemoTourRoot();
  tour.active = true;
  tour.step = 1;
  tour.visited = {};
  tour.cancel += 1;
  tour.root.hidden = false;
  nvDemoTourBuild();
  tour.nodes.forEach(function (node) { node.setAttribute('hidden', ''); });
  nvDemoTourGo(1);
}

function nvDemoTourNext() {
  var tour = nvDemoState.tour;
  if (!tour.active) return;
  if (tour.step >= NV_DEMO_TOUR_STEPS.length) {
    /* Während der Navigation zur letzten Station sind alle Knoten verborgen;
       ein Klick im In-flight-Fenster darf die Tour nicht vorzeitig schließen. */
    var last = tour.nodes[NV_DEMO_TOUR_STEPS.length - 1];
    if (!last || last.hasAttribute('hidden')) return;
    nvDemoTourClose();
    return;
  }
  nvDemoTourGo(tour.step + 1);
}

function nvDemoTourPrev() {
  var tour = nvDemoState.tour;
  if (!tour.active || tour.step <= 1) return;
  nvDemoTourGo(tour.step - 1);
}

function nvDemoTourClose() {
  var tour = nvDemoState.tour;
  tour.active = false;
  tour.cancel += 1;
  if (tour.root) tour.root.hidden = true;
}

NV.demo = {
  status: function () { return nvDemoLoadStatus(false); },
  refresh: function () { return nvDemoLoadStatus(true); },
  open: nvDemoOpen,
  remove: nvDemoRemove,
  isProject: nvDemoIsProject,
  banner: nvDemoBanner,
  lock: nvDemoLock,
  release: nvDemoRelease,
  start: nvDemoTourStart,
  next: nvDemoTourNext,
  prev: nvDemoTourPrev,
  close: nvDemoTourClose
};

/* Sprachwechsel: die Tour wird aus den neuen tr()-Texten neu aufgebaut und
   behält ihre Station; Banner und gesperrte Titel übersetzt der reguläre
   retranslateDOM-Lauf. */
window.addEventListener('vibe:langchange', function () {
  if (!nvDemoState.tour.active) return;
  nvDemoTourBuild();
  nvDemoTourReveal(nvDemoState.tour.step);
});

/* GH-295: Texte der Demo, Tour und Sperren (Schlüssel = deutscher Quelltext). */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'wird geladen …': 'loading …',
      'Englisch': 'English',
      'Deutsch': 'German',
      'Tour starten': 'Start tour',
      'Demo entfernen': 'Remove demo',
      'Demo-Projekt': 'Demo project',
      'schreibgeschützt': 'read-only',
      'Dieses Projekt ist nur lesbar. Aktionen, die einen Agenten starten, sind deaktiviert und erklären warum.':
        'This project is read-only. Actions that start an agent are disabled and explain why.',
      'Demo-Tickets und Beispiel-Log bleiben in der Sprache, in der sie angelegt wurden: {{language}}. Ein Sprachwechsel lädt nur Tour- und Oberflächentexte neu.':
        'Demo tickets and the sample log stay in the language they were created in: {{language}}. Switching the language only reloads tour and interface texts.',
      'Demo konnte nicht angelegt werden': 'The demo could not be created',
      'Demo konnte nicht angelegt werden: ': 'The demo could not be created: ',
      'Demo entfernt': 'Demo removed',
      'Demo konnte nicht entfernt werden': 'The demo could not be removed',
      'Demo konnte nicht entfernt werden: ': 'The demo could not be removed: ',
      'Demo-Tour': 'Demo tour',
      'Tour schließen': 'Close tour',
      'Station {{n}} von {{total}}': 'Stop {{n}} of {{total}}',
      'Zurück': 'Back',
      'Weiter': 'Next',
      'Tour beenden': 'End tour',
      'Projektliste': 'Project list',
      'Hier findest du alle Projekte. Das Demo-Projekt liegt im Runtime-Bereich und lässt sich jederzeit wieder entfernen.':
        'Here you find all projects. The demo project lives in the runtime area and can be removed at any time.',
      'Ticketbrett': 'Ticket board',
      'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung. Jedes Paket ist eine abgegrenzte Aufgabe.':
        'The board shows work packages in draft, ready and in progress. Each package is a bounded task.',
      'Run-Ausgabe': 'Run output',
      'Hier steht das Protokoll des letzten Laufs. Ein Run ist ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.':
        'This shows the log of the last run. A run is one pass in which an agent works on a work package.',
      'Ergebniskarte': 'Result card',
      'Die Ergebniskarte fasst Änderungen, Akzeptanzkriterien und den Nachweis zusammen. Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.':
        'The result card summarises changes, acceptance criteria and evidence. A finished agent does not yet mean the change has been applied.',
      'Einstellungen': 'Settings',
      'In den Einstellungen verwaltest du Anbieter, Modelle, MCP-Werkzeuge und die Sandbox.':
        'In settings you manage providers, models, MCP tools and the sandbox.',
      'Vibe-Assistent': 'Vibe assistant',
      'Der Vibe-Assistent ist ein schwebendes Chat-Fenster unten rechts. Er beantwortet Fragen zu Vibe und deinen Projekten und nutzt dafür den globalen Vibe-Agenten. Ohne einen globalen Vibe-Agenten bleibt der Einstieg verborgen.':
        'The Vibe assistant is a floating chat window in the bottom right. It answers questions about Vibe and your projects and uses the global vibe agent for that. Without a global vibe agent, the entry point stays hidden.',
      'Assistent': 'Assistant',
      'Der Assistent erscheint erst mit einem globalen Vibe-Agenten.':
        'The assistant only appears with a global vibe agent.',
      'In der Demo startet kein echter Lauf.': 'No real run starts in the demo.',
      'Das Demo-Projekt ist schreibgeschützt.': 'The demo project is read-only.',
      'Demo ansehen': 'View demo'
    },
    de: {
      'wird geladen …': 'wird geladen …',
      'Englisch': 'Englisch',
      'Deutsch': 'Deutsch',
      'Tour starten': 'Tour starten',
      'Demo entfernen': 'Demo entfernen',
      'Demo-Projekt': 'Demo-Projekt',
      'schreibgeschützt': 'schreibgeschützt',
      'Dieses Projekt ist nur lesbar. Aktionen, die einen Agenten starten, sind deaktiviert und erklären warum.':
        'Dieses Projekt ist nur lesbar. Aktionen, die einen Agenten starten, sind deaktiviert und erklären warum.',
      'Demo-Tickets und Beispiel-Log bleiben in der Sprache, in der sie angelegt wurden: {{language}}. Ein Sprachwechsel lädt nur Tour- und Oberflächentexte neu.':
        'Demo-Tickets und Beispiel-Log bleiben in der Sprache, in der sie angelegt wurden: {{language}}. Ein Sprachwechsel lädt nur Tour- und Oberflächentexte neu.',
      'Demo konnte nicht angelegt werden': 'Demo konnte nicht angelegt werden',
      'Demo konnte nicht angelegt werden: ': 'Demo konnte nicht angelegt werden: ',
      'Demo entfernt': 'Demo entfernt',
      'Demo konnte nicht entfernt werden': 'Demo konnte nicht entfernt werden',
      'Demo konnte nicht entfernt werden: ': 'Demo konnte nicht entfernt werden: ',
      'Demo-Tour': 'Demo-Tour',
      'Tour schließen': 'Tour schließen',
      'Station {{n}} von {{total}}': 'Station {{n}} von {{total}}',
      'Zurück': 'Zurück',
      'Weiter': 'Weiter',
      'Tour beenden': 'Tour beenden',
      'Projektliste': 'Projektliste',
      'Hier findest du alle Projekte. Das Demo-Projekt liegt im Runtime-Bereich und lässt sich jederzeit wieder entfernen.':
        'Hier findest du alle Projekte. Das Demo-Projekt liegt im Runtime-Bereich und lässt sich jederzeit wieder entfernen.',
      'Ticketbrett': 'Ticketbrett',
      'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung. Jedes Paket ist eine abgegrenzte Aufgabe.':
        'Das Brett zeigt Arbeitspakete in Entwurf, Bereit und In Umsetzung. Jedes Paket ist eine abgegrenzte Aufgabe.',
      'Run-Ausgabe': 'Run-Ausgabe',
      'Hier steht das Protokoll des letzten Laufs. Ein Run ist ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.':
        'Hier steht das Protokoll des letzten Laufs. Ein Run ist ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.',
      'Ergebniskarte': 'Ergebniskarte',
      'Die Ergebniskarte fasst Änderungen, Akzeptanzkriterien und den Nachweis zusammen. Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.':
        'Die Ergebniskarte fasst Änderungen, Akzeptanzkriterien und den Nachweis zusammen. Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.',
      'Einstellungen': 'Einstellungen',
      'In den Einstellungen verwaltest du Anbieter, Modelle, MCP-Werkzeuge und die Sandbox.':
        'In den Einstellungen verwaltest du Anbieter, Modelle, MCP-Werkzeuge und die Sandbox.',
      'Vibe-Assistent': 'Vibe-Assistent',
      'Der Vibe-Assistent ist ein schwebendes Chat-Fenster unten rechts. Er beantwortet Fragen zu Vibe und deinen Projekten und nutzt dafür den globalen Vibe-Agenten. Ohne einen globalen Vibe-Agenten bleibt der Einstieg verborgen.':
        'Der Vibe-Assistent ist ein schwebendes Chat-Fenster unten rechts. Er beantwortet Fragen zu Vibe und deinen Projekten und nutzt dafür den globalen Vibe-Agenten. Ohne einen globalen Vibe-Agenten bleibt der Einstieg verborgen.',
      'Assistent': 'Assistent',
      'Der Assistent erscheint erst mit einem globalen Vibe-Agenten.':
        'Der Assistent erscheint erst mit einem globalen Vibe-Agenten.',
      'In der Demo startet kein echter Lauf.': 'In der Demo startet kein echter Lauf.',
      'Das Demo-Projekt ist schreibgeschützt.': 'Das Demo-Projekt ist schreibgeschützt.',
      'Demo ansehen': 'Demo ansehen'
    }
  });
}
