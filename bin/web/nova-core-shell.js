/* Nova core shell — router, chrome, login, bell, questions and boot. */


/* ---------- Router: Hash → Ansicht, mit RENDER_TOKEN gegen Rennen ---------- */

window.RENDER_TOKEN = 0;
window.authorized = false;

function route() {
  var hash = (location.hash || '').replace(/^#\/?/, '');
  var parts = hash.split('/').filter(function (part) { return !!part; });
  var head = parts[0] || 'home';
  try {
    if (head === 'project' && parts[1]) {
      return {view: 'project', name: decodeURIComponent(parts[1]), tab: parts[2] || 'overview'};
    }
    if (head === 'teams') {
      return {view: 'agents', tab: 'teams'};
    }
    if (head === 'agents') {
      return {view: 'agents', tab: 'agents',
        name: parts[1] ? decodeURIComponent(parts[1]) : null};
    }
    if (head === 'models') {
      return {view: 'agents', tab: 'models'};
    }
    if (head === 'activity') return {view: 'activity'};
    if (head === 'setup') return {view: 'setup', step: parts[1] || null};
    if (head === 'evaluations') return {view: 'evaluations'};
    if (head === 'glossary') return {view: 'glossary'};
    if (head === 'settings') return {view: 'settings'};
  } catch (e) { /* defekter Hash fällt auf home zurück */ }
  return {view: 'home'};
}

NV.navigate = function (hash) { location.hash = hash; };

/* GH-291: Die Assistenten-Schritte folgen der serverseitig gespeicherten
   Sprache. Eine lokale Sprachwahl (Einstellungen, Sprachumschalter) hat
   Vorrang und wird im laufenden Dokument nicht wieder überschrieben. */
var NV_LANG_SYNC = {explicit: false, busy: false, suppressRender: false};

async function syncServerLanguage() {
  if (NV_LANG_SYNC.explicit || NV_LANG_SYNC.busy) return;
  var engine = i18n();
  if (!engine || typeof engine.set !== 'function'
      || typeof engine.current !== 'function') return;
  NV_LANG_SYNC.busy = true;
  try {
    var data = await api('/api/language');
    var value = data && data.language;
    if (value && engine.current() !== value) {
      NV_LANG_SYNC.suppressRender = true;
      try { engine.set(value); }
      finally { NV_LANG_SYNC.suppressRender = false; }
    }
  } catch (error) {
    /* Ohne Serverantwort bleibt die aktuelle Sprache sichtbar. */
  } finally {
    NV_LANG_SYNC.busy = false;
  }
}

function render(options) {
  return Promise.resolve().then(async function () {
    // Die Glocke darf nicht über einen Routenwechsel hinweg offen bleiben.
    closeBellPanel();
    if (!authorized) { showLogin(); return; }
    var context = route();
    if (context.view === 'setup') await syncServerLanguage();
    RENDER_TOKEN++;
    var token = RENDER_TOKEN;
    var main = document.getElementById('nv-main');
    /* GH-295: Der Demo-Schreibschutz gilt nur für die Demo-Projektansicht.
       Beim Wechsel in eine andere Ansicht wird der Beobachter gelöst; die
       Demo-Projektansicht selbst setzt ihn nach dem Laden neu. */
    if (window.NV && NV.demo
        && !(context.view === 'project' && NV.demo.isProject(context.name))) {
      NV.demo.release(main);
    }
    main.setAttribute('data-nv-view', context.view);
    document.querySelectorAll('[data-nv-nav]').forEach(function (button) {
      if (button.getAttribute('data-nv-nav') === context.view) {
        button.setAttribute('aria-current', 'page');
      } else {
        button.removeAttribute('aria-current');
      }
    });
    var renderer = NV.views[context.view] || NV.views.home;
    context.soft = !!(options && options.soft);
    return Promise.resolve(renderer(context, token)).then(function () {
      if (token === RENDER_TOKEN) enhanceView(main);
    }).catch(function (error) {
      if (token !== RENDER_TOKEN) return;
      NV.notify(tr('Ansicht konnte nicht geladen werden: ')
        + String(error && error.message || error), {kind: 'error'});
    });
  });
}
NV.render = render;

/* ---------- Kopfzeile, Anmeldung und Benachrichtigungen ---------- */

var NAV_KEYS = {home: 'Start', agents: 'Agenten & Teams', activity: 'Aktivität',
  evaluations: 'Auswertungen', settings: 'Globale Einstellungen'};

/* GH-257: Die Agentenansicht heißt „Agenten & Teams“. */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {'Agenten & Teams': 'Agents & Teams',
      'Keine Sandbox aktiv – Agenten ohne Schreibgrenze': 'No sandbox active – agents without a write boundary',
      'Sandbox nicht verfügbar – Agenten ohne Schreibgrenze': 'Sandbox not available – agents without a write boundary',
      'Sandbox nicht verfügbar': 'Sandbox not available',
      'Kein zentraler Vibe-Agent definiert.': 'No central Vibe agent is defined.',
      'Agenten öffnen': 'Open agents',
      'Globale Einstellungen': 'Global settings',
      'Theme': 'Theme',
      'Theme wechseln': 'Toggle theme',
      'Animation': 'Animations',
      'Meldungen': 'Notifications',
      'Meldungen anzeigen': 'Show notifications',
      'Prüfung bestanden': 'Check passed',
      'Prüfung fehlgeschlagen': 'Check failed',
      'Keine Sandbox': 'No sandbox'},
    de: {'Agenten & Teams': 'Agenten & Teams',
      'Keine Sandbox aktiv – Agenten ohne Schreibgrenze': 'Keine Sandbox aktiv – Agenten ohne Schreibgrenze',
      'Sandbox nicht verfügbar – Agenten ohne Schreibgrenze': 'Sandbox nicht verfügbar – Agenten ohne Schreibgrenze',
      'Sandbox nicht verfügbar': 'Sandbox nicht verfügbar',
      'Kein zentraler Vibe-Agent definiert.': 'Kein zentraler Vibe-Agent definiert.',
      'Agenten öffnen': 'Agenten öffnen',
      'Globale Einstellungen': 'Globale Einstellungen',
      'Theme': 'Darstellung',
      'Theme wechseln': 'Darstellung wechseln',
      'Animation': 'Animation',
      'Meldungen': 'Meldungen',
      'Meldungen anzeigen': 'Meldungen anzeigen',
      'Prüfung bestanden': 'Prüfung bestanden',
      'Prüfung fehlgeschlagen': 'Prüfung fehlgeschlagen',
      'Keine Sandbox': 'Keine Sandbox'}
  });
}

