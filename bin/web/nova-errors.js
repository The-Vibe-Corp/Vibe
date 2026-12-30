/* GH-294 — Verständliche Fehler: stabile Fehlerklassen und Fehlerkarten.
 *
 * Die Zuordnung von einem Lauf zu Meldung, Aktion und Ziel läuft
 * ausschließlich über die stabilen Codes in ``NV_ERROR_CLASSES``. Deutsche
 * Quelltexte sind die Übersetzungsschlüssel; ``VIBE_I18N.extend`` liefert die
 * englischen Fassungen. Rohmeldungen des Anbieters erscheinen nur bereinigt
 * im Detailbereich „Originalmeldung“.
 */
'use strict';

var NV_ERROR_CLASSES = [
  'auth', 'quota', 'network', 'other', 'signal', 'opencode_version', 'verify'
];

var NV_ERROR_HELP = {
  auth: {
    message: 'Der Anbieter-Schlüssel ist ungültig oder abgelaufen.',
    action: 'Anbieter-Schlüssel prüfen/erneuern',
    target: '#/setup/opencode',
    hint: 'Prüfe den Anbieter-Schlüssel und erneuere ihn im Einrichtungsschritt.'
  },
  quota: {
    message: 'Das Kontingent bei deinem Anbieter ist aufgebraucht.',
    action: 'Anderes Modell wählen',
    target: '#/setup/opencode',
    hint: 'Erhöhe das Kontingent bei deinem Anbieter oder wähle ein anderes Modell.'
  },
  network: {
    message: 'Die Verbindung zum Anbieter ist fehlgeschlagen.',
    action: 'Erneut versuchen',
    target: '#/project/{{name}}/output',
    hint: 'Prüfe deine Internetverbindung und versuche es erneut.'
  },
  other: {
    message: 'Der Lauf wurde wegen eines unerwarteten Fehlers beendet.',
    action: 'Protokoll ansehen',
    target: '#/project/{{name}}/output',
    hint: 'Sieh dir das bereinigte Protokoll im Ausgabebereich an.'
  },
  signal: {
    message: 'Der Lauf wurde von außen beendet (Signal {{name}}).',
    action: 'Arbeitsbereich öffnen',
    target: '#/project/{{name}}/work',
    hint: 'Prüfe den Lauf und starte ihn im Arbeitsbereich neu.'
  },
  opencode_version: {
    message: 'Die OpenCode-Version konnte nicht gelesen werden.',
    action: 'Neu prüfen',
    target: '#/setup/opencode',
    hint: 'Prüfe die OpenCode-Installation und lade den Zustand neu.'
  },
  verify: {
    message: 'Die Abschlussprüfung ist fehlgeschlagen; die Arbeit ist bereits integriert.',
    action: 'VERIFY_FULL prüfen und Lauf wiederholen',
    target: '#/project/{{name}}/output',
    hint: 'Prüfe VERIFY_FULL und wiederhole den Lauf; die integrierte Arbeit bleibt erhalten.'
  }
};

/* Rohmeldung des Anbieters aus den unterschiedlichen Aufrufern einsammeln.
   ``nvp``/Laufzustand nennen das Feld ``note``; die Tests und ältere Aufrufer
   nutzen ``raw``, ``original``, ``message``, ``text`` oder ``log``. */
function nvErrorRawText(opts) {
  var source = opts && typeof opts === 'object' ? opts : {};
  var names = ['raw', 'original', 'message', 'text', 'log', 'note'];
  for (var index = 0; index < names.length; index++) {
    var value = source[names[index]];
    if (value != null && String(value).trim() !== '') return String(value);
  }
  return '';
}

/* Entfernt Header und Zugangsdaten, bevor eine Rohmeldung sichtbar wird.
   Die Ersetzungen sind bewusst großzügig: lieber ein Platzhalter zu viel als
   ein Token im Detailbereich (SPEC). Es ist eine reine Deny-List bekannter
   Formate; der Treffer wird nie protokolliert oder zurückgegeben. */
