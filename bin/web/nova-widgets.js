/* F33 WP2 — Kombobox-Widget (Combobox/Agenten/Wizard/Editor).
 *
 * NV.combobox(values, current, opts) liefert
 * div.nv-combobox[data-nv-combobox][data-nv-field=<field>] mit
 * input[data-nv-combobox-input] (role=combobox, aria-expanded,
 * aria-controls) und ul[data-nv-combobox-list] (role=listbox) mit
 * li[data-nv-combobox-option] (role=option, aria-selected).
 *
 * Verhalten: Klick auf das Eingabefeld öffnet die gefilterte Liste
 * (Teilstring, case-insensitiv); Pfeiltasten navigieren; Enter/Klick
 * wählt; Esc schließt; der Wert steht in data-nv-value am Container und
 * im Eingabefeld. opts.blank erlaubt den leeren Wert (Anzeige opts.blank).
 * opts.onchange bekommt den neuen Wert. Alle Zustände über [hidden] auf
 * der Liste — keine display-Manipulation; DOM nur über el()/Textknoten.
 *
 * NV.modelCombobox nutzt seit GH-258 den schlanken NV.modelPicker mit
 * Volltextsuche, Anbieterfilter und „Zuletzt verwendet“ statt der früheren
 * Schnellfilter-Boxen. NV.combobox (Agenten-/Teamnamen) bleibt generisch.
 */
'use strict';

var NV_COMBOBOX_SEQUENCE = 0;

/* GH-131 — Schnellfilter über der Modellliste in den Einstellungen.
 *
 * Die Achsen entstehen aus den Modelldetails: Anbieter, Modellfamilie (ID vor
 * dem Schrägstrich), Kontextfenster, maximale Ausgabe, Bild-Eingabe, Preis und
 * Status. Assertion-Knoten (fakten.*) tragen ihren Wert in .wert. Leere und
 * bedeutungslose Werte ("unbekannt", "n/a", "-" …) erzeugen keine Option; eine
 * Achse erscheint erst ab zwei verschiedenen Werten. Die Auswahl gilt global
 * je Achse: alle montierten Leisten spiegeln sie, matches() verknüpft sie als
 * UND. GH-258 entfernte die Leisten aus den Modell-Comboboxen; die
 * Modelltabelle nutzt das Modul unverändert weiter.
 */
var NV_QUICK_MEANINGLESS = {
  '': true, 'unbekannt': true, 'unknown': true, 'keine angaben': true,
  'keine daten': true, 'n/a': true, 'na': true, '-': true, '--': true,
  '—': true, '–': true, 'null': true, 'none': true
};

var NV_QUICK_DIMENSIONS = [
  {key: 'anbieter', label: 'Anbieter', value: function (id, model) {
    return model.anbieter;
  }},
  {key: 'familie', label: 'Modellfamilie', value: function (id) {
    var text = String(id || '');
    var slash = text.indexOf('/');
    return slash > 0 ? text.slice(0, slash) : '';
  }},
  {key: 'kontext', label: 'Kontext', value: function (id, model) {
    return nvQuickFact(model, 'kontext');
  }},
  {key: 'ausgabe', label: 'Max. Ausgabe', value: function (id, model) {
    /* models.dev liefert fakten.max_output, der ausgelieferte Katalog
       fakten.ausgabe; beide plus das Top-Level-Feld abdecken. */
    return nvQuickMeaningful(nvQuickFact(model, 'ausgabe'))
      || nvQuickMeaningful(nvQuickFact(model, 'max_output'))
      || nvQuickMeaningful(model && model.max_output);
  }},
  {key: 'bild', label: 'Bild-Eingabe', value: function (id, model) {
    return nvQuickFact(model, 'bild');
  }},
  {key: 'preis', label: 'Preis', value: function (id, model) {
    return model.preis && model.preis.status;
  }},
  {key: 'status', label: 'Status', value: function (id, model) {
    return model.status;
  }}
];

var NV_QUICK_STATE = {};
var NV_QUICK_SUBSCRIBERS = [];

function nvQuickFact(model, key) {
  var node = model && model.fakten && model.fakten[key];
  if (node && typeof node === 'object') return node.wert;
  return node;
}

/* Ein Datenwert als Filteroption; '' heißt: keine verwertbare Angabe. */
function nvQuickMeaningful(raw) {
  if (raw === true) return 'ja';
  if (raw === false) return 'nein';
  if (raw == null || (typeof raw === 'object')) return '';
  var text = String(raw).trim();
  if (!text) return '';
  return NV_QUICK_MEANINGLESS[text.toLowerCase()] ? '' : text;
}

function nvQuickValue(dimension, id, model) {
  return nvQuickMeaningful(dimension.value(id || '', model || {}));
}

function nvQuickStateValue(key) {
  return Object.prototype.hasOwnProperty.call(NV_QUICK_STATE, key)
    ? NV_QUICK_STATE[key] : '';
}

/* Abgehängte Leisten werden beim nächsten Lauf aussortiert. Eine Leiste, die
   noch nie verbunden war (Aufbau im losen Baum), bleibt registriert. */
function nvQuickNotify() {
  NV_QUICK_SUBSCRIBERS = NV_QUICK_SUBSCRIBERS.filter(function (entry) {
    if (entry.node && entry.node.isConnected) entry.seen = true;
    if (entry.node && entry.seen && !entry.node.isConnected) return false;
    try {
      entry.fn();
    } catch (error) {
      /* Eine defekte Leiste darf die übrigen nicht blockieren. */
    }
    return true;
  });
}

function nvQuickSubscribe(fn, node) {
  var entry = {fn: fn, node: node || null,
    seen: !!(node && node.isConnected)};
  NV_QUICK_SUBSCRIBERS.push(entry);
  return function () {
    var index = NV_QUICK_SUBSCRIBERS.indexOf(entry);
    if (index >= 0) NV_QUICK_SUBSCRIBERS.splice(index, 1);
  };
}

function nvQuickSet(key, value) {
  key = String(key || '');
  if (!key) return;
  var text = String(value == null ? '' : value);
  if (text) NV_QUICK_STATE[key] = text;
  else delete NV_QUICK_STATE[key];
  nvQuickNotify();
}

function nvQuickReset() {
  NV_QUICK_STATE = {};
  nvQuickNotify();
}

/* Achsen mit den tatsächlich vorkommenden Werten, dedupliziert und sortiert.
   Sind verfügbare IDs übergeben, zählen nur diese Modelle; Katalogeinträge
   ohne aktuelles Modell erzeugen damit keine Filter. */
