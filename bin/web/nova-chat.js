/* Nova support chat (GH-278) — floating "Vibe" assistant.
 *
 * Vanilla ES module in the style of the other bin/web files: the shared
 * helpers el()/tr()/api()/NV come from nova-core-base.js and the module
 * creates its own DOM at load time. The widget never lives inside #nv-main,
 * so a view change (hashchange) cannot close or reset it. It is hidden until
 * the backend reports that a global Vibe-role agent exists.
 *
 * All protocol and user content is rendered as text nodes only — never
 * innerHTML. Markdown and the local syntax highlighting build spans, so code
 * from the assistant cannot become markup.
 */
'use strict';

var NV_CHAT = {
  available: false,
  state: 'closed',
  sessionId: '',
  sessions: [],
  job: null,
  pending: null,
  timer: null,
  questionsLoaded: false,
  side: 'right',
  size: 'window',
  statusError: null,
  pollSeq: 0,
  pollAppliedSeq: 0,
  pollInFlightSeq: 0,
  pollTick: 0,
  backgroundJobKey: '',
  backgroundUntil: 0,
  sessionFingerprint: ''
};

var CHAT_STATE_KEY = 'nv-chat-state';
/* GH-282: layout preferences live in localStorage so they survive a reload;
   the open/min/closed state deliberately stays in sessionStorage. */
var CHAT_SIDE_KEY = 'nv-chat-side';
var CHAT_SIZE_KEY = 'nv-chat-size';
/* GH-462: the active session is remembered per tab so a reload during a
   running answer restores the conversation and resumes polling. */
var CHAT_SESSION_KEY = 'nv-chat-session';
/* GH-475: a terminal job keeps polling the open session for a bounded
   background phase, then at a slower cadence so late persisted replies still
   appear without a manual reload. */
var CHAT_BACKGROUND_MS = 30000;
var CHAT_SLOW_POLL_EVERY = 5;

/* GH-278: chat strings (key = German source text). */
if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    de: {
      'Vibe-Assistent öffnen': 'Vibe-Assistent öffnen',
      'Vibe-Assistent maximieren': 'Vibe-Assistent maximieren',
      'Assistent': 'Assistent',
      'Vibe-Assistent': 'Vibe-Assistent',
      'Neue Sitzung': 'Neue Sitzung',
      'Minimieren': 'Minimieren',
      'Schließen': 'Schließen',
      'Sitzungen': 'Sitzungen',
      'Sitzung auswählen': 'Sitzung auswählen',
      'Keine Sitzung': 'Keine Sitzung',
      'Noch keine Nachrichten.': 'Noch keine Nachrichten.',
      'Der Assistent antwortet …': 'Der Assistent antwortet …',
      'letztes Werkzeug: {{tool}}': 'letztes Werkzeug: {{tool}}',
      'seit {{seconds}} s': 'seit {{seconds}} s',
      'Abbrechen': 'Abbrechen',
      'Abbruch nur im startenden Dashboard möglich':
        'Abbruch nur im startenden Dashboard möglich',
      'Dieser laufende Auftrag kann nicht von diesem Dashboard abgebrochen werden.':
        'Dieser laufende Auftrag kann nicht von diesem Dashboard abgebrochen werden.',
      'Nachricht an den Assistenten …': 'Nachricht an den Assistenten …',
      'Senden': 'Senden',
      'Nachricht nicht gesendet.': 'Nachricht nicht gesendet.',
      'Aktion fehlgeschlagen.': 'Aktion fehlgeschlagen.',
      'Sitzung konnte nicht geladen werden.': 'Sitzung konnte nicht geladen werden.',
      'Vorschlag übernehmen': 'Vorschlag übernehmen',
      'Eigene Antwort …': 'Eigene Antwort …',
      'Antwort senden': 'Antwort senden',
      'Bitte eine Antwort eingeben.': 'Bitte eine Antwort eingeben.',
      'Antwort nicht gespeichert.': 'Antwort nicht gespeichert.',
      'Antwort gespeichert.': 'Antwort gespeichert.',
      'Agent im Lauf': 'Agent im Lauf',
      'Laufprotokoll öffnen': 'Laufprotokoll öffnen',
      'Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.':
        'Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.',
      'Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.':
        'Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.',
      'Fehler': 'Fehler',
      'Abgebrochen.': 'Abgebrochen.',
      'Kein Vibe-Agent konfiguriert.': 'Kein Vibe-Agent konfiguriert.',
      'Nachricht fehlt.': 'Nachricht fehlt.',
      'Nachricht ist zu lang.': 'Nachricht ist zu lang.',
      'Für diese Chat-Session läuft bereits ein Auftrag.':
        'Für diese Chat-Session läuft bereits ein Auftrag.',
      'Chat-Session nicht gefunden: {{id}}': 'Chat-Session nicht gefunden: {{id}}',
      'Unbekannte Aktion': 'Unbekannte Aktion',
      'Kein Auftrag für diese Chat-Session.': 'Kein Auftrag für diese Chat-Session.',
      'Zeitüberschreitung: Der Agent hat nicht innerhalb von {{seconds}} Sekunden geantwortet.':
        'Zeitüberschreitung: Der Agent hat nicht innerhalb von {{seconds}} Sekunden geantwortet.',
      'Der Agent endete mit Fehler (Exit {{code}}).':
        'Der Agent endete mit Fehler (Exit {{code}}).',
      'Der Agentenprozess ist fehlgeschlagen: {{detail}}':
        'Der Agentenprozess ist fehlgeschlagen: {{detail}}',
      'Nach links verschieben': 'Nach links verschieben',
      'Nach rechts verschieben': 'Nach rechts verschieben',
      'Bildschirmfüllend anzeigen': 'Bildschirmfüllend anzeigen',
      'Fenster anzeigen': 'Fenster anzeigen',
      'Auftrag im Hintergrund – neue Antwort wird automatisch geladen.':
        'Auftrag im Hintergrund – neue Antwort wird automatisch geladen.',
      'Neue Antwort eingegangen – aktualisieren':
        'Neue Antwort eingegangen – aktualisieren'
    },
    en: {
      'Vibe-Assistent öffnen': 'Open Vibe assistant',
      'Vibe-Assistent maximieren': 'Maximize Vibe assistant',
      'Assistent': 'Assistant',
      'Vibe-Assistent': 'Vibe assistant',
      'Neue Sitzung': 'New session',
      'Minimieren': 'Minimize',
      'Schließen': 'Close',
      'Sitzungen': 'Sessions',
      'Sitzung auswählen': 'Choose a session',
      'Keine Sitzung': 'No session',
      'Noch keine Nachrichten.': 'No messages yet.',
      'Der Assistent antwortet …': 'The assistant is replying …',
      'letztes Werkzeug: {{tool}}': 'last tool: {{tool}}',
      'seit {{seconds}} s': '{{seconds}} s elapsed',
      'Abbrechen': 'Cancel',
      'Abbruch nur im startenden Dashboard möglich':
        'cancellation only possible in the starting dashboard',
      'Dieser laufende Auftrag kann nicht von diesem Dashboard abgebrochen werden.':
        'This running job cannot be cancelled from this dashboard.',
      'Nachricht an den Assistenten …': 'Message to the assistant …',
      'Senden': 'Send',
      'Nachricht nicht gesendet.': 'Message not sent.',
      'Aktion fehlgeschlagen.': 'Action failed.',
      'Sitzung konnte nicht geladen werden.': 'The session could not be loaded.',
      'Vorschlag übernehmen': 'Apply suggestion',
      'Eigene Antwort …': 'Your own answer …',
      'Antwort senden': 'Send answer',
      'Bitte eine Antwort eingeben.': 'Please enter an answer.',
      'Antwort nicht gespeichert.': 'Answer not saved.',
      'Antwort gespeichert.': 'Answer saved.',
      'Agent im Lauf': 'Agent in the run',
      'Laufprotokoll öffnen': 'Open run log',
      'Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.':
        'Your answer goes to the waiting run agent, not to the chat. Progress and result appear in the run log.',
      'Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.':
        'Answer sent to the agent in the run. Progress and result in the run log.',
      'Fehler': 'Error',
      'Abgebrochen.': 'Cancelled.',
      'Kein Vibe-Agent konfiguriert.': 'No Vibe agent configured.',
      'Nachricht fehlt.': 'Message missing.',
      'Nachricht ist zu lang.': 'Message is too long.',
      'Für diese Chat-Session läuft bereits ein Auftrag.':
        'A job is already running for this chat session.',
      'Chat-Session nicht gefunden: {{id}}': 'Chat session not found: {{id}}',
      'Unbekannte Aktion': 'Unknown action',
      'Kein Auftrag für diese Chat-Session.': 'No job for this chat session.',
      'Zeitüberschreitung: Der Agent hat nicht innerhalb von {{seconds}} Sekunden geantwortet.':
        'Timeout: The agent did not respond within {{seconds}} seconds.',
      'Der Agent endete mit Fehler (Exit {{code}}).':
        'The agent exited with an error (exit {{code}}).',
      'Der Agentenprozess ist fehlgeschlagen: {{detail}}':
        'The agent process failed: {{detail}}',
      'Nach links verschieben': 'Move to the left',
      'Nach rechts verschieben': 'Move to the right',
      'Bildschirmfüllend anzeigen': 'Show full screen',
      'Fenster anzeigen': 'Show window',
      'Auftrag im Hintergrund – neue Antwort wird automatisch geladen.':
        'Job in the background – new reply will be loaded automatically.',
      'Neue Antwort eingegangen – aktualisieren':
        'New reply received – refresh'
    }
  });
}

