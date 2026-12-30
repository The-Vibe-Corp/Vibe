/* Nova core base — helpers, settings, theme and accent state. */
/* AP22 — neue Shell: Boot, Auth, Router, Präferenzen, Toasts, Glocke.
 *
 * Bewusst als gewöhnliches Skript ohne Build-Schritt: die Helfer el/tr/bt/api
 * entsprechen den bestehenden Mustern der Oberfläche. Die Ansichtsdateien registrieren
 * ihre Renderer in NV.views; dieser Kern dispatched nur und schützt den Render
 * mit einem Token gegen Rennbedingungen. Der Token aus #t= bleibt nur im
 * Speicher und wird beim Boot gegen einen Session-Cookie getauscht.
 */
'use strict';

var OC_URL = (document.querySelector('meta[name="vibe-opencode-url"]') || {}).content || '';

/* Der Token kommt ausschließlich aus dem Hash und wird sofort aus der URL
   entfernt (wie im Bestand). Er wird nie in localStorage/sessionStorage
   geschrieben. */
var T = (function () {
  var m = location.hash.match(/t=([^&]+)/);
  if (m) history.replaceState(null, '', location.pathname);
  try { return m ? decodeURIComponent(m[1]) : ''; } catch (e) { return m ? m[1] : ''; }
})();

var NV = window.NV = {
  views: {},
  stale: function (token) { return token !== RENDER_TOKEN; },
  token: function () { return T; },
  ocUrl: OC_URL
};

/* ---------- Akzent (F33/4): gültige IDs für data-accent/localStorage. ---------- */
var ACCENT_IDS = ['blue', 'teal', 'cyan', 'green', 'lime', 'yellow',
  'amber', 'orange', 'red', 'pink', 'violet', 'indigo'];

function errText(j, status) {
  var e = j && j.error;
  return (e && (e.message || e)) || (j && j.message) || ('HTTP ' + status);
}

/* GET wirft auf HTTP-Fehler (der Aufrufer zeigt die Anmeldung), POST liefert
   auch bei 400 das JSON zurück, damit Fachfehler (ok:false) sichtbar bleiben. */
async function api(path, body, extra) {
  var options = body
    ? {method: 'POST', headers: {'X-Token': T, 'Content-Type': 'application/json'}, body: JSON.stringify(body)}
    : {headers: {'X-Token': T}};
  if (extra && extra.keepalive) options.keepalive = true;
  if (extra && extra.signal) options.signal = extra.signal;
  var response = await fetch(path, options);
  var data = await response.json().catch(function () { return {}; });
  if (!response.ok && !body) {
    var error = new Error(errText(data, response.status));
    error.status = response.status;
    /* GH-316: stabile Fehlerkennung mitgeben, damit die Oberfläche sie
       übersetzen kann, statt nur den Servertext zu zeigen. */
    var detail = data && data.error && typeof data.error === 'object'
      ? data.error : {};
    if (detail.code) error.code = String(detail.code);
    if (detail.params && typeof detail.params === 'object') {
      error.params = detail.params;
    }
    throw error;
  }
  return data;
}

/* DOM-only Knotenbau — nie innerHTML mit Server-/Protokoll-/Nutzerinhalt.
   Boxed Strings tragen den Ursprungsschlüssel, damit ein Sprachwechsel nur
   wirklich aus dem Wörterbuch stammende Knoten/Attribute neu übersetzt. */
function el(tag, attrs) {
  var node = document.createElement(tag);
  var all = Array.prototype.slice.call(arguments, 2);
  Object.keys(attrs || {}).forEach(function (key) {
    var value = attrs[key];
    if (key === 'on') {
      Object.keys(value).forEach(function (event) {
        node.addEventListener(event, value[event]);
      });
    } else if (key === 'class') {
      node.className = value;
    } else if (key === 'value') {
      node.value = value;
    } else if (key === 'checked') {
      node.checked = !!value;
    } else {
      node.setAttribute(key, value);
      if (value && value.__i18n) {
        node.__i18nAttrs = node.__i18nAttrs || {};
        node.__i18nAttrs[key] = value.__i18n;
      }
    }
  });
  all.flat().forEach(function (child) {
    if (child === null || child === undefined || child === false) return;
    var text = child.nodeType ? child : document.createTextNode(String(child));
    if (child && child.__i18n) text.__i18n = child.__i18n;
    node.append(text);
  });
  return node;
}

