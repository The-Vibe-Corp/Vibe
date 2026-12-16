"""Versionierter Modellkatalog für vibe (V-011, nur Standardbibliothek).

Der Katalog ``models.json`` trennt belegte Fakten von Einschätzungen. Jede
nicht triviale Angabe trägt Quelle und Datum; unbekannte Werte sind erlaubt und
werden ausdrücklich als ``unbekannt`` geführt. Preise nennen Währung, Einheit,
Gültigkeitsdatum, Quelle und getrennte Tarife. Unbestätigte Modell-IDs und
veraltete Preise werden gemeldet, nicht stillschweigend übernommen.

Der alte Katalog (Schema 1, ``{"models": [...]}``) bleibt lesbar. Er wird als
Altbestand markiert: alle Angaben erhalten Quelle und Datum des Altkatalogs,
Altpreise ohne Gültigkeitsdatum werden zu ``unbekannt``.

Der Import dieses Moduls liest keine Dateien und startet keine Prozesse.
"""

import datetime
import importlib
import json
import os
import re
import threading
import time
import urllib.request
from datetime import date

SCHEMA_VERSION = 2
MAX_PREIS_ALTER_TAGE = 90
MODELS_DEV_URL = "https://models.dev/api.json"
MODELS_DEV_MAX_BYTES = 32 * 1024 * 1024
# models.dev antwortet ohne User-Agent mit HTTP 403; der Standardpfad sendet
# deshalb immer diesen Header. Der Wert wird statisch gehalten, damit der
# Modulimport weiterhin keine Dateien liest.
MODELS_DEV_USER_AGENT = "vibe/1.0 (+https://github.com/The-Vibe-Corp/Vibe)"

PREIS_STATUS = ("kostenlos", "bekannt", "unbekannt")
ID_STATUS = ("bestaetigt", "entfernt")
FAKTEN_ARTEN = ("fakt", "messung", "altbestand")
EINSCHAETZUNG_ARTEN = ("einschaetzung", "nutzerbericht", "messung", "altbestand")
ALLE_ARTEN = tuple(sorted(set(FAKTEN_ARTEN) | set(EINSCHAETZUNG_ARTEN)))

_UNBEKANNT = {
    "",
    "unbekannt",
    "unklar",
    "keine daten",
    "keine angabe",
    "keine angaben",
    "kein wert",
    "n/a",
    "unbekannt (altbestand)",
}
_DATUM_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WAEHRUNG_RE = re.compile(r"^[A-Z]{3}$")


def _text(value):
    return "" if value is None else str(value).strip()


def is_unknown(value):
    """Unbekannt ist ein zulässiger Wert, keine fehlende Angabe."""
    if value is None:
        return True
    return _text(value).lower() in _UNBEKANNT


def parse_date(value):
    """Liest ein ISO-Datum (JJJJ-MM-TT) oder lässt unbekannt (None) stehen."""
    text = _text(value)
    if not _DATUM_RE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def assertion_text(node):
    """Sichtbarer Wert einer Angabe; ``unbekannt`` bleibt ``unbekannt``."""
    if not isinstance(node, dict):
        return "unbekannt"
    value = node.get("wert", node.get("text"))
    return "unbekannt" if is_unknown(value) else _text(value)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "?"
    return f"{value:.2f}".replace(".", ",")


def price_text(price):
    """Preisangabe mit Währung, Einheit und getrennten Tarifen.

    ``unbekannt`` wird nicht durch ``0`` ersetzt. Eine andere Währung wird
    unverändert genannt, damit keine falsche Euro-Angabe entsteht.
    """
    if not isinstance(price, dict):
        return "unbekannt"
    status = _text(price.get("status"))
    if status == "unbekannt":
        return "unbekannt"
    waehrung = _text(price.get("waehrung")) or "?"
    einheit = _text(price.get("einheit")) or "?"
    tarife = price.get("tarife") if isinstance(price.get("tarife"), dict) else {}
    eingabe = _number(tarife.get("eingabe"))
    ausgabe = _number(tarife.get("ausgabe"))
    if status == "kostenlos":
        return f"kostenlos (Eingabe {eingabe} / Ausgabe {ausgabe} {waehrung} je {einheit})"
    return f"{eingabe} / {ausgabe} {waehrung} je {einheit}"


def is_free(entry):
    """Kostenloses Modell laut Katalog; alles andere ist nicht automatisch frei."""
    price = entry.get("preis") if isinstance(entry, dict) else None
    return isinstance(price, dict) and _text(price.get("status")) == "kostenlos"


def _add(findings, code, pfad, text):
    findings.append({"code": code, "pfad": pfad, "text": text})


def _check_assertion(node, pfad, allowed_arts, findings):
    """Prüft eine einzelne Angabe; unbekannte Werte brauchen keine Quelle."""
    if not isinstance(node, dict):
        _add(findings, "angabe_ungueltig", pfad, "Angabe ist kein Objekt.")
        return
    value = node.get("wert", node.get("text"))
    if is_unknown(value):
        return
    art = _text(node.get("art"))
    if not art:
        _add(
            findings,
            "art_fehlt",
            pfad,
            "Art der Angabe fehlt (fakt, messung, nutzerbericht, einschaetzung, altbestand).",
        )
    elif art not in ALLE_ARTEN:
        _add(findings, "art_ungueltig", pfad, f"Unbekannte Art '{art}'.")
    elif art not in allowed_arts:
        _add(findings, "art_falsch", pfad, f"Art '{art}' gehört nicht in diesen Abschnitt.")
    if not _text(node.get("quelle")):
        _add(findings, "quelle_fehlt", pfad, "Quelle fehlt.")
    datum = _text(node.get("datum"))
    if not datum:
        _add(findings, "datum_fehlt", pfad, "Datum fehlt.")
    elif parse_date(datum) is None:
        _add(findings, "datum_ungueltig", pfad, f"Datum '{datum}' ist kein ISO-Datum (JJJJ-MM-TT).")