function nvQuickDimensions(details, availableIds) {
  var map = details && typeof details === 'object' ? details : {};
  var ids = Array.isArray(availableIds)
    ? availableIds.map(function (id) { return String(id); })
    : Object.keys(map);
  var dimensions = [];
  NV_QUICK_DIMENSIONS.forEach(function (dimension) {
    var values = {};
    ids.forEach(function (id) {
      var value = nvQuickValue(dimension, id, map[id]);
      if (value) values[value] = true;
    });
    var list = Object.keys(values).sort(function (a, b) {
      return a.localeCompare(b);
    });
    if (list.length < 2) return;
    dimensions.push({key: dimension.key, label: dimension.label,
      values: list});
  });
  return dimensions;
}

function nvQuickMatches(id, details) {
  var model = details || {};
  var keys = Object.keys(NV_QUICK_STATE);
  for (var i = 0; i < keys.length; i++) {
    var wanted = NV_QUICK_STATE[keys[i]];
    if (!wanted) continue;
    var dimension = null;
    for (var j = 0; j < NV_QUICK_DIMENSIONS.length; j++) {
      if (NV_QUICK_DIMENSIONS[j].key === keys[i]) {
        dimension = NV_QUICK_DIMENSIONS[j];
        break;
      }
    }
    if (!dimension) continue;
    if (nvQuickValue(dimension, String(id || ''), model) !== wanted) {
      return false;
    }
  }
  return true;
}

/* Eine Leiste mit je einem select[data-nv-quick-filter] pro Achse und einem
   gemeinsamen Reset. Alle Leisten teilen den Zustand und werden nach Änderungen
   einer anderen Leiste nachgezogen. */
function nvQuickBar(details, availableIds) {
  var dimensions = nvQuickDimensions(details, availableIds);
  var bar = el('div', {class: 'nv-quick-filters',
    'data-nv-quick-filters': '', role: 'group',
    'aria-label': String(tr('Schnellfilter'))});
  var selects = {};

  dimensions.forEach(function (dimension) {
    var select = el('select', {
      'data-nv-quick-filter': dimension.key,
      'aria-label': String(tr(dimension.label))
    });
    select.append(el('option', {value: ''}, String(tr('Alle'))));
    dimension.values.forEach(function (value) {
      select.append(el('option', {value: value}, value));
    });
    select.value = nvQuickStateValue(dimension.key);
    select.addEventListener('change', function () {
      nvQuickSet(dimension.key, select.value);
    });
    selects[dimension.key] = select;
    bar.append(el('label', {class: 'nv-quick-filter'},
      el('span', {class: 'nv-quick-filter-label'},
        String(tr(dimension.label))), select));
  });

  var reset = el('button', {class: 'nv-btn nv-ghost nv-quick-filter-reset',
    type: 'button', 'data-nv-quick-filter-reset': ''},
    String(tr('Filter zurücksetzen')));
  reset.addEventListener('click', function () { nvQuickReset(); });
  bar.append(reset);

  nvQuickSubscribe(function () {
    Object.keys(selects).forEach(function (key) {
      var select = selects[key];
      var wanted = nvQuickStateValue(key);
      var known = false;
      for (var i = 0; i < select.options.length; i++) {
        if (select.options[i].value === wanted) { known = true; break; }
      }
      select.value = known ? wanted : '';
    });
  }, bar);

  if (!dimensions.length) bar.hidden = true;
  return bar;
}

NV.quickFilters = {
  bar: nvQuickBar,
  set: nvQuickSet,
  reset: nvQuickReset,
  subscribe: nvQuickSubscribe,
  matches: nvQuickMatches,
  dimensions: nvQuickDimensions
};

/* GH-226 — gemeinsame Agentenauswahl: eine beschriftete Checkbox je Agent,
 * darüber ein Suchfeld. Anders als die Modell-Combobox gibt es hier bewusst
 * keine Schnellfilter; die Auswahl bleibt als Liste im DOM sichtbar. Der
 * Container meldet `opts.onchange(liste)` in Optionsreihenfolge.
 *
 * Hooks: [data-nv-agent-picker], [data-nv-agent-picker-search],
 * [data-nv-agent-option].
 */
NV.agentPicker = function (options, selected, opts) {
  var settings = opts || {};
  var names = [];
  var seen = {};
  (options == null ? [] : options).forEach(function (value) {
    var name = String(value == null ? '' : value);
    if (!name || seen[name]) return;
    seen[name] = true;
    names.push(name);
  });
  var picked = {};
  function mark(values) {
    picked = {};
    (values == null ? [] : values).forEach(function (value) {
      var name = String(value && typeof value === 'object'
        ? value.name : value == null ? '' : value);
      if (seen[name]) picked[name] = true;
    });
  }
  mark(selected);

  var onchange = typeof settings.onchange === 'function' ? settings.onchange : null;
  var placeholder = settings.placeholder || tr('Agenten suchen …');
  var search = el('input', {type: 'search',
    'data-nv-agent-picker-search': '', class: 'nv-agent-picker-search',
    placeholder: placeholder, 'aria-label': placeholder});
  var list = el('div', {class: 'nv-agent-picker-list', role: 'group',
    'aria-label': String(tr('Agenten'))});
  var rows = [];
  var container = el('div', {class: 'nv-agent-picker',
    'data-nv-agent-picker': '',
    'data-nv-field': settings.field == null ? '' : String(settings.field)},
    search, list);

  function value() {
    return names.filter(function (name) { return picked[name]; });
  }

  function notify() {
    container.setAttribute('data-nv-value', value().join(','));
    if (onchange) onchange(value());
  }

  names.forEach(function (name) {
    var box = el('input', {type: 'checkbox', value: name,
      'data-nv-agent-checkbox': '', 'aria-label': name});
    box.checked = !!picked[name];
    box.addEventListener('change', function () {
      if (box.checked) picked[name] = true;
      else delete picked[name];
      notify();
    });
    var row = el('label', {class: 'nv-agent-option',
      'data-nv-agent-option': name}, box,
      el('span', {class: 'nv-agent-option-name'}, name));
    rows.push({name: name, node: row});
    list.append(row);
  });
  if (!names.length) {
    list.append(el('p', {class: 'nv-muted'}, tr('Keine Agenten vorhanden')));
  }

  search.addEventListener('input', function () {
    var needle = String(search.value || '').trim().toLowerCase();
    rows.forEach(function (row) {
      row.node.hidden = !!needle && row.name.toLowerCase().indexOf(needle) < 0;
    });
  });

  container.setAttribute('data-nv-value', value().join(','));
  return container;
};