function i18n() { return window.VIBE_I18N || window.I18N; }

function tr(key, vars) {
  var engine = i18n();
  var value = engine && typeof engine.t === 'function' ? engine.t(key, vars) : String(key);
  var boxed = new String(value);
  boxed.__i18n = {key: key, vars: vars};
  return boxed;
}

function setTx(node, value) {
  node.textContent = value;
  if (value && value.__i18n) {
    node.__i18n = value.__i18n;
    node.__i18nOwn = true;
  }
}

function setAttrTx(node, name, key) {
  node.setAttribute(name, String(tr(key)));
  node.__i18nAttrs = node.__i18nAttrs || {};
  node.__i18nAttrs[name] = {key: key, vars: undefined};
}

function setAttrTxVars(node, name, key, vars) {
  node.setAttribute(name, String(tr(key, vars)));
  node.__i18nAttrs = node.__i18nAttrs || {};
  node.__i18nAttrs[name] = {key: key, vars: vars};
}

/* F33/3d: Das Animations-Label trägt aria-label/title "Animationen: an/aus"
   (Zustand im Label); die Glyph/der Glyph-Text bleibt unberührt. */
function setAnimLabel(animToggle) {
  var label = animToggle.closest('label');
  var key = animToggle.checked ? 'Animationen: an' : 'Animationen: aus';
  if (label) setAttrTx(label, 'aria-label', key);
  setAttrTx(animToggle, 'aria-label', key);
  setAttrTx(animToggle, 'title', key);
}

/* Shell-Chrome: das Markup ist sprachneutral (leere Attribute), die deutschen
   Quellschlüssel hier sind die einzige Textquelle. setTx/setAttrTx merken sich
   den Key, damit retranslateDOM() ihn beim Sprachwechsel neu übersetzt. */
function setChromeLabel(node, key, glyph) {
  if (!node) return;
  if (glyph) setTx(node, glyph);
  setAttrTx(node, 'aria-label', key);
  setAttrTx(node, 'title', key);
}

/* Backend-Antworten bleiben im Deutschen (API-Vertrag); die Zuordnung liegt
   clientseitig. Im deutschen Modus wird der Originaltext unverändert gezeigt. */
var NEWS_PHRASES = [
  ['Sandbox nicht startbar', 'Sandbox cannot start'],
  ['Kein Vibe-Agent definiert. In der Agentenverwaltung muss ein Agent die Rolle \'vibe\' erhalten.',
    'No Vibe agent defined. In agent management an agent must be given the \'vibe\' role.'],
  ['Zugriffssicherheit gespeichert', 'Access security saved'],
  ['Kennwort gesetzt', 'Password set'],
  ['Kennwort entfernt', 'Password removed'],
  ['Ordner existiert nicht: ', 'Folder does not exist: '],
  ['Verzeichnis hinzugefügt', 'Directory added'],
  ['Verzeichnis entfernt', 'Directory removed'],
  ['Unbekannte Aktion', 'Unknown action'],
  ['Der Assistent unterstützt nur OpenCode. Aktiver Harness: unbekannt.',
    'The assistant supports only OpenCode. Active harness: unknown.'],
  ['Der Assistent unterstützt nur OpenCode. Aktiver Harness: ',
    'The assistant supports only OpenCode. Active harness: '],
  ['OpenCode konnte nicht geprüft werden: ', 'OpenCode could not be checked: '],
  [' wurde nicht gefunden (', ' was not found ('],
  ['; PATH prüfen oder installieren).', '; check PATH or install it).'],
  [' (PATH prüfen oder installieren).', ' (check PATH or install it).'],
  ['Zeitüberschreitung: ', 'Timeout: '],
  [' antwortet nicht innerhalb von ', ' does not answer within '],
  [' endete mit Exit ', ' exited with code '],
  [' ist vorhanden, die Version wurde aber nicht erkannt: ',
    ' is available, but the version could not be detected: '],
  [' ist vorhanden, die Version ist aber nicht lesbar.',
    ' is available, but the version cannot be read.'],
  [' ist vorhanden.', ' is available.'],
  ['(leer)', '(empty)'],
  ['Dashboard-Port ', 'Dashboard port '],
  ['VIBE-Ordner beschreibbar', 'VIBE folder writable'],
  ['freier Platz auf Datenpartition', 'Free space on data partition'],
  ['freier Platz im Home', 'Free space in the home folder'],
  ['freier Platz im Benutzerordner', 'Free space in the home folder'],
  ['-Version ', ' version '],
  [' installiert (', ' installed ('],
  ['Sandbox-Zustand ', 'Sandbox state '],
  [' ist von einem fremden Dienst belegt', ' is in use by another service'],
  ['Node.js 22.19 oder neuer installieren: ', 'Install Node.js 22.19 or newer: '],
  ['gespeichert', 'saved'],
  ['gesetzt', 'set'],
  ['entfernt', 'removed'],
  ['fehlgeschlagen', 'failed'],
  ['Android', 'Android']
];