/* F34: Die fünf Navigationspunkte bleiben dauerhaft in der Kopfzeile. Die
   leere aside.nv-side wird nicht mehr als Nav-Container verwendet. */

/* Neutraler Leerzustand für die neue Route, bis WP3 die Ansicht liefert. */
NV.views.evaluations = function (context, token) {
  if (NV.stale(token)) return;
  document.getElementById('nv-main').replaceChildren(
    el('section', {class: 'nv-card'},
      el('h2', {}, tr('Auswertungen')),
      el('p', {class: 'nv-muted'},
        tr('Auswertungen sind hier noch nicht verfügbar.'))));
};

/* GH-291/GH-494: Gemeinsame Sandbox-Warnung. Sie erscheint, solange die
   Plattform keine Sandbox anbietet, oder wenn eine Zustimmung gespeichert
   ist und für kein Projekt eine Sandbox aktiv ist. Bei nicht verfügbarer
   Plattform bleibt sie unabhängig von der Zustimmung sichtbar. */
NV.applySandboxWarning = function (data) {
  var button = document.querySelector('[data-nv-sandbox-warning]');
  if (!button) return;
  var platform = data && data.platform && typeof data.platform === 'object'
    ? data.platform : {};
  var unavailable = platform.available === false;
  var consent = !!(data && data.consent && data.consent.given);
  var projects = data && Array.isArray(data.projects) ? data.projects : [];
  var active = projects.some(function (project) {
    var sandbox = project && project.sandbox && typeof project.sandbox === 'object'
      ? project.sandbox : {};
    if (typeof sandbox.enabled === 'boolean') return sandbox.enabled;
    var state = String(sandbox.state || '');
    return state === 'on' || state === '1' || state === 'true' || state === 'yes';
  });
  var label = button.querySelector('[data-nv-sandbox-label]');
  if (unavailable) {
    setChromeLabel(button, 'Sandbox nicht verfügbar – Agenten ohne Schreibgrenze');
    if (label) setTx(label, tr('Sandbox nicht verfügbar'));
  } else {
    setChromeLabel(button, 'Keine Sandbox aktiv – Agenten ohne Schreibgrenze');
    if (label) setTx(label, tr('Keine Sandbox'));
  }
  button.hidden = !(unavailable || (consent && !active));
};

NV.refreshSandboxWarning = function () {
  return api('/api/setup/security').then(function (data) {
    NV.applySandboxWarning(data);
    return data;
  }).catch(function () { return null; });
};

/* GH-323: globale Warnung, solange kein zentraler Vibe-Agent definiert ist.
   Der Status kommt frisch aus /api/vibe_agent; Name entscheidet, nicht das
   Modell (ein definierter Agent ohne Modell wird in der Karte gewarnt). */
var NV_VIBE_AGENT_NAME = null;
NV.applyVibeAgentWarning = function (status) {
  var banner = document.querySelector('[data-nv-vibe-agent-warning]');
  var name = status && typeof status === 'object'
    ? String(status.name || '').trim() : '';
  if (banner) banner.hidden = !!name;
  var changed = NV_VIBE_AGENT_NAME !== null && NV_VIBE_AGENT_NAME !== name;
  NV_VIBE_AGENT_NAME = name;
  /* GH-342: Der Chat-Launcher folgt dem zentralen Agenten auch ohne Reload. */
  if (window.NV && NV.chat && typeof NV.chat.refresh === 'function') {
    var recover = !!name && typeof NV.chat.available === 'function'
      && !NV.chat.available();
    if (changed || recover) NV.chat.refresh();
  }
};

NV.refreshVibeAgentWarning = function () {
  return api('/api/vibe_agent').then(function (status) {
    NV.applyVibeAgentWarning(status);
    return status;
  }).catch(function () { return null; });
};