def _check_tarif(tarif, pfad, findings):
    if not isinstance(tarif, dict):
        _add(findings, "tarif_ungueltig", pfad, "Tarif ist kein Objekt.")
        return
    for key in ("eingabe", "ausgabe"):
        value = tarif.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            _add(
                findings,
                "tarif_ungueltig",
                pfad + "." + key,
                f"Tarif '{key}' muss eine nichtnegative Zahl sein.",
            )
    for key in ("cache_lesen", "cache_schreiben"):
        cache = tarif.get(key)
        if cache is not None and (
            isinstance(cache, bool) or not isinstance(cache, (int, float)) or cache < 0
        ):
            _add(
                findings,
                "tarif_ungueltig",
                pfad + "." + key,
                f"Cachetarif '{key}' muss eine nichtnegative Zahl sein.",
            )


def _check_price(price, pfad, heute, findings):
    if not isinstance(price, dict):
        _add(findings, "preis_ungueltig", pfad, "Preis ist kein Objekt.")
        return
    status = _text(price.get("status"))
    if status not in PREIS_STATUS:
        _add(
            findings,
            "preis_status_ungueltig",
            pfad,
            "Preisstatus muss kostenlos, bekannt oder unbekannt sein.",
        )
        return
    if status == "unbekannt":
        if not _text(price.get("grund")):
            _add(findings, "preis_grund_fehlt", pfad, "Unbekannter Preis braucht einen Grund.")
        return
    if not _WAEHRUNG_RE.match(_text(price.get("waehrung"))):
        _add(
            findings,
            "waehrung_fehlt",
            pfad,
            "Währung fehlt oder ist kein ISO-4217-Kürzel (z. B. USD, EUR).",
        )
    if not _text(price.get("einheit")):
        _add(findings, "einheit_fehlt", pfad, "Tarifeinheit fehlt (z. B. 1 Mio. Tokens).")
    quelle = _text(price.get("quelle"))
    stand = _text(price.get("stand"))
    if not quelle or not stand:
        _add(findings, "preis_beleg_fehlt", pfad, "Preis braucht Quelle und Gültigkeitsdatum.")
    else:
        datum = parse_date(stand)
        if datum is None:
            _add(
                findings,
                "preis_datum_ungueltig",
                pfad,
                f"Gültigkeitsdatum '{stand}' ist kein ISO-Datum.",
            )
        elif (heute - datum).days > MAX_PREIS_ALTER_TAGE:
            _add(
                findings,
                "preis_veraltet",
                pfad,
                f"Preis vom {stand} ist älter als {MAX_PREIS_ALTER_TAGE} Tage.",
            )
    tarife = price.get("tarife")
    if not isinstance(tarife, dict):
        tarife = {}
    if status in ("bekannt", "kostenlos"):
        _check_tarif(tarife, pfad + ".tarife", findings)
    for index, staffel in enumerate(tarife.get("staffeln") or []):
        staffel_pfad = f"{pfad}.tarife.staffeln[{index}]"
        if not isinstance(staffel, dict):
            _add(findings, "tarif_ungueltig", staffel_pfad, "Staffel ist kein Objekt.")
            continue
        ab = staffel.get("ab_kontext")
        if isinstance(ab, bool) or not isinstance(ab, int) or ab <= 0:
            _add(
                findings,
                "tarif_ungueltig",
                staffel_pfad,
                "Staffel braucht eine positive Kontextgröße 'ab_kontext'.",
            )
        _check_tarif(staffel, staffel_pfad, findings)


def _check_model(model, index, heute, findings, seen):
    pfad = f"modelle[{index}]"
    if not isinstance(model, dict):
        _add(findings, "modell_ungueltig", pfad, "Modelleintrag ist kein Objekt.")
        return
    model_id = _text(model.get("id"))
    if not model_id:
        _add(findings, "id_fehlt", pfad, "Modell-ID fehlt.")
    elif model_id in seen:
        _add(findings, "doppelte_id", pfad, f"Modell-ID '{model_id}' kommt mehrfach vor.")
    seen.add(model_id)

    status = _text(model.get("id_status"))
    if status not in ID_STATUS:
        _add(
            findings,
            "unbestaetigte_id",
            pfad,
            f"Modell-ID '{model_id}' ist nicht bestätigt (id_status={status or 'leer'}).",
        )
    if status == "entfernt":
        if not _text(model.get("entfernt_quelle")) or parse_date(model.get("entfernt_am")) is None:
            _add(
                findings,
                "entfernt_beleg_fehlt",
                pfad,
                "Entferntes Modell braucht 'entfernt_quelle' und 'entfernt_am'.",
            )
    else:
        beleg = model.get("id_beleg")
        if (
            not isinstance(beleg, dict)
            or not _text(beleg.get("quelle"))
            or parse_date(beleg.get("datum")) is None
        ):
            _add(findings, "id_beleg_fehlt", pfad, "Modell-ID braucht Quelle und Datum (id_beleg).")

    fakten = model.get("fakten")
    if not isinstance(fakten, dict):
        _add(findings, "fakten_fehlt", pfad, "Abschnitt 'fakten' fehlt.")
    else:
        for key, node in fakten.items():
            _check_assertion(node, f"{pfad}.fakten.{key}", FAKTEN_ARTEN, findings)

    einschaetzungen = model.get("einschaetzungen")
    if not isinstance(einschaetzungen, dict):
        _add(findings, "einschaetzungen_fehlen", pfad, "Abschnitt 'einschaetzungen' fehlt.")
        einschaetzungen = {}
    for key, node in einschaetzungen.items():
        if key in ("staerken", "schwaechen"):
            if not isinstance(node, list):
                _add(
                    findings,
                    "angabe_ungueltig",
                    f"{pfad}.einschaetzungen.{key}",
                    "Stärken und Schwächen müssen Listen sein.",
                )
                continue
            for item_index, item in enumerate(node):
                _check_assertion(
                    item,
                    f"{pfad}.einschaetzungen.{key}[{item_index}]",
                    EINSCHAETZUNG_ARTEN,
                    findings,
                )
        else:
            _check_assertion(node, f"{pfad}.einschaetzungen.{key}", EINSCHAETZUNG_ARTEN, findings)

    _check_price(model.get("preis"), f"{pfad}.preis", heute, findings)


