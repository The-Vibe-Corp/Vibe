/* Nova settings models — model catalog section. */


function fillModels(section, agentsData) {
  var data = agentsData;
  var filterKey = 'nv-models-configured-filter';
  function readFilter() {
    try {
      return window.localStorage.getItem(filterKey) === 'on';
    } catch (failure) {
      return false;
    }
  }
  function writeFilter(enabled) {
    try {
      window.localStorage.setItem(filterKey, enabled ? 'on' : 'off');
    } catch (failure) {
      /* Ohne localStorage bleibt der Filter nur für diese Ansicht aktiv. */
    }
  }
  var filterConfigured = readFilter();
  var holder = el('div', {class: 'nv-table-wrap'});
  var stand = el('div', {class: 'nv-muted', 'data-nv-models-stand': ''});
  var configuredBox = el('input', {type: 'checkbox',
    checked: filterConfigured,
    'data-nv-models-filter': 'configured',
    'aria-label': tr('Nur konfigurierte Modelle'),
    on: {change: function () {
      filterConfigured = this.checked;
      writeFilter(filterConfigured);
      applyFilter();
    }}});
  var toolbar = el('div', {class: 'nv-models-toolbar'},
    el('label', {class: 'nv-muted'},
      configuredBox, ' ' + tr('Nur konfigurierte Modelle')));
  var quickBar = null;
  var quickUnsubscribe = null;

  /* GH-131: Die Schnellfilter stehen als erste Zeile der Werkzeugleiste und
     damit vor der Tabelle. Die Achsen entstehen bei jedem Neuzeichnen aus den
     aktuell verfügbaren Modellen und ihren Modelldetails; alle Leisten teilen
     den Filterzustand. */
  function mountQuickFilters() {
    if (quickUnsubscribe) quickUnsubscribe();
    var next = NV.quickFilters.bar(data.model_details || {},
      data.models || []);
    if (quickBar && quickBar.parentNode === toolbar) {
      toolbar.replaceChild(next, quickBar);
    } else {
      toolbar.insertBefore(next, toolbar.firstChild);
    }
    quickBar = next;
    quickUnsubscribe = NV.quickFilters.subscribe(applyFilter, next);
  }
  var details = el('details', {class: 'nv-card', 'data-nv-models': ''},
    el('summary', {}, tr('Modellliste')), toolbar, holder);
  var refresh = el('button', {class: 'nv-btn nv-primary', type: 'button',
    'data-nv-action': 'models-refresh', on: {click: async function () {
      try {
        var answer = await api('/api/agents', {action: 'refresh_models'}) || {};
        var errors = (answer.errors || []).map(function (error) {
          return String(error);
        });
        if (answer.ok === false) {
          var failure = nvBackend(answer.message) || tr('Aktualisierung fehlgeschlagen');
          if (errors.length && failure.indexOf(errors[0]) < 0) {
            failure += ' — ' + errors.join(' · ');
          }
          toast(failure);
          return;
        }
        data = answer.models != null ? answer : data;
        details.open = true;
        draw();
        var total = (data.models || []).length;
        var incomplete = (answer.info_unvollstaendig || []).length;
        var summary = answer.message
          ? nvBackend(answer.message)
          : (incomplete
            ? tr('Modelle aktualisiert') + ' — ' + incomplete + '/' + total
              + ' ' + tr('unvollständig')
            : tr('Modelle aktualisiert'));
        if (errors.length && summary.indexOf(errors[0]) < 0) {
          summary += ' — ' + errors.join(' · ');
        }
        toast(summary);
      } catch (failure) {
        toast(tr('Aktualisierung fehlgeschlagen: ')
          + String(failure && failure.message || failure));
      }
    }}}, tr('Aktualisieren'));

  function applyFilter() {
    var models = data.model_details || {};
    Array.prototype.forEach.call(
      holder.querySelectorAll('tr[data-nv-model]'), function (row) {
        var id = row.getAttribute('data-nv-model') || '';
        var hide = filterConfigured
          && !row.hasAttribute('data-nv-configured');
        /* GH-131: Bestandsfilter und Schnellfilter wirken als UND. */
        if (!hide) hide = !NV.quickFilters.matches(id, models[id] || {});
        row.style.display = hide ? 'none' : '';
      });
  }

  function modelDetail(id) {
    var model = (data.model_details || {})[id] || {};
    var price = model.preis || {};
    var source = model.quelldaten || {};
    var facts = Object.keys(model.fakten || {}).map(function (key) {
      return nvAssert(key, model.fakten[key]);
    });
    var assessments = Object.keys(model.einschaetzungen || {}).map(function (key) {
      return nvAssert(key, model.einschaetzungen[key]);
    });
    function line(label, value) {
      return value ? el('p', {}, el('b', {}, tr(label) + ': '), nvText(value))
        : null;
    }
    var content = el('div', {class: 'nv-stack', 'data-nv-model-detail': ''},
      el('p', {}, el('b', {}, tr('Anbieter') + ': '),
        nvText(model.anbieter || tr('unbekannt'))),
      line('Kontext', model.kontext),
      line('Max. Ausgabe', model.max_output),
      model.bild != null ? el('p', {}, el('b', {}, tr('Bild-Eingabe') + ': '),
        nvText(model.bild ? tr('ja') : tr('nein'))) : null,
      line('Veröffentlicht', model.veroeffentlicht),
      line('Aktualisiert', model.aktualisiert),
      el('p', {}, el('b', {}, tr('Preis') + ': '),
        nvText(price.text || tr('unbekannt'))),
      el('p', {}, el('b', {}, tr('Status') + ': '),
        nvText(model.status || tr('unbekannt'))),
      model.hinweis ? el('p', {class: 'nv-note', 'data-nv-model-hinweis': ''},
        nvText(model.hinweis)) : null,
      el('div', {}, el('b', {}, tr('Fakten')), ...facts,
        facts.length ? null : el('div', {class: 'nv-muted'}, tr('keine Angaben'))),
      el('div', {}, el('b', {}, tr('Einschätzungen')), ...assessments,
        assessments.length ? null : el('div', {class: 'nv-muted'}, tr('keine Angaben'))),
      el('p', {class: 'nv-muted'}, tr('Preisquelle') + ': '
        + nvText(price.quelle || tr('unbekannt'))),
      source.name ? el('p', {class: 'nv-muted', 'data-nv-model-source': ''},
        tr('Quelldaten') + ': ' + nvText(source.name)
        + (source.datum ? ' (' + nvText(source.datum) + ')' : '')) : null);
    var foot = nvActions();
    foot.append(el('button', {class: 'nv-btn', type: 'button',
      on: {click: function () { NV.editView.close(); }}}, tr('Schließen')));
    NV.editView.open({title: id, content: content, footer: foot});
  }

  function draw() {
    mountQuickFilters();
    var ids = (data.models || []).slice();
    var configured = {};
    (data.configured_models || []).forEach(function (id) {
      configured[id] = true;
    });
    var incomplete = {};
    (data.info_unvollstaendig || []).forEach(function (id) {
      incomplete[id] = true;
    });
    var source = data.models_stand || '';
    stand.replaceChildren(document.createTextNode(
      String(tr('Letzte Aktualisierung')) + ': ' + (source || '—')));
    if (!ids.length) {
      details.open = true;
      holder.replaceChildren(el('div', {class: 'nv-empty',
        'data-nv-models-empty': ''},
        tr('Keine Modelle vorhanden. Mit „Aktualisieren“ werden die Modelle des Harness geladen.'),
        data.models_error ? el('div', {'data-nv-models-error': ''},
          nvText(data.models_error)) : null));
      return;
    }
    var table = el('table', {class: 'nv-table', 'data-nv-models-table': ''},
      el('tr', {}, el('th', {}, tr('Modell')), el('th', {}, tr('Anbieter')),
        el('th', {}, tr('Preis')), el('th', {}, tr('Quelle')),
        el('th', {}, tr('Status'))));
    ids.forEach(function (id) {
      var model = (data.model_details || {})[id] || {};
      var isConfigured = configured[id] === true;
      var rowClass = 'nv-clickable' + (isConfigured ? ' nv-configured' : '');
      var attrs = {'data-nv-model': id, class: rowClass,
        title: model.hinweis || '',
        on: {click: function () { modelDetail(id); }}};
      if (isConfigured) attrs['data-nv-configured'] = '';
      var status = model.status || tr('unbekannt');
      if (incomplete[id] && model.hinweis) status = tr('unvollständig');
      table.append(el('tr', attrs,
        el('td', {}, el('b', {}, id)),
        el('td', {}, nvText(model.anbieter || tr('unbekannt'))),
        el('td', {}, nvText((model.preis || {}).text || tr('unbekannt'))),
        el('td', {}, nvText((model.preis || {}).quelle || tr('unbekannt'))),
        el('td', {}, nvText(status))));
    });
    holder.replaceChildren(table);
    applyFilter();
  }
  draw();

  var head = nvActions();
  head.append(refresh);
  section.append(head, stand, details);
}

/* ES-module bridge: publish the shared script globals for other files. */
export { fillModels };
Object.assign(window, { fillModels });