/* GH-278: stable backend codes keep server texts localized. Older responses
   that only carry ``message`` still fall back to bt() (English phrase table). */
var CHAT_TEXTS = {
  'chat.no_agent': function () { return tr('Kein Vibe-Agent konfiguriert.'); },
  'chat.text_missing': function () { return tr('Nachricht fehlt.'); },
  'chat.text_too_long': function () { return tr('Nachricht ist zu lang.'); },
  'chat.job_running': function () {
    return tr('Für diese Chat-Session läuft bereits ein Auftrag.');
  },
  'chat.session_unknown': function (params) {
    return tr('Chat-Session nicht gefunden: {{id}}',
      {id: params.id != null ? params.id : ''});
  },
  'chat.action_unknown': function () { return tr('Unbekannte Aktion'); },
  'chat.no_job': function () { return tr('Kein Auftrag für diese Chat-Session.'); },
  'chat.job_not_cancellable': function () {
    return tr('Dieser laufende Auftrag kann nicht von diesem Dashboard abgebrochen werden.');
  },
  'job.cancelled': function () { return tr('Abgebrochen.'); },
  'job.timeout': function (params) {
    return tr('Zeitüberschreitung: Der Agent hat nicht innerhalb von {{seconds}} Sekunden geantwortet.',
      {seconds: params.seconds != null ? params.seconds : ''});
  },
  'job.exit': function (params) {
    return tr('Der Agent endete mit Fehler (Exit {{code}}).',
      {code: params.code != null ? params.code : ''});
  },
  'job.failed': function (params) {
    return tr('Der Agentenprozess ist fehlgeschlagen: {{detail}}',
      {detail: params.detail != null ? params.detail : ''});
  }
};

function chatText(code, params, fallback) {
  var builder = CHAT_TEXTS[String(code == null ? '' : code)];
  if (builder) return String(builder(params || {}));
  if (fallback == null || fallback === '') return '';
  return String(bt(fallback));
}


/* ---------- Root, launcher and panel ---------- */

var chatLauncherGlyph = el('span', {class: 'nv-chat-launcher-icon', 'aria-hidden': 'true'}, '💬');
var chatLauncherLabel = el('span', {class: 'nv-chat-launcher-text'}, tr('Assistent'));
var chatLauncher = el('button', {
  class: 'nv-chat-launcher', type: 'button', 'data-nv-chat-launcher': '',
  'aria-label': tr('Vibe-Assistent öffnen'), title: tr('Vibe-Assistent öffnen')
}, chatLauncherGlyph, chatLauncherLabel);

var chatTitle = el('h2', {class: 'nv-chat-title', 'data-nv-chat-title': ''},
  tr('Vibe-Assistent'));
var chatNew = el('button', {class: 'nv-btn nv-ghost nv-chat-new', type: 'button',
  'data-nv-chat-new': '', 'aria-label': tr('Neue Sitzung'), title: tr('Neue Sitzung')}, '+');
var chatPosition = el('button', {class: 'nv-btn nv-ghost nv-chat-position', type: 'button',
  'data-nv-chat-position': '', 'aria-label': tr('Nach links verschieben'),
  title: tr('Nach links verschieben')}, '⇄');
var chatSizeToggle = el('button', {class: 'nv-btn nv-ghost nv-chat-size-toggle',
  type: 'button', 'data-nv-chat-size-toggle': '',
  'aria-label': tr('Bildschirmfüllend anzeigen'),
  title: tr('Bildschirmfüllend anzeigen')}, '⤢');
var chatMinimize = el('button', {class: 'nv-btn nv-ghost nv-chat-minimize', type: 'button',
  'data-nv-chat-minimize': '', 'aria-label': tr('Minimieren'), title: tr('Minimieren')}, '–');
var chatClose = el('button', {class: 'nv-btn nv-ghost nv-chat-close', type: 'button',
  'data-nv-chat-close': '', 'aria-label': tr('Schließen'), title: tr('Schließen')}, '×');
var chatSessions = el('select', {class: 'nv-chat-sessions', 'data-nv-chat-sessions': '',
  'aria-label': tr('Sitzungen')});

var chatMessages = el('div', {class: 'nv-chat-messages', 'data-nv-chat-messages': '',
  role: 'log', 'aria-live': 'polite'});
var chatQuestions = el('div', {class: 'nv-chat-questions', 'data-nv-chat-questions': '',
  hidden: ''});
var chatAssist = el('div', {class: 'nv-chat-assist', 'data-nv-chat-assist': '', hidden: ''});
var chatStatus = el('div', {class: 'nv-chat-status', 'data-nv-chat-status': '',
  role: 'status', hidden: ''});
var chatBackground = el('div', {class: 'nv-chat-background',
  'data-nv-chat-background': '', role: 'status', hidden: ''});
var chatRefreshHint = el('button', {class: 'nv-btn nv-ghost nv-chat-refresh',
  type: 'button', 'data-nv-chat-refresh': '', hidden: ''},
  tr('Neue Antwort eingegangen – aktualisieren'));

var chatInput = el('textarea', {class: 'nv-chat-input', 'data-nv-chat-input': '',
  rows: '2', 'aria-label': tr('Nachricht an den Assistenten …'),
  placeholder: tr('Nachricht an den Assistenten …')});
var chatSend = el('button', {class: 'nv-btn nv-primary nv-chat-send', type: 'button',
  'data-nv-chat-send': ''}, tr('Senden'));
var chatCancel = el('button', {class: 'nv-btn nv-ghost nv-chat-cancel', type: 'button',
  'data-nv-chat-cancel': '', 'aria-label': tr('Abbrechen'), title: tr('Abbrechen'),
  hidden: ''}, tr('Abbrechen'));

var chatComposer = el('div', {class: 'nv-chat-composer'},
  chatInput, chatCancel, chatSend);