function nvErrorSanitize(text) {
  var out = String(text == null ? '' : text);
  out = out.replace(
    /\b(?:authorization|proxy-authorization|cookie|set-cookie|x-api-key|api-key|x-auth-token|x-goog-api-key|x-access-token|x-api-token)\b\s*[:=][^\r\n]*/gi,
    '[entfernt]');
  out = out.replace(/Bearer\s+[A-Za-z0-9._~+\/=-]+/gi, 'Bearer [entfernt]');
  /* GitHub- und GitLab-Tokens. */
  out = out.replace(
    /\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b/g,
    '[entfernt]');
  out = out.replace(/\bglpat-[A-Za-z0-9_-]{16,}\b/g, '[entfernt]');
  /* AWS-Zugangsschlüssel; das Secret selbst wird über den Feldnamen erkannt. */
  out = out.replace(/\bAKIA[0-9A-Z]{16}\b/g, '[entfernt]');
  /* Google-API-Schlüssel. */
  out = out.replace(/\bAIza[0-9A-Za-z_-]{35}\b/g, '[entfernt]');
  /* Slack- und Stripe-Tokens. */
  out = out.replace(/\bxox[baprs]-[A-Za-z0-9-]{10,}\b/gi, '[entfernt]');
  out = out.replace(/\b(?:sk|rk)_live_[A-Za-z0-9]{16,}\b/g, '[entfernt]');
  /* JWTs (drei Base64url-Segmente, beginnen mit ``eyJ``). */
  out = out.replace(
    /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g,
    '[entfernt]');
  out = out.replace(/\bsk-[A-Za-z0-9._-]+/g, '[entfernt]');
  out = out.replace(
    /([?&](?:api[_-]?key|token|secret|access_token|key)=)[^&\s]+/gi, '$1[entfernt]');
  out = out.replace(
    /(\b(?:api[_-]?key|apikey|access[_-]?token|secret_access_key|aws_secret_access_key|secret|password)\b\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;]+)/gi,
    '$1[entfernt]');
  return out;
}

function nvErrorSanitizedLog(opts) {
  return nvErrorSanitize(nvErrorRawText(opts));
}

function nvErrorText(code, vars) {
  var help = NV_ERROR_HELP[code];
  if (!help) return '';
  return String(tr(help.message, vars || {}));
}

function nvErrorAction(code, vars) {
  var help = NV_ERROR_HELP[code];
  if (!help) return '';
  return String(tr(help.action, vars || {}));
}

function nvErrorTarget(code, vars) {
  var help = NV_ERROR_HELP[code];
  if (!help) return '';
  var values = vars && typeof vars === 'object' ? vars : {};
  var name = values.name != null ? encodeURIComponent(String(values.name)) : '';
  return String(help.target || '').split('{{name}}').join(name);
}

function nvErrorHint(code, vars) {
  var help = NV_ERROR_HELP[code];
  if (!help) return '';
  return String(tr(help.hint, vars || {}));
}

/* Platzhalterwerte für Meldungen kommen aus stabilen Feldern, nie aus dem
   angezeigten Hinweistext. Für ein Signal ist der Name das ``error_detail``
   des Laufs; Aufrufer können fertige Werte über ``vars`` vorgeben. */
function nvErrorVars(code, opts) {
  var values = opts && typeof opts === 'object' ? opts : {};
  if (values.vars && typeof values.vars === 'object') return values.vars;
  if (code === 'signal') {
    var detail = values.error_detail == null ? '' : String(values.error_detail);
    if (detail) return {name: detail};
  }
  if (values.name !== undefined && values.name !== null && values.name !== '') {
    return {name: String(values.name)};
  }
  if (code === 'signal') return {name: '?'};
  return {};
}

function nvErrorNavigate(target) {
  if (!target) return;
  if (typeof NV.navigate === 'function') NV.navigate(String(target));
  else location.hash = String(target);
}