function bt(value) {
  var text = String(value == null ? '' : value);
  if (!text) return text;
  var engine = i18n();
  if (!engine || engine.current() !== 'en') return text;
  if (engine.DICTS && engine.DICTS.en &&
      Object.prototype.hasOwnProperty.call(engine.DICTS.en, text)) return tr(text);
  var out = text;
  NEWS_PHRASES.forEach(function (pair) { out = out.split(pair[0]).join(pair[1]); });
  return out;
}

/* GH-460: Zwei Kanäle — flüchtige Toasts für Routine-Bestätigungen und
   dauerhafte Glocken-Einträge für Fehler, Warnungen und Handlungsbedarf
   (max. 100, neueste zuerst). */
var NOTIFICATIONS_KEY = 'nv-notifications';
var MAX_NOTIFICATIONS = 100;
var toastBox = document.getElementById('nv-toasts');

function readJSON(key, fallback) {
  try {
    var raw = localStorage.getItem(key);
    if (raw == null) return fallback;
    var data = JSON.parse(raw);
    return data == null ? fallback : data;
  } catch (error) { return fallback; }
}

/* Ausblendungen und gesehene Fragen sind sitzungsbezogen (F34-Vertrag). */
function readSessionJSON(key, fallback) {
  try {
    var raw = sessionStorage.getItem(key);
    if (raw == null) return fallback;
    var data = JSON.parse(raw);
    return data == null ? fallback : data;
  } catch (error) { return fallback; }
}
function saveSessionJSON(key, value) {
  try { sessionStorage.setItem(key, JSON.stringify(value)); }
  catch (error) { /* Sitzungsspeicher nicht verfügbar */ }
}

function readNotifications() {
  var data = readJSON(NOTIFICATIONS_KEY, []);
  if (!Array.isArray(data)) return [];
  return data.filter(function (entry) {
    return entry && typeof entry === 'object' && entry.text != null;
  }).map(function (entry) {
    return {
      id: String(entry.id || ''),
      text: String(entry.text),
      /* GH-412: Der i18n-Quellschlüssel überlebt die Speicherung, damit die
         Glocke den Eintrag in der aktuellen UI-Sprache rendern kann. */
      key: entry.key ? String(entry.key) : '',
      vars: entry.vars && typeof entry.vars === 'object' ? entry.vars : null,
      kind: String(entry.kind || 'info'),
      href: entry.href ? String(entry.href) : '',
      ts: Number(entry.ts) || 0,
      read: !!entry.read
    };
  });
}

function saveNotifications(entries) {
  try {
    localStorage.setItem(NOTIFICATIONS_KEY,
      JSON.stringify(entries.slice(0, MAX_NOTIFICATIONS)));
  } catch (error) { /* Speicher nicht verfügbar: Peek bleibt trotzdem sichtbar */ }
}

