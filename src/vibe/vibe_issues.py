#!/usr/bin/env python3
"""vibe_issues — GitHub-Issues-Sync für vibe (AP3-Korbat).

Das Modul ist das Backbone für den Issues-Sync: der vollständige
GitHub-REST-Zugriff und die Sync-Logik liegen hier; Oberfläche (Nova/JS) und
CLI rufen ausschließlich Dienstfunktionen auf, nie REST direkt. REST läuft
ausschließlich über die bestehenden Helpers von ``vibe_github``
(``token_for_rest``, ``_http_json``, ``GitHubError``, ``quote``,
``mask_embedded_credentials``); Tokens erscheinen nie in Meldungen oder Logs.

GitHub ist die Quelle der Wahrheit: Der Sync zieht alle Issues
(``state=all``, ohne Pull-Requests, seitenweise gelesen, optional mit
Assignee-Filter) und aktualisiert Titel und Zustand der lokalen Tickets im
Ticketspeicher, legt neue Tickets als ``GH-<n>`` an und setzt lokale Tickets,
deren Issue auf GitHub geschlossen wurde, auf ``done``. Offene lokale Pakete
ohne GitHub-Bezug werden als Issue angelegt und erhalten danach
``github=<n>``. Zustände sind mindestens Open, In Progress (Label) und
Closed; Entwürfe bleiben ohne Ready-Label und werden vom Läufer
übersprungen. Der Ticketspeicher (``.vibe/tickets.json``) wird ausschließlich
über ``vibe_tickets``/``vibe_storage`` geschrieben (erwartete Prüfsumme);
kollidierende Änderungen werden als Konflikt gemeldet, nie still
überschrieben.

Mit ausdrücklichem Assignee-Filter gleicht der Sync den lokalen Bestand gegen
die gefilterte Remote-Liste ab: Ein lokales, nicht erledigtes Ticket mit
GitHub-Bezug, dessen Issue nicht mehr in der Liste erscheint (an eine andere
Person umgehängt oder gelöscht), wird lokal gelöscht. Erledigte Tickets
bleiben als Nachweis erhalten; ohne Assignee-Filter findet keine solche
Bereinigung statt. Die Löschung nutzt den normalen Ticket-Löschpfad
(``vibe_tickets.delete``) und keinen GitHub-Tombstone, damit ein später
wieder zugewiesenes Issue beim nächsten Sync neu angelegt werden kann.
"""

import hashlib
import re
import urllib.parse

from vibe import vibe_github, vibe_tickets
from vibe.vibe_projects import ppath

ISSUE_STATES = ("draft", "ready", "in-progress", "open")

# GH-Kennung eines importierten Tickets (``GH-<n>``).
_GH_ID = re.compile(r"^GH-(\d+)$")