/* Meldet eine abgelehnte oder gescheiterte Laufanforderung sichtbar, statt
   sie still zu schlucken. */
function nvErrorStartFailure(result, error) {
  var message = '';
  if (result && typeof result === 'object' && result.ok === false) {
    message = result.message != null ? String(result.message) : '';
  } else if (error) {
    message = error.message != null ? String(error.message) : String(error);
  }
  if (message && NV && typeof NV.notify === 'function') {
    NV.notify(message, {kind: 'error'});
  }
}

/* Netzwerk- und Verify-Fehler laden zu einem erneuten Versuch ein; der
   Aufruf läuft best effort, weil der eigentliche Knopf auch ohne Projektziel
   die passende Ansicht öffnen muss. Signale starten bewusst keinen Lauf.
   Verify meldet eine abgelehnte Startantwort sichtbar; Netzwerk behält sein
   bisheriges Verhalten bei. */
function nvErrorRetry(opts, reportFailure) {
  var project = String((opts && (opts.project || opts.name)) || '').trim();
  if (!project || typeof api !== 'function') return;
  function failed(result, error) {
    if (reportFailure) nvErrorStartFailure(result, error);
  }
  try {
    var request = api('/api/run', {name: project});
    if (request && typeof request.then === 'function') {
      request.then(function (result) {
        if (result && typeof result === 'object' && result.ok === false) {
          failed(result, null);
        }
      }, function (error) {
        failed(null, error);
      });
    }
  } catch (error) {
    failed(null, error);
  }
}

/* Liefert ein Promise<boolean>: nur ein tatsächlich erfolgreiches Kopieren
   darf als Erfolg gemeldet werden. */
function nvErrorCopy(text) {
  var value = String(text == null ? '' : text);
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(value).then(function () {
        return true;
      }, function () {
        return nvErrorCopyFallback(value);
      });
    }
  } catch (error) { /* Rückfall unten */ }
  return Promise.resolve(nvErrorCopyFallback(value));
}

function nvErrorCopyFallback(text) {
  var area = null;
  var ok = false;
  try {
    area = document.createElement('textarea');
    area.value = String(text == null ? '' : text);
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.append(area);
    area.select();
    ok = document.execCommand('copy') !== false;
  } catch (error) {
    ok = false;
  } finally {
    if (area && area.parentNode) area.remove();
  }
  return ok;
}

function nvErrorCard(code, opts) {
  var values = opts && typeof opts === 'object' ? opts : {};
  var cls = NV_ERROR_HELP[code] ? String(code) : 'other';
  var vars = nvErrorVars(cls, values);
  var target = nvErrorTarget(cls, values);
  var sanitized = nvErrorSanitizedLog(values);
  var details = null;

  var card = el('section', {class: 'nv-error-card', 'data-nv-error-card': '',
    'data-nv-error-class': cls, role: 'alert'},
  el('p', {class: 'nv-error-message'}, nvErrorText(cls, vars)),
  el('p', {class: 'nv-error-hint'}, nvErrorHint(cls, vars)));

  var actions = el('div', {class: 'nv-error-actions'});
  var action = el('button', {class: 'nv-btn nv-primary nv-error-action',
    type: 'button', 'data-nv-error-action': '', 'data-nv-target': target},
  nvErrorAction(cls, vars));
  action.addEventListener('click', function (event) {
    event.preventDefault();
    if (typeof values.onAction === 'function') {
      values.onAction();
      return;
    }
    if (cls === 'network') nvErrorRetry(values, false);
    if (cls === 'verify') nvErrorRetry(values, true);
    if (cls === 'other' && details) {
      details.open = true;
      details.setAttribute('data-open', '');
    }
    nvErrorNavigate(target);
  });
  actions.append(action);

  if (cls === 'other' && sanitized) {
    var copy = el('button', {class: 'nv-btn nv-secondary nv-error-copy',
      type: 'button', 'data-nv-error-copy': ''},
    tr('Bereinigtes Protokoll kopieren'));
    copy.addEventListener('click', function () {
      Promise.resolve(nvErrorCopy(sanitized)).then(function (ok) {
        if (ok) toast(tr('Protokoll kopiert'));
        else NV.notify(tr('Kopieren fehlgeschlagen'), {kind: 'error'});
      }, function () {
        NV.notify(tr('Kopieren fehlgeschlagen'), {kind: 'error'});
      });
    });
    actions.append(copy);
  }
  card.append(actions);

  if (sanitized) {
    details = el('details', {class: 'nv-error-original',
      'data-nv-error-original': ''},
    el('summary', {}, tr('Originalmeldung')),
    el('pre', {class: 'nv-error-pre'}, sanitized));
    card.append(details);
  }
  return card;
}