function persistNotification(text, opts) {
  var settings = opts || {};
  var entry = {
    id: 'nv-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8),
    text: String(text == null ? '' : text),
    key: settings.key ? String(settings.key) : '',
    vars: settings.vars && typeof settings.vars === 'object' ? settings.vars : null,
    kind: String(settings.kind || 'info'),
    href: settings.href ? String(settings.href) : '',
    ts: Date.now(),
    read: false
  };
  var all = readNotifications();
  all.unshift(entry);
  saveNotifications(all);
  if (typeof refreshBell === 'function') refreshBell();
  return entry;
}

function toast(message, opts) {
  var text = String(message == null ? '' : message);
  var settings = opts || {};
  /* GH-412: Ein geboxter tr()-String trägt seinen Quellschlüssel in
     __i18n; er wird mitgespeichert, statt nur den gerenderten Text abzulegen. */
  var mark = message && typeof message === 'object' && message.__i18n
    ? message.__i18n : null;
  var storeOpts = settings;
  if (!storeOpts.key && mark && mark.key) {
    storeOpts = Object.assign({}, settings, {key: mark.key, vars: mark.vars});
  }
  if (settings.persist === true && settings.store !== false) {
    persistNotification(text, storeOpts);
  }
  if (!toastBox) return;
  var card = el('div', {class: 'nv-toast', 'data-nv-toast-auto': ''}, el('span', {}, text),
    el('button', {class: 'nv-toast-close', type: 'button',
      'aria-label': tr('Meldung schließen'), on: {click: function () { card.remove(); }}}, '×'));
  startToastTimer(card);
  toastBox.append(card);
}

/* Öffentliche API für Ansichten: dauerhafter Glocken-Eintrag + Toast.
   Routine-Bestätigungen nutzen toast() ohne persist und bleiben flüchtig. */
NV.notify = function (text, opts) {
  return toast(text, Object.assign({}, opts || {}, {persist: true, store: true}));
};
NV.notifications = function () { return readNotifications(); };
NV.dismissNotification = function (id) {
  saveNotifications(readNotifications().filter(function (entry) {
    return entry.id !== String(id);
  }));
  renderBell(lastPulse);
};
NV.clearNotifications = function () {
  saveNotifications(readNotifications().map(function (entry) {
    entry.read = true;
    return entry;
  }));
  var dismissed = readDismissedLive();
  liveRows(lastPulse).forEach(function (row) {
    if (dismissed.indexOf(row.key) === -1) dismissed.push(row.key);
  });
  saveDismissedLive(dismissed);
  renderBell(lastPulse);
};

/* F33/3c: Toasts sind kurzlebig — Karten mit data-nv-toast-auto werden
   nach ~6 s selbst entfernt; Hover/Fokus in der Karte pausiert den Timer,
   das manuelle Schließen bleibt immer möglich (der Timer prüft isConnected). */
var TOAST_AUTO_MS = 6000;
function startToastTimer(card) {
  var remaining = TOAST_AUTO_MS;
  var started = 0;
  var timer = null;
  var paused = false;
  function tick() {
    started = Date.now();
    timer = setTimeout(function () {
      timer = null;
      if (card.isConnected) card.remove();
    }, remaining);
  }
  function pause() {
    if (!timer || paused) return;
    clearTimeout(timer);
    timer = null;
    remaining -= Date.now() - started;
    if (remaining < 0) remaining = 0;
    paused = true;
  }
  function resume() {
    if (!paused) return;
    paused = false;
    tick();
  }
  card.addEventListener('mouseenter', pause);
  card.addEventListener('focusin', pause);
  card.addEventListener('mouseleave', resume);
  card.addEventListener('focusout', function (event) {
    if (card.contains(event.relatedTarget)) return;
    resume();
  });
  tick();
}

