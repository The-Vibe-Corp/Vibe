/* i18n entry (GH-149) — assembles the split dictionaries and public API.
 *
 * The four dictionary modules keep the original keys and values; this entry
 * merges them in order and then registers the existing extend blocks and the
 * window.VIBE_I18N / window.I18N bridge.
 */
import { DICTS, api, extend, applyLang } from './i18n-core.js';
import { en1 } from './i18n-en-1.js';
import { en2 } from './i18n-en-2.js';
import { de1 } from './i18n-de-1.js';
import { de2 } from './i18n-de-2.js';

Object.assign(DICTS.en, en1, en2);
Object.assign(DICTS.de, de1, de2);

extend({
    en: {
      "Glocke: dauerhafte Hinweise. Toasts: kurzes Feedback.": "Bell: lasting notices. Toasts: brief feedback.",
      "Alle als gelesen": "Mark all as read",
      "Eintrag schließen": "Dismiss entry",
      "Fragen": "Questions",
      "Offene Fragen: {{n}}": "{{n}} open questions",
      "{{n}} offene Fragen": "{{n}} open questions",
      "Antworten": "Answer",
      "Keine offenen Fragen.": "No open questions.",
      "Suchen": "Search",
      "Suche löschen": "Clear search",
      "Kontext schließen": "Close panel",
      "Auswertungen sind hier noch nicht verfügbar.": "Evaluations are not available here yet.",
      "Modell suchen …": "Search model …",
      "Zuletzt verwendet": "Recently used",
      "Keine Modelle gefunden": "No models found",
      "Anbieter": "Provider",
      "Bitte eine Antwort eingeben.": "Please enter an answer.",
      "Antwort nicht gespeichert.": "Answer not saved.",
      "Antwort gespeichert.": "Answer saved.",
      "Auswertungen": "Evaluations"
    },
    de: {
      "Glocke: dauerhafte Hinweise. Toasts: kurzes Feedback.": "Glocke: dauerhafte Hinweise. Toasts: kurzes Feedback.",
      "Alle als gelesen": "Alle als gelesen",
      "Eintrag schließen": "Eintrag schließen",
      "Fragen": "Fragen",
      "Offene Fragen: {{n}}": "Offene Fragen: {{n}}",
      "{{n}} offene Fragen": "{{n}} offene Fragen",
      "Antworten": "Antworten",
      "Keine offenen Fragen.": "Keine offenen Fragen.",
      "Suchen": "Suchen",
      "Suche löschen": "Suche löschen",
      "Kontext schließen": "Kontext schließen",
      "Auswertungen sind hier noch nicht verfügbar.": "Auswertungen sind hier noch nicht verfügbar.",
      "Modell suchen …": "Modell suchen …",
      "Zuletzt verwendet": "Zuletzt verwendet",
      "Keine Modelle gefunden": "Keine Modelle gefunden",
      "Anbieter": "Anbieter",
      "Bitte eine Antwort eingeben.": "Bitte eine Antwort eingeben.",
      "Antwort nicht gespeichert.": "Antwort nicht gespeichert.",
      "Antwort gespeichert.": "Antwort gespeichert.",
      "Auswertungen": "Auswertungen"
    }
  });
extend({
    en: {
      "Weitere Aktionen": "More actions",
      "Ein Lauf ist bereits aktiv": "A run is already active",
      "Startet die Arbeit am Projekt": "Starts work on the project",
      "Eine Sitzung läuft bereits": "A session is already running"
    },
    de: {
      "Weitere Aktionen": "Weitere Aktionen",
      "Ein Lauf ist bereits aktiv": "Ein Lauf ist bereits aktiv",
      "Startet die Arbeit am Projekt": "Startet die Arbeit am Projekt",
      "Eine Sitzung läuft bereits": "Eine Sitzung läuft bereits"
    }
  });
extend({
    en: {
      "Schnellfilter": "Quick filters",
      "Alle": "All",
      "Filter zurücksetzen": "Reset filters",
      "Modellfamilie": "Model family",
      "Status": "Status"
    },
    de: {
      "Schnellfilter": "Schnellfilter",
      "Alle": "Alle",
      "Filter zurücksetzen": "Filter zurücksetzen",
      "Modellfamilie": "Modellfamilie",
      "Status": "Status"
    }
  });
window.VIBE_I18N = api;
window.I18N = api;
applyLang(api.current());
