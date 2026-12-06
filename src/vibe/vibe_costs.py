"""Kosten, Preise und Paketzuordnung.

Ermittelt Token- und Euro-Kosten aus dem Ticketspeicher, verwaltet Nutzerpreise
je Projekt und global und ordnet Session-Titel bekannten Paket-IDs zu.
"""

import json
import math
import os
import re
import time

from vibe import vibe_models, vibe_paths, vibe_storage, vibe_tickets
from vibe.vibe_models import models_info_map
from vibe.vibe_projects import project_map

COSTS_CURRENCY = "EUR"

COSTS_UNIT_TOKENS = 1_000_000

COSTS_MAX_PRICE = 1_000_000.0

PRICE_FIELDS = ("input", "cached_input", "output")

def _zero_tokens():
    return {"input": 0, "cached": 0, "output": 0}

def _add_tokens(target, source):
    for field in ("input", "cached", "output"):
        target[field] += source[field]

def _month_key(epoch):
    """Kalendermonat (YYYY-MM, UTC) einer Sitzung; unlesbare Zeit bleibt leer."""
    try:
        value = int(epoch)
    except (TypeError, ValueError, OverflowError):
        return ""
    if value <= 0:
        return ""
    return time.strftime("%Y-%m", time.gmtime(value))

def _month_bucket():
    """Zähler für einen Monat: Tokens, Kosten, Sitzungen."""
    return {"tokens": _zero_tokens(), "cost": 0.0, "sessions": 0}

def _add_month(target, month, tokens, cost=0.0, sessions=0):
    """Fügt einem Monatszähler Tokens, Kosten und Sitzungen hinzu."""
    bucket = target.setdefault(month, _month_bucket())
    _add_tokens(bucket["tokens"], tokens)
    bucket["cost"] += cost
    bucket["sessions"] += sessions

def _month_rows(months):
    """Monatsliste, neueste zuerst (additiv zu den bestehenden Feldern)."""
    return [
        dict(month=month, **_month_view(months[month])) for month in sorted(months, reverse=True)
    ]

def _month_view(bucket):
    """Kopie eines Monatszählers ohne interne Referenzen."""
    return {
        "tokens": dict(bucket["tokens"]),
        "cost": bucket["cost"],
        "sessions": bucket["sessions"],
    }