function initChrome() {
  var skip = document.querySelector('.nv-skip');
  if (skip) setTx(skip, tr('Zum Inhalt springen'));
  var toggle = document.querySelector('[data-nv-nav-toggle]');
  if (toggle) {
    setChromeLabel(toggle, 'Menü', '☰');
    toggle.addEventListener('click', function () {
      var open = toggle.getAttribute('aria-expanded') === 'true';
      toggle.setAttribute('aria-expanded', open ? 'false' : 'true');
    });
    /* Der Dimmer ist nur mobil sichtbar; ein Tippen darauf schließt das Menü
       über genau dasselbe Attribut, das auch seine Sichtbarkeit steuert. */
    var scrim = document.querySelector('[data-nv-nav-scrim]');
    if (scrim) scrim.addEventListener('click', function () {
      toggle.setAttribute('aria-expanded', 'false');
    });
  }
  var nav = document.querySelector('[data-nv-navs]');
  if (nav) setAttrTx(nav, 'aria-label', 'Navigation');
  document.querySelectorAll('[data-nv-nav]').forEach(function (button) {
    var view = button.getAttribute('data-nv-nav');
    setTx(button, tr(NAV_KEYS[view] || 'Start'));
    button.addEventListener('click', function () { NV.navigate('#/' + view); });
  });
  var animToggle = document.querySelector('[data-nv-anim-toggle]');
  if (animToggle) {
    animToggle.checked = document.documentElement.getAttribute('data-animations') !== 'off';
    setAnimLabel(animToggle);
    animToggle.addEventListener('change', function () {
      NV.setAnimations(animToggle.checked);
      setAnimLabel(animToggle);
    });
  }
  var animLabel = document.querySelector('[data-nv-anim-label]');
  if (animLabel) setTx(animLabel, tr('Animation'));
  var themeToggle = document.querySelector('[data-nv-theme-toggle]');
  if (themeToggle) {
    setChromeLabel(themeToggle, 'Theme wechseln');
    var themeLabel = themeToggle.querySelector('[data-nv-theme-label]');
    if (themeLabel) setTx(themeLabel, tr('Theme'));
    themeToggle.addEventListener('click', function () { NV.toggleTheme(); });
  }
  var sandboxWarning = document.querySelector('[data-nv-sandbox-warning]');
  if (sandboxWarning) {
    setChromeLabel(sandboxWarning, 'Keine Sandbox aktiv – Agenten ohne Schreibgrenze');
    var sandboxLabel = sandboxWarning.querySelector('[data-nv-sandbox-label]');
    if (sandboxLabel) setTx(sandboxLabel, tr('Keine Sandbox'));
    sandboxWarning.addEventListener('click', function () {
      NV.navigate('#/setup/security');
    });
  }
  var vibeWarning = document.querySelector('[data-nv-vibe-agent-warning]');
  if (vibeWarning) {
    var vibeWarningText = vibeWarning.querySelector('[data-nv-vibe-agent-warning-text]');
    if (vibeWarningText) {
      setTx(vibeWarningText, tr('Kein zentraler Vibe-Agent definiert.'));
    }
    var vibeWarningLink = vibeWarning.querySelector('[data-nv-vibe-agent-warning-link]');
    if (vibeWarningLink) {
      setTx(vibeWarningLink, tr('Agenten öffnen'));
      vibeWarningLink.addEventListener('click', function () {
        NV.navigate('#/agents');
      });
    }
  }
  var setupLink = document.querySelector('[data-nv-setup-link]');
  if (setupLink) {
    setAttrTx(setupLink, 'aria-label', 'Einrichtung');
    setAttrTx(setupLink, 'title', 'Einrichtung öffnen');
    var setupLabel = setupLink.querySelector('[data-nv-setup-label]');
    if (setupLabel) setTx(setupLabel, tr('Einrichtung'));
    setupLink.addEventListener('click', function () { NV.navigate('#/setup'); });
  }
  var questionsButton = document.querySelector('[data-nv-questions-button]');
  if (questionsButton) {
    var label = questionsButton.querySelector('.nv-questions-label');
    if (label) setTx(label, tr('Fragen'));
    setChromeLabel(questionsButton, 'Fragen');
    questionsButton.addEventListener('click', function () { NV.questions.openInbox(); });
  }
  var banner = document.querySelector('[data-nv-question-banner]');
  if (banner) {
    // Der Inhalt wird bei jedem Poll neu gezeichnet → Delegation.
    banner.addEventListener('click', function (event) {
      if (event.target.closest('[data-nv-question-banner-open]')) {
        NV.questions.openInbox();
      }
    });
  }
  var contextClose = document.querySelector('[data-nv-context-close]');
  if (contextClose) {
    setChromeLabel(contextClose, 'Kontext schließen', '×');
    contextClose.addEventListener('click', function () { NV.context.close(); });
  }
  var bell = document.querySelector('[data-nv-bell]');
  if (bell) {
    setChromeLabel(bell, 'Meldungen anzeigen');
    var bellLabel = bell.querySelector('[data-nv-bell-label]');
    if (bellLabel) setTx(bellLabel, tr('Meldungen'));
    bell.addEventListener('click', function (event) {
      event.stopPropagation();
      var panel = document.querySelector('[data-nv-bell-panel]');
      if (!panel) return;
      var shouldOpen = panel.hidden;
      closeBellPanel();
      if (shouldOpen) {
        panel.hidden = false;
        bell.setAttribute('aria-expanded', 'true');
        bell.classList.add('is-open');
      }
    });
    var panel = document.querySelector('[data-nv-bell-panel]');
    if (panel) {
      // Der Schließen-Knopf wird bei jedem Refresh neu gebaut → Delegation.
      panel.addEventListener('click', function (event) {
        if (event.target.closest('[data-nv-bell-close]')) {
          closeBellPanel();
          bell.focus();
        } else if (event.target.closest('[data-nv-bell-clear]')) {
          event.stopPropagation();
          NV.clearNotifications();
        }
      });
    }
  }
  // Klick außerhalb und Escape schließen die Glocke zuverlässig.
  document.addEventListener('click', function (event) {
    var panel = document.querySelector('[data-nv-bell-panel]');
    if (!panel || panel.hidden) return;
    var wrap = document.querySelector('.nv-bell-wrap');
    if (wrap && wrap.contains(event.target)) return;
    closeBellPanel();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    closeBellPanel();
  });
  window.addEventListener('hashchange', function () {
    // GH-67: Ein Routenwechsel schließt alle Sidebars (Kontext und
    // Bearbeitungsansicht); sonst blockiert ein Scrim die neue Seite.
    NV.sidebar.closeAll();
    render();
  });
  window.addEventListener('vibe:langchange', function () {
    if (!NV_LANG_SYNC.suppressRender) NV_LANG_SYNC.explicit = true;
    retranslateDOM();
    if (NV_LANG_SYNC.suppressRender) return;
    setTimeout(function () { render(); }, 20);
  });
  window.addEventListener('nv:featureschange', function (event) {
    if (event && event.detail && event.detail.source === 'settings') return;
    var scroll = window.scrollY;
    var pending = render();
    if (pending && typeof pending.then === 'function') {
      pending.then(function () { window.scrollTo(0, scroll); });
    }
  });
  var scheme = media('(prefers-color-scheme: dark)');
  if (scheme && scheme.addEventListener) {
    scheme.addEventListener('change', function () {
      if (NV.themePreference() === 'auto') applyTheme();
    });
  }
  window.addEventListener('unhandledrejection', function (event) {
    if (event && event.preventDefault) event.preventDefault();
    NV.notify(tr('Aktion fehlgeschlagen: ')
      + String(event && event.reason && event.reason.message
        || event && event.reason || ''), {kind: 'error'});
  });
  // Die Schublade sofort mit Kopf, Erklärung und Aktion füllen; die Live-
  // Quellen kommen anschließend asynchron über refreshBell().
  renderBell();
  /* Auf Tabletbreiten wächst die Kopfzeile durch umbrechende Nav-Knöpfe über
     das Token hinaus. Sticky-Leisten, Anker-Marge und Toasts richten sich
     deshalb nach der gemessenen Höhe; ein Beobachter folgt Breiten- und
     Sprachwechseln. */
  var header = document.querySelector('header.nv-top');
  if (header) {
    syncTopHeight();
    if (typeof ResizeObserver === 'function') {
      new ResizeObserver(syncTopHeight).observe(header);
    } else {
      window.addEventListener('resize', syncTopHeight);
    }
  }
}