NV.combobox = function (values, current, opts) {
  var options = (values == null ? [] : values).map(function (value) {
    return String(value);
  });
  var blank = opts && opts.blank != null ? String(opts.blank) : null;
  var onchange = opts && typeof opts.onchange === 'function' ? opts.onchange : null;
  var placeholder = (opts && opts.placeholder) || tr('Modell suchen …');

  var list = el('ul', {class: 'nv-combobox-list',
    'data-nv-combobox-list': '', role: 'listbox',
    id: 'nv-combobox-' + (NV_COMBOBOX_SEQUENCE += 1), hidden: ''});
  var input = el('input', {'data-nv-combobox-input': '', type: 'text',
    role: 'combobox', 'aria-expanded': 'false', 'aria-controls': list.id,
    placeholder: placeholder, 'aria-label': placeholder});
  var icon = el('span', {class: 'nv-combobox-icon', 'aria-hidden': 'true'}, '⌕');
  var field = el('div', {class: 'nv-combobox-field'}, icon, input);
  var container = el('div', {class: 'nv-combobox',
    'data-nv-combobox': '', 'data-nv-field': opts && opts.field
      ? String(opts.field) : ''}, field, list);

  var selected = String(current == null ? '' : current);
  var filter = '';
  var active = -1;
  var rendered = [];

  function display() {
    input.value = selected ? String(selected) : (blank || '');
  }

  function buildItems() {
    var items = [];
    if (blank != null) items.push('');
    var needle = filter.toLowerCase();
    options.forEach(function (value) {
      if (needle && value.toLowerCase().indexOf(needle) < 0) return;
      items.push(value);
    });
    return items;
  }

  function isOpen() { return list.hidden !== true; }

  function markActive() {
    rendered.forEach(function (item, index) {
      item.node.setAttribute('aria-selected', String(index === active));
    });
  }

  function render() {
    rendered = buildItems().map(function (value) {
      var node = el('li', {class: 'nv-combobox-option',
        'data-nv-combobox-option': '', role: 'option', 'aria-selected': 'false'});
      node.append(document.createTextNode(value ? value : (blank || '')));
      node.addEventListener('click', function () { select(value); });
      return {value: value, node: node};
    });
    list.replaceChildren();
    rendered.forEach(function (item) { list.append(item.node); });
    if (active >= rendered.length) {
      active = rendered.length ? 0 : -1;
    } else if (active < 0 && rendered.length) {
      active = 0;
    }
    markActive();
  }

  function open() {
    if (isOpen()) return;
    filter = '';
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    render();
    var wanted = -1;
    for (var i = 0; i < rendered.length; i++) {
      if (rendered[i].value === selected) { wanted = i; break; }
    }
    active = wanted >= 0 ? wanted : 0;
    markActive();
  }

  function close() {
    if (!isOpen()) return;
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    display();
  }
  /* Der globale Klick-außerhalb-Handler schließt über denselben Pfad, damit
     das Eingabefeld wieder den gewählten Wert statt des Suchtexts zeigt. */
  container.__nvComboboxClose = close;

  function select(value) {
    selected = value;
    container.setAttribute('data-nv-value', value);
    close();
    display();
    if (onchange) onchange(value);
  }

  /* F34: Fokus und Klick öffnen die Liste; ein offener Klick klappt sie nicht
     wieder zu. Schließen über Escape oder Klick außerhalb. */
  input.addEventListener('focus', function () { open(); });
  input.addEventListener('click', function () { open(); });

  input.addEventListener('input', function () {
    if (!isOpen()) return;
    filter = input.value;
    render();
  });


  input.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && isOpen()) {
      close();
      return;
    }
    if (event.key === 'Enter' && isOpen()) {
      if (active >= 0 && rendered[active]) {
        event.preventDefault();
        select(rendered[active].value);
      }
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!isOpen()) open();
      active = event.key === 'ArrowDown'
        ? Math.min(active + 1, Math.max(rendered.length - 1, 0))
        : Math.max(active - 1, 0);
      markActive();
    }
  });

  container.setAttribute('data-nv-value', selected);
  display();
  return container;
};

document.addEventListener('click', function (event) {
  document.querySelectorAll('[data-nv-combobox]').forEach(function (container) {
    if (container.contains(event.target)) return;
    var input = container.querySelector('[data-nv-combobox-input]');
    if (!input || input.getAttribute('aria-expanded') !== 'true') return;
    if (typeof container.__nvComboboxClose === 'function') {
      container.__nvComboboxClose();
      return;
    }
    var list = container.querySelector('[data-nv-combobox-list]');
    if (list) list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
  });
});

/* GH-372 — Fragetext mit Markdown-Links: nur [Text](Ziel) wird zum Anker,
   alles andere bleibt unveränderter Textknoten. Interne Ziele (#/...) lösen
   NV.navigate aus, ohne die Rückfrage zu beantworten; http(s)/mailto öffnen
   in einem neuen Tab. Unvollständige Klammern bleiben wörtlich stehen. */
NV.linkedText = function (text) {
  var frag = document.createDocumentFragment();
  var source = String(text == null ? '' : text);
  function appendLink(label, rawTarget) {
    var href = String(rawTarget == null ? '' : rawTarget).trim();
    if (/^#\//.test(href)) {
      var anchor = el('a', {href: href, class: 'nv-question-link',
        'data-nv-question-link': ''}, label);
      (function (target) {
        anchor.addEventListener('click', function (event) {
          event.preventDefault();
          if (typeof NV.navigate === 'function') NV.navigate(target);
        });
      })(href);
      frag.append(anchor);
      return true;
    }
    if (/^https?:\/\//i.test(href) || /^mailto:/i.test(href)) {
      frag.append(el('a', {href: href, class: 'nv-question-link',
        target: '_blank', rel: 'noopener noreferrer'}, label));
      return true;
    }
    return false;
  }
  var pattern = /\[([^\]\n]+)\]\(([^)\n]+)\)/g;
  var last = 0;
  var match;
  while ((match = pattern.exec(source))) {
    if (match.index > last) {
      frag.append(document.createTextNode(source.slice(last, match.index)));
    }
    if (!appendLink(match[1], match[2])) {
      frag.append(document.createTextNode(match[0]));
    }
    last = pattern.lastIndex;
  }
  if (last < source.length) {
    frag.append(document.createTextNode(source.slice(last)));
  }
  return frag;
};