def _int_tokens(value):
    """Nichtnegative Ganzzahl; kaputte Werte zählen als 0."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0

def package_catalog(name):
    """Bekannte Paket-IDs mit Kurztitel aus dem Ticketspeicher.

    Grundlage ist der Ticketspeicher (``.vibe/tickets.json``); die erste
    Fundstelle gewinnt.
    """
    root = project_map().get(name)
    if not root:
        return {}
    found = {}
    for record in vibe_tickets.load(root):
        pid = record.get("id")
        if pid:
            found.setdefault(pid, (record.get("title") or "")[:80])
    return found

def package_ids(name):
    return set(package_catalog(name))

def package_for_title(title, ids):
    """Ordnet einen Sitzungstitel dem genannten Paket zu.

    Es zählt die früheste Fundstelle einer bekannten Paket-ID als eigenes
    Wort; bei gleicher Stelle gewinnt die längere ID (F12 vor F1).
    """
    text = title or ""
    best = None
    for pid in ids:
        if not pid:
            continue
        match = re.search(r"(?<![A-Za-z0-9_-])" + re.escape(pid) + r"(?![A-Za-z0-9_-])", text)
        if not match:
            continue
        key = (match.start(), -len(pid))
        if best is None or key < best[0]:
            best = (key, pid)
    return best[1] if best else ""

def _normalize_price(price):
    """Prüft einen Preis (Euro je 1 Mio. Tokens) und liefert ihn als Zahlen."""
    if not isinstance(price, dict):
        raise ValueError("Preis muss ein Objekt mit input, cached_input und output sein")
    extra = set(price) - set(PRICE_FIELDS)
    if extra:
        raise ValueError("Unbekannte Preisfelder: " + ", ".join(sorted(map(str, extra))))
    out = {}
    for field in PRICE_FIELDS:
        if field not in price:
            raise ValueError("Preis unvollständig: " + field + " fehlt")
        value = price[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Preis für " + field + " muss eine Zahl sein")
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise ValueError("Preis für " + field + " muss eine nichtnegative Zahl sein")
        if number > COSTS_MAX_PRICE:
            raise ValueError("Preis für " + field + " ist unrealistisch hoch")
        out[field] = number
    return out

def _costs_data():
    """Nutzerpreise lesen; liefert (Daten, Snapshot) ohne still zu reparieren."""
    paths = vibe_paths.current()
    snapshot = vibe_storage.read_snapshot(paths.costs_file)
    if not snapshot.exists:
        return {"version": 1, "projects": {}}, snapshot
    try:
        data = json.loads(snapshot.text)
    except ValueError:
        raise ValueError(
            "Preisdatei ist nicht lesbar (kein gültiges JSON): " + paths.costs_file
        )
    if not isinstance(data, dict) or not isinstance(data.get("projects", {}), dict):
        raise ValueError("Preisdatei hat ein unbekanntes Format: " + paths.costs_file)
    data.setdefault("version", 1)
    data.setdefault("projects", {})
    return data, snapshot

def _project_prices_from(data, name):
    entry = data["projects"].get(name)
    if not isinstance(entry, dict):
        return {}
    models = entry.get("models")
    if not isinstance(models, dict):
        return {}
    out = {}
    for model, price in models.items():
        try:
            out[str(model)] = _normalize_price(price)
        except ValueError:
            continue
    return out

def project_prices(name):
    data, _ = _costs_data()
    return _project_prices_from(data, name)

def _known_project(name):
    path = project_map().get(name)
    if not path:
        raise ValueError("Unbekanntes Projekt: " + str(name))
    return path

def _normalize_prices(prices):
    """Validiert eine Preis-Map und liefert ``Modell-ID → Preis oder None``.

    ``None`` entfernt die Nutzereingabe. Ungültige Eingaben lösen ``ValueError``
    aus und schreiben nichts; die Meldungen sind Teil des API-Vertrags.
    """
    if not isinstance(prices, dict):
        raise ValueError("prices muss ein Objekt sein")
    normalized = {}
    for model, price in prices.items():
        model = str(model).strip()
        if not model:
            raise ValueError("Modellname fehlt")
        if len(model) > 200 or any(char in model for char in "\r\n\t"):
            raise ValueError("Modellname ist ungültig: " + model[:60])
        normalized[model] = None if price is None else _normalize_price(price)
    return normalized

def costs_set_prices(name, prices, expected=None):
    """Speichert Nutzerpreise für genau ein Projekt.

    ``prices`` bildet Modell-ID auf ``{input, cached_input, output}`` ab. Ein
    Wert ``None`` entfernt die Nutzereingabe, sodass wieder der systemische
    Preis gilt. Ungültige Eingaben ändern die Datei nicht.
    """
    paths = vibe_paths.current()
    _known_project(name)
    normalized = _normalize_prices(prices)
    data, snapshot = _costs_data()
    entry = data["projects"].get(name)
    if not isinstance(entry, dict):
        entry = {"models": {}}
    models = entry.get("models")
    if not isinstance(models, dict):
        models = {}
    for model, price in normalized.items():
        if price is None:
            models.pop(model, None)
        else:
            models[model] = price
    entry["models"] = models
    if models:
        data["projects"][name] = entry
    else:
        data["projects"].pop(name, None)
    if expected is None:
        expected = snapshot.digest if snapshot.exists else vibe_storage.MISSING
    os.makedirs(paths.install, exist_ok=True)
    vibe_storage.write_text(
        paths.costs_file, json.dumps(data, indent=1, ensure_ascii=False) + "\n", expected=expected
    )
    return project_prices(name)

def costs_set_global_prices(prices):
    """Speichert persönliche globale Modellpreise im Zustandsordner.

    ``prices`` bildet Modell-ID auf ``{input, cached_input, output}`` ab; ein
    ``None``-Wert entfernt den Eintrag. Ungültige Eingaben lösen
    ``ValueError`` aus und schreiben nichts. Liefert ``global_prices()``.
    """
    paths = vibe_paths.current()
    normalized = _normalize_prices(prices)
    kept = {model: price for model, price in normalized.items() if price is not None}
    vibe_storage.write_text(
        paths.global_prices_file,
        json.dumps(kept, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
    )
    return global_prices()

def global_prices():
    """Globale Nutzerpreise: Modell → ``{input, cached_input, output}``.

    Fehlende Datei ist das leere Objekt. Rangfolge bei der Berechnung:
    Projektpreise > globale Nutzerpreise > Katalog.
    """
    paths = vibe_paths.current()
    snapshot = vibe_storage.read_snapshot(paths.global_prices_file)
    if not snapshot.exists:
        return {}
    try:
        data = json.loads(snapshot.text)
    except ValueError:
        raise ValueError(
            "Globale Preise sind nicht lesbar (kein gültiges JSON): "
            + paths.global_prices_file
        )
    if not isinstance(data, dict):
        raise ValueError(
            "Globale Preise haben ein unbekanntes Format: " + paths.global_prices_file
        )
    out = {}
    for model, price in data.items():
        try:
            out[str(model)] = _normalize_price(price)
        except ValueError:
            continue
    return out

def _global_user_prices(name):
    """Nutzerpreise mit globalen Preisen: Projekt überlagert global."""
    merged = global_prices()
    merged.update(project_prices(name))
    return merged

def _system_prices():
    """Optionale systemische Preise in Euro aus ``_toolchain/prices.json``.

    Eine andere Währung wird nicht als Euro ausgegeben; solche Einträge gelten
    als unbekannt. Ungültige Einzelpreise werden übersprungen.
    """
    paths = vibe_paths.current()
    try:
        with open(paths.prices_file, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    currency = str(data.get("waehrung") or "").strip().upper()
    if currency and currency != COSTS_CURRENCY:
        return {}
    models = data.get("modelle")
    if not isinstance(models, dict):
        return {}
    out = {}
    for model, price in models.items():
        try:
            out[str(model)] = _normalize_price(price)
        except ValueError:
            continue
    return out

def _price_for(model, user_prices, system_prices, catalog):
    """Preis und Herkunft: Nutzer vor systemisch vor kostenlos vor unbekannt."""
    if model in user_prices:
        return dict(user_prices[model]), "user"
    if model in system_prices:
        return dict(system_prices[model]), "system"
    info = catalog.get(model)
    if vibe_models.is_free(info):
        return {"input": 0.0, "cached_input": 0.0, "output": 0.0}, "kostenlos"
    return {"input": 0.0, "cached_input": 0.0, "output": 0.0}, "unbekannt"

def _cost_of(tokens, price):
    """Euro-Kosten; gecachte Eingabe wird zum Cachepreis gerechnet."""
    uncached = max(tokens["input"] - tokens["cached"], 0)
    return (
        uncached / COSTS_UNIT_TOKENS * price["input"]
        + tokens["cached"] / COSTS_UNIT_TOKENS * price["cached_input"]
        + tokens["output"] / COSTS_UNIT_TOKENS * price["output"]
    )

def _session_month(usage, costs, session_id):
    """Monat einer Session: gespeicherter Monat, sonst Flush-Zeitpunkt."""
    month = usage.get("month") if isinstance(usage, dict) else None
    if isinstance(month, str) and re.fullmatch(r"\d{4}-\d{2}", month):
        return month
    months = costs.get("months") if isinstance(costs, dict) else None
    if isinstance(months, dict):
        fallback = months.get(session_id)
        if isinstance(fallback, str) and re.fullmatch(r"\d{4}-\d{2}", fallback):
            return fallback
    return ""

def _project_stats(name, tickets, user_prices, system_prices, catalog):
    """Paket- und Modellstatistik aus den persistierten Paketkosten (GH-99).

    Die opencode-Datenbank ist keine Quelle der Übersicht mehr; sie wird nur
    beim Spülen gelesen. Ein Paket erscheint, sobald es gespeicherten Verbrauch
    besitzt. Monatsbuckets kommen aus dem gespeicherten Session-Monat, sonst
    aus dem beim Spülen festgehaltenen Rückfallmonat.
    """
    packages = {}
    for record in tickets:
        pid = str(record.get("id") or "")
        if not pid:
            continue
        costs = vibe_tickets.usage_of(record)
        sessions = costs.get("sessions") if isinstance(costs, dict) else {}
        if not isinstance(sessions, dict) or not sessions:
            continue
        package = packages.setdefault(
            pid,
            {
                "id": pid,
                "title": str(record.get("title") or ""),
                "sessions": 0,
                "models": {},
                "tokens": _zero_tokens(),
                "cost": 0.0,
                "_months": {},
                "_month_sessions": {},
            },
        )
        for session_id, usage in sessions.items():
            if not isinstance(usage, dict):
                continue
            package["sessions"] += 1
            month = _session_month(usage, costs, session_id)
            if month:
                package["_month_sessions"][month] = package["_month_sessions"].get(month, 0) + 1
            models = usage.get("models")
            if not isinstance(models, dict):
                continue
            for model, entry in models.items():
                if not isinstance(entry, dict):
                    continue
                agent = str(entry.get("agent") or "")
                tokens = {
                    "input": _int_tokens(entry.get("input")),
                    "cached": _int_tokens(entry.get("cached_input")),
                    "output": _int_tokens(entry.get("output")),
                }
                model_entry = package["models"].setdefault(
                    (agent, model),
                    {
                        "agent": agent,
                        "model": model,
                        "tokens": _zero_tokens(),
                        "cost": 0.0,
                        "_by_month": {},
                    },
                )
                _add_tokens(model_entry["tokens"], tokens)
                if month:
                    _add_month(model_entry["_by_month"], month, tokens)
    total = {
        "tokens": _zero_tokens(),
        "cost": 0.0,
        "sessions": sum(p["sessions"] for p in packages.values()),
    }
    total_months = {}
    models = {}
    for package in packages.values():
        for key in sorted(package["models"]):
            entry = package["models"][key]
            price, source = _price_for(entry["model"], user_prices, system_prices, catalog)
            entry["price"] = price
            entry["price_source"] = source
            entry["cost"] = _cost_of(entry["tokens"], price)
            for month, bucket in entry.pop("_by_month", {}).items():
                tokens = bucket["tokens"]
                month_cost = _cost_of(tokens, price)
                _add_month(package["_months"], month, tokens, month_cost)
                _add_month(total_months, month, tokens, month_cost)
            _add_tokens(package["tokens"], entry["tokens"])
            package["cost"] += entry["cost"]
            aggregated = models.setdefault(
                entry["model"],
                {
                    "model": entry["model"],
                    "agents": [],
                    "tokens": _zero_tokens(),
                    "cost": 0.0,
                    "price": price,
                    "price_source": source,
                },
            )
            if entry["agent"] not in aggregated["agents"]:
                aggregated["agents"].append(entry["agent"])
            _add_tokens(aggregated["tokens"], entry["tokens"])
            aggregated["cost"] += entry["cost"]
        for month, count in package.pop("_month_sessions").items():
            _add_month(package["_months"], month, _zero_tokens(), 0.0, count)
            _add_month(total_months, month, _zero_tokens(), 0.0, count)
        _add_tokens(total["tokens"], package["tokens"])
        total["cost"] += package["cost"]
        package["months"] = {
            month: _month_view(bucket) for month, bucket in package.pop("_months").items()
        }
        monthly = _month_rows(package["months"])
        package["monthly"] = monthly
        package["month"] = monthly[0]["month"] if monthly else ""
        package["models"] = [package["models"][key] for key in sorted(package["models"])]
    ordered = [
        packages[pid] for pid in sorted(packages, key=lambda pid: (pid == "", _natural_key(pid)))
    ]
    return {
        "packages": ordered,
        "total": total,
        "models": [models[key] for key in sorted(models)],
        "monthly": _month_rows(total_months),
    }

def _natural_key(value):
    return [
        int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value or "")
    ]

def costs_project(name):
    """Kostenübersicht eines Projekts aus den persistierten Paketkosten."""
    path = _known_project(name)
    tickets = vibe_tickets.load(path)
    stats = _project_stats(
        name, tickets, _global_user_prices(name), _system_prices(), models_info_map()
    )
    return {
        "available": True,
        "message": "",
        "db": "",
        "currency": COSTS_CURRENCY,
        "unit": "1M",
        "project": name,
        "sessions": stats["total"]["sessions"],
        "packages": stats["packages"],
        "total": stats["total"],
        "models": stats["models"],
        "monthly": stats["monthly"],
        "user_prices": project_prices(name),
        "global_prices": global_prices(),
    }

def costs_overview():
    """Kostenübersicht aller Projekte aus den persistierten Paketkosten."""
    projects = {name: path for name, path in project_map().items()}
    system_prices = _system_prices()
    catalog = models_info_map()
    rows = []
    total = {"tokens": _zero_tokens(), "cost": 0.0, "sessions": 0}
    monthly = {}
    for name in sorted(projects):
        try:
            tickets = vibe_tickets.load(projects[name])
        except (OSError, ValueError):
            tickets = []
        stats = _project_stats(name, tickets, _global_user_prices(name), system_prices, catalog)
        row = {
            "name": name,
            "packages": len(stats["packages"]),
            "sessions": stats["total"]["sessions"],
            "tokens": stats["total"]["tokens"],
            "cost": stats["total"]["cost"],
            "monthly": stats["monthly"],
        }
        rows.append(row)
        for entry in stats["monthly"]:
            _add_month(monthly, entry["month"], entry["tokens"], entry["cost"], entry["sessions"])
        _add_tokens(total["tokens"], row["tokens"])
        total["cost"] += row["cost"]
        total["sessions"] += row["sessions"]
    return {
        "available": True,
        "message": "",
        "db": "",
        "currency": COSTS_CURRENCY,
        "unit": "1M",
        "projects": rows,
        "total": total,
        "monthly": _month_rows(monthly),
        "global_prices": global_prices(),
    }

def _num(value):
    return f"{int(value):,}".replace(",", ".")

def _euro(value):
    return f"{value:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"