function syncTopHeight() {
  var header = document.querySelector('header.nv-top');
  if (!header) return;
  var height = header.offsetHeight;
  if (height > 0) {
    document.documentElement.style.setProperty('--nv-top-h', height + 'px');
  }
}

function showLogin() {
  authorized = false;
  var input = el('input', {type: 'password', 'data-nv-login-input': '',
    placeholder: tr('Kennwort oder Token'), 'aria-label': tr('Kennwort oder Token')});
  var submit = function () { doLogin(input); };
  var button = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-login-submit': '', on: {click: submit}}, tr('Anmelden'));
  input.addEventListener('keydown', function (event) {
    if (event.key === 'Enter') { event.preventDefault(); submit(); }
  });
  var card = el('div', {class: 'nv-card nv-login', 'data-nv-login': ''},
    el('h2', {}, tr('Anmeldung')),
    el('p', {class: 'nv-muted'}, tr('Diese Oberfläche ist geschützt. Bitte Kennwort oder Token eingeben.')),
    el('label', {}, tr('Kennwort oder Token')), input,
    el('div', {class: 'nv-row'}, button));
  document.getElementById('nv-main').replaceChildren(card);
  input.focus();
}

async function doLogin(input) {
  var value = String(input.value || '').trim();
  if (!value) { input.focus(); return; }
  try {
    // Ein Eingabefeld für beides: der Server prüft zuerst das Token und fällt
    // sonst auf das Kennwort zurück. Keiner der Werte erscheint in einer Meldung.
    var result = await api('/api/login', {token: value, password: value});
    if (result.ok) {
      authorized = true;
      await render();
      refreshBell();
      NV.refreshSandboxWarning();
    } else {
      NV.notify(bt(result.message) || tr('Anmeldung fehlgeschlagen.'),
        {kind: 'error'});
    }
  } catch (error) {
    NV.notify(tr('Anmeldung fehlgeschlagen: ')
      + String(error && error.message || error), {kind: 'error'});
  }
}
NV.logout = function () {
  api('/api/logout', {}).catch(function () {}).then(function () {
    authorized = false;
    showLogin();
  });
};

/* Die Glocke hat genau einen offenen Zustand: Panel sichtbar, aria-expanded
   und Marker am Knopf. Alles andere (Route, Außenklick, Escape, Schließen)
   ruft diesen einen Reset — damit bleibt kein Zustand zurück. */
function closeBellPanel() {
  var panel = document.querySelector('[data-nv-bell-panel]');
  var bell = document.querySelector('[data-nv-bell]');
  if (panel) panel.hidden = true;
  if (bell) {
    bell.removeAttribute('aria-expanded');
    bell.classList.remove('is-open');
  }
}
NV.closeBellPanel = closeBellPanel;

/* Gemeinsame Momentaufnahme für Glocke und Aktivitäts-Kacheln. Quellen sind
   offene Fragen, Läufe (/api/projects) und blockierte Pakete (/api/project je
   Projekt mit offenen Einträgen). Der Detailaufruf ist bewusst auf Projekte
   mit offenen Einträgen beschränkt; die Ansicht bleibt dadurch auch bei vielen
   Projekten klein. Ein fehlgeschlagener Detailaufruf darf die übrigen Quellen
   nicht verdecken. */
NV.pulse = async function pulse() {
  var questions = await api('/api/questions');
  var projects = await api('/api/projects');
  var rows = projects || [];
  var running = rows.filter(function (row) { return row && !!row.running; });
  var failed = rows.filter(function (row) {
    return row && row.run && String(row.run.state || '') === 'failed';
  });
  var withOpen = rows.filter(function (row) { return row && (row.open || 0) > 0; });
  var details = await Promise.all(withOpen.map(function (row) {
    return api('/api/project?name=' + encodeURIComponent(String(row.name)))
      .then(function (data) { return {name: String(row.name), tickets: (data && data.tickets) || []}; })
      .catch(function () { return {name: String(row.name), tickets: []}; });
  }));
  var blocked = [];
  details.forEach(function (detail) {
    detail.tickets.forEach(function (ticket) {
      if (String(ticket && ticket.state || '') === 'BLOCKIERT') {
        blocked.push({project: detail.name, id: String(ticket.id || ''),
          title: String(ticket.title || ticket.id || '')});
      }
    });
  });
  /* GH-460: Abgeschlossene manuelle Prüfläufe als Live-Hinweise einsammeln;
     ein fehlgeschlagener Prüfabruf darf die übrigen Quellen nicht verdecken. */
  var verifies = await Promise.all(rows.map(function (row) {
    var name = String((row && row.name) || '');
    if (!name) return Promise.resolve(null);
    return api('/api/verify?name=' + encodeURIComponent(name))
      .then(function (data) {
        if (!data || data.ok === false || !data.verify) return null;
        var verify = data.verify;
        var state = String(verify.state || '');
        if (state !== 'passed' && state !== 'failed') return null;
        return {
          name: name,
          state: state,
          mode: String(verify.mode || ''),
          started_at: verify.started_at ? String(verify.started_at) : '',
          finished_at: verify.finished_at ? String(verify.finished_at) : '',
          exit_code: typeof verify.exit_code === 'number' ? verify.exit_code : null
        };
      })
      .catch(function () { return null; });
  }));
  var verifications = verifies.filter(function (item) { return !!item; });
  return {questions: (questions && questions.questions) || [], projects: rows,
    running: running, failed: failed, blocked: blocked,
    verifications: verifications};
};

/* ---------- Glocke: gespeicherte Einträge + ausblendbare Live-Einträge ---------- */

var LIVE_KEY = 'nv-dismissed-live';
window.lastPulse = {questions: [], blocked: [], failed: [], running: [],
  verifications: []};

function readDismissedLive() {
  var data = readSessionJSON(LIVE_KEY, []);
  return Array.isArray(data) ? data.map(String) : [];
}
function saveDismissedLive(keys) { saveSessionJSON(LIVE_KEY, keys); }

/* Live-Einträge tragen stabile Keys, damit das Ausblenden nur die Glocke
   betrifft: Zähler in Kopfzeile und Banner bleiben bis zur Antwort stehen. */
