/* i18n core — dictionaries holder, language detection and public API. */
const DICTS = {en: {}, de: {}};
const LOCALES = {en: 'en-US', de: 'de-DE'};
const STORAGE_KEY = 'vibe_i18n_lang';
const DEFAULT_LANG = 'en';
function isSupported(value) {
    return typeof value === 'string'
      && Object.prototype.hasOwnProperty.call(DICTS, value);
  }
function readStored() {
    try {
      var store = window.localStorage || (typeof localStorage !== 'undefined' ? localStorage : null);
      var value = store && store.getItem(STORAGE_KEY);
      return isSupported(value) ? value : null;
    } catch (error) { return null; }
  }
function readMeta() {
    try {
      var doc = window.document;
      if (!doc || typeof doc.querySelector !== 'function') return null;
      var node = doc.querySelector('meta[name="vibe-language"]');
      var value = node && (node.getAttribute
        ? node.getAttribute('content') : node.content);
      return isSupported(value) ? value : null;
    } catch (error) { return null; }
  }
function readBrowser() {
    try {
      var nav = typeof navigator !== 'undefined' ? navigator : null;
      if (!nav) return null;
      var values = [];
      if (Array.isArray(nav.languages)) values = values.concat(nav.languages);
      if (nav.language) values.push(nav.language);
      for (var index = 0; index < values.length; index += 1) {
        var value = values[index];
        if (typeof value !== 'string') continue;
        var base = value.trim().toLowerCase().split(/[-_]/)[0];
        if (isSupported(base)) return base;
      }
    } catch (error) { return null; }
    return null;
  }
window.lang = readMeta() || readStored() || readBrowser() || DEFAULT_LANG;
function available() { return Object.keys(DICTS); }
function current() { return lang; }
function locale() { return LOCALES[lang] || LOCALES[DEFAULT_LANG]; }
function t(key, vars) {
    var text = key;
    var dict = DICTS[lang] || DICTS[DEFAULT_LANG];
    if (Object.prototype.hasOwnProperty.call(dict, key)) text = dict[key];
    else if (Object.prototype.hasOwnProperty.call(DICTS[DEFAULT_LANG], key)) text = DICTS[DEFAULT_LANG][key];
    text = String(text);
    if (vars) {
      Object.keys(vars).forEach(function (name) {
        text = text.split('{{' + name + '}}').join(String(vars[name]));
      });
    }
    return text;
  }
function applyLang(value) {
    var doc = window.document;
    if (doc && doc.documentElement) {
      doc.documentElement.setAttribute('lang', value);
      try { doc.documentElement.lang = value; } catch (error) { /* attrs suffice */ }
    }
  }
function set(next) {
    if (!Object.prototype.hasOwnProperty.call(DICTS, next)) return false;
    lang = next;
    applyLang(lang);
    try {
      var store = window.localStorage || (typeof localStorage !== 'undefined' ? localStorage : null);
      if (store) store.setItem(STORAGE_KEY, lang);
    } catch (error) { /* private mode: session-only choice */ }
    try {
      window.dispatchEvent(new window.CustomEvent('vibe:langchange', {detail: {lang: lang}}));
    } catch (error) { /* older browsers: listeners poll current() */ }
    return true;
  }
function formatNumber(value) { return Number(value || 0).toLocaleString(locale()); }
function formatCurrency(value) {
    return Number(value || 0).toLocaleString(locale(), {minimumFractionDigits: 4, maximumFractionDigits: 4}) + ' €';
  }
function extend(dicts) {
    if (!dicts || typeof dicts !== 'object') return api;
    ['en', 'de'].forEach(function (lang) {
      var extra = dicts[lang];
      if (!extra || typeof extra !== 'object') return;
      var target = DICTS[lang] || (DICTS[lang] = {});
      Object.keys(extra).forEach(function (key) { target[key] = extra[key]; });
    });
    return api;
  }
const api = {
    available: available,
    current: current,
    set: set,
    t: t,
    extend: extend,
    locale: locale,
    formatNumber: formatNumber,
    formatCurrency: formatCurrency,
    number: formatNumber,
    currency: formatCurrency,
    DICTS: DICTS
  };

export { DICTS, api, extend, applyLang };