/* F34 — gemeinsame Rückfrage-Karte für Postfach und Aktivität.
 * Antworten werden lokal gezeichnet (Karte entfernen, Toast, Zähler/Banner/
 * Glocke über NV.questions aktualisieren); ein Voll-Neurender gibt es nicht.
 */
NV.questionCard = function (question, opts) {
  var q = question || {};
  var id = String(q.id || '');
  var settings = opts || {};
  var options = Array.isArray(q.options) ? q.options.map(String) : [];
  var runOrigin = String(q.origin || '') === 'run';
  var articleAttrs = {class: 'nv-question-card',
    'data-nv-question': '', 'data-nv-question-id': id};
  if (runOrigin) articleAttrs['data-nv-question-origin'] = 'run';
  var article = el('article', articleAttrs);
  var meta = [q.project, q.agent].filter(Boolean).map(String).join(' · ');
  if (meta) article.append(el('div', {class: 'nv-question-meta'}, meta));
  article.append(el('p', {class: 'nv-question-text'}, NV.linkedText(String(q.text || ''))));
  if (runOrigin) {
    article.append(el('span', {class: 'nv-question-origin-badge',
      'data-nv-question-origin-badge': ''}, tr('Agent im Lauf')));
    article.append(el('p', {class: 'nv-question-target-note',
      'data-nv-question-target-note': ''},
      tr('Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.')));
    var project = String(q.project || '');
    if (project) {
      article.append(el('a', {class: 'nv-question-output-link',
        'data-nv-question-output-link': '',
        href: '#/project/' + encodeURIComponent(project) + '/output'},
        tr('Laufprotokoll öffnen')));
    }
  }

  var error = el('p', {class: 'nv-form-error', 'data-nv-question-error': '', hidden: ''});
  var fields = [];
  var controls = [];

  function setBusy(busy) {
    if (busy) article.setAttribute('aria-busy', 'true');
    else article.removeAttribute('aria-busy');
    fields.forEach(function (field) { field.disabled = busy; });
    controls.forEach(function (button) { button.disabled = busy; });
  }

  async function send(payload) {
    if (article.getAttribute('aria-busy') === 'true') return;
    error.hidden = true;
    setBusy(true);
    try {
      var body = {action: 'answer', id: id};
      var engine = i18n();
      if (engine && typeof engine.current === 'function') body.lang = engine.current();
      Object.keys(payload).forEach(function (key) { body[key] = payload[key]; });
      var result = await api('/api/questions', body);
      if (result && result.ok === false) {
        throw new Error(bt(result.message) || tr('Antwort nicht gespeichert.'));
      }
      var message = bt(result && result.message) || tr('Antwort gespeichert.');
      article.remove();
      if (NV.questions && typeof NV.questions.remove === 'function') {
        NV.questions.remove(id);
      }
      toast(message);
      if (typeof settings.onAnswered === 'function') settings.onAnswered(q, result);
    } catch (e) {
      error.hidden = false;
      error.textContent = String(e && e.message || e);
    } finally {
      setBusy(false);
    }
  }

  if (options.length) {
    var choices = el('div', {class: 'nv-question-options'});
    var defaultOption = typeof q.default_option === 'number'
      && q.default_option % 1 === 0 ? q.default_option : -1;
    options.forEach(function (label, index) {
      var isDefault = index === defaultOption;
      var attrs = {class: isDefault ? 'nv-btn nv-primary' : 'nv-btn nv-ghost',
        type: 'button', 'data-nv-answer': String(index + 1)};
      if (isDefault) {
        attrs['data-nv-default-option'] = '';
        attrs['aria-current'] = 'true';
      }
      var button = el('button', attrs, bt(String(label)));
      // Der Hook ist 1-basiert, das Backend erwartet den 0-basierten Index.
      button.addEventListener('click', function () { send({option: index}); });
      controls.push(button);
      choices.append(button);
    });
    article.append(choices);
  }

  if (q.free_text !== false) {
    var field = el('input', {type: 'text', 'data-nv-answer-field': '',
      'data-nv-field': 'answer',
      'aria-label': tr('Eigene Antwort …'), placeholder: tr('Eigene Antwort …')});
    var sendButton = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-answer-send': ''}, tr('Antwort senden'));
    sendButton.addEventListener('click', function () {
      var value = String(field.value || '').trim();
      if (!value) {
        error.hidden = false;
        error.textContent = String(tr('Bitte eine Antwort eingeben.'));
        field.focus();
        return;
      }
      send({text: value});
    });
    field.addEventListener('keydown', function (event) {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      sendButton.click();
    });
    fields.push(field);
    controls.push(sendButton);
    article.append(el('div', {class: 'nv-question-answer'}, field, sendButton));
  }

  article.append(error);
  return article;
};

/* ------------------------------------------------------------------------- */
/* GH-57 — gemeinsame Komponenten der Einstellungen                          */
/* ------------------------------------------------------------------------- */

/* Beliebige Inhalte in einen Container übernehmen (wie NV.context.fillNode,
   aber lokal, damit die Komponenten unabhängig von der Kerndatei bleiben). */
function nvWidgetFill(target, value) {
  if (!target) return;
  var holder = el('div', {}, value);
  target.replaceChildren.apply(target, Array.prototype.slice.call(holder.childNodes));
}

var NV_EDITVIEW_WIDTH_KEY = 'nv-editview-width';
var editView = document.querySelector('aside[data-nv-editview]');
var editScrim = document.querySelector('[data-nv-editview-scrim]');
var editViewMarker = null;

function nvEditViewMarked() {
  return !!(editView && editView.hasAttribute('data-nv-ticket-editor'));
}

function nvEditViewWidth() {
  var ticket = nvEditViewMarked();
  var minimum = ticket ? 480 : 352;
  var stored = sessionStorage.getItem(NV_EDITVIEW_WIDTH_KEY);
  var pixels = parseFloat(stored);
  return isFinite(pixels) && pixels >= minimum
    ? Math.min(pixels, window.innerWidth * 0.7) + 'px'
    : ticket ? 'max(38vw, 30rem)' : 'max(30vw, 22rem)';
}

/* GH-322: Die reale Breite der Bearbeitungsansicht an CSS melden, damit die
   Toast-Spalte links davon Platz findet. Die Inline-Breite ist bereits vor
   dem Einblenden gesetzt; mobil setzt CSS den Versatz ohnehin zurück. */
