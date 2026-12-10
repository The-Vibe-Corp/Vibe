"""Gemeinsamer HTTP-Client für den lokalen opencode-Server.

Der Läufer und die gemeinsamen Fachdienste prüfen den opencode-Server über
denselben schlanken Client. Das Kennwort wird ausschließlich als
Basic-Auth-Header übertragen; es erscheint nie in einer Prozess-Kommandozeile,
in einem Protokoll oder in einer Fehlermeldung. Transportfehler liefern
``(0, b"")`` statt einer Ausnahme, damit Aufrufer den Serverzustand ohne
eigene Fehlerbehandlung prüfen können.

Der Import des Moduls startet keine Prozesse und verändert keine Dateien.
"""

import base64
import http.client
from urllib.parse import urlsplit


def request(method, url, password=None, timeout=2, headers=None, body=None):
    """Sendet eine HTTP-Anfrage und liefert ``(Status, Rumpf)``.

    ``url`` muss das Schema ``http`` verwenden. Hostname und Port stammen aus
    der URL (IPv6-Adressen in Klammern werden toleriert, ein fehlender Port
    ist 80); der Pfad enthält die Query. Bei einem nichtleeren ``password``
    wird ``Authorization: Basic …`` für ``opencode`` gesetzt, ohne einen
    bereits in ``headers`` gesetzten Authorization-Header zu überschreiben.
    Ein optionaler ``body`` (``bytes`` oder ``str``) wird als UTF-8 gesendet;
    die Länge steht in ``Content-Length``. Der Rumpf kann ein Geheimnis
    enthalten und wird deshalb nie protokolliert oder in eine Meldung
    übernommen. Ungültige Ziele und Transportfehler ergeben ``(0, b"")``;
    sonst gilt der Status der Antwort und ihr vollständig gelesener Rumpf.
    """
    try:
        parts = urlsplit(str(url))
        host = parts.hostname
        port = parts.port or 80
        if parts.scheme.lower() != "http" or not host:
            return 0, b""
        request_headers = dict(headers or {})
        if password:
            token = base64.b64encode(("opencode:" + str(password)).encode("utf-8")).decode("ascii")
            request_headers.setdefault("Authorization", "Basic " + token)
        payload = None
        if body is not None:
            payload = body.encode("utf-8") if isinstance(body, str) else bytes(body)
            request_headers.setdefault("Content-Length", str(len(payload)))
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            connection.request(str(method), path, body=payload, headers=request_headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()
    except (OSError, http.client.HTTPException, ValueError):
        return 0, b""