/* ---------- Präferenzen: Server-Einstellungen mit localStorage-Spiegel ----------
 *
 * GH-117: Die fünf Einstellungen (Darstellung, Akzent, Funktionen, angeheftete
 * Projekte, angeheftete Agenten) liegen maßgeblich in der Serverdatei und
 * werden über die Meta-Angabe ``vibe-settings`` beim Start übernommen. Die
 * bisherigen localStorage-Schlüssel bleiben als Spiegel erhalten, damit
 * bestehende Ansichten und Tests unverändert funktionieren.
 */

var SETTINGS_THEMES = ['light', 'dark', 'auto'];
var SETTINGS_FEATURE_IDS = ['github', 'agentsfile', 'writeaccess', 'models',
  'mcp', 'harness', 'gates', 'priority'];
/* Dieselben Grenzen wie im Backend (bin/vibe_settings.py): sonst würde die
   Oberfläche einen Wert optimistisch spiegeln, den der Server verwirft. */
var SETTINGS_MAX_TEXT = 200;
var SETTINGS_MAX_LIST = 200;

function defaultFeatureSettings() {
  var map = {};
  SETTINGS_FEATURE_IDS.forEach(function (id) { map[id] = false; });
  return map;
}

function defaultSettings() {
  return {
    theme: 'light',
    accent: 'blue',
    features: defaultFeatureSettings(),
    favorite_projects: [],
    favorite_agents: []
  };
}

function normalizeFeatures(input) {
  var map = defaultFeatureSettings();
  var source = input && typeof input === 'object' ? input : {};
  SETTINGS_FEATURE_IDS.forEach(function (id) {
    if (Object.prototype.hasOwnProperty.call(source, id)) map[id] = !!source[id];
  });
  return map;
}

function normalizeNames(input) {
  if (!Array.isArray(input)) return [];
  var seen = {};
  var names = [];
  input.forEach(function (item) {
    if (typeof item !== 'string' || !item || item.length > SETTINGS_MAX_TEXT) return;
    if (seen[item] || names.length >= SETTINGS_MAX_LIST) return;
    seen[item] = true;
    names.push(item);
  });
  return names;
}

function normalizeAgents(input) {
  if (!Array.isArray(input)) return [];
  var seen = {};
  var agents = [];
  input.forEach(function (item) {
    if (!item || typeof item !== 'object') return;
    var name = item.name;
    var scope = item.scope;
    if (typeof name !== 'string' || !name || name.length > SETTINGS_MAX_TEXT) return;
    if (typeof scope !== 'string' || !scope || scope.length > SETTINGS_MAX_TEXT) return;
    var key = scope + '\u0000' + name;
    if (seen[key] || agents.length >= SETTINGS_MAX_LIST) return;
    seen[key] = true;
    agents.push({scope: scope, name: name});
  });
  return agents;
}

function normalizeSettings(input) {
  var source = input && typeof input === 'object' ? input : {};
  return {
    theme: SETTINGS_THEMES.indexOf(source.theme) !== -1 ? source.theme : 'light',
    accent: ACCENT_IDS.indexOf(source.accent) !== -1 ? source.accent : 'blue',
    features: normalizeFeatures(source.features),
    favorite_projects: normalizeNames(source.favorite_projects),
    favorite_agents: normalizeAgents(source.favorite_agents)
  };
}

NV.settings = defaultSettings();
NV.settingsStored = false;

function legacyValue(key) {
  try { return localStorage.getItem(key); }
  catch (error) { return null; }
}

function legacyFeatures() {
  var raw = legacyValue('nv-features');
  if (raw == null) return null;
  try {
    var data = JSON.parse(raw);
    return data && typeof data === 'object' ? normalizeFeatures(data) : null;
  } catch (error) { return null; }
}

function legacyNames(key) {
  var raw = legacyValue(key);
  if (raw == null) return null;
  try {
    var data = JSON.parse(raw);
    return Array.isArray(data) ? normalizeNames(data) : null;
  } catch (error) { return null; }
}

function legacyAgents() {
  var raw = legacyValue('nv-pinned-agents');
  if (raw == null) return null;
  try {
    var data = JSON.parse(raw);
    return Array.isArray(data) ? normalizeAgents(data) : null;
  } catch (error) { return null; }
}