function nvSyncToastEditViewWidth(width) {
  var value = width == null ? '' : String(width).trim();
  if (value) {
    document.body.style.setProperty('--nv-toast-editview', value);
  } else {
    document.body.style.removeProperty('--nv-toast-editview');
  }
}

/* GH-56: Der Ticket-Editor markiert das geteilte Aside, damit CSS und
   Breitenlogik ihn von den übrigen Bearbeitungsansichten unterscheiden. */
function nvSetEditViewMarker(attribute) {
  if (editViewMarker && editViewMarker !== attribute) {
    editView.removeAttribute(editViewMarker);
  }
  editViewMarker = attribute || null;
  if (editViewMarker) editView.setAttribute(editViewMarker, '');
}

var editViewSidebar = editView ? NV.sidebar.attach({
  panel: editView,
  scrim: editScrim,
  bodyAttribute: 'data-nv-editview-open',
  modal: true,
  fill: function (opts) {
    nvSetEditViewMarker(opts.marker || null);
    nvWidgetFill(editView.querySelector('[data-nv-editview-title]'), opts.title);
    nvWidgetFill(editView.querySelector('[data-nv-editview-body]'), opts.content);
    nvWidgetFill(editView.querySelector('[data-nv-editview-foot]'), opts.footer);
    editView.style.width = nvEditViewWidth();
    nvSyncToastEditViewWidth(editView.style.width);
  },
  onClose: function () {
    nvSetEditViewMarker(null);
    nvSyncToastEditViewWidth('');
  }
}) : null;

NV.editView = {
  open: function (options) {
    if (editViewSidebar) editViewSidebar.open(options);
  },
  close: function () {
    if (editViewSidebar) editViewSidebar.close();
  },
  isOpen: function () { return !!editViewSidebar && editViewSidebar.isOpen(); }
};

if (editView) {
  var editClose = editView.querySelector('[data-nv-editview-close]');
  if (editClose) {
    editClose.setAttribute('aria-label', tr('Bearbeitung schließen'));
    editClose.setAttribute('title', tr('Bearbeitung schließen'));
    editClose.addEventListener('click', function () { NV.editView.close(); });
  }
  editView.setAttribute('aria-label', tr('Bearbeitungsansicht'));

  var resizeHandle = editView.querySelector('[data-nv-editview-resize]');
  if (resizeHandle) {
    resizeHandle.addEventListener('pointerdown', function (event) {
      if (window.innerWidth <= 768) return;
      event.preventDefault();
      var startX = event.clientX;
      var startWidth = editView.getBoundingClientRect().width;
      var minimum = nvEditViewMarked() ? 480 : 352;
      var limit = window.innerWidth * 0.7;
      function move(moveEvent) {
        var next = Math.min(limit, Math.max(minimum,
          startWidth + startX - moveEvent.clientX));
        editView.style.width = Math.round(next) + 'px';
        nvSyncToastEditViewWidth(editView.style.width);
      }
      function stop() {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', stop);
        sessionStorage.setItem(NV_EDITVIEW_WIDTH_KEY,
          String(Math.round(editView.getBoundingClientRect().width)));
      }
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', stop);
    });
  }
}

/* Bestätigungen ohne window.confirm — immer im kleineren Kontext-Panel. */
NV.confirmView = function (options) {
  var opts = options || {};
  var foot = el('div', {class: 'nv-form-actions'},
    el('button', {class: 'nv-btn nv-primary' + (opts.danger ? ' nv-danger' : ''),
      type: 'button',
      on: {click: function () {
        NV.context.close();
        if (typeof opts.onConfirm === 'function') opts.onConfirm();
      }}}, opts.confirmLabel || tr('Bestätigen')),
    el('button', {class: 'nv-btn', type: 'button',
      on: {click: function () { NV.context.close(); }}}, tr('Abbrechen')));
  NV.context.open({title: opts.title || tr('Bestätigung'),
    content: el('div', {class: 'nv-stack'},
      opts.message || el('p', {}, ''), opts.content || null),
    footer: foot, modal: true});
};

/* GH-450: Bestätigungsdialog vor jedem Fortsetzen-Start. Die Vorschau wird
 * ohne Nebenwirkung abgefragt; der Dialog öffnet erst mit ihrem Ergebnis,
 * damit Zielpaket und Modus sofort stimmen. Abbrechen schließt ohne POST;
 * Bestätigen reicht die getrimmte Anweisung nur dann weiter, wenn sie nicht
 * leer ist. */
var NV_RESUME_DIALOG_SEQ = 0;

NV.resumeTargetText = function (pkg) {
  var id = String(pkg && pkg.id || '');
  var title = String(pkg && pkg.title || '');
  if (id && title) return id + ' · ' + title;
  return id || title;
};

NV.resumeDialog = function (options) {
  var opts = options || {};
  var name = String(opts.name || '');
  var session = String(opts.session || '').trim();
  var query = '/api/continue-preview?name=' + encodeURIComponent(name);
  if (session) query += '&session=' + encodeURIComponent(session);
  var seq = ++NV_RESUME_DIALOG_SEQ;

  function show(preview) {
    if (seq !== NV_RESUME_DIALOG_SEQ) return;
    var data = preview && typeof preview === 'object' ? preview : {};
    var ok = data.ok !== false && String(data.mode || '') !== 'none';
    var mode = ok ? String(data.mode || 'resume') : 'none';
    var effectiveSession = String(data.session || session || '');
    var targetText = NV.resumeTargetText(data.package)
      || tr('Kein offenes Arbeitspaket');
    var modeText;
    if (mode === 'resume') {
      modeText = tr('Bestehende Sitzung fortsetzen')
        + (effectiveSession ? ': ' + effectiveSession : '');
    } else if (mode === 'new') {
      modeText = tr('Neue Sitzung starten');
    } else {
      modeText = tr('Es wird nichts gestartet.');
    }
    var messageText = ok ? '' : (bt(data.message) || tr('Aktion fehlgeschlagen'));
    var message = el('p', {'data-nv-resume-message': '', class: 'nv-muted'},
      messageText);
    message.hidden = !messageText;
    var instruction = el('textarea', {'data-nv-resume-instruction': '',
      rows: '3', 'aria-label': tr('Anschluss-Anweisung (optional)'),
      placeholder: tr('Anschluss-Anweisung (optional)')});
    var confirm = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-action': 'resume-confirm'}, tr('Bestätigen'));
    confirm.disabled = !ok;
    var cancel = el('button', {class: 'nv-btn', type: 'button',
      'data-nv-action': 'resume-cancel'}, tr('Abbrechen'));
    var actionRow = el('div', {class: 'nv-form-actions'}, confirm, cancel);
    var dialog = el('div', {'data-nv-resume-dialog': '', class: 'nv-stack'},
      el('p', {}, el('strong', {}, tr('Zielpaket') + ': '),
        el('span', {'data-nv-resume-target': ''}, targetText)),
      el('p', {}, el('strong', {}, tr('Modus') + ': '),
        el('span', {'data-nv-resume-mode': ''}, modeText)),
      message,
      el('label', {class: 'nv-field'},
        el('span', {}, tr('Anschluss-Anweisung (optional)')), instruction),
      actionRow);
    cancel.addEventListener('click', function () {
      NV.context.close();
    });
    confirm.addEventListener('click', function () {
      if (confirm.disabled) return;
      confirm.disabled = true;
      var text = String(instruction.value || '').trim();
      NV.context.close();
      if (typeof opts.onConfirm === 'function') opts.onConfirm(text, data);
    });
    NV.context.open({title: tr('Fortsetzen bestätigen'), content: dialog});
  }

  api(query).then(function (preview) {
    show(preview);
  }).catch(function (error) {
    show({ok: false, mode: 'none',
      message: String(error && error.message || error)});
  });
};