def validate(catalog, heute=None, aktuell=None):
    """Prüft einen Katalog und liefert eine Liste von Befunden (leer = gültig).

    ``aktuell`` ist die Modellliste aus ``opencode models``. Ist sie gesetzt,
    werden entfernte und unbekannte Modelle zusätzlich gemeldet.
    """
    heute = heute or date.today()
    findings = []
    if not isinstance(catalog, dict):
        _add(findings, "schema_ungueltig", "", "Katalog ist kein Objekt.")
        return findings
    if catalog.get("schema") == 1 or ("models" in catalog and "modelle" not in catalog):
        _add(
            findings,
            "altkatalog",
            "",
            "Altkatalog (Schema 1): Angaben sind nicht erneut geprüft und nur als Altbestand lesbar.",
        )
        return findings
    if catalog.get("schema") != SCHEMA_VERSION:
        _add(
            findings,
            "schema_ungueltig",
            "schema",
            f"Erwartet wird Schema {SCHEMA_VERSION}, gefunden: {catalog.get('schema')!r}.",
        )
    if parse_date(catalog.get("stand")) is None:
        _add(
            findings,
            "katalog_stand_fehlt",
            "stand",
            "Katalog braucht ein Stand-Datum (JJJJ-MM-TT).",
        )
    models = catalog.get("modelle")
    if not isinstance(models, list) or not models:
        _add(findings, "keine_modelle", "modelle", "Katalog enthält keine Modelle.")
        models = []
    seen = set()
    for index, model in enumerate(models):
        _check_model(model, index, heute, findings, seen)

    uebernommen = catalog.get("nicht_uebernommen")
    if uebernommen is not None:
        if not isinstance(uebernommen, list):
            _add(
                findings,
                "nicht_uebernommen_ungueltig",
                "nicht_uebernommen",
                "'nicht_uebernommen' muss eine Liste sein.",
            )
        else:
            for index, item in enumerate(uebernommen):
                pfad = f"nicht_uebernommen[{index}]"
                if not isinstance(item, dict) or not _text(item.get("id")):
                    _add(
                        findings,
                        "nicht_uebernommen_ungueltig",
                        pfad,
                        "Eintrag braucht eine Modell-ID.",
                    )
                    continue
                if not _text(item.get("grund")):
                    _add(
                        findings,
                        "nicht_uebernommen_beleg_fehlt",
                        pfad,
                        "Eintrag braucht einen Grund.",
                    )
                if not _text(item.get("quelle")) or parse_date(item.get("datum")) is None:
                    _add(
                        findings,
                        "nicht_uebernommen_beleg_fehlt",
                        pfad,
                        "Eintrag braucht Quelle und Datum.",
                    )

    if aktuell is not None:
        current = {_text(item) for item in aktuell}
        catalog_ids = {_text(model.get("id")) for model in models if isinstance(model, dict)}
        for index, model in enumerate(models):
            if not isinstance(model, dict):
                continue
            model_id = _text(model.get("id"))
            if model_id and model_id not in current and _text(model.get("id_status")) != "entfernt":
                _add(
                    findings,
                    "modell_entfernt",
                    f"modelle[{index}]",
                    f"'{model_id}' steht nicht in 'opencode models' (entfernt oder Anbieter nicht verbunden).",
                )
        for model_id in sorted(current - catalog_ids):
            _add(
                findings,
                "modell_unbekannt",
                "opencode models",
                f"'{model_id}' ist verbunden, hat aber keinen Katalogeintrag (keine Einschätzung).",
            )
    return findings


def compare(catalog_view, aktuell):
    """Abgleich einer Sicht mit der tatsächlich verfügbaren Modellliste.

    Liefert nur ergänzende Befunde; die Katalogprüfung selbst bleibt in
    :func:`validate`.
    """
    current = {_text(item) for item in (aktuell or [])}
    models = catalog_view.get("models") or []
    known = {_text(model.get("id")) for model in models}
    findings = []
    for index, model in enumerate(models):
        model_id = _text(model.get("id"))
        if model_id and model_id not in current and _text(model.get("id_status")) != "entfernt":
            _add(
                findings,
                "modell_entfernt",
                f"modelle[{index}]",
                f"'{model_id}' steht nicht in 'opencode models' (entfernt oder Anbieter nicht verbunden).",
            )
    for model_id in sorted(current - known):
        _add(
            findings,
            "modell_unbekannt",
            "opencode models",
            f"'{model_id}' ist verbunden, hat aber keinen Katalogeintrag (keine Einschätzung).",
        )
    return findings


def _normalized_price(price):
    if not isinstance(price, dict):
        return {"status": "unbekannt", "text": "unbekannt", "grund": "kein Preis im Katalog"}
    result = dict(price)
    result["status"] = _text(result.get("status")) or "unbekannt"
    result["text"] = price_text(result)
    return result


def _legacy_assertion(value, stand, art="altbestand"):
    if is_unknown(value):
        return {"wert": "unbekannt"}
    return {"wert": _text(value), "art": art, "quelle": "Altkatalog (Schema 1)", "datum": stand}


def _legacy_entry(model, stand):
    if not isinstance(model, dict):
        return {
            "id": "",
            "name": "",
            "anbieter": "",
            "id_status": "unbestaetigt",
            "preis": _normalized_price({"status": "unbekannt", "grund": "Modelleintrag unlesbar"}),
            "fakten": {},
            "einschaetzungen": {},
            "staerken": [],
            "schwaechen": [],
        }
    rohpreis = _text(model.get("preis"))
    if rohpreis.lower() == "kostenlos":
        price = {
            "status": "kostenlos",
            "text": "kostenlos",
            "quelle": "Altkatalog (Schema 1)",
            "stand": stand,
            "grund": "",
        }
    else:
        price = {
            "status": "unbekannt",
            "text": "unbekannt",
            "grund": "Altpreis ohne Gültigkeitsdatum nicht übernommen",
        }
    fakten = {
        "kontext": _legacy_assertion(model.get("ctx"), stand),
        "bild": _legacy_assertion(model.get("vision"), stand),
        "daten": _legacy_assertion(model.get("daten_text") or model.get("daten"), stand),
    }
    einschaetzungen = {
        "tempo": _legacy_assertion(model.get("tempo"), stand),
        "aufwand": _legacy_assertion(model.get("aufwand"), stand),
        "coder": _legacy_assertion(model.get("coder"), stand),
        "reviewer": _legacy_assertion(model.get("reviewer"), stand),
    }
    staerken = [
        {
            "text": _text(item),
            "art": "altbestand",
            "quelle": "Altkatalog (Schema 1)",
            "datum": stand,
        }
        for item in (model.get("staerken") or [])
        if not is_unknown(item)
    ]
    schwaechen = [
        {
            "text": _text(item),
            "art": "altbestand",
            "quelle": "Altkatalog (Schema 1)",
            "datum": stand,
        }
        for item in (model.get("schwaechen") or [])
        if not is_unknown(item)
    ]
    return {
        "id": _text(model.get("id")),
        "name": _text(model.get("name")) or _text(model.get("id")),
        "anbieter": _text(model.get("lab")),
        "id_status": "unbestaetigt",
        "id_beleg": {},
        "preis": _normalized_price(price),
        "fakten": fakten,
        "einschaetzungen": einschaetzungen,
        "staerken": staerken,
        "schwaechen": schwaechen,
    }