var chatHeader = el('div', {class: 'nv-chat-header', 'data-nv-chat-header': ''},
  chatTitle,
  el('span', {class: 'nv-chat-header-spacer'}),
  chatPosition, chatSizeToggle, chatNew, chatMinimize, chatClose);

var chatPanel = el('section', {class: 'nv-chat-panel', 'data-nv-chat-panel': '',
  role: 'dialog', 'aria-label': tr('Vibe-Assistent')},
  chatHeader,
  el('div', {class: 'nv-chat-session-row'}, chatSessions),
  chatMessages,
  chatQuestions,
  chatAssist,
  chatRefreshHint,
  chatComposer,
  chatBackground,
  chatStatus);

var chatRoot = el('div', {class: 'nv-chat', 'data-nv-chat': '',
  'data-nv-chat-state': 'closed', 'data-nv-chat-side': 'right',
  'data-nv-chat-size': 'window', hidden: ''}, chatLauncher, chatPanel);

/* ---------- State, persistence and status ---------- */

function chatReadState() {
  try {
    var value = sessionStorage.getItem(CHAT_STATE_KEY);
    return value === 'open' || value === 'min' ? value : '';
  } catch (error) { return ''; }
}

function chatStoreState(value) {
  try {
    if (value === 'open' || value === 'min') sessionStorage.setItem(CHAT_STATE_KEY, value);
    else sessionStorage.removeItem(CHAT_STATE_KEY);
  } catch (error) { /* session storage not available: state remains in memory */ }
}

function chatReadSessionId() {
  try {
    var value = sessionStorage.getItem(CHAT_SESSION_KEY);
    return value ? String(value) : '';
  } catch (error) { return ''; }
}

function chatStoreSessionId(value) {
  try {
    if (value) sessionStorage.setItem(CHAT_SESSION_KEY, String(value));
    else sessionStorage.removeItem(CHAT_SESSION_KEY);
  } catch (error) { /* session storage not available: id remains in memory */ }
}

/* GH-282: layout preferences are stored in localStorage and degrade to the
   in-memory defaults when storage is blocked. */
function chatReadPref(key, allowed, fallback) {
  try {
    var value = localStorage.getItem(key);
    return allowed.indexOf(value) >= 0 ? value : fallback;
  } catch (error) { return fallback; }
}

function chatStorePref(key, value) {
  try { localStorage.setItem(key, value); } catch (error) {
    /* localStorage not available: the preference remains in memory */
  }
}

function chatSetSide(side) {
  var next = side === 'left' ? 'left' : 'right';
  NV_CHAT.side = next;
  chatRoot.setAttribute('data-nv-chat-side', next);
  chatStorePref(CHAT_SIDE_KEY, next);
  var label = next === 'left' ? 'Nach rechts verschieben' : 'Nach links verschieben';
  setAttrTx(chatPosition, 'aria-label', label);
  setAttrTx(chatPosition, 'title', label);
}

function chatSetSize(size) {
  var next = size === 'full' ? 'full' : 'window';
  NV_CHAT.size = next;
  chatRoot.setAttribute('data-nv-chat-size', next);
  chatStorePref(CHAT_SIZE_KEY, next);
  var label = next === 'full' ? 'Fenster anzeigen' : 'Bildschirmfüllend anzeigen';
  setAttrTx(chatSizeToggle, 'aria-label', label);
  setAttrTx(chatSizeToggle, 'title', label);
}

function chatToggleSide() {
  chatSetSide(NV_CHAT.side === 'left' ? 'right' : 'left');
}

function chatToggleSize() {
  chatSetSize(NV_CHAT.size === 'full' ? 'window' : 'full');
}

function chatApplyLayoutPrefs() {
  chatSetSide(chatReadPref(CHAT_SIDE_KEY, ['left', 'right'], 'right'));
  chatSetSize(chatReadPref(CHAT_SIZE_KEY, ['full', 'window'], 'window'));
}

function chatSetStatus(text, state) {
  if (text == null || text === '') {
    chatStatus.hidden = true;
    chatStatus.removeAttribute('data-state');
    chatStatus.replaceChildren();
    return;
  }
  chatStatus.hidden = false;
  chatStatus.setAttribute('data-state', state || '');
  setTx(chatStatus, text);
}

function chatJobTerminal(job) {
  return !!(job && typeof job.state === 'string' && job.state !== 'running');
}

function chatClearRefreshHint() {
  chatRefreshHint.hidden = true;
}

function chatShowRefreshHint() {
  if (NV_CHAT.state !== 'open') return;
  setTx(chatRefreshHint, tr('Neue Antwort eingegangen – aktualisieren'));
  chatRefreshHint.hidden = false;
}

function chatSyncBackground() {
  var job = NV_CHAT.job;
  var terminal = chatJobTerminal(job);
  if (!terminal || !NV_CHAT.sessionId) {
    NV_CHAT.backgroundJobKey = '';
    NV_CHAT.backgroundUntil = 0;
  } else {
    var key = [
      NV_CHAT.sessionId,
      job.id != null ? String(job.id) : '',
      job.state,
      job.code != null ? String(job.code) : '',
      job.ended != null ? String(job.ended) : '',
      job.generation != null ? String(job.generation) : ''
    ].join('|');
    if (key !== NV_CHAT.backgroundJobKey) {
      NV_CHAT.backgroundJobKey = key;
      NV_CHAT.backgroundUntil = Date.now() + CHAT_BACKGROUND_MS;
      NV_CHAT.pollTick = 0;
    }
  }
  var show = !!(terminal && job.state === 'error'
    && NV_CHAT.backgroundUntil > Date.now());
  if (show) {
    setTx(chatBackground, tr('Auftrag im Hintergrund – neue Antwort wird automatisch geladen.'));
    chatBackground.hidden = false;
  } else {
    chatBackground.hidden = true;
  }
}

function chatRunning() {
  return !!(NV_CHAT.job && NV_CHAT.job.state === 'running');
}

function chatSetBusy(busy) {
  chatSend.disabled = !!busy;
  chatPanel.setAttribute('aria-busy', busy ? 'true' : 'false');
}

function chatEmptyStatus() {
  chatSetStatus(tr('Noch keine Nachrichten.'), 'empty');
}

function chatRunningStatusText() {
  var job = NV_CHAT.job || {};
  var parts = [String(tr('Der Assistent antwortet …'))];
  var progress = job.progress;
  if (progress && typeof progress === 'object' && progress.tool != null
      && String(progress.tool) !== '') {
    parts.push(String(tr('letztes Werkzeug: {{tool}}',
      {tool: String(progress.tool)})));
  }
  var started = job.started;
  if (typeof started === 'number' && isFinite(started) && started > 0) {
    var elapsed = Math.max(0, Math.floor(Date.now() / 1000 - started));
    parts.push(String(tr('seit {{seconds}} s', {seconds: String(elapsed)})));
  }
  if (job.can_cancel === false) {
    parts.push(String(tr('Abbruch nur im startenden Dashboard möglich')));
  }
  return parts.join(' · ');
}

function chatSyncRunning() {
  chatSyncBackground();
  var busy = chatRunning();
  chatSetBusy(busy);
  var canCancel = busy && !(NV_CHAT.job && NV_CHAT.job.can_cancel === false);
  chatCancel.hidden = !canCancel;
  chatCancel.disabled = !canCancel || !!NV_CHAT.cancelPending;
  if (NV_CHAT.statusError) {
    chatSetStatus(NV_CHAT.statusError, 'error');
    return;
  }
  if (busy) {
    chatSetStatus(chatRunningStatusText(), 'running');
  } else if (NV_CHAT.job && NV_CHAT.job.state === 'error') {
    chatSetStatus(String(chatText(NV_CHAT.job.code, NV_CHAT.job.params,
      NV_CHAT.job.message) || tr('Fehler')), 'error');
  } else if (NV_CHAT.job && NV_CHAT.job.state === 'cancelled') {
    chatSetStatus(String(chatText('job.cancelled', null, '')), 'cancelled');
  } else {
    var session = NV_CHAT.session || null;
    if (session && Array.isArray(session.messages) && session.messages.length) {
      chatSetStatus(null);
    } else {
      chatEmptyStatus();
    }
  }
}