/* GH-258 — schlanker Modell-Picker: gestyltes Dropdown mit Volltextsuche,
 * optionalem Anbieterfilter und „Zuletzt verwendet“. Öffentliche Hooks:
 * div[data-nv-combobox][data-nv-model-picker], input[data-nv-combobox-input],
 * [data-nv-model-panel], ul[data-nv-combobox-list] und
 * [data-nv-model-providers]. Die alte Optionsliste mit Schnellfiltern entfällt.
 */
var NV_MODEL_RECENT_KEY = 'nv-model-recent';
var NV_MODEL_RECENT_LIMIT = 3;

function nvModelProviderPrefix(value) {
  var text = String(value == null ? '' : value);
  var slash = text.indexOf('/');
  return slash > 0 ? text.slice(0, slash) : '';
}

function nvModelReadRecent() {
  try {
    var raw = window.localStorage.getItem(NV_MODEL_RECENT_KEY);
    var parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed.map(function (value) { return String(value); });
  } catch (error) {
    return [];
  }
}

function nvModelRemember(value) {
  if (!value) return;
  var entries = nvModelReadRecent().filter(function (entry) {
    return entry !== value;
  });
  entries.unshift(String(value));
  try {
    window.localStorage.setItem(NV_MODEL_RECENT_KEY,
      JSON.stringify(entries.slice(0, NV_MODEL_RECENT_LIMIT)));
  } catch (error) {
    /* Ohne Speicher bleibt die Auswahl trotzdem gültig. */
  }
}

