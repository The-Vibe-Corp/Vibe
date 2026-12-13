/* GH-294 — Begriffshilfe: stabile Glossardaten und Glossarseite.
 *
 * Die Schlüssel in ``NV_GLOSSARY_TERMS`` adressieren die Begriffe in der
 * Oberfläche (``NV.term('harness')``) und auf der Glossarseite. Deutsche
 * Quelltexte sind die Übersetzungsschlüssel; ``VIBE_I18N.extend`` liefert die
 * englischen Definitionen und die Anzeigenamen in beiden Sprachen.
 *
 * Die Datei registriert bewusst nur Daten und die Ansicht
 * ``NV.views.glossary``. Das Widget selbst (``NV.term``/``NV.termOnce``)
 * liegt in ``nova-widgets.js`` und liest die Objekte über ``window``.
 */
'use strict';

var NV_GLOSSARY_TERMS = [
  'harness', 'opencode', 'provider', 'api_key', 'model', 'agent', 'team',
  'work_package', 'run', 'runner', 'worktree', 'verification', 'mcp',
  'sandbox', 'pull_request', 'assistant'
];

var NV_GLOSSARY = {
  harness: 'Das Programm, das die KI-Modelle ansteuert und im Projekt arbeitet. Vibe nutzt aktuell OpenCode.',
  opencode: 'Ein Programm für KI-gestütztes Programmieren. Vibe startet und überwacht es.',
  provider: 'Die Firma, bei der du KI-Modelle nutzt, z. B. über einen API-Schlüssel.',
  api_key: 'Ein geheimer Zugangscode, mit dem OpenCode bei deinem Anbieter Modelle nutzen darf.',
  model: 'Das KI-Modell, das die Arbeit ausführt. Es unterscheidet sich in Qualität, Geschwindigkeit und Preis.',
  agent: 'Eine Rolle mit festen Anweisungen, z. B. Programmierer oder Prüfer.',
  team: 'Eine Zusammenstellung von Agenten, optional mit eigenem Modell je Agent.',
  work_package: 'Eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien.',
  run: 'Ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.',
  runner: 'Der Teil von Vibe, der Pakete, Arbeitsordner, Prüfungen und Abschluss koordiniert.',
  worktree: 'Ein eigener Arbeitsordner für ein Paket, damit dein Hauptstand unberührt bleibt.',
  verification: 'Automatische Prüfungen, die bestanden sein müssen, bevor ein Paket als fertig gilt.',
  mcp: 'Eine Schnittstelle, über die Agenten zusätzliche Werkzeuge nutzen können.',
  sandbox: 'Eine Schutzgrenze, die dem Agenten nur das Schreiben in erlaubten Ordnern erlaubt.',
  pull_request: 'Der Vorschlag, die Änderung zu übernehmen, und die tatsächliche Übernahme.',
  assistant: 'Das schwebende Chat-Fenster unten rechts beantwortet Fragen zu Vibe und deinen Projekten. Es nutzt den globalen Vibe-Agenten.'
};

var NV_GLOSSARY_LABELS = {
  harness: 'Harness',
  opencode: 'OpenCode',
  provider: 'Anbieter',
  api_key: 'API-Schlüssel',
  model: 'Modell',
  agent: 'Agent',
  team: 'Team',
  work_package: 'Arbeitspaket',
  run: 'Run',
  runner: 'Runner',
  worktree: 'Worktree',
  verification: 'Verifikation und Gate',
  mcp: 'MCP',
  sandbox: 'Sandbox',
  pull_request: 'Pull Request und Merge',
  assistant: 'Vibe-Assistent'
};

/* Das Widget greift über ``window`` auf die Daten zu; die Datei wird vor
   allen Ansichten geladen, die Begriffe einbinden. */
window.NV_GLOSSARY_TERMS = NV_GLOSSARY_TERMS;
window.NV_GLOSSARY = NV_GLOSSARY;
window.NV_GLOSSARY_LABELS = NV_GLOSSARY_LABELS;
NV.GLOSSARY_TERMS = NV_GLOSSARY_TERMS;