function chatSetState(next) {
  var state = next === 'open' || next === 'min' ? next : 'closed';
  NV_CHAT.state = state;
  chatRoot.setAttribute('data-nv-chat-state', state);
  chatStoreState(state);
  if (state === 'open') {
    setAttrTx(chatLauncher, 'aria-label', 'Vibe-Assistent maximieren');
    setAttrTx(chatLauncher, 'title', 'Vibe-Assistent maximieren');
    chatSetBusy(chatRunning());
  } else {
    setAttrTx(chatLauncher, 'aria-label', 'Vibe-Assistent öffnen');
    setAttrTx(chatLauncher, 'title', 'Vibe-Assistent öffnen');
  }
  if (state === 'open' && NV_CHAT.available) chatStartTimer();
  else chatStopTimer();
}

/* ---------- Sessions and messages ---------- */

function chatRenderSessions(sessions, current) {
  NV_CHAT.sessions = Array.isArray(sessions) ? sessions.slice() : [];
  chatSessions.replaceChildren();
  if (!NV_CHAT.sessions.length) {
    chatSessions.append(el('option', {value: ''}, tr('Keine Sitzung')));
    chatSessions.disabled = true;
    return;
  }
  chatSessions.disabled = false;
  NV_CHAT.sessions.forEach(function (row) {
    var id = String((row && row.id) || '');
    if (!id) return;
    var title = String((row && row.title) || '') || tr('Neue Sitzung');
    var option = el('option', {value: id}, title);
    if (id === current) option.selected = true;
    chatSessions.append(option);
  });
  if (current) {
    try { chatSessions.value = current; } catch (error) { /* option may not exist */ }
  }
}

/* Reasoning is never shown. The backend already persists only text/error
   parts, but a legacy line starting with [Denken] is filtered here as well. */
function chatStripReasoning(text) {
  return String(text == null ? '' : text).split('\n').filter(function (line) {
    return !/^\s*\[Denken\]/i.test(line) && !/^\s*\[Thinking\]/i.test(line);
  }).join('\n');
}

function chatMessageNode(message) {
  var role = String((message && message.role) || 'assistant');
  if (role !== 'user' && role !== 'assistant' && role !== 'system') role = 'assistant';
  var text = String((message && message.text) || '');
  var article = el('article', {class: 'nv-chat-msg', 'data-nv-chat-message': '',
    'data-role': role});
  if (role === 'assistant') {
    article.append(chatMarkdown(chatStripReasoning(text)));
  } else {
    article.append(el('p', {class: 'nv-chat-plain'}, text));
  }
  return article;
}

/* GH-475: browser fixtures keep ``updated`` constant, so the revision also
   includes the message count and the last message identity/content. */
function chatMessageFingerprint(message) {
  if (!message) return '';
  return [
    String(message.id == null ? '' : message.id),
    String(message.role == null ? '' : message.role),
    String(message.at == null ? '' : message.at),
    String(message.text == null ? '' : message.text)
  ].join('\u001f');
}

function chatSessionFingerprint(session) {
  var messages = (session && Array.isArray(session.messages)) ? session.messages : [];
  var last = messages.length ? messages[messages.length - 1] : null;
  return [
    String(session && session.updated != null ? session.updated : ''),
    String(messages.length),
    chatMessageFingerprint(last)
  ].join('\u001e');
}