function liveRows(pulseData) {
  var p = pulseData || lastPulse;
  var rows = [];
  ((p && p.questions) || []).forEach(function (question) {
    var id = String((question && question.id) || '');
    if (!id) return;
    rows.push({key: 'question:' + id, kind: 'question',
      text: tr('Frage') + ': ' + String(question.text || ''),
      sub: String(question.project || ''), question: question, href: ''});
  });
  ((p && p.blocked) || []).forEach(function (item) {
    var id = String((item && (item.id || item.title)) || '');
    rows.push({key: 'blocked:' + id, kind: 'blocked',
      text: tr('Blockiert') + ': ' + id, sub: String((item && item.project) || ''),
      href: '#/project/' + encodeURIComponent(String((item && item.project) || '')) + '/work'});
  });
  ((p && p.failed) || []).forEach(function (item) {
    var name = String((item && item.name) || '');
    var run = (item && item.run) || {};
    var cls = String(run.error_class || '');
    if (cls && typeof NV.errorText === 'function' && NV.ERROR_HELP[cls]) {
      var vars = NV.errorVars(cls, run);
      rows.push({key: 'failed:' + name, kind: 'failed',
        text: NV.errorText(cls, vars),
        sub: String(run.run_id || ''),
        raw: String(run.log_tail || run.note || ''),
        href: NV.errorTarget(cls, {name: name}),
        action: NV.errorAction(cls, vars),
        errorClass: cls});
      return;
    }
    rows.push({key: 'failed:' + name, kind: 'failed',
      text: tr('Lauf fehlgeschlagen') + ': ' + name,
      sub: String(run.run_id || ''),
      href: '#/project/' + encodeURIComponent(name) + '/output'});
  });
  ((p && p.verifications) || []).forEach(function (item) {
    var name = String((item && item.name) || '');
    var state = String((item && item.state) || '');
    if (!name || (state !== 'passed' && state !== 'failed')) return;
    var failed = state === 'failed';
    var stamp = String((item && item.started_at) || '') + ':'
      + String((item && item.finished_at) || '');
    rows.push({
      key: 'verify:' + name + ':' + state + ':'
        + String((item && item.mode) || '') + ':' + stamp,
      kind: failed ? 'failed' : 'passed',
      text: (failed ? tr('Prüfung fehlgeschlagen') : tr('Prüfung bestanden'))
        + ': ' + name,
      sub: String((item && item.mode) || ''),
      href: '#/project/' + encodeURIComponent(name) + '/output'
    });
  });
  ((p && p.running) || []).forEach(function (item) {
    var name = String((item && item.name) || '');
    rows.push({key: 'running:' + name, kind: 'running',
      text: tr('Lauf läuft') + ': ' + name, sub: '',
      href: '#/project/' + encodeURIComponent(name) + '/output'});
  });
  return rows;
}

/* GH-460: Fehler, Blockaden, Rückfragen und Warnungen stehen vor
   gewöhnlichen Info-Meldungen; die gespeicherten kind-Werte bleiben gleich. */
function bellPriority(kind) {
  var value = String(kind || 'info').toLowerCase();
  if (value === 'error' || value === 'failed' || value === 'blocked'
      || value === 'critical') return 0;
  if (value === 'question') return 1;
  if (value === 'warning') return 2;
  if (value === 'passed' || value === 'success') return 3;
  return 9;
}

function renderBell(pulseData) {
  if (pulseData) lastPulse = pulseData;
  var stored = readNotifications().filter(function (entry) { return !entry.read; });
  var dismissed = readDismissedLive();
  var live = liveRows().filter(function (row) {
    return dismissed.indexOf(row.key) === -1;
  });
  var count = stored.length + live.length;
  var badge = document.querySelector('[data-nv-bell-count]');
  if (badge) {
    badge.textContent = String(count);
    if (count) badge.removeAttribute('hidden'); else badge.setAttribute('hidden', '');
  }
  var panel = document.querySelector('[data-nv-bell-panel]');
  if (!panel) return;
  var head = el('div', {class: 'nv-drawer-head'},
    el('span', {class: 'nv-drawer-title'}, tr('Benachrichtigungen')),
    el('button', {class: 'nv-btn nv-ghost nv-close', type: 'button',
      'data-nv-bell-close': '', 'aria-label': tr('Benachrichtigungen schließen'),
      title: tr('Benachrichtigungen schließen')}, '×'));
  var explain = el('p', {class: 'nv-bell-explain', 'data-nv-bell-explain': ''},
    tr('Glocke: dauerhafte Hinweise. Toasts: kurzes Feedback.'));
  var clear = el('button', {class: 'nv-btn nv-ghost nv-bell-clear', type: 'button',
    'data-nv-bell-clear': ''}, tr('Alle als gelesen'));
  var list = el('div', {class: 'nv-bell-list'});
  var items = [];
  stored.forEach(function (entry, index) {
    items.push({type: 'stored', priority: bellPriority(entry.kind),
      order: index, entry: entry});
  });
  live.forEach(function (row, index) {
    items.push({type: 'live', priority: bellPriority(row.kind),
      order: stored.length + index, row: row});
  });
  items.sort(function (left, right) {
    return left.priority - right.priority || left.order - right.order;
  });
  items.forEach(function (item) {
    if (item.type === 'stored') {
      var entry = item.entry;
      /* GH-412: Gespeicherte i18n-Einträge rendern in der aktuellen Sprache;
         Einträge ohne Schlüssel (Altbestand, Freitext) bleiben unverändert. */
      var storedMain = el('div', {class: 'nv-bell-row-main'},
        el('span', {class: 'nv-bell-text'},
          entry.key ? tr(entry.key, entry.vars) : entry.text));
      if (entry.kind === 'question') {
        storedMain.append(el('button', {class: 'nv-bell-link', type: 'button',
          'data-nv-notification-open': '', on: {click: function () {
            NV.questions.openInbox();
          }}}, tr('Öffnen')));
      } else if (entry.href) {
        storedMain.append(el('a', {class: 'nv-bell-link', href: entry.href}, tr('Öffnen')));
      }
      list.append(el('div', {class: 'nv-bell-row', 'data-nv-notification': '',
        'data-nv-notification-id': entry.id}, storedMain,
        el('button', {class: 'nv-bell-dismiss', type: 'button',
          'data-nv-notification-dismiss': '', 'aria-label': tr('Eintrag schließen'),
          title: tr('Eintrag schließen'), on: {click: function (event) {
            event.stopPropagation();
            NV.dismissNotification(entry.id);
          }}}, '×')));
      return;
    }
    var row = item.row;
    var main = el('div', {class: 'nv-bell-row-main'},
      el('span', {class: 'nv-bell-text'}, String(row.text)));
    if (row.sub) main.append(el('small', {class: 'nv-bell-sub'}, String(row.sub)));
    if (row.question) {
      main.append(el('button', {class: 'nv-btn nv-ghost nv-bell-answer', type: 'button',
        'data-nv-live-question-open': '', on: {click: function () {
          closeBellPanel();
          NV.questions.openInbox();
        }}}, tr('Antworten')));
    } else if (row.href) {
      main.append(el('a', {class: 'nv-bell-link', href: row.href},
        String(row.action || tr('Öffnen'))));
    }
    list.append(el('div', {class: 'nv-bell-row nv-bell-live',
      'data-nv-live-item': '', 'data-nv-live-key': row.key}, main,
      el('button', {class: 'nv-bell-dismiss', type: 'button',
        'data-nv-live-dismiss': '',
        'aria-label': tr('Eintrag schließen'), title: tr('Eintrag schließen'),
        on: {click: function (event) {
          event.stopPropagation();
          var keys = readDismissedLive();
          if (keys.indexOf(row.key) === -1) keys.push(row.key);
          saveDismissedLive(keys);
          renderBell();
        }}}, '×')));
  });
  if (!stored.length && !live.length) {
    list.append(el('p', {class: 'nv-muted nv-bell-empty'},
      tr('Keine Benachrichtigungen gerade')));
  }
  panel.replaceChildren(head, explain, clear, list);
}