NV.modelPicker = function (models, current, opts) {
  var settings = opts || {};
  var options = (models == null ? [] : models).map(function (value) {
    return String(value);
  });
  var blank = settings.blank != null ? String(settings.blank) : null;
  var onchange = typeof settings.onchange === 'function' ? settings.onchange : null;
  var placeholder = settings.placeholder || tr('Modell suchen …');

  var selected = String(current == null ? '' : current);
  var filter = '';
  var provider = '';
  var active = -1;
  var mainRows = [];

  var listId = 'nv-model-list-' + (NV_COMBOBOX_SEQUENCE += 1);
  var mainList = el('ul', {class: 'nv-combobox-list nv-model-list',
    'data-nv-combobox-list': '', role: 'listbox', id: listId});
  var input = el('input', {'data-nv-combobox-input': '', type: 'text',
    role: 'combobox', 'aria-expanded': 'false', 'aria-controls': listId,
    placeholder: placeholder, 'aria-label': placeholder});
  var icon = el('span', {class: 'nv-combobox-icon', 'aria-hidden': 'true'}, '⌕');
  var field = el('div', {class: 'nv-combobox-field'}, icon, input);

  var recentSection = el('section', {class: 'nv-model-recent',
    'data-nv-model-recent': '', hidden: ''});
  var recentList = el('ul', {class: 'nv-model-recent-list'});
  recentSection.append(
    el('div', {class: 'nv-model-section-title'}, tr('Zuletzt verwendet')),
    recentList);
  var noResults = el('p', {class: 'nv-model-empty',
    'data-nv-model-empty': '', hidden: ''}, tr('Keine Modelle gefunden'));
  var listArea = el('div', {class: 'nv-model-list-area'},
    recentSection, mainList, noResults);

  /* Anbieterleiste nur ab zwei verschiedenen Präfixen und nur, wenn
     mindestens eine ID einen Schrägstrich trägt. */
  var prefixSeen = {};
  options.forEach(function (value) {
    var prefix = nvModelProviderPrefix(value);
    if (prefix) prefixSeen[prefix] = true;
  });
  var prefixes = Object.keys(prefixSeen).sort();
  var providersBar = null;
  var providerButtons = [];
  if (prefixes.length >= 2) {
    providersBar = el('div', {class: 'nv-model-providers',
      'data-nv-model-providers': '', role: 'group',
      'aria-label': tr('Anbieter')});
    [{key: '', label: tr('Alle')}].concat(prefixes.map(function (prefix) {
      return {key: prefix, label: prefix};
    })).forEach(function (entry) {
      var attrs = {type: 'button', class: 'nv-model-provider',
        'data-nv-provider': entry.key,
        'aria-pressed': String(entry.key === '')};
      if (entry.key) attrs['data-nv-model-provider'] = '';
      var button = el('button', attrs, entry.label);
      button.addEventListener('click', function (event) {
        event.preventDefault();
        setProvider(entry.key);
      });
      providersBar.append(button);
      providerButtons.push({key: entry.key, node: button});
    });
  }

  var panelBody = el('div', {class: 'nv-model-panel-body'});
  if (providersBar) panelBody.append(providersBar);
  panelBody.append(listArea);
  var panel = el('div', {class: 'nv-model-panel',
    'data-nv-model-panel': '', hidden: ''}, panelBody);

  var container = el('div', {class: 'nv-combobox nv-model-combobox',
    'data-nv-combobox': '', 'data-nv-model-picker': '',
    'data-nv-field': settings.field == null ? '' : String(settings.field)},
    field, panel);

  function isOpen() { return panel.hidden !== true; }

  function display() {
    input.value = selected ? String(selected) : (blank || '');
  }

  function matchesProvider(value) {
    if (!provider) return true;
    return nvModelProviderPrefix(value) === provider;
  }

  function matchesSearch(value) {
    var needle = filter.trim().toLowerCase();
    return !needle || value.toLowerCase().indexOf(needle) >= 0;
  }

  function addRow(list, value, text, recent) {
    var attrs = {class: 'nv-combobox-option nv-model-option',
      'data-nv-combobox-option': '', role: 'option', 'aria-selected': 'false'};
    if (recent) attrs['data-nv-recent'] = '';
    var node = el('li', attrs);
    node.append(document.createTextNode(text));
    node.addEventListener('click', function () { select(value); });
    list.append(node);
    return node;
  }

  function renderMain() {
    mainList.replaceChildren();
    mainRows = [];
    if (blank != null) {
      mainRows.push({value: '', node: addRow(mainList, '', blank, false)});
    }
    options.forEach(function (value) {
      if (!matchesProvider(value) || !matchesSearch(value)) return;
      mainRows.push({value: value,
        node: addRow(mainList, value, value, false)});
    });
    if (active >= mainRows.length) active = mainRows.length ? 0 : -1;
    else if (active < 0 && mainRows.length) active = 0;
    markActive();
    noResults.hidden = mainRows.length > 0;
  }

  function renderRecent() {
    recentList.replaceChildren();
    var offered = {};
    options.forEach(function (value) { offered[value] = true; });
    var seen = {};
    var items = [];
    nvModelReadRecent().forEach(function (value) {
      if (items.length >= NV_MODEL_RECENT_LIMIT) return;
      if (!offered[value] || value === selected || seen[value]) return;
      if (!matchesProvider(value)) return;
      seen[value] = true;
      items.push(value);
    });
    items.forEach(function (value) {
      addRow(recentList, value, value, true);
    });
    recentSection.hidden = !items.length || !!filter.trim();
  }

  function render() {
    renderMain();
    renderRecent();
  }

  function markActive() {
    mainRows.forEach(function (row, index) {
      row.node.setAttribute('aria-selected', String(index === active));
    });
  }

  function open(selectAll) {
    if (isOpen()) return;
    filter = '';
    panel.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    render();
    var wanted = -1;
    for (var i = 0; i < mainRows.length; i++) {
      if (mainRows[i].value === selected) { wanted = i; break; }
    }
    active = wanted >= 0 ? wanted : (mainRows.length ? 0 : -1);
    markActive();
    if (selectAll) {
      try { input.select(); } catch (error) { /* Auswahl ist nur Komfort. */ }
    }
  }

  function close() {
    if (!isOpen()) return;
    panel.hidden = true;
    filter = '';
    input.setAttribute('aria-expanded', 'false');
    display();
  }
  container.__nvComboboxClose = close;

  function select(value) {
    selected = String(value == null ? '' : value);
    container.setAttribute('data-nv-value', selected);
    nvModelRemember(selected);
    close();
    display();
    if (onchange) onchange(selected);
  }

  function setProvider(key) {
    provider = String(key || '');
    providerButtons.forEach(function (entry) {
      entry.node.setAttribute('aria-pressed',
        String(entry.key === provider));
    });
    active = mainRows.length ? 0 : -1;
    render();
  }

  input.addEventListener('focus', function () { open(true); });
  input.addEventListener('click', function () { open(true); });
  input.addEventListener('input', function () {
    /* Nach Escape/Klick außerhalb ohne select-all öffnen, damit der frisch
       getippte Text nicht durch die Markierung des Anzeigewerts verloren geht. */
    if (!isOpen()) open(false);
    filter = input.value;
    render();
  });
  input.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && isOpen()) {
      event.stopPropagation();
      close();
      return;
    }
    if (event.key === 'Enter' && isOpen()) {
      if (active >= 0 && mainRows[active]) {
        event.preventDefault();
        select(mainRows[active].value);
      }
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!isOpen()) open(false);
      active = event.key === 'ArrowDown'
        ? Math.min(active + 1, Math.max(mainRows.length - 1, 0))
        : Math.max(active - 1, 0);
      markActive();
    }
    /* Eine geschlossene Liste tippt nach Escape/Klick außerhalb weiter: den
       alten Anzeigewert vor der Standard-Einfügung leeren, damit der
       input-Handler nur die neue Suche sieht. */
    if (!isOpen() && event.key.length === 1 && !event.ctrlKey
        && !event.metaKey && !event.altKey) {
      input.value = '';
    }
  });

  container.setAttribute('data-nv-value', selected);
  display();
  return container;
};

/* Einheitlicher Modell-Auswahlkasten mit sichtbarer Default-Kette. */
NV.modelCombobox = function (models, current, options) {
  var opts = Object.assign({}, options || {});
  var original = typeof opts.onchange === 'function' ? opts.onchange : null;
  var resolve = typeof opts.resolveDefault === 'function' ? opts.resolveDefault : null;
  var node, hint = null;

  function update(value) {
    if (!resolve) return;
    var fallback = String(resolve() || '');
    if (String(value || '') === '' && fallback) {
      if (!hint) {
        hint = el('small', {class: 'nv-default-hint',
          'data-nv-default-hint': '', 'data-nv-profile-default-hint': ''});
        node.append(hint);
      }
      hint.replaceChildren(document.createTextNode(
        String(tr('Default')) + ' → ' + fallback));
      hint.hidden = false;
    } else if (hint) {
      hint.hidden = true;
    }
  }

  opts.onchange = function (value) {
    update(value);
    if (original) original(value);
  };
  node = NV.modelPicker(models, current, opts);
  update(String(current == null ? '' : current));
  return node;
};

/* Status eines MCP-Servers / einer Installation — immer mit Text und Punkt. */
NV.stateBadge = function (options) {
  var opts = options || {};
  var on = !!opts.on;
  var label = on
    ? (opts.labelOn || tr('Aktiv'))
    : (opts.labelOff || tr('Inaktiv'));
  return el('span', {class: 'nv-state-badge', 'data-nv-state-badge': '',
    'data-on': String(on)}, label);
};