function chatRenderMessages(session) {
  NV_CHAT.session = session || null;
  NV_CHAT.sessionFingerprint = chatSessionFingerprint(session);
  var messages = (session && Array.isArray(session.messages)) ? session.messages : [];
  chatMessages.replaceChildren();
  if (!messages.length) {
    chatEmptyStatus();
  } else {
    messages.forEach(function (message) {
      chatMessages.append(chatMessageNode(message));
    });
    chatSyncRunning();
  }
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function chatApplySession(data) {
  if (!data) return;
  if (data.available === false) {
    chatSetUnavailable();
    return;
  }
  NV_CHAT.available = true;
  chatRoot.hidden = false;
  if (Array.isArray(data.sessions)) {
    chatRenderSessions(data.sessions, data.session && data.session.id);
  }
  if (data.session && data.session.id) {
    var sessionId = String(data.session.id);
    if (NV_CHAT.sessionId && NV_CHAT.sessionId !== sessionId) {
      chatClearRefreshHint();
    }
    NV_CHAT.sessionId = sessionId;
    chatStoreSessionId(NV_CHAT.sessionId);
    chatRenderMessages(data.session);
  } else if (data.session === null) {
    chatClearRefreshHint();
    NV_CHAT.sessionId = '';
    NV_CHAT.session = null;
    chatStoreSessionId('');
    chatRenderMessages(null);
  }
  if (Object.prototype.hasOwnProperty.call(data, 'job')) {
    NV_CHAT.job = data.job || null;
  }
  chatSyncRunning();
}

function chatApplyPost(data) {
  if (!data) return false;
  if (data.ok === false) {
    chatSetStatus(String(chatText(data.code, data.params, data.message)
      || tr('Aktion fehlgeschlagen.')), 'error');
    return false;
  }
  chatInvalidatePolls();
  chatClearRefreshHint();
  if (Array.isArray(data.sessions)) {
    chatRenderSessions(data.sessions, data.session && data.session.id);
  }
  if (data.session && data.session.id) {
    NV_CHAT.sessionId = String(data.session.id);
    chatStoreSessionId(NV_CHAT.sessionId);
    chatRenderMessages(data.session);
  }
  if (Object.prototype.hasOwnProperty.call(data, 'job')) {
    NV_CHAT.job = data.job || null;
  } else {
    NV_CHAT.job = null;
  }
  chatSyncRunning();
  return true;
}

/* ---------- API actions ---------- */

function chatSetUnavailable() {
  NV_CHAT.available = false;
  NV_CHAT.job = null;
  NV_CHAT.statusError = null;
  NV_CHAT.backgroundJobKey = '';
  NV_CHAT.backgroundUntil = 0;
  chatBackground.hidden = true;
  chatClearRefreshHint();
  chatRoot.hidden = true;
  chatStopTimer();
  chatClearAssist();
  NV_CHAT.sessionId = '';
  chatStoreSessionId('');
}

function chatLoad() {
  if (!NV_CHAT.available) return Promise.resolve(false);
  var path = '/api/chat';
  if (NV_CHAT.sessionId) path += '?session=' + encodeURIComponent(NV_CHAT.sessionId);
  return api(path).then(function (data) {
    if (!data || data.ok === false) return false;
    chatApplySession(data);
    return true;
  }).catch(function () {
    return false;
  });
}

function chatNewSession(fresh) {
  if (!NV_CHAT.available) return Promise.resolve(false);
  if (fresh) chatClearAssist();
  NV_CHAT.statusError = null;
  chatClearRefreshHint();
  chatInvalidatePolls();
  return api('/api/chat', {action: 'new'}).then(function (data) {
    if (!chatApplyPost(data)) return false;
    chatRefreshQuestions();
    return true;
  }).catch(function (error) {
    chatSetStatus(String(error && error.message || error), 'error');
    return false;
  });
}

function chatSelectSession(id) {
  var sid = String(id || '');
  if (!sid || sid === NV_CHAT.sessionId) return Promise.resolve(false);
  chatClearAssist();
  NV_CHAT.statusError = null;
  chatClearRefreshHint();
  chatInvalidatePolls();
  return api('/api/chat', {action: 'select', session: sid}).then(function (data) {
    if (!chatApplyPost(data)) return false;
    chatRefreshQuestions();
    return true;
  }).catch(function (error) {
    chatSetStatus(String(error && error.message || error), 'error');
    chatRenderSessions(NV_CHAT.sessions, NV_CHAT.sessionId);
    return false;
  });
}

function chatEnsureSession() {
  if (NV_CHAT.sessionId) return Promise.resolve(NV_CHAT.sessionId);
  return api('/api/chat', {action: 'new'}).then(function (data) {
    if (!chatApplyPost(data)) return '';
    return NV_CHAT.sessionId;
  }).catch(function () { return ''; });
}

function chatSendText(raw) {
  var text = String(raw == null ? '' : raw).trim();
  if (!text) return Promise.resolve(false);
  if (chatRunning()) return Promise.resolve(false);
  NV_CHAT.statusError = null;
  chatClearRefreshHint();
  chatInvalidatePolls();
  return chatEnsureSession().then(function (sid) {
    if (!sid) {
      chatSetStatus(tr('Nachricht nicht gesendet.'), 'error');
      return false;
    }
    chatSetBusy(true);
    chatSetStatus(tr('Der Assistent antwortet …'), 'running');
    return api('/api/chat', {action: 'send', session: sid, text: text});
  }).then(function (data) {
    if (!data) return false;
    if (data.ok === false) {
      chatSetBusy(false);
      chatSetStatus(String(chatText(data.code, data.params, data.message)
        || tr('Nachricht nicht gesendet.')), 'error');
      return false;
    }
    chatInvalidatePolls();
    if (Array.isArray(data.sessions)) {
      chatRenderSessions(data.sessions, data.session && data.session.id);
    }
    if (data.session && data.session.id) {
      NV_CHAT.sessionId = String(data.session.id);
      chatStoreSessionId(NV_CHAT.sessionId);
      chatRenderMessages(data.session);
    }
    NV_CHAT.job = data.job || null;
    chatSyncRunning();
    chatStartTimer();
    if (!chatRunning()) chatPollChat('completion');
    return true;
  }).catch(function (error) {
    chatSetBusy(false);
    chatSetStatus(String(error && error.message || error), 'error');
    return false;
  });
}

function chatSelectValue(id) {
  var value = String(id || '');
  if (!value) return;
  chatSelectSession(value);
}

function chatCancelCurrent() {
  if (!NV_CHAT.sessionId) return Promise.resolve(false);
  if (NV_CHAT.cancelPending) return Promise.resolve(false);
  NV_CHAT.cancelPending = true;
  chatCancel.disabled = true;
  chatInvalidatePolls();
  return api('/api/chat', {action: 'cancel', session: NV_CHAT.sessionId})
    .then(function (data) {
      NV_CHAT.cancelPending = false;
      if (data && data.ok === false) {
        NV_CHAT.statusError = String(chatText(data.code, data.params,
          data.message) || tr('Aktion fehlgeschlagen.'));
        chatSyncRunning();
        return false;
      }
      NV_CHAT.statusError = null;
      chatInvalidatePolls();
      if (data && data.job) NV_CHAT.job = data.job;
      chatSyncRunning();
      return chatLoad();
    }).catch(function () {
      NV_CHAT.cancelPending = false;
      chatSyncRunning();
      return false;
    });
}

/* ---------- Polling ---------- */

function chatStartTimer() {
  chatStopTimer();
  if (!NV_CHAT.available || NV_CHAT.state !== 'open') return;
  NV_CHAT.timer = setInterval(chatPoll, 1000);
}

function chatStopTimer() {
  if (NV_CHAT.timer) {
    clearInterval(NV_CHAT.timer);
    NV_CHAT.timer = null;
  }
}

function chatPoll() {
  if (!NV_CHAT.available || NV_CHAT.state !== 'open') {
    chatStopTimer();
    return;
  }
  if (chatRunning()) chatSyncRunning();
  chatSyncBackground();
  chatRefreshQuestions();
  NV_CHAT.pollTick += 1;
  if (!NV_CHAT.sessionId) return;
  if (chatRunning()) {
    chatPollChat('timer');
  } else if (chatJobTerminal(NV_CHAT.job)) {
    if (NV_CHAT.backgroundUntil > Date.now()
        || (NV_CHAT.pollTick % CHAT_SLOW_POLL_EVERY) === 0) {
      chatPollChat('timer');
    }
  }
}

/* Any mutation (send, select, new session) invalidates older in-flight
   session polls so a pre-mutation snapshot cannot overwrite the new state. */
function chatInvalidatePolls() {
  NV_CHAT.pollAppliedSeq = ++NV_CHAT.pollSeq;
  NV_CHAT.pollInFlightSeq = 0;
}

function chatPollChat(reason) {
  if (!NV_CHAT.sessionId) return;
  if (reason === 'timer' && NV_CHAT.pollInFlightSeq
      && NV_CHAT.pollInFlightSeq === NV_CHAT.pollAppliedSeq) return;
  var sid = NV_CHAT.sessionId;
  var seq = ++NV_CHAT.pollSeq;
  NV_CHAT.pollAppliedSeq = seq;
  NV_CHAT.pollInFlightSeq = seq;
  function done() {
    if (NV_CHAT.pollInFlightSeq === seq) NV_CHAT.pollInFlightSeq = 0;
  }
  api('/api/chat?session=' + encodeURIComponent(sid)).then(function (data) {
    done();
    if (!data || data.ok === false || NV_CHAT.state !== 'open') return;
    if (seq !== NV_CHAT.pollAppliedSeq) return;
    if (NV_CHAT.sessionId !== sid) return;
    if (data.session && data.session.id
        && String(data.session.id) !== sid) return;
    var previousFingerprint = NV_CHAT.sessionFingerprint;
    var wasTerminal = chatJobTerminal(NV_CHAT.job);
    if (Array.isArray(data.sessions)) {
      chatRenderSessions(data.sessions, data.session && data.session.id);
    }
    var hasSession = !!(data.session && data.session.id);
    var incomingFingerprint = hasSession
      ? chatSessionFingerprint(data.session) : previousFingerprint;
    var sessionIdChanged = hasSession && NV_CHAT.sessionId !== String(data.session.id);
    var needsRender = hasSession && (reason === 'refresh' || sessionIdChanged
      || !NV_CHAT.sessionFingerprint
      || NV_CHAT.sessionFingerprint !== incomingFingerprint);
    if (hasSession) {
      NV_CHAT.sessionId = String(data.session.id);
      chatStoreSessionId(NV_CHAT.sessionId);
      if (needsRender) {
        chatRenderMessages(data.session);
      } else {
        NV_CHAT.session = data.session;
      }
    }
    if (Object.prototype.hasOwnProperty.call(data, 'job')) {
      NV_CHAT.job = data.job || null;
    }
    var changed = hasSession && previousFingerprint !== ''
      && incomingFingerprint !== previousFingerprint;
    chatSyncRunning();
    if (!chatRunning()) chatFinishAssist(data.session);
    if (reason === 'refresh') {
      chatClearRefreshHint();
      if (hasSession && !needsRender) {
        chatMessages.scrollTop = chatMessages.scrollHeight;
      }
    } else if (changed && wasTerminal && chatJobTerminal(NV_CHAT.job)
        && reason !== 'completion') {
      chatShowRefreshHint();
    }
  }).catch(function () {
    done();
    /* keep the last state; the next tick retries */
  });
}

function chatRefreshQuestions() {
  if (!NV_CHAT.available || NV_CHAT.state !== 'open') return Promise.resolve();
  return api('/api/questions').then(function (data) {
    if (!NV_CHAT.available || NV_CHAT.state !== 'open') return;
    chatRenderQuestions((data && data.questions) || []);
  }).catch(function () { /* questions stay at the last state */ });
}

/* ---------- Open questions inside the chat ---------- */

function chatQuestionOutputHref(project) {
  var name = String(project || '');
  return name ? '#/project/' + encodeURIComponent(name) + '/output' : '';
}

function chatQuestionHasContent() {
  return !!chatQuestions.querySelector(
    '[data-nv-chat-question], [data-nv-chat-question-status]');
}

function chatQuestionCard(question) {
  var id = String(question.id || '');
  var runOrigin = String(question.origin || '') === 'run';
  var attrs = {class: 'nv-chat-question', 'data-nv-chat-question': '',
    'data-question-id': id};
  if (runOrigin) attrs['data-nv-question-origin'] = 'run';
  var card = el('div', attrs);
  card.append(el('p', {class: 'nv-chat-question-text'},
    NV.linkedText(String(question.text || ''))));
  if (runOrigin) {
    card.append(el('span', {class: 'nv-question-origin-badge',
      'data-nv-question-origin-badge': ''}, tr('Agent im Lauf')));
    card.append(el('p', {class: 'nv-question-target-note',
      'data-nv-question-target-note': ''},
      tr('Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.')));
    var outputHref = chatQuestionOutputHref(question.project);
    if (outputHref) {
      card.append(el('a', {class: 'nv-question-output-link',
        'data-nv-question-output-link': '', href: outputHref},
        tr('Laufprotokoll öffnen')));
    }
  }
  var options = Array.isArray(question.options) ? question.options.map(String) : [];
  if (options.length) {
    var row = el('div', {class: 'nv-chat-options'});
    var defaultOption = typeof question.default_option === 'number'
      && question.default_option % 1 === 0
      && question.default_option >= 0
      && question.default_option < options.length
      ? question.default_option : -1;
    options.forEach(function (label, index) {
      var isDefault = index === defaultOption;
      var attrs = {class: isDefault
        ? 'nv-btn nv-primary nv-chat-option' : 'nv-btn nv-ghost nv-chat-option',
        type: 'button', 'data-nv-chat-option': '', 'data-option-index': String(index)};
      if (isDefault) {
        attrs['data-nv-default-option'] = '';
        attrs['aria-current'] = 'true';
      }
      var button = el('button', attrs, bt(String(label)));
      button.addEventListener('click', function () {
        chatAnswerQuestion(card, id, {option: index});
      });
      row.append(button);
    });
    card.append(row);
  }
  if (question.free_text !== false) {
    var field = el('input', {type: 'text', class: 'nv-chat-answer', 'data-nv-chat-answer': '',
      'aria-label': tr('Eigene Antwort …'), placeholder: tr('Eigene Antwort …')});
    var send = el('button', {class: 'nv-btn nv-primary', type: 'button',
      'data-nv-chat-answer-send': ''}, tr('Antwort senden'));
    function submit() {
      var value = String(field.value || '').trim();
      if (!value) {
        chatSetStatus(tr('Bitte eine Antwort eingeben.'), 'error');
        field.focus();
        return;
      }
      chatAnswerQuestion(card, id, {text: value});
    }
    send.addEventListener('click', submit);
    field.addEventListener('keydown', function (event) {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      submit();
    });
    card.append(el('div', {class: 'nv-chat-answer-row'}, field, send));
  }
  return card;
}

function chatAppendQuestionStatus(id, href) {
  Array.prototype.slice.call(
    chatQuestions.querySelectorAll('[data-nv-chat-question-status]')
  ).forEach(function (entry) {
    if (entry.getAttribute('data-question-id') === id) entry.remove();
  });
  var status = el('div', {class: 'nv-chat-question-status',
    'data-nv-chat-question-status': '', 'data-question-id': id,
    role: 'status'});
  status.append(el('span', {}, tr('Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis im Laufprotokoll.')));
  if (href) {
    status.append(el('a', {class: 'nv-question-output-link',
      'data-nv-question-output-link': '', href: href},
      tr('Laufprotokoll öffnen')));
  }
  chatQuestions.append(status);
}

function chatAnswerQuestion(card, id, payload) {
  var body = {action: 'answer', id: id};
  var engine = i18n();
  if (engine && typeof engine.current === 'function') body.lang = engine.current();
  Object.keys(payload || {}).forEach(function (key) { body[key] = payload[key]; });
  api('/api/questions', body).then(function (result) {
    if (result && result.ok === false) {
      throw new Error(String(chatText(result.code, result.params, result.message)
        || tr('Antwort nicht gespeichert.')));
    }
    var runOrigin = card.getAttribute('data-nv-question-origin') === 'run';
    var outputLink = runOrigin
      ? card.querySelector('a[data-nv-question-output-link]') : null;
    var outputHref = outputLink ? outputLink.getAttribute('href') : '';
    card.remove();
    if (runOrigin) chatAppendQuestionStatus(id, outputHref);
    chatQuestions.hidden = !chatQuestionHasContent();
    toast(String(tr('Antwort gespeichert.')));
    chatRefreshQuestions();
  }).catch(function (error) {
    chatSetStatus(String(error && error.message || error), 'error');
  });
}

function chatFindQuestion(id) {
  var cards = chatQuestions.querySelectorAll('[data-nv-chat-question]');
  for (var i = 0; i < cards.length; i += 1) {
    if (cards[i].getAttribute('data-question-id') === id) return cards[i];
  }
  return null;
}

function chatRenderQuestions(list) {
  var wanted = {};
  list.forEach(function (question) {
    if (question && question.id != null) wanted[String(question.id)] = question;
  });
  Array.prototype.slice.call(chatQuestions.querySelectorAll('[data-nv-chat-question]'))
    .forEach(function (card) {
      var id = card.getAttribute('data-question-id') || '';
      if (!wanted[id]) card.remove();
    });
  list.forEach(function (question) {
    if (!question || question.id == null) return;
    var id = String(question.id);
    if (!chatFindQuestion(id)) chatQuestions.append(chatQuestionCard(question));
  });
  chatQuestions.hidden = !chatQuestionHasContent();
}

/* ---------- Assist API: existing AI entry points route through the chat ---------- */

function chatLastAssistantText(session) {
  var messages = (session && Array.isArray(session.messages)) ? session.messages : [];
  for (var i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i] && messages[i].role === 'assistant') {
      return String(messages[i].text || '');
    }
  }
  return '';
}