/* Glocke aus den vertraglichen Quellen auffüllen; ein fehlgeschlagener
   Detailaufruf darf die gespeicherten Einträge nicht verdecken. */
async function refreshBell() {
  try {
    renderBell(await NV.pulse());
  } catch (error) {
    if (error && error.status === 403) showLogin();
    renderBell({questions: NV.questions.list(), blocked: [], failed: [],
      running: [], verifications: []});
  }
}
NV.refreshBell = refreshBell;

/* ---------- F34: zentrale Rückfragen ---------- */

var SEEN_KEY = 'nv-seen-questions';
window.questionsState = {list: [], loading: false, firstLoad: true};
var questionsGeneration = 0;
var questionsReloadPending = false;

function readSeenQuestions() {
  var data = readSessionJSON(SEEN_KEY, []);
  return Array.isArray(data) ? data.map(String) : [];
}
function saveSeenQuestions(ids) {
  saveSessionJSON(SEEN_KEY, ids.slice(-200));
}

function updateQuestionUI() {
  var open = questionsState.list.length;
  var button = document.querySelector('[data-nv-questions-button]');
  if (button) {
    var count = button.querySelector('[data-nv-questions-count]');
    if (count) {
      count.textContent = String(open);
      if (open) count.removeAttribute('hidden'); else count.setAttribute('hidden', '');
    }
    button.classList.toggle('is-active', open > 0);
    if (open) {
      setAttrTxVars(button, 'aria-label', 'Offene Fragen: {{n}}', {n: open});
    } else {
      setAttrTx(button, 'aria-label', 'Fragen');
    }
  }
  var banner = document.querySelector('[data-nv-question-banner]');
  if (banner) {
    if (!open) {
      banner.hidden = true;
      banner.replaceChildren();
    } else {
      var latest = questionsState.list[questionsState.list.length - 1] || {};
      var text = String(latest.text || '');
      if (text.length > 120) text = text.slice(0, 117) + '…';
      banner.replaceChildren(
        el('span', {class: 'nv-question-banner-count'},
          tr('{{n}} offene Fragen', {n: open})),
        el('span', {class: 'nv-question-banner-text'}, text),
        el('span', {class: 'nv-question-banner-meta'},
          [latest.project, latest.agent].filter(Boolean).map(String).join(' · ')),
        el('button', {class: 'nv-btn nv-primary', type: 'button',
          'data-nv-question-banner-open': ''}, tr('Antworten')));
      banner.hidden = false;
    }
  }
}

async function loadQuestions() {
  if (!authorized) return;
  if (questionsState.loading) {
    questionsReloadPending = true;
    return;
  }
  questionsState.loading = true;
  var generation = questionsGeneration;
  try {
    var data = await api('/api/questions');
    if (!authorized) return;
    if (generation !== questionsGeneration) {
      // Veraltete Antwort nach lokalem Entfernen: verwerfen, die lokale
      // Liste ist neuer. Ein vorgemerkter Reload ist damit ebenfalls erledigt.
      questionsReloadPending = false;
      return;
    }
    var list = (data && Array.isArray(data.questions)) ? data.questions.filter(function (q) {
      return q && q.id != null;
    }) : [];
    var seen = readSeenQuestions();
    var first = questionsState.firstLoad;
    var additions = [];
    list.forEach(function (question) {
      var id = String(question.id);
      if (seen.indexOf(id) === -1) {
        if (!first) additions.push(question);
        seen.push(id);
      }
    });
    questionsState.firstLoad = false;
    saveSeenQuestions(seen);
    questionsState.list = list;
    updateQuestionUI();
    renderBell({questions: list,
      blocked: (lastPulse && lastPulse.blocked) || [],
      failed: (lastPulse && lastPulse.failed) || [],
      running: (lastPulse && lastPulse.running) || [],
      verifications: (lastPulse && lastPulse.verifications) || []});
    additions.forEach(function (question) {
      NV.notify(tr('Neue Rückfrage') + ': ' + String(question.text || ''),
        {kind: 'question'});
    });
  } catch (error) {
    if (error && error.status === 403) showLogin();
  } finally {
    questionsState.loading = false;
    if (questionsReloadPending) {
      questionsReloadPending = false;
      loadQuestions();
    }
  }
}