if (window.VIBE_I18N && typeof VIBE_I18N.extend === 'function') {
  VIBE_I18N.extend({
    en: {
      'Das Programm, das die KI-Modelle ansteuert und im Projekt arbeitet. Vibe nutzt aktuell OpenCode.':
        'The program that drives the AI models and works inside the project. Vibe currently uses OpenCode.',
      'Ein Programm für KI-gestütztes Programmieren. Vibe startet und überwacht es.':
        'A program for AI-assisted programming. Vibe starts and monitors it.',
      'Die Firma, bei der du KI-Modelle nutzt, z. B. über einen API-Schlüssel.':
        'The company where you use AI models, e.g. with an API key.',
      'Ein geheimer Zugangscode, mit dem OpenCode bei deinem Anbieter Modelle nutzen darf.':
        'A secret access code that lets OpenCode use models at your provider.',
      'Das KI-Modell, das die Arbeit ausführt. Es unterscheidet sich in Qualität, Geschwindigkeit und Preis.':
        'The AI model that does the work. It differs in quality, speed and price.',
      'Eine Rolle mit festen Anweisungen, z. B. Programmierer oder Prüfer.':
        'A role with fixed instructions, e.g. programmer or reviewer.',
      'Eine Zusammenstellung von Agenten, optional mit eigenem Modell je Agent.':
        'A combination of agents, optionally with its own model per agent.',
      'Eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien.':
        'A bounded task with a goal and acceptance criteria.',
      'Ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.':
        'One pass in which an agent works on a work package.',
      'Der Teil von Vibe, der Pakete, Arbeitsordner, Prüfungen und Abschluss koordiniert.':
        'The part of Vibe that coordinates packages, work folders, checks and completion.',
      'Ein eigener Arbeitsordner für ein Paket, damit dein Hauptstand unberührt bleibt.':
        'A separate working folder for a package so your main checkout stays untouched.',
      'Automatische Prüfungen, die bestanden sein müssen, bevor ein Paket als fertig gilt.':
        'Automatic checks that must pass before a package counts as done.',
      'Eine Schnittstelle, über die Agenten zusätzliche Werkzeuge nutzen können.':
        'An interface that lets agents use additional tools.',
      'Eine Schutzgrenze, die dem Agenten nur das Schreiben in erlaubten Ordnern erlaubt.':
        'A protective boundary that only lets the agent write to permitted folders.',
      'Der Vorschlag, die Änderung zu übernehmen, und die tatsächliche Übernahme.':
        'The proposal to apply the change, and the actual application.',
      'Das schwebende Chat-Fenster unten rechts beantwortet Fragen zu Vibe und deinen Projekten. Es nutzt den globalen Vibe-Agenten.':
        'The floating chat window in the bottom right answers questions about Vibe and your projects. It uses the global vibe agent.',
      'Harness': 'Harness',
      'OpenCode': 'OpenCode',
      'Anbieter': 'Provider',
      'API-Schlüssel': 'API key',
      'Modell': 'Model',
      'Agent': 'Agent',
      'Team': 'Team',
      'Arbeitspaket': 'Work package',
      'Run': 'Run',
      'Runner': 'Runner',
      'Worktree': 'Worktree',
      'Verifikation und Gate': 'Verification and gate',
      'MCP': 'MCP',
      'Sandbox': 'Sandbox',
      'Pull Request und Merge': 'Pull request and merge',
      'Vibe-Assistent': 'Vibe assistant',
      'Mehr im Glossar': 'More in the glossary',
      'Begriffshilfe: ': 'Glossary: ',
      'Glossar': 'Glossary',
      'Fachbegriffe aus der Oberfläche, kurz erklärt.':
        'Technical terms from the interface, briefly explained.'
    },
    de: {
      'Das Programm, das die KI-Modelle ansteuert und im Projekt arbeitet. Vibe nutzt aktuell OpenCode.':
        'Das Programm, das die KI-Modelle ansteuert und im Projekt arbeitet. Vibe nutzt aktuell OpenCode.',
      'Ein Programm für KI-gestütztes Programmieren. Vibe startet und überwacht es.':
        'Ein Programm für KI-gestütztes Programmieren. Vibe startet und überwacht es.',
      'Die Firma, bei der du KI-Modelle nutzt, z. B. über einen API-Schlüssel.':
        'Die Firma, bei der du KI-Modelle nutzt, z. B. über einen API-Schlüssel.',
      'Ein geheimer Zugangscode, mit dem OpenCode bei deinem Anbieter Modelle nutzen darf.':
        'Ein geheimer Zugangscode, mit dem OpenCode bei deinem Anbieter Modelle nutzen darf.',
      'Das KI-Modell, das die Arbeit ausführt. Es unterscheidet sich in Qualität, Geschwindigkeit und Preis.':
        'Das KI-Modell, das die Arbeit ausführt. Es unterscheidet sich in Qualität, Geschwindigkeit und Preis.',
      'Eine Rolle mit festen Anweisungen, z. B. Programmierer oder Prüfer.':
        'Eine Rolle mit festen Anweisungen, z. B. Programmierer oder Prüfer.',
      'Eine Zusammenstellung von Agenten, optional mit eigenem Modell je Agent.':
        'Eine Zusammenstellung von Agenten, optional mit eigenem Modell je Agent.',
      'Eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien.':
        'Eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien.',
      'Ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.':
        'Ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.',
      'Der Teil von Vibe, der Pakete, Arbeitsordner, Prüfungen und Abschluss koordiniert.':
        'Der Teil von Vibe, der Pakete, Arbeitsordner, Prüfungen und Abschluss koordiniert.',
      'Ein eigener Arbeitsordner für ein Paket, damit dein Hauptstand unberührt bleibt.':
        'Ein eigener Arbeitsordner für ein Paket, damit dein Hauptstand unberührt bleibt.',
      'Automatische Prüfungen, die bestanden sein müssen, bevor ein Paket als fertig gilt.':
        'Automatische Prüfungen, die bestanden sein müssen, bevor ein Paket als fertig gilt.',
      'Eine Schnittstelle, über die Agenten zusätzliche Werkzeuge nutzen können.':
        'Eine Schnittstelle, über die Agenten zusätzliche Werkzeuge nutzen können.',
      'Eine Schutzgrenze, die dem Agenten nur das Schreiben in erlaubten Ordnern erlaubt.':
        'Eine Schutzgrenze, die dem Agenten nur das Schreiben in erlaubten Ordnern erlaubt.',
      'Der Vorschlag, die Änderung zu übernehmen, und die tatsächliche Übernahme.':
        'Der Vorschlag, die Änderung zu übernehmen, und die tatsächliche Übernahme.',
      'Das schwebende Chat-Fenster unten rechts beantwortet Fragen zu Vibe und deinen Projekten. Es nutzt den globalen Vibe-Agenten.':
        'Das schwebende Chat-Fenster unten rechts beantwortet Fragen zu Vibe und deinen Projekten. Es nutzt den globalen Vibe-Agenten.',
      'Harness': 'Harness',
      'OpenCode': 'OpenCode',
      'Anbieter': 'Anbieter',
      'API-Schlüssel': 'API-Schlüssel',
      'Modell': 'Modell',
      'Agent': 'Agent',
      'Team': 'Team',
      'Arbeitspaket': 'Arbeitspaket',
      'Run': 'Run',
      'Runner': 'Runner',
      'Worktree': 'Worktree',
      'Verifikation und Gate': 'Verifikation und Gate',
      'MCP': 'MCP',
      'Sandbox': 'Sandbox',
      'Pull Request und Merge': 'Pull Request und Merge',
      'Vibe-Assistent': 'Vibe-Assistent',
      'Mehr im Glossar': 'Mehr im Glossar',
      'Begriffshilfe: ': 'Begriffshilfe: ',
      'Glossar': 'Glossar',
      'Fachbegriffe aus der Oberfläche, kurz erklärt.':
        'Fachbegriffe aus der Oberfläche, kurz erklärt.'
    }
  });
}

NV.views.glossary = function glossary(context, token) {
  if (NV.stale(token)) return;
  var list = el('div', {class: 'nv-glossary', 'data-nv-glossary': ''});
  NV_GLOSSARY_TERMS.forEach(function (key) {
    list.append(el('section', {class: 'nv-glossary-entry',
      'data-nv-glossary-term': key},
      el('h3', {class: 'nv-glossary-label'}, tr(NV_GLOSSARY_LABELS[key])),
      el('p', {class: 'nv-glossary-definition'}, tr(NV_GLOSSARY[key]))));
  });
  document.getElementById('nv-main').replaceChildren(
    el('h2', {class: 'nv-page-title'}, tr('Glossar')),
    el('p', {class: 'nv-muted'}, tr('Fachbegriffe aus der Oberfläche, kurz erklärt.')),
    list);
};