function chatLastCodeBlock(text) {
  var lines = String(text == null ? '' : text).split(/\r?\n/);
  var blocks = [];
  var current = null;
  lines.forEach(function (line) {
    if (/^\s*```/.test(line)) {
      if (current === null) current = [];
      else { blocks.push(current.join('\n')); current = null; }
      return;
    }
    if (current !== null) current.push(line);
  });
  return blocks.length ? blocks[blocks.length - 1].trim() : '';
}

function chatClearAssist() {
  NV_CHAT.pending = null;
  chatAssist.replaceChildren();
  chatAssist.hidden = true;
}

function chatFinishAssist(session) {
  if (!NV_CHAT.pending) return;
  if (chatAssist.querySelector('[data-nv-chat-apply]')) return;
  var reply = chatLastAssistantText(session);
  if (!reply) return;
  var block = chatLastCodeBlock(reply);
  var applyText = block || reply.trim();
  var pending = NV_CHAT.pending;
  var apply = el('button', {class: 'nv-btn nv-primary nv-chat-apply', type: 'button',
    'data-nv-chat-apply': ''}, tr('Vorschlag übernehmen'));
  apply.addEventListener('click', function () {
    chatClearAssist();
    try {
      if (pending && typeof pending.apply === 'function') pending.apply(applyText);
    } catch (error) {
      chatSetStatus(String(error && error.message || error), 'error');
    }
  });
  chatAssist.replaceChildren(apply);
  chatAssist.hidden = false;
}

function chatOpen(startNew) {
  if (!NV_CHAT.available) return Promise.resolve(false);
  var wasClosed = NV_CHAT.state === 'closed';
  chatSetState('open');
  if (startNew) return chatNewSession(false);
  if (wasClosed || !NV_CHAT.session) return chatLoad().then(function (ok) {
    chatRefreshQuestions();
    return ok;
  });
  chatRefreshQuestions();
  return Promise.resolve(true);
}

/* ---------- Markdown and syntax highlighting (DOM only) ---------- */

var CHAT_HL_RULES = {
  bash: [
    [/"(?:[^"\\]|\\.)*"/y, 'hl-str'],
    [/'[^']*'/y, 'hl-str'],
    [/#[^\n]*/y, 'hl-think'],
    [/\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*/y, 'hl-code'],
    [/\b(?:if|then|else|elif|fi|for|while|until|do|done|case|esac|function|in|export|local|return|set|unset|source|echo|printf|cd|mkdir|rm|cp|mv|cat|grep|sed|awk|curl|git|npm|npx|python3?|pytest|bash|sh|docker|make|sudo)\b/y, 'hl-cmd'],
    [/\b\d+(?:\.\d+)?\b/y, 'hl-num']
  ],
  python: [
    [/"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/y, 'hl-str'],
    [/#[^\n]*/y, 'hl-think'],
    [/\b(?:def|class|import|from|return|if|elif|else|for|while|try|except|finally|with|as|in|not|and|or|is|None|True|False|lambda|yield|raise|pass|break|continue|async|await|global|nonlocal)\b/y, 'hl-head'],
    [/\b(?:print|len|range|str|int|float|list|dict|set|tuple|open|enumerate|zip|isinstance|getattr|setattr|super)\b/y, 'hl-tool'],
    [/\b\d+(?:\.\d+)?\b/y, 'hl-num']
  ],
  javascript: [
    [/\/\/[^\n]*/y, 'hl-think'],
    [/\/\*[\s\S]*?\*\//y, 'hl-think'],
    [/`(?:[^`\\]|\\.)*`|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/y, 'hl-str'],
    [/\b(?:const|let|var|function|return|if|else|for|while|do|class|extends|new|import|export|from|default|async|await|try|catch|finally|throw|typeof|instanceof|this|null|true|false|undefined|switch|case|break|continue)\b/y, 'hl-head'],
    [/\b(?:console|document|window|JSON|Object|Array|String|Number|Boolean|Promise|Math|Date)\b/y, 'hl-tool'],
    [/\b\d+(?:\.\d+)?\b/y, 'hl-num']
  ],
  json: [
    [/"(?:[^"\\]|\\.)*"/y, 'hl-str'],
    [/\b(?:true|false|null)\b/y, 'hl-code'],
    [/\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b/y, 'hl-num']
  ],
  generic: [
    [/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/y, 'hl-str'],
    [/\/\/[^\n]*|#[^\n]*/y, 'hl-think'],
    [/\b\d+(?:\.\d+)?\b/y, 'hl-num'],
    [/\b[A-Za-z_][A-Za-z0-9_.-]*\/[A-Za-z0-9_.-]+/y, 'hl-path']
  ]
};

function chatHighlight(target, code, lang) {
  var key = chatLanguage(lang);
  var rules = CHAT_HL_RULES[key] || CHAT_HL_RULES.generic;
  var text = String(code == null ? '' : code);
  var plain = '';
  var index = 0;
  while (index < text.length) {
    var matched = false;
    for (var r = 0; r < rules.length; r += 1) {
      var rule = rules[r];
      var re = rule[0];
      re.lastIndex = index;
      var match = re.exec(text);
      if (match && match.index === index && match[0].length) {
        if (plain) { target.append(document.createTextNode(plain)); plain = ''; }
        target.append(el('span', {class: rule[1]}, match[0]));
        index += match[0].length;
        matched = true;
        break;
      }
    }
    if (!matched) {
      plain += text.charAt(index);
      index += 1;
    }
  }
  if (plain) target.append(document.createTextNode(plain));
  return target;
}

function chatLanguage(lang) {
  var value = String(lang || '').toLowerCase();
  if (value === 'sh' || value === 'shell' || value === 'zsh' || value === 'console') return 'bash';
  if (value === 'py') return 'python';
  if (value === 'js' || value === 'jsx' || value === 'ts' || value === 'typescript') {
    return 'javascript';
  }
  if (value === 'json') return 'json';
  if (value === 'bash' || value === 'python' || value === 'javascript') return value;
  return 'generic';
}

function chatCodeBlock(code, lang) {
  var node = el('code', {class: 'language-' + (chatLanguage(lang) === 'generic'
    ? 'text' : chatLanguage(lang))});
  chatHighlight(node, code, lang);
  return el('pre', {class: 'nv-chat-code'}, node);
}

function chatSafeLink(raw) {
  var href = String(raw == null ? '' : raw).trim();
  if (/^#\//.test(href)) return {href: href, internal: true};
  if (/^https?:\/\//i.test(href) || /^mailto:/i.test(href)) {
    return {href: href, internal: false};
  }
  return null;
}

var CHAT_INLINE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|_[^_\n]+_|\[[^\]\n]+\]\([^)\n]+\))/g;

/* One anchor per parsed link. Keeping the link in this function scope (instead
   of a loop-wide ``var``) ensures every click handler navigates to its own
   target when a paragraph contains several links. */
function chatLinkNode(link, label) {
  var attrs = {href: link.href};
  if (link.internal) {
    attrs['data-nv-chat-link'] = '';
    attrs['data-nv-chat-nav'] = '';
    attrs.class = 'nv-chat-nav';
  } else {
    attrs.target = '_blank';
    attrs.rel = 'noopener noreferrer';
  }
  var anchor = el('a', attrs, chatInline(label));
  if (link.internal) {
    var target = link.href;
    anchor.addEventListener('click', function (event) {
      event.preventDefault();
      if (typeof NV.navigate === 'function') NV.navigate(target);
    });
  }
  return anchor;
}

function chatInline(text) {
  var frag = document.createDocumentFragment();
  var source = String(text == null ? '' : text);
  var pattern = new RegExp(CHAT_INLINE.source, 'g');
  var last = 0;
  var match;
  while ((match = pattern.exec(source))) {
    if (match.index > last) {
      frag.append(document.createTextNode(source.slice(last, match.index)));
    }
    var token = match[0];
    if (token.charAt(0) === '`') {
      frag.append(el('code', {class: 'nv-chat-inline-code'}, token.slice(1, -1)));
    } else if (token.slice(0, 2) === '**') {
      frag.append(el('strong', {}, chatInline(token.slice(2, -2))));
    } else if (token.charAt(0) === '[') {
      var linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      var link = linkMatch ? chatSafeLink(linkMatch[2]) : null;
      if (link) frag.append(chatLinkNode(link, linkMatch[1]));
      else frag.append(document.createTextNode(token));
    } else if (token.charAt(0) === '_') {
      frag.append(el('em', {}, chatInline(token.slice(1, -1))));
    } else {
      frag.append(el('em', {}, chatInline(token.slice(1, -1))));
    }
    last = pattern.lastIndex;
  }
  if (last < source.length) frag.append(document.createTextNode(source.slice(last)));
  return frag;
}

function chatIsBlockStart(line) {
  return /^\s*```/.test(line)
    || /^(#{1,6})\s+/.test(line)
    || /^\s*>\s?/.test(line)
    || /^\s*[-*+]\s+/.test(line)
    || /^\s*\d+[.)]\s+/.test(line);
}

function chatMarkdown(text) {
  var frag = document.createDocumentFragment();
  var lines = String(text == null ? '' : text).replace(/\r\n?/g, '\n').split('\n');
  var index = 0;
  while (index < lines.length) {
    var line = lines[index];
    if (/^\s*$/.test(line)) { index += 1; continue; }

    var fence = line.match(/^\s*```\s*([A-Za-z0-9_+-]*)\s*$/);
    if (fence) {
      var codeLines = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      frag.append(chatCodeBlock(codeLines.join('\n'), fence[1]));
      continue;
    }

    var heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      var level = Math.min(6, heading[1].length);
      frag.append(el('h' + level, {class: 'nv-chat-heading'},
        chatInline(heading[2].replace(/\s+#+\s*$/, ''))));
      index += 1;
      continue;
    }

    if (/^\s*>\s?/.test(line)) {
      var quoted = [];
      while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
        quoted.push(lines[index].replace(/^\s*>\s?/, ''));
        index += 1;
      }
      frag.append(el('blockquote', {class: 'nv-chat-quote'},
        chatMarkdown(quoted.join('\n'))));
      continue;
    }

    if (/^\s*[-*+]\s+/.test(line)) {
      var bullets = el('ul', {class: 'nv-chat-list'});
      while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
        bullets.append(el('li', {}, chatInline(lines[index].replace(/^\s*[-*+]\s+/, ''))));
        index += 1;
      }
      frag.append(bullets);
      continue;
    }

    var ordered = line.match(/^\s*(\d+)[.)]\s+/);
    if (ordered) {
      var numbers = el('ol', {class: 'nv-chat-list'});
      var start = parseInt(ordered[1], 10);
      if (isFinite(start) && start > 1) numbers.setAttribute('start', String(start));
      while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
        numbers.append(el('li', {},
          chatInline(lines[index].replace(/^\s*\d+[.)]\s+/, ''))));
        index += 1;
      }
      frag.append(numbers);
      continue;
    }

    var paragraph = [line];
    index += 1;
    while (index < lines.length && !/^\s*$/.test(lines[index])
        && !chatIsBlockStart(lines[index])) {
      paragraph.push(lines[index]);
      index += 1;
    }
    frag.append(el('p', {class: 'nv-chat-p'}, chatInline(paragraph.join(' '))));
  }
  return frag;
}