NV.questions = {
  list: function () { return questionsState.list.slice(); },
  count: function () { return questionsState.list.length; },
  load: loadQuestions,
  refresh: loadQuestions,
  remove: function (id) {
    var key = String(id);
    questionsGeneration += 1;
    questionsState.list = questionsState.list.filter(function (question) {
      return String(question.id) !== key;
    });
    updateQuestionUI();
    renderBell({questions: questionsState.list,
      blocked: (lastPulse && lastPulse.blocked) || [],
      failed: (lastPulse && lastPulse.failed) || [],
      running: (lastPulse && lastPulse.running) || [],
      verifications: (lastPulse && lastPulse.verifications) || []});
    loadQuestions();
  },
  openInbox: function () {
    if (!NV.questionCard) return;
    var section = el('section', {'data-nv-question-inbox': ''},
      el('h3', {}, tr('Offene Fragen')));
    if (!questionsState.list.length) {
      section.append(el('p', {class: 'nv-empty'}, tr('Keine offenen Fragen.')));
    } else {
      questionsState.list.forEach(function (question) {
        section.append(NV.questionCard(question, {
          onAnswered: function () {
            if (!questionsState.list.length) {
              section.append(el('p', {class: 'nv-empty'}, tr('Keine offenen Fragen.')));
            }
          }
        }));
      });
    }
    NV.context.open({title: tr('Offene Fragen'), content: section});
  }
};

/* Sprachwechsel: nur von tr() stammende Knoten/Attribute umschalten; Daten
   aus Protokollen und Nutzereingaben bleiben unberührt (wie bisher). */
function retranslateDOM() {
  var walk = function (node) {
    if (node.nodeType === 3) {
      var mark = node.__i18n;
      if (mark && node.parentNode && !node.parentNode.closest('[aria-label="Language"]')) {
        node.nodeValue = String(tr(mark.key, mark.vars));
      }
      return;
    }
    if (node.nodeType !== 1 || node.closest('[aria-label="Language"]')) return;
    var own = node.__i18n;
    if (node.__i18nOwn && own) setTx(node, tr(own.key, own.vars));
    var attrs = node.__i18nAttrs;
    if (attrs) Object.keys(attrs).forEach(function (attribute) {
      var mark = attrs[attribute];
      node.setAttribute(attribute, String(tr(mark.key, mark.vars)));
    });
    Array.prototype.slice.call(node.childNodes).forEach(walk);
  };
  walk(document.body);
}

/* ---------- F34: Kontext-Panel, Suche und Filterleiste ---------- */

/* Beliebige Inhalte (Text, Boxed-String, Knoten, Arrays) in einen Container
   übernehmen — ohne innHTML und ohne Objekte als "[object …]" auszugeben. */
function fillNode(target, value) {
  if (!target) return;
  var holder = el('div', {}, value);
  target.replaceChildren.apply(target, Array.prototype.slice.call(holder.childNodes));
}

/* GH-67: Eine gemeinsame Sidebar-Steuerung für Kontext-Panel und
   Bearbeitungsansicht. attach() liefert open/close/isOpen; Escape, Scrim,
   body-Attribut und Fokus-Rückgabe werden nur hier behandelt. */
NV.sidebar = (function () {
  var attached = [];
  var sequence = 0;
  var lastEntry = null;
  var inertMarked = [];

  function topEntry() {
    var found = null;
    attached.forEach(function (entry) {
      if (!entry.instance.isOpen()) return;
      if (!found || entry.order > found.order) found = entry;
    });
    return found;
  }

  /* GH-418: Solange eine modale dynamische Seitenleiste offen ist, darf der
     Hintergrund nicht bedienbar sein. Chat und Toasts bleiben ausgenommen,
     offene Panels samt Scrim bleiben erreichbar; versteckte Panels werden
     nicht markiert. Die Markierung wird bei jedem Öffnen/Schließen neu
     berechnet, damit keine Reste zurückbleiben. */
  function openEntries() {
    return attached.filter(function (entry) {
      return entry.instance.isOpen();
    });
  }

  function clearInert() {
    inertMarked.forEach(function (node) {
      if (node && node.removeAttribute) node.removeAttribute('inert');
    });
    inertMarked = [];
  }

  function applyInert() {
    clearInert();
    var hasModal = openEntries().some(function (entry) {
      return entry.modal === true;
    });
    if (!hasModal || !document.body) return;
    var exempt = [];
    openEntries().forEach(function (entry) {
      if (entry.panel) exempt.push(entry.panel);
      if (entry.scrim) exempt.push(entry.scrim);
    });
    Array.prototype.slice.call(document.body.children).forEach(function (node) {
      if (!node || node.nodeType !== 1) return;
      var tag = String(node.tagName || '').toUpperCase();
      if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'LINK'
          || tag === 'TEMPLATE') return;
      if (node.hidden) return;
      if (exempt.indexOf(node) >= 0) return;
      if (node.matches && node.matches(
          '#nv-toasts, .nv-toasts, [data-nv-chat], .nv-chat, dialog')) return;
      node.setAttribute('inert', '');
      inertMarked.push(node);
    });
  }

  function attach(options) {
    var opts = options || {};
    var panel = opts.panel;
    if (!panel) return null;
    var scrim = opts.scrim || null;
    var attribute = opts.bodyAttribute ? String(opts.bodyAttribute) : '';
    var returnFocus = null;
    var entry = {order: 0, panel: panel, scrim: scrim, modal: false,
      instance: null};

    entry.instance = {
      open: function (state) {
        var trigger = document.activeElement;
        if (trigger && trigger !== document.body && !panel.contains(trigger)) {
          returnFocus = trigger;
        }
        if (state && typeof state.modal === 'boolean') {
          entry.modal = state.modal;
        } else {
          entry.modal = opts.modal === true;
        }
        if (typeof opts.fill === 'function') opts.fill(state || {});
        panel.hidden = false;
        if (scrim) scrim.hidden = false;
        if (attribute) document.body.setAttribute(attribute, 'true');
        if (!panel.hasAttribute('tabindex')) panel.setAttribute('tabindex', '-1');
        entry.order = sequence += 1;
        applyInert();
        panel.focus();
      },
      close: function () {
        var wasOpen = !panel.hidden;
        panel.hidden = true;
        if (scrim) scrim.hidden = true;
        if (attribute) document.body.removeAttribute(attribute);
        entry.modal = false;
        if (wasOpen) applyInert();
        var focus = returnFocus;
        returnFocus = null;
        if (!wasOpen) return;
        if (typeof opts.onClose === 'function') opts.onClose();
        if (focus && document.contains(focus)) focus.focus();
      },
      isOpen: function () { return !panel.hidden; }
    };
    attached.push(entry);
    lastEntry = entry;
    if (scrim) scrim.addEventListener('click', function () {
      entry.instance.close();
    });
    return entry.instance;
  }

  function closeAll() {
    attached.forEach(function (entry) {
      if (entry.instance.isOpen()) entry.instance.close();
    });
  }

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    var top = topEntry();
    if (!top) return;
    // Eine offene Modellliste schließt zuerst sich selbst (NV.combobox).
    if (top.panel.querySelector(
        'input[data-nv-combobox-input][aria-expanded="true"]')) return;
    top.instance.close();
  });

  return {
    attach: attach,
    closeAll: closeAll,
    open: function (state) {
      var target = topEntry() || lastEntry;
      if (target) target.instance.open(state);
    },
    close: function () {
      var top = topEntry();
      if (top) top.instance.close();
    },
    isOpen: function () { return !!topEntry(); }
  };
})();