/* GH-294 — Begriffshilfe: Fachbegriff mit Tooltip.
 *
 * ``NV.term(key)`` liefert ``span.nv-term[data-nv-term][tabindex=0]`` mit
 * sichtbarem, übersetztem Label und einem eingebetteten
 * ``span.nv-term-tip[role=tooltip]``. Der Tooltip hängt über
 * ``aria-describedby`` an einer eindeutigen ID (``nv-term-<n>``) und enthält
 * die übersetzte Definition sowie den Link „Mehr im Glossar“. Er erscheint
 * bei Hover und Fokus; Klick, Enter und Leertaste schalten ``[data-open]``,
 * Escape schließt. Auf schmalen Geräten liegt der Tooltip als feste,
 * zentrierte Fläche am unteren Rand, damit er nicht aus dem Viewport läuft.
 *
 * ``NV.termOnce(key)`` markiert nur das erste Vorkommen je Render. Die
 * Markierung hängt an ``RENDER_TOKEN``; ``NV.resetTerms()`` setzt sie
 * ausdrücklich zurück. ``labelKey`` erlaubt eine grammatisch passende
 * Beschriftung (z. B. „Agenten“), ohne einen zweiten Begriff einzuführen.
 */
var NV_TERM_SEQUENCE = 0;
var NV_TERM_ONCE = {token: null, seen: null};

function nvTermLabel(key, labelKey) {
  var labels = window.NV_GLOSSARY_LABELS || {};
  var label = labelKey == null ? labels[key] : labelKey;
  if (label == null || label === '') label = key;
  return label;
}

NV.term = function (key, labelKey) {
  var labels = window.NV_GLOSSARY_LABELS || {};
  var definitions = window.NV_GLOSSARY || {};
  var label = nvTermLabel(key, labelKey);
  var definition = definitions[key];
  if (!definition) return el('span', {class: 'nv-term-plain'}, tr(label));

  NV_TERM_SEQUENCE += 1;
  var tipId = 'nv-term-' + NV_TERM_SEQUENCE;
  var tip = el('span', {class: 'nv-term-tip', id: tipId, role: 'tooltip'},
    el('span', {class: 'nv-term-def'}, tr(definition)),
    el('a', {class: 'nv-term-link', href: '#/glossary'}, tr('Mehr im Glossar')));
  var node = el('span', {class: 'nv-term', 'data-nv-term': key,
    tabindex: '0', 'aria-describedby': tipId}, tr(label), tip);

  function open() {
    node.removeAttribute('data-dismissed');
    node.setAttribute('data-open', '');
  }
  function close(dismiss) {
    node.removeAttribute('data-open');
    if (dismiss) node.setAttribute('data-dismissed', '');
  }

  node.addEventListener('click', function (event) {
    if (event.target && event.target.closest
        && event.target.closest('a')) return;
    if (node.hasAttribute('data-open')) {
      close(true);
      if (document.activeElement === node) node.blur();
    } else {
      open();
    }
  });
  node.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' || event.key === ' ' || event.key === 'Spacebar') {
      event.preventDefault();
      if (node.hasAttribute('data-open')) close(true);
      else open();
    } else if (event.key === 'Escape') {
      event.preventDefault();
      close(true);
    }
  });
  node.addEventListener('blur', function () {
    node.removeAttribute('data-dismissed');
  });
  return node;
};

NV.resetTerms = function (token) {
  NV_TERM_ONCE.token = token == null ? window.RENDER_TOKEN : token;
  NV_TERM_ONCE.seen = {};
};

NV.termOnce = function (key, labelKey) {
  var token = window.RENDER_TOKEN;
  if (NV_TERM_ONCE.token !== token || !NV_TERM_ONCE.seen) {
    NV.resetTerms(token);
  }
  if (NV_TERM_ONCE.seen[key]) {
    return el('span', {class: 'nv-term-plain'}, tr(nvTermLabel(key, labelKey)));
  }
  NV_TERM_ONCE.seen[key] = true;
  return NV.term(key, labelKey);
};

if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Fortsetzen bestätigen': 'Confirm resume',
      'Zielpaket': 'Target package',
      'Bestehende Sitzung fortsetzen': 'Resume existing session',
      'Neue Sitzung starten': 'Start new session',
      'Es wird nichts gestartet.': 'Nothing will be started.',
      'Anschluss-Anweisung (optional)': 'Follow-up instruction (optional)',
      'Kein offenes Arbeitspaket bereit; es wurde nichts gestartet.': 'No open work package is ready; nothing was started.',
      'Fortsetzen ist nur bei gestopptem Lauf möglich; für dieses Projekt läuft bereits ein Lauf.': 'Resuming is only possible while the run is stopped; a run is already active for this project.',
      'Fortsetzen ist bei Pi nicht möglich: Pi läuft im Print-Modus (--no-session) ohne fortsetzbare Session; es wurde nichts gestartet.': 'Resuming is not possible with Pi: Pi runs in print mode (--no-session) without a resumable session; nothing was started.',
      'Keine erfasste Session zum Fortsetzen: Der letzte Lauf hat keine Session hinterlassen.': 'No captured session to resume: the last run did not leave a session.',
      'Agent im Lauf': 'Agent in the run',
      'Laufprotokoll öffnen': 'Open run log',
      'Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.': 'Your answer goes to the waiting run agent, not to the chat. Progress and result appear in the run log.',
      'Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.': 'Answer sent to the agent in the run. Progress and result in the run log.'
    },
    de: {
      'Fortsetzen bestätigen': 'Fortsetzen bestätigen',
      'Zielpaket': 'Zielpaket',
      'Bestehende Sitzung fortsetzen': 'Bestehende Sitzung fortsetzen',
      'Neue Sitzung starten': 'Neue Sitzung starten',
      'Es wird nichts gestartet.': 'Es wird nichts gestartet.',
      'Anschluss-Anweisung (optional)': 'Anschluss-Anweisung (optional)',
      'Kein offenes Arbeitspaket bereit; es wurde nichts gestartet.': 'Kein offenes Arbeitspaket bereit; es wurde nichts gestartet.',
      'Fortsetzen ist nur bei gestopptem Lauf möglich; für dieses Projekt läuft bereits ein Lauf.': 'Fortsetzen ist nur bei gestopptem Lauf möglich; für dieses Projekt läuft bereits ein Lauf.',
      'Fortsetzen ist bei Pi nicht möglich: Pi läuft im Print-Modus (--no-session) ohne fortsetzbare Session; es wurde nichts gestartet.': 'Fortsetzen ist bei Pi nicht möglich: Pi läuft im Print-Modus (--no-session) ohne fortsetzbare Session; es wurde nichts gestartet.',
      'Keine erfasste Session zum Fortsetzen: Der letzte Lauf hat keine Session hinterlassen.': 'Keine erfasste Session zum Fortsetzen: Der letzte Lauf hat keine Session hinterlassen.',
      'Agent im Lauf': 'Agent im Lauf',
      'Laufprotokoll öffnen': 'Laufprotokoll öffnen',
      'Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.': 'Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.',
      'Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.': 'Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.'
    }
  });
}