def view(catalog, heute=None, aktuell=None):
    """Normalisierte Sicht für CLI und Dashboard.

    Die Sicht enthält zusätzlich ``findings``; sie ersetzt keine Prüfung und
    keine Quelle. ``legacy`` markiert den alten, ungeprüften Altbestand.
    ``aktuell`` ist optional die Modellliste aus ``opencode models``.
    """
    findings = validate(catalog, heute=heute, aktuell=aktuell)
    legacy = isinstance(catalog, dict) and (
        catalog.get("schema") == 1 or ("models" in catalog and "modelle" not in catalog)
    )
    base = {
        "schema": 1 if legacy else (catalog.get("schema") if isinstance(catalog, dict) else 0),
        "version": _text(catalog.get("version")) if isinstance(catalog, dict) else "",
        "stand": _text(catalog.get("stand")) if isinstance(catalog, dict) else "",
        "waehrung": _text(catalog.get("waehrung")) if isinstance(catalog, dict) else "",
        "einheit": _text(catalog.get("einheit")) if isinstance(catalog, dict) else "",
        "hinweis": _text(catalog.get("hinweis")) if isinstance(catalog, dict) else "",
        "findings": findings,
        "legacy": legacy,
        "quellen": list(catalog.get("quellen") or []) if isinstance(catalog, dict) else [],
        "nicht_uebernommen": [],
        "models": [],
    }
    if not isinstance(catalog, dict):
        return base
    if legacy:
        base["models"] = [
            _legacy_entry(model, base["stand"]) for model in (catalog.get("models") or [])
        ]
        return base

    for model in catalog.get("modelle") or []:
        if not isinstance(model, dict):
            continue
        einschaetzungen = model.get("einschaetzungen")
        if not isinstance(einschaetzungen, dict):
            einschaetzungen = {}
        base["models"].append(
            {
                "id": _text(model.get("id")),
                "name": _text(model.get("name")) or _text(model.get("id")),
                "anbieter": _text(model.get("anbieter")),
                "id_status": _text(model.get("id_status")),
                "id_beleg": (
                    model.get("id_beleg") if isinstance(model.get("id_beleg"), dict) else {}
                ),
                "entfernt_am": _text(model.get("entfernt_am")),
                "entfernt_quelle": _text(model.get("entfernt_quelle")),
                "preis": _normalized_price(model.get("preis")),
                "fakten": dict(
                    model.get("fakten") if isinstance(model.get("fakten"), dict) else {}
                ),
                "einschaetzungen": {
                    key: value
                    for key, value in einschaetzungen.items()
                    if key not in ("staerken", "schwaechen")
                },
                "staerken": list(einschaetzungen.get("staerken") or []),
                "schwaechen": list(einschaetzungen.get("schwaechen") or []),
            }
        )
    uebernommen = catalog.get("nicht_uebernommen")
    base["nicht_uebernommen"] = list(uebernommen) if isinstance(uebernommen, list) else []
    return base


def enrich(models, live_ids, heute=None):
    """Reichert die Details tatsächlich verfügbarer Modelle an.

    ``models`` ist die normalisierte Katalogliste aus :func:`view`.
    ``live_ids`` ist die Modellliste des aktiven Harness. Für jede Live-ID
    entsteht ein Eintrag mit den sichtbaren Feldern der Modellliste. Fehlende,
    unvollständige oder veraltete Angaben werden nicht ersetzt, sondern über
    ``hinweis`` erklärt und in ``info_unvollstaendig`` geführt.
    """
    heute = heute or date.today()
    catalogue = {}
    for model in models or []:
        if isinstance(model, dict) and _text(model.get("id")):
            catalogue[_text(model.get("id"))] = model
    info = {}
    incomplete = []
    for model_id in [str(item) for item in (live_ids or [])]:
        detail = _enriched_entry(model_id, catalogue.get(model_id), heute)
        info[model_id] = detail["info"]
        if detail["unvollstaendig"]:
            incomplete.append(model_id)
    return {"info": info, "info_unvollstaendig": incomplete}


def _enriched_entry(model_id, model, heute):
    """Detailansicht eines Modells samt erklärendem Hinweis."""
    if not isinstance(model, dict):
        return {
            "info": {
                "id": model_id,
                "anbieter": "",
                "preis": {
                    "status": "unbekannt",
                    "text": "unbekannt",
                    "quelle": "",
                    "grund": "kein Katalogeintrag",
                },
                "status": "unbekannt",
                "fakten": {},
                "einschaetzungen": {},
                "hinweis": (
                    "Kein Katalogeintrag für '"
                    + model_id
                    + "'; Anbieter, Preis und Details sind unbekannt."
                ),
            },
            "unvollstaendig": True,
        }

    anbieter = _text(model.get("anbieter"))
    if is_unknown(anbieter):
        anbieter = ""
    price = dict(model.get("preis") if isinstance(model.get("preis"), dict) else {})
    price_status = _text(price.get("status")) or "unbekannt"
    price_value = _text(price.get("text")) or price_text(price)
    price_quelle = _text(price.get("quelle"))
    fakten = model.get("fakten") if isinstance(model.get("fakten"), dict) else {}
    einschaetzungen = (
        model.get("einschaetzungen") if isinstance(model.get("einschaetzungen"), dict) else {}
    )
    status = _text(model.get("id_status")) or "unbekannt"

    reasons = []
    if not anbieter:
        reasons.append("Anbieter ist unbekannt")
    if price_status == "unbekannt" or is_unknown(price_value):
        grund = _text(price.get("grund"))
        reasons.append("Preis unbekannt" + (": " + grund if grund else ""))
    else:
        stand = _text(price.get("stand"))
        datum = parse_date(stand)
        if datum is None:
            reasons.append("Preisstand fehlt oder ist kein ISO-Datum")
        elif (heute - datum).days > MAX_PREIS_ALTER_TAGE:
            reasons.append(
                "Preis vom "
                + stand
                + " ist veraltet (älter als "
                + str(MAX_PREIS_ALTER_TAGE)
                + " Tage)"
            )
    if not fakten:
        reasons.append("keine Fakten im Katalogeintrag")

    price["status"] = price_status
    price["text"] = price_value if price_value else "unbekannt"
    price["quelle"] = price_quelle
    return {
        "info": {
            # Angereicherte Katalogfelder für die Detailansicht (etwa Name,
            # id_status und id_beleg) in dieser Ansicht.
            "id": model_id,
            "name": _text(model.get("name")) or model_id,
            "anbieter": anbieter,
            "id_status": status,
            "id_beleg": (
                dict(model.get("id_beleg")) if isinstance(model.get("id_beleg"), dict) else {}
            ),
            "entfernt_am": _text(model.get("entfernt_am")),
            "entfernt_quelle": _text(model.get("entfernt_quelle")),
            "preis": price,
            "status": status,
            "fakten": dict(fakten),
            "einschaetzungen": dict(einschaetzungen),
            "staerken": list(model.get("staerken") or []),
            "schwaechen": list(model.get("schwaechen") or []),
            "hinweis": "; ".join(reasons),
        },
        "unvollstaendig": bool(reasons),
    }