/* Der localStorage-Spiegel hält exakt den effektiven Stand: Funktionen wie
   vorher nur als true-Einträge, Projekte als Namensarray, Agenten als
   {scope,name}-Array. */
function mirrorSettings() {
  try {
    localStorage.setItem('nv-theme', NV.settings.theme);
    localStorage.setItem('nv-accent', NV.settings.accent);
    var features = {};
    SETTINGS_FEATURE_IDS.forEach(function (id) {
      if (NV.settings.features[id]) features[id] = true;
    });
    localStorage.setItem('nv-features', JSON.stringify(features));
    localStorage.setItem('nv-pinned-projects',
      JSON.stringify(NV.settings.favorite_projects));
    localStorage.setItem('nv-pinned-agents',
      JSON.stringify(NV.settings.favorite_agents));
  } catch (error) { /* Speicher nicht verfügbar: der Serverstand bleibt gültig */ }
}

var settingsSaveSeq = 0;
var settingsSaveChain = Promise.resolve();

/* Teil-Patch an den Server. Fehler bleiben lokal folgenlos (keine
   unbehandelte Rejection); bei Erfolg wird der Serverstand übernommen.
   Aufrufe laufen nacheinander, damit sich Teil-Patches nicht überholen. */
NV.saveSettings = function (patch) {
  var payload = patch && typeof patch === 'object' ? patch : {};
  var seq = ++settingsSaveSeq;
  // Kleine Patches überleben einen schnellen Ansichtswechsel (keepalive).
  // Das Browserlimit gilt für UTF-8-Bytes, nicht für JS-Zeichen (UTF-16):
  // 200 lange Favoritennamen mit Nicht-ASCII-Zeichen wären sonst scheinbar
  // klein, würden von fetch abgelehnt und stillschweigend nicht gespeichert.
  var keepalive = false;
  try {
    var encoded = JSON.stringify(payload);
    keepalive = typeof TextEncoder === 'function'
      && new TextEncoder().encode(encoded).length < 60000;
  } catch (error) { keepalive = false; }
  var request = settingsSaveChain.then(function () {
    return api('/api/settings', payload, {keepalive: keepalive});
  }).then(function (response) {
    if (response && response.ok && response.settings) {
      NV.settingsStored = true;
      if (seq === settingsSaveSeq) {
        NV.settings = normalizeSettings(response.settings);
        mirrorSettings();
      }
    }
    return response || null;
  }).catch(function () { return null; });
  settingsSaveChain = request.then(function () {}, function () {});
  return request;
};

function media(query) {
  return window.matchMedia ? window.matchMedia(query) : null;
}

function resolvedTheme(preference) {
  if (preference === 'dark' || preference === 'light') return preference;
  var query = media('(prefers-color-scheme: dark)');
  return query && query.matches ? 'dark' : 'light';
}

/* Der Select in den Einstellungen zeigt die gespeicherte Präferenz (light,
   dark, auto), data-theme dagegen immer den aufgelösten Wert. Beide Controls
   bleiben so in beide Richtungen synchron. */
NV.themePreference = function () {
  if (NV.settings && SETTINGS_THEMES.indexOf(NV.settings.theme) !== -1) {
    return NV.settings.theme;
  }
  var stored = legacyValue('nv-theme');
  return SETTINGS_THEMES.indexOf(stored) !== -1 ? stored : 'light';
};

function applyTheme() {
  document.documentElement.setAttribute('data-theme', resolvedTheme(NV.themePreference()));
}

NV.setTheme = function (preference) {
  var theme = SETTINGS_THEMES.indexOf(preference) !== -1 ? preference : 'light';
  NV.settings.theme = theme;
  mirrorSettings();
  applyTheme();
  var select = document.querySelector('[data-nv-theme-select]');
  if (select) select.value = theme;
  return NV.saveSettings({theme: theme});
};

NV.toggleTheme = function () {
  var current = document.documentElement.getAttribute('data-theme');
  NV.setTheme(current === 'dark' ? 'light' : 'dark');
};