var contextPanel = document.querySelector('aside[data-nv-context]');
var contextScrim = document.querySelector('[data-nv-context-scrim]');
var contextSidebar = NV.sidebar.attach({
  panel: contextPanel,
  scrim: contextScrim,
  bodyAttribute: 'data-nv-context-open',
  fill: function (opts) {
    if (!contextPanel) return;
    fillNode(contextPanel.querySelector('[data-nv-context-title]'),
      opts.title == null ? '' : opts.title);
    fillNode(contextPanel.querySelector('[data-nv-context-body]'),
      opts.content == null ? '' : opts.content);
    fillNode(contextPanel.querySelector('[data-nv-context-foot]'),
      opts.footer == null ? '' : opts.footer);
  }
});

NV.context = {
  open: function (options) {
    if (contextSidebar) contextSidebar.open(options);
  },
  close: function () {
    if (contextSidebar) contextSidebar.close();
  },
  isOpen: function () { return !!contextSidebar && contextSidebar.isOpen(); }
};

NV.search = function (options) {
  var opts = options || {};
  var input = opts.input;
  if (!input) {
    input = el('input', {type: 'search', 'data-nv-search-input': '',
      placeholder: opts.placeholder || tr('Suchen'),
      'aria-label': opts.placeholder || tr('Suchen')});
  }
  input.setAttribute('type', 'search');
  input.setAttribute('data-nv-search-input', '');
  var icon = el('span', {class: 'nv-search-icon', 'aria-hidden': 'true'}, '⌕');
  var clearLabel = tr('Suche löschen');
  var clear = el('button', {class: 'nv-search-clear', type: 'button',
    'data-nv-search-clear': '', 'aria-label': clearLabel, title: clearLabel}, '×');
  var wrap = el('div', {class: 'nv-search', 'data-nv-search': ''}, icon, input, clear);
  function sync() {
    var hasValue = !!(input.value && String(input.value).length);
    clear.disabled = !hasValue;
  }
  input.addEventListener('input', function () {
    sync();
    if (typeof opts.oninput === 'function') opts.oninput(input.value);
  });
  clear.addEventListener('click', function () {
    input.value = '';
    sync();
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.focus();
  });
  sync();
  return wrap;
};

NV.filterBar = function () {
  var bar = el('div', {class: 'nv-filter-bar', 'data-nv-filter-bar': ''});
  Array.prototype.slice.call(arguments).forEach(function (child) { bar.append(child); });
  return bar;
};

/* Bestandsansichten (z. B. die Startseite) haben bereits Inputs. Wir hüllen
   sie ein, statt sie zu ersetzen — ihre Listener bleiben damit erhalten. */
function enhanceView(main) {
  if (!main) return;
  main.querySelectorAll('input[type="search"]').forEach(function (input) {
    if (input.closest('[data-nv-search]')) return;
    var parent = input.parentNode;
    if (!parent) return;
    var next = input.nextSibling;
    // NV.search übernimmt das vorhandene Input (Listener bleiben erhalten).
    var wrap = NV.search({input: input, placeholder: input.getAttribute('placeholder')});
    parent.insertBefore(wrap, next);
  });
  var search = main.querySelector('[data-nv-search]');
  if (!search || main.querySelector('[data-nv-filter-bar]')) return;
  var row = search.parentNode;
  if (!row || row === main || row.classList.contains('nv-card')) row = search;
  var bar = NV.filterBar();
  row.parentNode.insertBefore(bar, row);
  bar.append(row);
}

/* ---------- Boot ---------- */

async function boot() {
  bootSettings();
  applyTheme();
  applyAnimations();
  applyAccent();
  initChrome();
  try {
    if (T) await api('/api/login', {token: T});
    await api('/api/projects');
    authorized = true;
    await render();
    refreshBell();
    loadQuestions();
    NV.refreshSandboxWarning();
    NV.refreshVibeAgentWarning();
    // F34: Poll nur bei sichtbarem Tab; Antworten aktualisieren zusätzlich
    // lokal über NV.questions.remove(). GH-323: derselbe Takt hält die
    // globale Vibe-Agent-Warnung auf allen offenen Seiten aktuell.
    setInterval(function () {
      if (document.visibilityState === 'visible') {
        loadQuestions();
        NV.refreshVibeAgentWarning();
      }
    }, 5000);
  } catch (error) {
    showLogin();
  }
}

/* ES-module bridge: publish the shared script globals for other files. */
export { route, render, NAV_KEYS, initChrome, showLogin, doLogin, closeBellPanel, LIVE_KEY, readDismissedLive, saveDismissedLive, liveRows, renderBell, refreshBell, SEEN_KEY, readSeenQuestions, saveSeenQuestions, updateQuestionUI, loadQuestions, retranslateDOM, fillNode, contextPanel, contextScrim, contextSidebar, enhanceView, boot };
Object.assign(window, { route, render, NAV_KEYS, initChrome, showLogin, doLogin, closeBellPanel, LIVE_KEY, readDismissedLive, saveDismissedLive, liveRows, renderBell, refreshBell, SEEN_KEY, readSeenQuestions, saveSeenQuestions, updateQuestionUI, loadQuestions, retranslateDOM, fillNode, contextPanel, contextScrim, contextSidebar, enhanceView, boot });