def load_models_dev(url=None, timeout=10, fetcher=None):
    """Lädt den models.dev-Katalog als Anbieterobjekt.

    Die Funktion greift nur auf die Standardbibliothek zurück, wirft keine
    Ausnahme und cached nichts. ``url`` hat Vorrang vor
    ``VIBE_MODELS_DEV_URL`` und dem Standardendpunkt. ``fetcher(url, timeout)``
    wird für Tests und Offline-Läufe unterstützt; ``file://``-URLs liest
    ``urllib`` ohne Netzwerk.
    """
    target = url or os.environ.get("VIBE_MODELS_DEV_URL") or MODELS_DEV_URL
    try:
        if fetcher is not None:
            payload = fetcher(target, timeout)
        else:
            request = urllib.request.Request(target, headers={"User-Agent": MODELS_DEV_USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read(MODELS_DEV_MAX_BYTES + 1)
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        if len(payload) > MODELS_DEV_MAX_BYTES:
            return {"ok": False, "providers": {}, "error": "models.dev: Antwort ist zu groß"}
        data = json.loads(payload.decode("utf-8"))
    except Exception as error:  # pylint: disable=broad-exception-caught
        detail = str(error) or type(error).__name__
        return {"ok": False, "providers": {}, "error": "models.dev: " + detail}
    if not isinstance(data, dict):
        return {
            "ok": False,
            "providers": {},
            "error": "models.dev: Antwort ist kein Anbieterobjekt",
        }
    providers = {}
    for provider_id, provider in data.items():
        if not isinstance(provider, dict) or not isinstance(provider.get("models"), dict):
            return {
                "ok": False,
                "providers": {},
                "error": ("models.dev: Anbieter '" + str(provider_id) + "' hat kein Modellobjekt"),
            }
        providers[str(provider_id)] = provider
    return {"ok": True, "providers": providers, "error": ""}


def _token_text(value):
    """Formatiert eine Tokenzahl für die Detailansicht; sonst leer."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return f"{int(value):,}".replace(",", ".") + " Token"


def _models_dev_fact(value, heute):
    return {"wert": value, "art": "fakt", "quelle": "models.dev", "datum": heute}


def _models_dev_price(model, heute):
    cost = model.get("cost") if isinstance(model.get("cost"), dict) else {}
    tarife = {"eingabe": cost.get("input"), "ausgabe": cost.get("output")}
    known = [
        value
        for value in tarife.values()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not known:
        status = "unbekannt"
    elif all(value == 0 for value in known):
        status = "kostenlos"
    else:
        status = "bekannt"
    price = {
        "status": status,
        "waehrung": "USD",
        "einheit": "1 Mio. Tokens",
        "tarife": tarife,
        "quelle": "models.dev",
        "stand": heute,
    }
    price["text"] = price_text(price) if status != "unbekannt" else "unbekannt"
    return price


def _models_dev_detail(provider_id, model_key, model, heute):
    """Detailfelder eines models.dev-Modells; fehlende Werte bleiben leer."""
    limit = model.get("limit") if isinstance(model.get("limit"), dict) else {}
    modalities = model.get("modalities") if isinstance(model.get("modalities"), dict) else {}
    inputs = modalities.get("input")
    bild = isinstance(inputs, list) and "image" in [str(value).lower() for value in inputs]
    detail = {
        "name": _text(model.get("name")) or model_key,
        "anbieter": provider_id,
        "kontext": _token_text(limit.get("context")),
        "max_output": _token_text(limit.get("output")),
        "bild": bool(bild),
        "veroeffentlicht": _text(model.get("release_date")),
        "aktualisiert": _text(model.get("last_updated")),
        "preis": _models_dev_price(model, heute),
        "status": _text(model.get("status")) or "bekannt",
        "fakten": {},
        "quelldaten": {"name": "models.dev", "datum": heute},
    }
    fakten = {}
    if detail["kontext"]:
        fakten["kontext"] = _models_dev_fact(detail["kontext"], heute)
    if detail["max_output"]:
        fakten["max_output"] = _models_dev_fact(detail["max_output"], heute)
    if "input" in modalities:
        fakten["bild"] = _models_dev_fact("ja" if bild else "nein", heute)
    if detail["veroeffentlicht"]:
        fakten["veroeffentlicht"] = _models_dev_fact(detail["veroeffentlicht"], heute)
    if detail["aktualisiert"]:
        fakten["aktualisiert"] = _models_dev_fact(detail["aktualisiert"], heute)
    detail["fakten"] = fakten
    return detail


def match_models_dev(providers, live_ids):
    """Ordnet Harness-Modell-IDs den models.dev-Details zu.

    Zuerst zählt der exakte Anbieter aus ``anbieter/modell``; fehlt er, wird
    ein eindeutiger Anbieter mit derselben Modell-ID verwendet. Nicht
    zuordenbare IDs landen in ``unmatched``.
    """
    heute = date.today().isoformat()
    details = {}
    unmatched = []
    for raw in live_ids or []:
        model_id = str(raw)
        provider_id = None
        model_key = model_id
        if "/" in model_id:
            provider_id, model_key = model_id.split("/", 1)
        model = None
        owner = None
        if provider_id is not None:
            provider = providers.get(provider_id)
            if isinstance(provider, dict):
                models = provider.get("models")
                if isinstance(models, dict) and model_key in models:
                    model = models[model_key]
                    owner = provider_id
        if model is None:
            candidates = []
            for candidate_id, candidate in (providers or {}).items():
                if not isinstance(candidate, dict):
                    continue
                models = candidate.get("models")
                if isinstance(models, dict) and model_key in models:
                    candidates.append((candidate_id, models[model_key]))
            if len(candidates) == 1:
                owner, model = candidates[0]
        if not isinstance(model, dict):
            unmatched.append(model_id)
            continue
        details[model_id] = _models_dev_detail(owner, model_key, model, heute)
    return {"details": details, "unmatched": unmatched}


def _empty(hinweis, code=None):
    findings = []
    if code:
        _add(findings, code, "", hinweis)
    return {
        "schema": 0,
        "version": "",
        "stand": "",
        "waehrung": "",
        "einheit": "",
        "hinweis": hinweis,
        "findings": findings,
        "legacy": False,
        "quellen": [],
        "nicht_uebernommen": [],
        "models": [],
    }


def load(path, aktuell=None):
    """Liest einen Katalog; ein fehlender oder defekter Katalog ist kein Absturz."""
    try:
        with open(path, encoding="utf-8") as handle:
            catalog = json.load(handle)
    except FileNotFoundError:
        return _empty("Kein Modellkatalog gefunden: " + str(path))
    except OSError as error:
        return _empty("Modellkatalog nicht lesbar: " + str(error), "katalog_ungueltig")
    except ValueError as error:
        return _empty("Modellkatalog ist kein gültiges JSON: " + str(error), "katalog_ungueltig")
    return view(catalog, aktuell=aktuell)


def _models_cache():
    """Gelesener Modell-Cache oder ``None`` (fehlend/unlesbar)."""
    from vibe import vibe_paths, vibe_storage  # pylint: disable=import-outside-toplevel

    paths = vibe_paths.current()
    snapshot = vibe_storage.read_snapshot(paths.models_cache_file)
    if not snapshot.exists:
        return None
    try:
        data = json.loads(snapshot.text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return None
    info = data.get("info")
    if not isinstance(info, dict):
        info = {}
    incomplete = data.get("info_unvollstaendig")
    if not isinstance(incomplete, list):
        incomplete = []
    providers = data.get("providers")
    if not isinstance(providers, list):
        providers = []
    return {
        "models": [str(model) for model in data["models"]],
        "providers": [str(provider) for provider in providers],
        "stand": str(data.get("stand") or ""),
        "info": info,
        "info_unvollstaendig": [str(model) for model in incomplete],
    }


def models_list():
    """Alle Modelle des aktiven Harness; ein vorhandener Cache hat Vorrang."""
    from vibe import vibe_harness, vibe_paths  # pylint: disable=import-outside-toplevel

    cached = _models_cache()
    if cached is not None:
        return list(cached["models"])
    return vibe_harness.list_models(state_dir=vibe_paths.current().state)["models"]


def models_state():
    """Modelle samt Cache-Stand, Details und Fehlermeldung des Live-Laufs."""
    from vibe import vibe_harness, vibe_paths  # pylint: disable=import-outside-toplevel

    cached = _models_cache()
    if cached is not None:
        return {
            "models": list(cached["models"]),
            "providers": list(cached["providers"]),
            "stand": cached["stand"],
            "error": "",
            "info": cached["info"],
            "info_unvollstaendig": list(cached["info_unvollstaendig"]),
        }
    try:
        result = vibe_harness.list_models(state_dir=vibe_paths.current().state)
    except vibe_harness.HarnessError as error:
        return {
            "models": [],
            "providers": [],
            "stand": "",
            "error": str(error),
            "info": {},
            "info_unvollstaendig": [],
        }
    live = [str(model) for model in (result.get("models") or [])]
    enriched = enrich(models_info().get("models") or [], live)
    return {
        "models": live,
        "providers": _model_providers(live, result.get("providers")),
        "stand": "",
        "error": str(result.get("error") or ""),
        "info": enriched["info"],
        "info_unvollstaendig": enriched["info_unvollstaendig"],
    }


def _model_providers(models, harness_providers=None):
    """Anbieter aus Harness-Antwort und Modell-ID-Präfixen, ohne Duplikate."""
    providers = []
    for value in harness_providers or []:
        name = str(value or "").strip()
        if name and name not in providers:
            providers.append(name)
    for model_id in models or []:
        if "/" not in model_id:
            continue
        name = model_id.split("/", 1)[0].strip()
        if name and name not in providers:
            providers.append(name)
    return providers


def _seed_previous_details(enriched, previous, live, details):
    """Übernimmt zuvor gespeicherte Details für Modelle ohne frische Daten.

    Nur aktuell verfügbare Modelle werden betrachtet; Angaben zu entfernten
    Modellen oder Anbietern wandern nicht in den neuen Cache. Die frische
    Katalog-Anreicherung füllt fehlende Felder, ohne die gespeicherten Werte zu
    überschreiben. Liefert die Liste der ergänzten Modell-IDs.
    """
    if not isinstance(previous, dict):
        return []
    prior_info = previous.get("info")
    if not isinstance(prior_info, dict):
        return []
    prior_incomplete = set(previous.get("info_unvollstaendig") or [])
    info = enriched.setdefault("info", {})
    incomplete = enriched.setdefault("info_unvollstaendig", [])
    seeded = []
    for model_id in live:
        if model_id in details:
            continue
        prior = prior_info.get(model_id)
        if not isinstance(prior, dict):
            continue
        base = dict(prior)
        fresh = info.get(model_id)
        if isinstance(fresh, dict):
            for key, value in fresh.items():
                if key == "fakten":
                    fakten = dict(value or {})
                    prior_fakten = base.get("fakten")
                    if isinstance(prior_fakten, dict):
                        fakten.update(prior_fakten)
                    base["fakten"] = fakten
                elif key == "preis":
                    status = (value or {}).get("status") if isinstance(value, dict) else ""
                    if status in ("bekannt", "kostenlos") or not base.get("preis"):
                        base["preis"] = value
                elif key == "hinweis":
                    continue
                elif key not in base or base.get(key) in ("", None, [], {}):
                    base[key] = value
        info[model_id] = base
        seeded.append(model_id)
        if model_id in prior_incomplete and model_id not in incomplete:
            incomplete.append(model_id)
    return seeded


def _merge_model_details(enriched, details, live, seed_ids=()):
    """models.dev-Felder gewinnen; lokale Katalogdaten füllen Lücken."""
    info = dict(enriched.get("info") or {})
    incomplete = list(enriched.get("info_unvollstaendig") or [])
    seeded = set(seed_ids or ())
    for model_id in live:
        detail = details.get(model_id)
        if not isinstance(detail, dict) and model_id not in seeded:
            continue
        base = dict(info.get(model_id) or {})
        for key, value in (detail or {}).items():
            if key == "fakten":
                fakten = dict(base.get("fakten") or {})
                fakten.update(value or {})
                base["fakten"] = fakten
            elif key == "quelldaten":
                base["quelldaten"] = dict(value)
            elif key == "preis":
                status = (value or {}).get("status") if isinstance(value, dict) else ""
                if status in ("bekannt", "kostenlos") or not base.get("preis"):
                    base["preis"] = value
            elif key == "bild":
                base["bild"] = bool(value)
            elif value not in ("", None):
                base[key] = value
        price = base.get("preis") if isinstance(base.get("preis"), dict) else {}
        complete = (
            bool(base.get("name"))
            and bool(base.get("anbieter"))
            and price.get("status") in ("bekannt", "kostenlos")
        )
        if complete:
            base["hinweis"] = ""
            if model_id in incomplete:
                incomplete.remove(model_id)
        elif not base.get("hinweis"):
            base["hinweis"] = "Angaben zu diesem Modell sind unvollständig."
        info[model_id] = base
    return info, incomplete


def _models_refresh_message(persisted, models, providers, incomplete, errors, stand):
    """Deutschsprachige Zusammenfassung des Refresh-Ergebnisses."""
    if persisted:
        text = (
            "Modelle aktualisiert: "
            + str(len(models))
            + " Modelle von "
            + str(len(providers))
            + " Anbietern (Stand "
            + stand
            + ")."
        )
        if incomplete:
            text += (
                " "
                + str(len(incomplete))
                + " der "
                + str(len(models))
                + " Modelle haben unvollständige Daten."
            )
        elif models:
            text += " Alle " + str(len(models)) + " Modelle haben vollständige Daten."
        if errors:
            text += " Nicht alle Quellen waren erreichbar: " + " | ".join(errors)
        return text
    text = "Modellaktualisierung fehlgeschlagen."
    if models:
        text += " " + str(len(models)) + " Modelle wurden geladen, aber nicht gespeichert."
    if errors:
        text += " Fehler: " + " | ".join(errors)
    else:
        text += " Keine Modelle vom Harness erhalten."
    return text


def _sync_selected_key(state_dir):
    """Synchronisiert die gewählte Tresor-Auswahl als opencode-Credential.

    ``vibe_keys`` wird erst zur Laufzeit geladen, damit der Modulimport frei
    von Dateizugriffen bleibt. Fehlende Module und Fehler aus dem Sync werden
    als ``(False, Grund)`` gemeldet statt geworfen, damit der Modell-Refresh
    brauchbare Harness-Daten behält.
    """
    try:
        vibe_keys = importlib.import_module("vibe.vibe_keys")
    except Exception as error:  # pylint: disable=broad-exception-caught
        return False, "Key-Sync-Modul nicht verfügbar: " + (str(error) or type(error).__name__)
    try:
        ok, message = vibe_keys.sync(state_dir, "opencode")
    except Exception as error:  # pylint: disable=broad-exception-caught
        return False, str(error) or type(error).__name__
    return bool(ok), str(message)


def models_refresh():
    """Holt alle Modelle und Anbieter live und schreibt den Cache neu.

    Ein erfolgreicher Lauf ersetzt die Daten vollständig. Zuvor gespeicherte
    Details bleiben nur für Modelle erhalten, für die models.dev diesmal keine
    frischen Angaben liefert. Fehler einzelner Quellen werden gesammelt;
    brauchbare Harness-Daten bleiben erhalten. Nur ein Lauf mit Modellen
    schreibt.
    """
    from vibe import vibe_harness, vibe_paths, vibe_storage  # pylint: disable=import-outside-toplevel

    paths = vibe_paths.current()
    previous = _models_cache()
    errors = []
    models = []
    harness_providers = []
    try:
        synced, sync_message = _sync_selected_key(paths.state)
    except Exception as error:  # pylint: disable=broad-exception-caught
        synced, sync_message = False, str(error) or type(error).__name__
    if not synced:
        errors.append("Key-Sync: " + sync_message)
    try:
        result = vibe_harness.list_models(state_dir=paths.state)
    except Exception as error:  # pylint: disable=broad-exception-caught
        result = None
        errors.append("Harness: " + (str(error) or type(error).__name__))
    if isinstance(result, dict):
        if result.get("ok"):
            models = [str(model) for model in (result.get("models") or [])]
            harness_providers = result.get("providers") or []
        else:
            errors.append(
                "Harness: " + str(result.get("error") or "Modelle konnten nicht geladen werden")
            )

    dev_providers = {}
    try:
        dev = load_models_dev()
    except Exception as error:  # pylint: disable=broad-exception-caught
        dev = None
        errors.append("models.dev: " + (str(error) or type(error).__name__))
    if isinstance(dev, dict):
        if dev.get("ok"):
            dev_providers = dev.get("providers") or {}
        elif dev.get("error"):
            errors.append(str(dev.get("error")))
        else:
            errors.append("models.dev: Katalog konnte nicht geladen werden")

    providers = _model_providers(models, harness_providers)
    stand = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if not models:
        if not errors:
            errors.append("Harness: Keine Modelle erhalten")
        return {
            "ok": False,
            "errors": errors,
            "models": [],
            "providers": providers,
            "stand": stand,
            "persisted": False,
            "partial": bool(errors),
            "message": _models_refresh_message(False, [], providers, [], errors, stand),
        }

    matched = match_models_dev(dev_providers, models)
    details = matched.get("details") or {}
    enriched = enrich(models_info().get("models") or [], models)
    seeded = _seed_previous_details(enriched, previous, models, details)
    info, incomplete = _merge_model_details(enriched, details, models, seeded)
    payload = {
        "stand": stand,
        "models": models,
        "providers": providers,
        "info": info,
        "info_unvollstaendig": incomplete,
    }
    persisted = False
    try:
        vibe_storage.write_text(paths.models_cache_file, json.dumps(payload, ensure_ascii=False))
        persisted = True
    except (OSError, vibe_storage.StorageError) as error:
        errors.append("Cache: " + str(error))
    return {
        "ok": persisted,
        "errors": errors,
        "models": models,
        "providers": providers,
        "stand": stand,
        "persisted": persisted,
        "partial": bool(errors),
        "message": _models_refresh_message(persisted, models, providers, incomplete, errors, stand),
    }


def _cache_age_seconds(cache, now=None):
    """Alter des Cache-Stands in Sekunden; ``None`` bei fehlendem Datum."""
    stand = str((cache or {}).get("stand") or "")
    try:
        moment = datetime.datetime.strptime(stand, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc
        )
    except (TypeError, ValueError):
        return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    return (now - moment).total_seconds()


def models_refresh_if_due(force=False, now=None, max_age_seconds=86400):
    """Aktualisiert nur bei fehlendem, unlesbarem oder zu altem Cache."""
    cache = _models_cache()
    age = _cache_age_seconds(cache, now)
    if not force and cache is not None and age is not None and age <= max_age_seconds:
        return {
            "ok": True,
            "message": "Modell-Cache ist aktuell.",
            "errors": [],
            "models": list(cache["models"]),
            "providers": list(cache["providers"]),
            "stand": cache["stand"],
            "persisted": False,
            "partial": False,
            "skipped": True,
        }
    result = dict(models_refresh())
    result["skipped"] = False
    return result


def models_start_refresh_scheduler(interval_seconds=86400, on_tick=None):
    """Startet den täglichen Modell-Refresh als Daemon und liefert das Stop-Event."""
    stop = threading.Event()

    def notify(result):
        if on_tick is None:
            return
        try:
            on_tick(result)
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    def run():
        try:
            notify(models_refresh())
        except Exception as error:  # pylint: disable=broad-exception-caught
            notify({"ok": False, "message": str(error), "errors": [str(error)]})
        while not stop.wait(interval_seconds):
            try:
                notify(models_refresh_if_due())
            except Exception as error:  # pylint: disable=broad-exception-caught
                notify({"ok": False, "message": str(error), "errors": [str(error)]})

    threading.Thread(target=run, daemon=True, name="vibe-models-refresh").start()
    return stop


def models_info():
    """Modellkatalog als normalisierte Sicht inklusive Prüfbefunden."""
    from vibe import vibe_paths  # pylint: disable=import-outside-toplevel

    return load(vibe_paths.current().models_file)


def models_info_map():
    """Modellkatalog nach Modell-ID für die Kostenrechnung."""
    return {m["id"]: m for m in models_info().get("models", [])}


def model_value(model, section, key):
    """Sichtbarer Wert einer Angabe aus Fakten oder Einschätzungen."""
    node = (model.get(section) or {}).get(key)
    return assertion_text(node)


def model_sources(info):
    """Eindeutige Quellen mit Datum aus Katalogkopf und Angaben."""
    rows, seen = [], set()
    for item in info.get("quellen") or []:
        if not isinstance(item, dict):
            continue
        name, datum = str(item.get("name") or "").strip(), str(item.get("datum") or "").strip()
        if name and (name, datum) not in seen:
            seen.add((name, datum))
            rows.append((name, datum))
    if rows:
        return rows
    for model in info.get("models") or []:
        for section in ("fakten", "einschaetzungen"):
            for node in (model.get(section) or {}).values():
                if not isinstance(node, dict):
                    continue
                name, datum = (
                    str(node.get("quelle") or "").strip(),
                    str(node.get("datum") or "").strip(),
                )
                if name and (name, datum) not in seen:
                    seen.add((name, datum))
                    rows.append((name, datum))
    return rows


def model_detail_lines(model):
    """Detaildarstellung eines Modells als reine Zeilen ohne ANSI.

    Die Rückgabe enthält keinen abschließenden Zeilenumbruch; die Färbung
    übernimmt die CLI-Schicht.
    """
    model_id = model.get("id", "")
    lines = [f"{model.get('name') or model.get('id')}  {model_id}"]
    lines.append(
        "Anbieter: "
        + str(model.get("anbieter") or "unbekannt")
        + " | ID-Status: "
        + str(model.get("id_status") or "unbekannt")
    )
    beleg = model.get("id_beleg") or {}
    if beleg:
        lines.append(f"  ID-Beleg: {beleg.get('quelle', '?')} ({beleg.get('datum', '?')})")
    price = model.get("preis") or {}
    line = "Preis: " + price_text(price)
    if price.get("status") != "unbekannt":
        line += f" | Quelle: {price.get('quelle', '?')} | Stand: {price.get('stand', '?')}"
    elif price.get("grund"):
        line += " | Grund: " + str(price.get("grund"))
    lines.append(line)
    lines.append("Fakten:")
    for key, node in (model.get("fakten") or {}).items():
        text = assertion_text(node)
        if is_unknown(node.get("wert") if isinstance(node, dict) else None):
            lines.append(f"  {key}: {text}")
        else:
            lines.append(
                f"  {key}: {text} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    lines.append("Einschätzungen:")
    for key, node in (model.get("einschaetzungen") or {}).items():
        text = assertion_text(node)
        if is_unknown(node.get("wert") if isinstance(node, dict) else None):
            lines.append(f"  {key}: {text}")
        else:
            lines.append(
                f"  {key}: {text} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    for key, label in (("staerken", "Stärken"), ("schwaechen", "Schwächen")):
        rows = model.get(key) or []
        lines.append(label + ":")
        if not rows:
            lines.append("  keine Angaben")
        for node in rows:
            lines.append(
                f"  - {assertion_text(node)} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    return lines
