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
      "Startet einen neuen Lauf am Projekt": "Starts a new run for the project",
      "Eine Sitzung läuft bereits": "A session is already running"
    },
    de: {
      "Weitere Aktionen": "Weitere Aktionen",
      "Ein Lauf ist bereits aktiv": "Ein Lauf ist bereits aktiv",
      "Startet einen neuen Lauf am Projekt": "Startet einen neuen Lauf am Projekt",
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
/* GH-293 Ergebnis-Karte */
extend({
    en: {
      "Akzeptanzkriterien": "Acceptance criteria",
      "Zusammenfassung": "Summary",
      "Entwurf – noch nicht freigegeben": "Draft – not released yet",
      "Bereit – kann umgesetzt werden": "Ready – can be implemented",
      "In Arbeit – ein Agent bearbeitet das Paket": "In progress – an agent is working on the package",
      "Blockiert – Umsetzung gestoppt": "Blocked – implementation stopped",
      "Wartet auf Freigabe (Pull Request offen)": "Waiting for approval (pull request open)",
      "Wartet auf Freigabe (Zusammenführung offen)": "Waiting for approval (merge pending)",
      "Erledigt – Änderung übernommen": "Done – change applied",
      "Das Paket ist blockiert.": "The package is blocked.",
      "Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.": "A finished agent does not yet mean that the change has been applied.",
      "Aktualisiert: {{date}}": "Updated: {{date}}",
      "Grund: {{reason}}": "Reason: {{reason}}",
      "Hinweis: {{note}}": "Note: {{note}}",
      "{{n}} Commit": "{{n}} commit",
      "{{n}} Commits": "{{n}} commits",
      "{{n}} Datei": "{{n}} file",
      "{{n}} Dateien": "{{n}} files",
      "… und {{n}} weitere": "… and {{n}} more",
      "Commit {{hash}}": "Commit {{hash}}",
      "Commit: unbekannt": "Commit: unknown",
      "Pull Request: unbekannt": "Pull request: unknown",
      "Pull Request: nicht konfiguriert (lokaler Merge)": "Pull request: not configured (local merge)",
      "Pull Request öffnen": "Open pull request",
      "Nachweis: {{command}}": "Evidence: {{command}}",
      "Nachweis vorhanden": "Evidence available",
      "Nachweis vorhanden – Kriterien nicht einzeln geprüft": "Evidence available – criteria not individually checked",
      "Nachgewiesen": "Proven",
      "Nicht einzeln geprüft": "Not individually checked",
      "Offen": "Open",
      "nicht belegt": "not evidenced",
      "blockiert – nicht erledigt": "blocked – not completed",
      "offen": "open",
      "Automatische Auswertung der Ticket-Checkboxen; keine Einzelprüfung je Kriterium.": "Automatic evaluation of the ticket checkboxes; no individual check per criterion.",
      "Grenzen: Angaben stammen aus dem Ticket.": "Limits: details come from the ticket.",
      "Grenzen: Angaben stammen aus dem Arbeitsordner.": "Limits: details come from the worktree.",
      "Grenzen: Angaben stammen aus einem Commit.": "Limits: details come from a commit.",
      "Grenzen: Keine Quelle belegbar.": "Limits: no source can be verified.",
      "{{amount}} je {{unit}} Tokens": "{{amount}} per {{unit}} tokens",
      "Preis unbekannt – in den Auswertungen hinterlegen.": "Price unknown – add it in the evaluations.",
      "Noch keine Zusammenfassung übernommen.": "No summary applied yet.",
      "Zusammenfassung entwerfen": "Draft a summary",
      "Übernehmen": "Apply",
      "Verwerfen": "Discard",
      "Entwurf wird erstellt …": "Draft is being created …",
      "Der Entwurf wird erstellt.": "The draft is being created.",
      "Entwurf übernommen": "Draft applied",
      "Entwurf verworfen": "Draft discarded",
      "Abnahme": "Acceptance",
      "Startbefehl": "Start command",
      "Testbefehl": "Test command",
      "Vorschau": "Preview"
    },
    de: {
      "Akzeptanzkriterien": "Akzeptanzkriterien",
      "Zusammenfassung": "Zusammenfassung",
      "Entwurf – noch nicht freigegeben": "Entwurf – noch nicht freigegeben",
      "Bereit – kann umgesetzt werden": "Bereit – kann umgesetzt werden",
      "In Arbeit – ein Agent bearbeitet das Paket": "In Arbeit – ein Agent bearbeitet das Paket",
      "Blockiert – Umsetzung gestoppt": "Blockiert – Umsetzung gestoppt",
      "Wartet auf Freigabe (Pull Request offen)": "Wartet auf Freigabe (Pull Request offen)",
      "Wartet auf Freigabe (Zusammenführung offen)": "Wartet auf Freigabe (Zusammenführung offen)",
      "Erledigt – Änderung übernommen": "Erledigt – Änderung übernommen",
      "Das Paket ist blockiert.": "Das Paket ist blockiert.",
      "Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.": "Ein fertiger Agent bedeutet noch nicht, dass die Änderung übernommen ist.",
      "Aktualisiert: {{date}}": "Aktualisiert: {{date}}",
      "Grund: {{reason}}": "Grund: {{reason}}",
      "Hinweis: {{note}}": "Hinweis: {{note}}",
      "{{n}} Commit": "{{n}} Commit",
      "{{n}} Commits": "{{n}} Commits",
      "{{n}} Datei": "{{n}} Datei",
      "{{n}} Dateien": "{{n}} Dateien",
      "… und {{n}} weitere": "… und {{n}} weitere",
      "Commit {{hash}}": "Commit {{hash}}",
      "Commit: unbekannt": "Commit: unbekannt",
      "Pull Request: unbekannt": "Pull Request: unbekannt",
      "Pull Request: nicht konfiguriert (lokaler Merge)": "Pull Request: nicht konfiguriert (lokaler Merge)",
      "Pull Request öffnen": "Pull Request öffnen",
      "Nachweis: {{command}}": "Nachweis: {{command}}",
      "Nachweis vorhanden": "Nachweis vorhanden",
      "Nachweis vorhanden – Kriterien nicht einzeln geprüft": "Nachweis vorhanden – Kriterien nicht einzeln geprüft",
      "Nachgewiesen": "Nachgewiesen",
      "Nicht einzeln geprüft": "Nicht einzeln geprüft",
      "Offen": "Offen",
      "nicht belegt": "nicht belegt",
      "blockiert – nicht erledigt": "blockiert – nicht erledigt",
      "offen": "offen",
      "Automatische Auswertung der Ticket-Checkboxen; keine Einzelprüfung je Kriterium.": "Automatische Auswertung der Ticket-Checkboxen; keine Einzelprüfung je Kriterium.",
      "Grenzen: Angaben stammen aus dem Ticket.": "Grenzen: Angaben stammen aus dem Ticket.",
      "Grenzen: Angaben stammen aus dem Arbeitsordner.": "Grenzen: Angaben stammen aus dem Arbeitsordner.",
      "Grenzen: Angaben stammen aus einem Commit.": "Grenzen: Angaben stammen aus einem Commit.",
      "Grenzen: Keine Quelle belegbar.": "Grenzen: Keine Quelle belegbar.",
      "{{amount}} je {{unit}} Tokens": "{{amount}} je {{unit}} Tokens",
      "Preis unbekannt – in den Auswertungen hinterlegen.": "Preis unbekannt – in den Auswertungen hinterlegen.",
      "Noch keine Zusammenfassung übernommen.": "Noch keine Zusammenfassung übernommen.",
      "Zusammenfassung entwerfen": "Zusammenfassung entwerfen",
      "Übernehmen": "Übernehmen",
      "Verwerfen": "Verwerfen",
      "Entwurf wird erstellt …": "Entwurf wird erstellt …",
      "Der Entwurf wird erstellt.": "Der Entwurf wird erstellt.",
      "Entwurf übernommen": "Entwurf übernommen",
      "Entwurf verworfen": "Entwurf verworfen",
      "Abnahme": "Abnahme",
      "Startbefehl": "Startbefehl",
      "Testbefehl": "Testbefehl",
      "Vorschau": "Vorschau"
    }
  });
window.VIBE_I18N = api;
window.I18N = api;
applyLang(api.current());