function applyAnimations() {
  var stored = localStorage.getItem('nv-animations');
  if (stored === 'on' || stored === 'off') {
    document.documentElement.setAttribute('data-animations', stored);
    return;
  }
  // Ohne gespeicherte Wahl gilt der Systemwunsch — ohne ihn zu speichern.
  var query = media('(prefers-reduced-motion: reduce)');
  document.documentElement.setAttribute('data-animations', query && query.matches ? 'off' : 'on');
}

NV.setAnimations = function (enabled) {
  localStorage.setItem('nv-animations', enabled ? 'on' : 'off');
  applyAnimations();
};

/* Die Funktionen kommen aus NV.settings; solange noch kein Serverstand
   existiert, gilt zusätzlich der bisherige localStorage-Schlüssel (Migration
   und Tests, die den Spiegel vor dem Start setzen). */
function featureMap() {
  var map = normalizeFeatures((NV.settings && NV.settings.features) || {});
  if (!NV.settingsStored) {
    var legacy = legacyFeatures();
    if (legacy) map = legacy;
  }
  return map;
}

NV.feature = function (id) { return !!featureMap()[id]; };

NV.setFeature = function (id, enabled, options) {
  if (SETTINGS_FEATURE_IDS.indexOf(id) === -1) return;
  if (!NV.settings.features) NV.settings.features = defaultFeatureSettings();
  NV.settings.features[id] = !!enabled;
  mirrorSettings();
  var detail = {id: id, on: !!enabled};
  // Die Einstellungen zeichnen ihre Sektionen selbst; ein Voll-Neurender
  // würde dort die Scroll-Position verlieren (GH-57).
  if (options && options.source === 'settings') detail.source = 'settings';
  window.dispatchEvent(new CustomEvent('nv:featureschange', {detail: detail}));
  // Nur die geänderte Funktion senden; der Server mischt den Teil-Patch.
  var patch = {};
  patch[id] = !!enabled;
  return NV.saveSettings({features: patch});
};

/* Akzent: gespeicherte ID aus NV.settings, sonst der alte localStorage-Wert,
   sonst Blau. Die Wahl setzt data-accent sofort und spiegelt localStorage. */
NV.accent = function () {
  if (NV.settings && ACCENT_IDS.indexOf(NV.settings.accent) !== -1) {
    return NV.settings.accent;
  }
  var stored = legacyValue('nv-accent');
  return ACCENT_IDS.indexOf(stored) !== -1 ? stored : 'blue';
};

NV.setAccent = function (id) {
  var accent = ACCENT_IDS.indexOf(id) !== -1 ? id : 'blue';
  NV.settings.accent = accent;
  mirrorSettings();
  document.documentElement.setAttribute('data-accent', accent);
  return NV.saveSettings({accent: accent});
};

function applyAccent() {
  document.documentElement.setAttribute('data-accent', NV.accent());
}

/* Angeheftete Projekte und Agenten: NV.settings ist maßgeblich, der alte
   localStorage-Schlüssel bleibt als Spiegel (und als Übergangsquelle, solange
   kein Serverstand existiert). */
NV.favoriteProjects = function () {
  if (!NV.settingsStored) {
    var legacy = legacyNames('nv-pinned-projects');
    if (legacy) return legacy;
  }
  return normalizeNames((NV.settings && NV.settings.favorite_projects) || []);
};

NV.setFavoriteProjects = function (names) {
  var list = normalizeNames(names);
  NV.settings.favorite_projects = list;
  mirrorSettings();
  return NV.saveSettings({favorite_projects: list});
};

NV.favoriteAgents = function () {
  if (!NV.settingsStored) {
    var legacy = legacyAgents();
    if (legacy) return legacy;
  }
  return normalizeAgents((NV.settings && NV.settings.favorite_agents) || []);
};

NV.setFavoriteAgents = function (items) {
  var list = normalizeAgents(items);
  NV.settings.favorite_agents = list;
  mirrorSettings();
  return NV.saveSettings({favorite_agents: list});
};