Object.assign(window, {
  NV_ERROR_CLASSES: NV_ERROR_CLASSES,
  NV_ERROR_HELP: NV_ERROR_HELP
});
NV.ERROR_CLASSES = NV_ERROR_CLASSES;
NV.ERROR_HELP = NV_ERROR_HELP;
NV.errorText = nvErrorText;
NV.errorAction = nvErrorAction;
NV.errorTarget = nvErrorTarget;
NV.errorHint = nvErrorHint;
NV.errorVars = nvErrorVars;
NV.errorCard = nvErrorCard;
NV.sanitizedErrorLog = nvErrorSanitizedLog;

if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  /* GH-294 Fehlerhilfe */
  VIBE_I18N.extend({
    en: {
      'Der Anbieter-Schlüssel ist ungültig oder abgelaufen.':
        'The provider key is invalid or has expired.',
      'Anbieter-Schlüssel prüfen/erneuern':
        'Check or renew the provider key',
      'Prüfe den Anbieter-Schlüssel und erneuere ihn im Einrichtungsschritt.':
        'Check the provider key and renew it in the setup step.',
      'Das Kontingent bei deinem Anbieter ist aufgebraucht.':
        'The quota at your provider is exhausted.',
      'Anderes Modell wählen': 'Choose another model',
      'Erhöhe das Kontingent bei deinem Anbieter oder wähle ein anderes Modell.':
        'Raise the quota at your provider or choose another model.',
      'Die Verbindung zum Anbieter ist fehlgeschlagen.':
        'The connection to the provider failed.',
      'Erneut versuchen': 'Try again',
      'Prüfe deine Internetverbindung und versuche es erneut.':
        'Check your internet connection and try again.',
      'Der Lauf wurde wegen eines unerwarteten Fehlers beendet.':
        'The run was stopped because of an unexpected error.',
      'Protokoll ansehen': 'View log',
      'Sieh dir das bereinigte Protokoll im Ausgabebereich an.':
        'View the sanitized log in the output view.',
      'Der Lauf wurde von außen beendet (Signal {{name}}).':
        'The run was stopped externally (signal {{name}}).',
      'Neu starten': 'Restart',
      'Arbeitsbereich öffnen': 'Open work view',
      'Prüfe den Lauf und starte ihn im Arbeitsbereich neu.':
        'Check the run and restart it in the work view.',
      'Die OpenCode-Version konnte nicht gelesen werden.':
        'The OpenCode version could not be read.',
      'Neu prüfen': 'Check again',
      'Prüfe die OpenCode-Installation und lade den Zustand neu.':
        'Check the OpenCode installation and reload the state.',
      'Die Abschlussprüfung ist fehlgeschlagen; die Arbeit ist bereits integriert.':
        'The final verification failed; the work is already integrated.',
      'VERIFY_FULL prüfen und Lauf wiederholen':
        'Check VERIFY_FULL and repeat the run',
      'Prüfe VERIFY_FULL und wiederhole den Lauf; die integrierte Arbeit bleibt erhalten.':
        'Check VERIFY_FULL and repeat the run; the integrated work is kept.',
      'Prüfung fehlgeschlagen': 'Verification failed',
      'Originalmeldung': 'Original message',
      'Bereinigtes Protokoll kopieren': 'Copy sanitized log',
      'Protokoll kopiert': 'Log copied',
      'Kopieren fehlgeschlagen': 'Copy failed',
      'Letzter Lauf': 'Latest run'
    },
    de: {
      'Der Anbieter-Schlüssel ist ungültig oder abgelaufen.':
        'Der Anbieter-Schlüssel ist ungültig oder abgelaufen.',
      'Anbieter-Schlüssel prüfen/erneuern':
        'Anbieter-Schlüssel prüfen/erneuern',
      'Prüfe den Anbieter-Schlüssel und erneuere ihn im Einrichtungsschritt.':
        'Prüfe den Anbieter-Schlüssel und erneuere ihn im Einrichtungsschritt.',
      'Das Kontingent bei deinem Anbieter ist aufgebraucht.':
        'Das Kontingent bei deinem Anbieter ist aufgebraucht.',
      'Anderes Modell wählen': 'Anderes Modell wählen',
      'Erhöhe das Kontingent bei deinem Anbieter oder wähle ein anderes Modell.':
        'Erhöhe das Kontingent bei deinem Anbieter oder wähle ein anderes Modell.',
      'Die Verbindung zum Anbieter ist fehlgeschlagen.':
        'Die Verbindung zum Anbieter ist fehlgeschlagen.',
      'Erneut versuchen': 'Erneut versuchen',
      'Prüfe deine Internetverbindung und versuche es erneut.':
        'Prüfe deine Internetverbindung und versuche es erneut.',
      'Der Lauf wurde wegen eines unerwarteten Fehlers beendet.':
        'Der Lauf wurde wegen eines unerwarteten Fehlers beendet.',
      'Protokoll ansehen': 'Protokoll ansehen',
      'Sieh dir das bereinigte Protokoll im Ausgabebereich an.':
        'Sieh dir das bereinigte Protokoll im Ausgabebereich an.',
      'Der Lauf wurde von außen beendet (Signal {{name}}).':
        'Der Lauf wurde von außen beendet (Signal {{name}}).',
      'Neu starten': 'Neu starten',
      'Arbeitsbereich öffnen': 'Arbeitsbereich öffnen',
      'Prüfe den Lauf und starte ihn im Arbeitsbereich neu.':
        'Prüfe den Lauf und starte ihn im Arbeitsbereich neu.',
      'Die OpenCode-Version konnte nicht gelesen werden.':
        'Die OpenCode-Version konnte nicht gelesen werden.',
      'Neu prüfen': 'Neu prüfen',
      'Prüfe die OpenCode-Installation und lade den Zustand neu.':
        'Prüfe die OpenCode-Installation und lade den Zustand neu.',
      'Die Abschlussprüfung ist fehlgeschlagen; die Arbeit ist bereits integriert.':
        'Die Abschlussprüfung ist fehlgeschlagen; die Arbeit ist bereits integriert.',
      'VERIFY_FULL prüfen und Lauf wiederholen':
        'VERIFY_FULL prüfen und Lauf wiederholen',
      'Prüfe VERIFY_FULL und wiederhole den Lauf; die integrierte Arbeit bleibt erhalten.':
        'Prüfe VERIFY_FULL und wiederhole den Lauf; die integrierte Arbeit bleibt erhalten.',
      'Prüfung fehlgeschlagen': 'Prüfung fehlgeschlagen',
      'Originalmeldung': 'Originalmeldung',
      'Bereinigtes Protokoll kopieren': 'Bereinigtes Protokoll kopieren',
      'Protokoll kopiert': 'Protokoll kopiert',
      'Kopieren fehlgeschlagen': 'Kopieren fehlgeschlagen',
      'Letzter Lauf': 'Letzter Lauf'
    }
  });
}