/* ---------- Wiring ---------- */

chatLauncher.addEventListener('click', function () {
  if (!NV_CHAT.available) return;
  if (NV_CHAT.state === 'closed') {
    chatOpen(true);
  } else if (NV_CHAT.state === 'min') {
    chatSetState('open');
    chatRefreshQuestions();
    if (NV_CHAT.sessionId && !NV_CHAT.session) {
      chatLoad();
    }
  }
});

chatMinimize.addEventListener('click', function () { chatSetState('min'); });
chatClose.addEventListener('click', function () { chatSetState('closed'); });
chatPosition.addEventListener('click', chatToggleSide);
chatSizeToggle.addEventListener('click', chatToggleSize);
/* Escape leaves full-screen without closing the conversation. */
document.addEventListener('keydown', function (event) {
  if (event.key !== 'Escape') return;
  if (NV_CHAT.size === 'full') chatSetSize('window');
});
chatNew.addEventListener('click', function () {
  chatSetState('open');
  chatNewSession(true);
});
chatSessions.addEventListener('change', function () {
  chatSelectValue(chatSessions.value);
});
chatSend.addEventListener('click', function () {
  var value = String(chatInput.value || '');
  var text = value.trim();
  if (!text) { chatInput.focus(); return; }
  chatInput.value = '';
  chatSendText(text).then(function (ok) {
    if (!ok && !chatInput.value) chatInput.value = value;
  });
});
chatCancel.addEventListener('click', function () {
  if (!chatRunning() || NV_CHAT.cancelPending) return;
  chatCancelCurrent();
});
chatRefreshHint.addEventListener('click', function () {
  chatClearRefreshHint();
  if (!NV_CHAT.available || NV_CHAT.state !== 'open' || !NV_CHAT.sessionId) return;
  chatPollChat('refresh');
});