/* Beim Start: Meta-Angabe des Servers lesen. Fehlt oder bricht sie, bleibt
   der Standardzustand nutzbar; dann werden vorhandene localStorage-Werte in
   genau einem POST migriert. */
function readSettingsMeta() {
  var meta = document.querySelector('meta[name="vibe-settings"]');
  if (!meta) return null;
  try {
    var data = JSON.parse(meta.getAttribute('content') || '');
    return data && typeof data === 'object' ? data : null;
  } catch (error) { return null; }
}

function legacySettingsPatch() {
  var patch = {};
  var theme = legacyValue('nv-theme');
  if (theme !== null) {
    patch.theme = SETTINGS_THEMES.indexOf(theme) !== -1 ? theme : 'light';
  }
  var accent = legacyValue('nv-accent');
  if (accent !== null) {
    patch.accent = ACCENT_IDS.indexOf(accent) !== -1 ? accent : 'blue';
  }
  var features = legacyFeatures();
  if (features) patch.features = features;
  var projects = legacyNames('nv-pinned-projects');
  if (projects) patch.favorite_projects = projects;
  var agents = legacyAgents();
  if (agents) patch.favorite_agents = agents;
  return Object.keys(patch).length ? patch : null;
}

function bootSettings() {
  var meta = readSettingsMeta();
  if (meta && meta.settings && typeof meta.settings === 'object') {
    NV.settings = normalizeSettings(meta.settings);
    NV.settingsStored = meta.stored === true;
  } else {
    NV.settings = defaultSettings();
    NV.settingsStored = false;
  }
  if (NV.settingsStored) {
    mirrorSettings();
    return;
  }
  var patch = legacySettingsPatch();
  if (!patch) return;
  NV.settings = normalizeSettings(Object.assign({}, NV.settings, patch));
  mirrorSettings();
  NV.saveSettings(patch);
}

/* ES-module bridge: publish the shared script globals for other files. */
export { OC_URL, T, NV, ACCENT_IDS, errText, api, el, i18n, tr, setTx, setAttrTx, setAttrTxVars, setAnimLabel, setChromeLabel, NEWS_PHRASES, bt, NOTIFICATIONS_KEY, MAX_NOTIFICATIONS, toastBox, readJSON, readSessionJSON, saveSessionJSON, readNotifications, saveNotifications, persistNotification, toast, TOAST_AUTO_MS, startToastTimer, SETTINGS_THEMES, SETTINGS_FEATURE_IDS, SETTINGS_MAX_TEXT, SETTINGS_MAX_LIST, defaultFeatureSettings, defaultSettings, normalizeFeatures, normalizeNames, normalizeAgents, normalizeSettings, legacyValue, legacyFeatures, legacyNames, legacyAgents, mirrorSettings, settingsSaveSeq, settingsSaveChain, media, resolvedTheme, applyTheme, applyAnimations, featureMap, applyAccent, readSettingsMeta, legacySettingsPatch, bootSettings };
Object.assign(window, { OC_URL, T, NV, ACCENT_IDS, errText, api, el, i18n, tr, setTx, setAttrTx, setAttrTxVars, setAnimLabel, setChromeLabel, NEWS_PHRASES, bt, NOTIFICATIONS_KEY, MAX_NOTIFICATIONS, toastBox, readJSON, readSessionJSON, saveSessionJSON, readNotifications, saveNotifications, persistNotification, toast, TOAST_AUTO_MS, startToastTimer, SETTINGS_THEMES, SETTINGS_FEATURE_IDS, SETTINGS_MAX_TEXT, SETTINGS_MAX_LIST, defaultFeatureSettings, defaultSettings, normalizeFeatures, normalizeNames, normalizeAgents, normalizeSettings, legacyValue, legacyFeatures, legacyNames, legacyAgents, mirrorSettings, settingsSaveSeq, settingsSaveChain, media, resolvedTheme, applyTheme, applyAnimations, featureMap, applyAccent, readSettingsMeta, legacySettingsPatch, bootSettings });