def _text_hash(title, description):
    """hex-SHA256 über ``title + NUL + description`` als Textbasislinie."""
    raw = (str(title or "") + "\x00" + str(description or "")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _api(config):
    """API-Basis (Leerwert = offizielle GitHub-API)."""
    return str(config.get("api") or vibe_github.OFFICIAL_API).rstrip("/")


def _forge(config):
    """Plattform der Konfiguration: ``forgejo`` oder ``github``."""
    return vibe_github._config_forge(config)


def _http(config, method, url, *, token, payload=None):
    """REST-Aufruf der konfigurierten Plattform (GitHub/Forgejo)."""
    return vibe_github._http_for(_forge(config), method, url, token=token, payload=payload)


def _token(config, project_path):
    """Token für die REST-Ebene; nur über die bestehenden Wege."""
    return vibe_github.token_for_rest(_api(config), project_path)


def _forge_assignee_matches(item, assignee):
    """True, wenn das Forgejo-Issue der gewünschten Person zugewiesen ist.

    Der Vergleich ist wie der GitHub-Assignee-Filter case-insensitiv und
    ignoriert umgebende Leerzeichen."""
    wanted = str(assignee or "").strip().casefold()
    if not wanted:
        return True
    for entry in item.get("assignees") or []:
        if not isinstance(entry, dict):
            continue
        for key in ("login", "user_name", "username"):
            if str(entry.get(key) or "").strip().casefold() == wanted:
                return True
    return False


def _forge_label_ids(config, project_path, names):
    """Löst Label-Namen in Forgejo-IDs auf; fehlende Labels werden angelegt."""
    api = _api(config)
    repo = _repo(config)
    token = _token(config, project_path)
    base = api + "/repos/" + vibe_github.quote(repo) + "/labels"
    existing = {}
    seen_ids = set()
    page = 1
    page_size = None
    while True:
        query = urllib.parse.urlencode({"limit": "50", "page": str(page)})
        results = _http(config, "GET", base + "?" + query, token=token)
        if not isinstance(results, list):
            raise vibe_github.GitHubError("GitHub-Antwort für eine Liste ist ungewöhnlich.")
        if not results:
            break
        if page_size is None:
            page_size = len(results)
        fresh = 0
        for entry in results:
            if isinstance(entry, dict) and entry.get("id") is not None:
                marker = str(entry.get("id"))
                if marker in seen_ids:
                    continue
                seen_ids.add(marker)
                fresh += 1
                existing[str(entry.get("name") or "")] = entry.get("id")
        if len(results) < page_size or not fresh:
            break
        page += 1
    ids = []
    for raw_name in names:
        name = str(raw_name)
        if name in existing:
            ids.append(existing[name])
            continue
        created = _http(
            config,
            "POST",
            base,
            token=token,
            payload={"name": name, "color": "ededed"},
        )
        label_id = created.get("id") if isinstance(created, dict) else None
        if label_id is None:
            raise vibe_github.GitHubError("Label-Anlage lieferte keine Kennung.")
        existing[name] = label_id
        ids.append(label_id)
    return ids


def _repo(config):
    """Prüft owner/name; ungültig -> verständlicher Fehler ohne Token."""
    repo = str(config.get("repo") or "").strip()
    if not vibe_github.RE_REPO.match(repo):
        raise vibe_github.GitHubError("Repository in owner/name angeben")
    return repo


def list_issues(config, project_path=None, state="all"):
    """Alle GitHub-Issues (ohne Pull-Requests, optional Assignee-Filter).

    ``state`` ist ``all`` (Sync braucht auch geschlossene Issues); der
    Legacy-Label-Filter ``GITHUB_LABEL`` greift hier bewusst nicht. Gelesen
    wird seitenweise (``per_page=100`` plus ``page``), bis eine Rohseite
    kürzer als die zuvor beobachtete Seitengröße ist oder keine neuen
    Einträge mehr liefert. Pull-Requests werden erst nach dem Paging
    aussortiert, damit die Seitengröße die Rohantwort zählt und nicht die
    gefilterte Liste.
    """
    repo = _repo(config)
    api = _api(config)
    forge = _forge(config)
    assignee = str(config.get("issues_assignee") or "").strip()
    issues = []
    seen = set()
    page = 1
    page_size = None
    while True:
        if forge == "forgejo":
            query = {"state": state, "limit": "50", "page": str(page)}
        else:
            query = {"state": state, "per_page": "100", "page": str(page)}
            if assignee:
                query["assignee"] = assignee
        url = api + "/repos/" + vibe_github.quote(repo) + "/issues?" + urllib.parse.urlencode(query)
        results = _http(config, "GET", url, token=_token(config, project_path))
        if not isinstance(results, list):
            raise vibe_github.GitHubError("GitHub-Antwort für Issues ist ungewöhnlich.")
        if not results:
            break
        if page_size is None:
            page_size = len(results)
        fresh = 0
        for item in results:
            if not isinstance(item, dict):
                continue
            number = item.get("number")
            if number is not None:
                if number in seen:
                    continue
                seen.add(number)
            fresh += 1
            if item.get("pull_request"):
                continue  # Pull-Requests erscheinen auch in der Issue-Liste
            if forge == "forgejo" and assignee and not _forge_assignee_matches(item, assignee):
                continue  # Forgejo filtert Assignee nicht serverseitig
            issues.append(item)
        if len(results) < page_size or not fresh:
            break
        page += 1
    return issues


def get_issue(config, project_path, number):
    """Einzelnes Issue (für den aktuellen Label-Stand vor einem PATCH)."""
    url = _api(config) + "/repos/" + vibe_github.quote(_repo(config)) + "/issues/" + str(number)
    return _http(config, "GET", url, token=_token(config, project_path))


def create_issue(config, project_path, title, body="", labels=(), assignees=()):
    """Legt ein Issue an; Labels/Assignees sind optionale Listen."""
    url = _api(config) + "/repos/" + vibe_github.quote(_repo(config)) + "/issues"
    payload = {"title": str(title), "body": str(body or "")}
    label_list = [str(label) for label in (labels or ()) if str(label)]
    assignee_list = [str(assignee) for assignee in (assignees or ()) if str(assignee)]
    if label_list:
        if _forge(config) == "forgejo":
            payload["labels"] = _forge_label_ids(config, project_path, label_list)
        else:
            payload["labels"] = label_list
    if assignee_list:
        payload["assignees"] = assignee_list
    return _http(
        config,
        "POST",
        url,
        token=_token(config, project_path),
        payload=payload,
    )


def update_issue(config, project_path, number, payload):
    """PATCH auf ein Issue (z. B. Labels ändern)."""
    url = _api(config) + "/repos/" + vibe_github.quote(_repo(config)) + "/issues/" + str(number)
    request_payload = payload
    if _forge(config) == "forgejo" and isinstance(payload, dict) and "labels" in payload:
        labels = payload.get("labels") or []
        if all(isinstance(entry, int) and not isinstance(entry, bool) for entry in labels):
            mapped = list(labels)
        else:
            mapped = _forge_label_ids(config, project_path, [str(entry) for entry in labels])
        request_payload = dict(payload)
        request_payload["labels"] = mapped
    return _http(
        config,
        "PATCH",
        url,
        token=_token(config, project_path),
        payload=request_payload,
    )


def close_issue(config, project_path, number):
    """PATCH ``state=closed`` auf ein Issue (Best-effort-Close ohne echtes Löschen)."""
    return update_issue(config, project_path, number, {"state": "closed"})


def _label_names(issue):
    """Namen der Labels eines Issue-Datensatzes."""
    return [
        str(label.get("name", "")) for label in issue.get("labels", []) if isinstance(label, dict)
    ]


# ---------------------------------------------------------------- Sync
def _sanitize_title(value, number):
    """Einzeiliger Issue-Titel (Fallback mit Nummer)."""
    text = " ".join(str(value or "").split())
    return text or ("Issue " + str(number))


def _type_from_labels(labels):
    """Tickettyp aus Issue-Labels: bug/feature gewinnen, sonst task."""
    if "bug" in labels:
        return "bug"
    if "feature" in labels:
        return "feature"
    return "task"


def _state_from_labels(labels, in_progress, ready):
    """Lokaler Zustand aus Labels: In-Progress > Ready > Draft."""
    if in_progress in labels:
        return "in-progress"
    if ready in labels:
        return "open"
    return "draft"


def _local_state_value(state):
    """State-Aktion -> lokaler Speicherzustand (``ready`` mappt auf ``open``)."""
    return {"draft": "draft", "ready": "open", "in-progress": "in-progress", "open": "open"}[state]


def _ticket_number(record):
    """Issuenummer eines Tickets (Feld ``github`` oder ``GH-<n>``-ID)."""
    number = record.get("github")
    if number is not None:
        return int(number)
    match = _GH_ID.match(str(record.get("id") or ""))
    if match:
        return int(match.group(1))
    return None


def _gh_ticket(number, title, description, typ, state):
    """Normalisierter ``GH-<n>``-Datensatz inkl. Zeitstempel und Textbasislinie."""
    title = _sanitize_title(title, number)
    description = str(description or "")
    record = vibe_tickets.normalize(
        {
            "id": "GH-" + str(number),
            "title": title,
            "type": typ,
            "state": state,
            "github": number,
            "description": description,
            "gh_text": _text_hash(title, description),
        }
    )
    now = vibe_tickets._now_utc()
    record["created"] = now
    record["updated"] = now
    return record


def _sync_text(project, config, number, record, issue, stats):
    """Drei-Wege-Textabgleich für ein offenes, nicht erledigtes Ticket.

    ``record`` ist der lokale Datensatz, ``issue`` der Remote-Stand. Über die
    Hashes (lokal jetzt, remote jetzt, gespeicherte Basislinie ``gh_text``)
    wird entschieden: gleich -> Basislinie ergänzen; nur remote geändert ->
    Titel und Beschreibung übernehmen (``text_pulled`` + ``updated``); nur
    lokal geändert -> PATCH (``text_pushed``); beide geändert oder fehlende
    Basislinie bei unterschiedlichen Texten -> lokale Fassung gewinnt
    (``conflicts``). done-Tickets werden vom Aufrufer ausgeschlossen.
    """
    tid = str(record.get("id") or "")
    local_title = record.get("title") or ""
    local_description = record.get("description") or ""
    remote_title = _sanitize_title(issue.get("title"), number)
    remote_description = str(issue.get("body") or "")

    local_hash = _text_hash(local_title, local_description)
    remote_hash = _text_hash(remote_title, remote_description)
    baseline = record.get("gh_text") or ""

    if local_hash == remote_hash:
        if baseline != local_hash:
            vibe_tickets.update(project, tid, gh_text=local_hash)
        return

    if baseline and baseline == remote_hash:
        update_issue(config, project, number, {"title": local_title, "body": local_description})
        vibe_tickets.update(project, tid, gh_text=local_hash)
        stats["text_pushed"] += 1
        return

    if baseline and baseline == local_hash:
        vibe_tickets.update(
            project, tid, title=remote_title, description=remote_description, gh_text=remote_hash
        )
        stats["text_pulled"] += 1
        stats["updated"] += 1
        return

    update_issue(config, project, number, {"title": local_title, "body": local_description})
    vibe_tickets.update(project, tid, gh_text=local_hash)
    stats["conflicts"] += 1


def sync_issues(project_path, config):
    """Zentrale Dienstfunktion: Pull + Push + Close + Tombstone-Nacharbeiten.

    Liefert die Statistik ``created``/``updated``/``closed``/``pushed`` plus
    ``text_pushed``/``text_pulled``/``conflicts``/``closed_remote``/``removed``.
    Wirft bei einem Konflikt der Storage-Schicht ``ValueError`` (nie stilles
    Überschreiben) und bei REST-Fehlern ``vibe_github.GitHubError``.

    Ein lokal erledigtes Ticket bleibt erledigt, solange das zugehörige Issue
    offen bleibt (GH-48 Done-Schutz, kein Text-/Zustandssync). Hat der Sync
    das Issue zuvor geschlossen beobachtet (Ticketfeld ``github_closed``) oder
    trägt das Ticket noch den Closed-Sync-Marker als ``test`` (Altfall
    GH-496), wird ein wieder geöffnetes Issue übernommen: der lokale Zustand
    folgt den Remote-Labels (``in-progress`` > ``ready`` > ``draft``), der
    Nachweis bleibt erhalten und Text wird in diesem Schritt nicht
    synchronisiert. Der Textabgleich ist bidirektional über ``gh_text``; bei
    beidseitiger Änderung oder fehlender Basislinie mit unterschiedlichen
    Texten gewinnt die lokale Fassung.

    Mit ausdrücklichem Assignee-Filter werden nach dem Pull lokale, nicht
    erledigte Tickets mit GitHub-Bezug entfernt, deren Issue nicht mehr in
    der gefilterten Remote-Liste vorkommt (umgehängt oder gelöscht). Das
    zählt ``removed``; erledigte Tickets bleiben als Nachweis erhalten und
    ohne Assignee-Filter wird nicht bereinigt. Die Löschung läuft über
    ``vibe_tickets.delete`` (kein Tombstone), damit das Issue später wieder
    angelegt werden kann.
    """
    project = str(project_path)
    in_progress = config["issues_in_progress_label"]
    ready = config["issues_ready_label"]
    assignee = str(config.get("issues_assignee") or "").strip()

    stats = {
        "created": 0,
        "updated": 0,
        "closed": 0,
        "pushed": 0,
        "text_pushed": 0,
        "text_pulled": 0,
        "conflicts": 0,
        "closed_remote": 0,
        "removed": 0,
    }

    remote = list_issues(config, project, state="all")
    by_number = {}
    for issue in remote:
        number = int(issue.get("number") or 0)
        if number:
            by_number[number] = issue

    tombstones = set(vibe_tickets.github_deletions(project))

    tickets = vibe_tickets.load(project)
    by_github = {}
    for record in tickets:
        number = _ticket_number(record)
        if number is not None:
            by_github[number] = record

    # Phase A (Pull): bestehende Tickets aktualisieren/schließen, neue anlegen.
    # Offene Remote-Issues mit Tombstone werden bewusst nicht neu angelegt.
    for number, issue in by_number.items():
        issue_state = str(issue.get("state") or "")
        labels = _label_names(issue)
        remote_state = _state_from_labels(labels, in_progress, ready)
        located = by_github.get(number)
        if number in tombstones:
            continue
        if located is not None:
            tid = located["id"]
            if issue_state == "closed":
                if located.get("state") != "done":
                    # GH-48: Ein auf GitHub geschlossenes Issue gilt als
                    # erledigt; der github-Bezug ersetzt den Nachweis-Commit,
                    # das test-Feld hält die Herkunft fest (Done-Invariante).
                    vibe_tickets.update(
                        project,
                        tid,
                        confirm_done=True,
                        state="done",
                        test="GitHub-Issue #" + str(number) + " geschlossen",
                        github_closed=True,
                    )
                    stats["closed"] += 1
                elif not located.get("github_closed"):
                    # GH-544: Beobachtete Schließung festhalten, damit ein
                    # späteres Wiederöffnen erkannt werden kann (ohne Statistik).
                    vibe_tickets.update(project, tid, github_closed=True)
                continue
            if located.get("state") == "done":
                marker = "GitHub-Issue #" + str(number) + " geschlossen"
                if located.get("github_closed") or located.get("test") == marker:
                    # GH-544: Remote wieder geöffnet (beobachtet oder Altfall
                    # GH-496). Zustand aus den Labels übernehmen, Nachweis
                    # erhalten, Text in diesem Schritt nicht abgleichen.
                    vibe_tickets.update(project, tid, state=remote_state, github_closed=False)
                    stats["updated"] += 1
                # GH-48: Ohne beobachtete Schließung bleibt ein lokal
                # erledigtes Ticket erledigt (Done-Schutz).
                continue
            _sync_text(project, config, number, located, issue, stats)
            state_changed = located.get("state") != remote_state
            stale_closed = bool(located.get("github_closed"))
            if state_changed or stale_closed:
                fields = {"state": remote_state} if state_changed else {}
                if stale_closed:
                    fields["github_closed"] = False
                vibe_tickets.update(project, tid, **fields)
                if state_changed:
                    stats["updated"] += 1
        elif issue_state != "closed":
            vibe_tickets._insert(
                project,
                _gh_ticket(
                    number,
                    issue.get("title"),
                    issue.get("body"),
                    _type_from_labels(labels),
                    remote_state,
                ),
            )
            stats["created"] += 1

    # Phase A2 (Assignee-Abgleich): Mit ausdrücklichem Assignee-Filter werden
    # lokale Tickets entfernt, deren Issue nicht mehr in der gefilterten
    # Remote-Liste steht (umgehängt oder gelöscht). Erledigte Tickets bleiben
    # als Nachweis; Tombstones werden von Phase C nachgearbeitet. Die Löschung
    # nutzt den normalen lokalen Pfad, damit eine spätere Neuzuweisung das
    # Ticket wieder anlegen kann.
    if assignee:
        for record in vibe_tickets.load(project):
            number = _ticket_number(record)
            if number is None:
                continue
            if number in by_number or number in tombstones:
                continue
            if record.get("state") == "done":
                continue
            vibe_tickets.delete(project, str(record.get("id") or ""))
            stats["removed"] += 1

    # Phase B (Push): offene lokale Tickets ohne GitHub-Bezug als Issue anlegen.
    # Bewusste Änderung (GH-48): blocked/waiting-merge werden nicht gepusht;
    # nur open/in-progress (draft wird ohnehin nie gepusht).
    tickets = vibe_tickets.load(project)
    for record in tickets:
        tid = str(record.get("id") or "")
        if tid.startswith("GH-"):
            continue
        if record.get("github") is not None:
            continue
        if record.get("state") not in ("open", "in-progress"):
            continue
        labels = []
        if record.get("type") == "bug":
            labels.append("bug")
        elif record.get("type") == "feature":
            labels.append("feature")
        labels.append(ready)
        title = record.get("title") or tid
        description = record.get("description") or ""
        created = create_issue(
            config,
            project,
            title,
            description,
            labels=labels,
            assignees=([assignee] if assignee else ()),
        )
        number = int(created.get("number") or 0)
        if not number:
            continue
        vibe_tickets.update(project, tid, github=number, gh_text=_text_hash(title, description))
        stats["pushed"] += 1

    # Phase C (Tombstones nacharbeiten): gelöschte Tickets best effort schließen.
    # Ein Fehlschlag bricht den Sync nicht ab; der Tombstone bleibt und wird
    # beim nächsten Sync erneut versucht. Geschlossene oder verschwundene
    # Issues lassen den Tombstone entfallen.
    for number in sorted(tombstones):
        issue = by_number.get(number)
        if issue is None or str(issue.get("state") or "") == "closed":
            vibe_tickets.drop_github_deletion(project, number)
            continue
        try:
            close_issue(config, project, number)
        except vibe_github.GitHubError:
            continue
        vibe_tickets.drop_github_deletion(project, number)
        stats["closed_remote"] += 1

    return stats


def sync_message(stats):
    """Deutsche Sync-Meldung; nennt Text-/Konflikt-/Close-/Entfernungsanteile."""
    parts = [
        "%d angelegt" % stats["created"],
        "%d aktualisiert" % stats["updated"],
        "%d geschlossen" % stats["closed"],
        "%d gepusht" % stats["pushed"],
    ]
    if stats.get("text_pushed"):
        parts.append("%d Text hochgeladen" % stats["text_pushed"])
    if stats.get("text_pulled"):
        parts.append("%d Text übernommen" % stats["text_pulled"])
    if stats.get("conflicts"):
        parts.append("%d Konflikte (lokale Fassung gewinnt)" % stats["conflicts"])
    if stats.get("closed_remote"):
        parts.append("%d entfernte Issues geschlossen" % stats["closed_remote"])
    if stats.get("removed"):
        parts.append("%d nicht mehr zugewiesen entfernt" % stats["removed"])
    return "Issues synchronisiert: " + ", ".join(parts) + "."


def _state_labels(config, project_path, number, state):
    """Neue Label-Liste eines Issues für eine State-Aktion."""
    issue = get_issue(config, project_path, number)
    current = _label_names(issue)
    in_progress = config["issues_in_progress_label"]
    ready = config["issues_ready_label"]
    labels = [name for name in current if name not in (in_progress, ready)]
    if state in ("ready", "open"):
        # GH-47: ``open`` setzt das Ready-Label wie ``ready`` — sonst würde
        # der nächste Pull das Ticket ohne Ready-Label auf draft zurücksetzen.
        labels.append(ready)
    elif state == "in-progress":
        if ready in current:
            labels.append(ready)
        labels.append(in_progress)
    # draft: ready und in-progress sind bereits entfernt
    return labels


def set_issue_state(project_path, config, ticket_id, state):
    """State-Aktion: PATCH der Labels und sofortiger lokaler Zustand.

    ``state`` ist draft/ready/in-progress/open; ``ready`` mappt lokal auf
    ``open``. Liefert die Issuenummer; wirft bei fehlendem Bezug, unbekanntem
    Zustand, REST- oder Speicherfehler.
    """
    project = str(project_path)
    if state not in ISSUE_STATES:
        raise ValueError(
            "Unbekannter Issues-Zustand: " + str(state) + " (draft|ready|in-progress|open)"
        )
    record = vibe_tickets.find(vibe_tickets.load(project), str(ticket_id))
    if record is None:
        raise ValueError("Ticket nicht gefunden im Ticketspeicher: " + str(ticket_id))
    number = _ticket_number(record)
    if number is None:
        raise ValueError("Ticket hat keinen GitHub-Bezug: " + str(ticket_id))

    update_issue(config, project, number, {"labels": _state_labels(config, project, number, state)})

    local_state = _local_state_value(state)
    if record.get("state") != local_state:
        vibe_tickets.update(project, str(ticket_id), state=local_state)
    return number


def reopen_ticket(project_path, config, ticket_id):
    """Öffnet ein erledigtes Ticket wieder (``action: reopen``, GH-544).

    Nur ``done``-Tickets dürfen wieder geöffnet werden. Ohne GitHub-Bezug
    oder bei ausgeschaltetem Issues-Sync wird nur lokal ``open`` gesetzt.
    Bei verknüpftem Issue werden zuerst dessen aktuelle Labels gelesen, der
    Zielzustand daraus abgeleitet (``in-progress`` > ``ready`` > ``draft``)
    und das Issue per PATCH auf ``state=open`` mit normalisierten Labels
    gesetzt; erst danach folgt der lokale Zustand. Schlägt Lookup oder PATCH
    fehl, bleibt das Ticket unverändert ``done`` (Fehler wird durchgereicht).
    Nachweis-Felder (``commit``, ``test``, ``costs``, ``sessions``) bleiben
    erhalten; die Beobachtung einer früheren Schließung wird gelöscht.
    """
    project = str(project_path)
    tid = str(ticket_id or "").strip()
    record = vibe_tickets.find(vibe_tickets.load(project), tid)
    if record is None:
        raise ValueError("Ticket nicht gefunden im Ticketspeicher: " + tid)
    if record.get("state") != "done":
        raise ValueError("Nur erledigte Tickets können wieder geöffnet werden: " + tid)

    number = _ticket_number(record)
    fields = {}
    if record.get("github_closed"):
        fields["github_closed"] = False
    if number is None or not (config and config.get("issues_enabled")):
        fields["state"] = "open"
        vibe_tickets.update(project, tid, **fields)
        return tid

    issue = get_issue(config, project, number)
    current = _label_names(issue)
    in_progress = config["issues_in_progress_label"]
    ready = config["issues_ready_label"]
    target = _state_from_labels(current, in_progress, ready)
    labels = [name for name in current if name not in (in_progress, ready)]
    if target == "in-progress":
        labels.append(in_progress)
    elif target == "open":
        labels.append(ready)
    update_issue(config, project, number, {"state": "open", "labels": labels})
    fields["state"] = target
    vibe_tickets.update(project, tid, **fields)
    return tid


def delete_ticket_connected(project, config, ticket_id):
    """Löscht ein Ticket; bei GitHub-Bezug wird das Issue best effort geschlossen.

    done-Tickets werden vor jedem REST-Versuch abgelehnt (``ValueError``);
    ohne GitHub-Bezug wird nur lokal gelöscht. Mit Bezug wird das Issue per
    ``PATCH state=closed`` geschlossen; gelingt das, wird lokal gelöscht.
    Schlägt der Close fehl, wird die Nummer als Tombstone vermerkt, lokal
    gelöscht und eine Meldung geliefert, die den Fehlschlag und den erneuten
    Sync-Versuch nennt (nie das Token). Liefert die deutsche Meldung.
    """
    project = str(project)
    record = vibe_tickets.find(vibe_tickets.load(project), str(ticket_id))
    if record is None:
        raise ValueError("Ticket nicht gefunden im Ticketspeicher: " + str(ticket_id))
    if record.get("state") == "done":
        raise ValueError("Erledigte Tickets bleiben als Nachweis erhalten: " + str(ticket_id))
    number = _ticket_number(record)
    if number is None:
        vibe_tickets.delete(project, str(ticket_id))
        return str(ticket_id) + " gelöscht."
    try:
        close_issue(config, project, number)
    except vibe_github.GitHubError as error:
        vibe_tickets.mark_github_deletion(project, number)
        vibe_tickets.delete(project, str(ticket_id))
        return (
            str(ticket_id)
            + " lokal gelöscht; Issue #"
            + str(number)
            + " konnte nicht geschlossen werden ("
            + str(error)
            + ") — der Sync versucht es erneut."
        )
    vibe_tickets.delete(project, str(ticket_id))
    return str(ticket_id) + " gelöscht; Issue #" + str(number) + " geschlossen."


def add_ticket_connected(project_path, config, title, description, ttype, draft):
    """Legt im verbundenen Projekt zuerst das Issue an, dann das Speicher-Ticket.

    ``ttype`` ist der eine Tickettyp (``bug``/``feature``/``feedback``/``task``)
    und bestimmt zugleich das GitHub-Typ-Label (nur bug/feature/feedback; task
    erhält kein Typ-Label) und den Speichertyp. ``draft`` (Standard True) lässt
    das Ready-Label weg und legt das Ticket als ``state=draft`` an. Schlägt die
    Issue-Anlage fehl, bleibt der Ticketspeicher unverändert (wirft).
    """
    project = str(project_path)
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("Titel fehlt")
    if ttype not in vibe_tickets.TYPES:
        raise ValueError("Unbekannter Tickettyp: " + str(ttype))
    labels = []
    if ttype in ("bug", "feature", "feedback"):
        labels.append(ttype)
    if not draft:
        labels.append(config["issues_ready_label"])
    assignee = str(config.get("issues_assignee") or "").strip()
    created = create_issue(
        config,
        project,
        title,
        str(description or ""),
        labels=labels,
        assignees=([assignee] if assignee else ()),
    )
    number = int(created.get("number") or 0)
    if not number:
        raise vibe_github.GitHubError("Issue-Anlage lieferte keine Nummer.")

    state = "draft" if draft else "open"
    vibe_tickets._insert(project, _gh_ticket(number, title, description, ttype, state))
    return "GH-" + str(number)


def github_issues_sync(name):
    """Führt den Issues-Sync aus (Pull + Push + Close); Opt-in-Pflicht."""
    project = ppath(name)
    config = vibe_github.read_config(vibe_github.github_env_path(name))
    if not config["issues_enabled"]:
        raise ValueError(
            "Issues-Sync ist für dieses Projekt nicht aktiv " + "(GITHUB_ISSUES_ENABLED=1)."
        )
    stats = sync_issues(project, config)
    return True, sync_message(stats)


def github_issues_state(name, ticket_id, state):
    """Setzt den Issues-Zustand (draft/ready/in-progress/open)."""
    project = ppath(name)
    config = vibe_github.read_config(vibe_github.github_env_path(name))
    if not config["issues_enabled"]:
        raise ValueError(
            "Issues-Sync ist für dieses Projekt nicht aktiv " + "(GITHUB_ISSUES_ENABLED=1)."
        )
    number = set_issue_state(project, config, ticket_id, state)
    return True, (
        "Zustand von "
        + str(ticket_id)
        + " (Issue #"
        + str(number)
        + ") auf "
        + str(state)
        + " gesetzt."
    )