function chatRefreshOnActivate() {
  if (!NV_CHAT.available || NV_CHAT.state !== 'open') return;
  if (!NV_CHAT.sessionId || !NV_CHAT.job) return;
  chatPollChat('activate');
}
window.addEventListener('focus', chatRefreshOnActivate);
document.addEventListener('visibilitychange', function () {
  if (document.visibilityState === 'visible') chatRefreshOnActivate();
});
chatInput.addEventListener('keydown', function (event) {
  if (!(event.ctrlKey || event.metaKey) || event.key !== 'Enter') return;
  event.preventDefault();
  chatSend.click();
});

/* A fetch response enables the launcher unless it failed or explicitly says
   the global Vibe agent is missing. */
function chatPayloadAvailable(data) {
  return !!(data && data.ok !== false && data.available !== false);
}

/* Re-check availability without touching an already available chat. Called
   when the global Vibe agent may have changed (GH-342). */
var chatRefreshPromise = null;
function chatRefresh() {
  if (chatRefreshPromise) return chatRefreshPromise;
  chatRefreshPromise = api('/api/chat').then(function (data) {
    if (!chatPayloadAvailable(data)) {
      if (NV_CHAT.available) {
        chatSetUnavailable();
        chatSetState('closed');
      }
      return false;
    }
    if (NV_CHAT.available) return true;
    chatApplySession(data);
    chatSetState('closed');
    return true;
  }).catch(function () {
    /* A transient fetch error must not hide an available chat. */
    return !!NV_CHAT.available;
  }).then(function (result) {
    chatRefreshPromise = null;
    return result;
  });
  return chatRefreshPromise;
}

/* Public surface for the other views: availability and the guided AI assist. */
NV.chat = {
  available: function () { return !!NV_CHAT.available; },
  refresh: chatRefresh,
  assist: function (options) {
    var settings = options || {};
    if (!NV_CHAT.available) {
      chatClearAssist();
      return Promise.resolve(false);
    }
    chatClearAssist();
    NV_CHAT.pending = {
      kind: String(settings.kind || ''),
      apply: typeof settings.apply === 'function' ? settings.apply : null
    };
    var prompt = String(settings.prompt || '');
    return chatOpen(true).then(function () {
      if (!prompt) return false;
      return chatSendText(prompt);
    });
  },
  open: function () { return chatOpen(false); },
  cancel: chatCancelCurrent
};

/* Boot: the launcher only exists when a global Vibe-role agent is defined. */
chatApplyLayoutPrefs();
document.body.append(chatRoot);
var chatBootPath = '/api/chat';
var chatRestoredSid = chatReadSessionId();
if (chatRestoredSid) chatBootPath += '?session=' + encodeURIComponent(chatRestoredSid);
api(chatBootPath).then(function (data) {
  if (!chatPayloadAvailable(data)) {
    chatSetUnavailable();
    return;
  }
  chatApplySession(data);
  var saved = chatReadState();
  if (saved === 'open') {
    chatSetState('open');
    chatLoad();
  } else if (saved === 'min') {
    chatSetState('min');
  } else {
    chatSetState('closed');
  }
}).catch(function () {
  chatSetUnavailable();
});
