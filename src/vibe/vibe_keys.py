#!/usr/bin/env python3
"""AP23 – lokales Key Management für vibe (nur Python-Standardbibliothek).

Der Vault liegt unter ``<state>/keys.json`` und enthält nur AES-256-GCM-
Chiffretexte; der 32-Byte-Vault-Key kommt aus ``VIBE_KEYS_VAULT_KEY`` (Base64),
aus ``<state>/vault.key`` (0600, nur wenn beim Erststart weder Umgebung noch
OS-Keyring verfügbar waren) oder – im regulären CLI-Pfad – aus dem OS-Keyring
(Linux: secret-tool). Secrets landen nie in Logs, nie im Vault-Klartext und
bleiben im Harness nur für die Dauer eines Agentenlaufs (Least Privilege).

Die Auswahl für den nächsten Lauf wird zusätzlich als 0600-geschützte
Sitzungsdatei ``<state>/selected.json`` abgelegt: Der ``select`` entschlüsselt
das Secret einmalig mit dem Vault-Key, ``sync`` kann es danach auch dann in die
Harness-Config übernehmen, wenn der Läufer die VIBE_*-Umgebung bereinigt hat.
``sync-reset`` entfernt diese Datei wieder. Ist ein Vault-Key verfügbar, wird
bei ``sync`` grundsätzlich frisch aus dem Vault entschlüsselt.

``sync`` legt ``auth.json`` weiter für ältere OpenCode-Versionen ab und
registriert den gewählten Schlüssel zusätzlich im Credential-Store der
installierten OpenCode-CLI (``label`` ``vibe``). Die Registrierung bleibt
bestehen, solange der Eintrag gewählt ist; ``sync-reset``, das Entfernen eines
Eintrags und das Wechseln auf einen anderen Schlüssel melden die alten
Vibe-Credentials ab. Der Läufer behält die Registrierung nach einem Agentenlauf
(``sync --reset --keep-store``), räumt dabei aber Vibe-eigene ``auth.json``- und
Sitzungseinträge weiter auf. Seit GH-290/Spike S2 kann ``sync`` den Zugang
zusätzlich über die Server-API ``POST /api/credential`` ablegen; dieser Weg ist
der Fallback, wenn der Store-Import nicht unterstützt wird oder scheitert.
``sync-reset`` löscht dort nur die von vibe angelegten Einträge (``label``
``vibe``).
"""

import argparse
import base64
import binascii
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from vibe import opencode_client, vibe_opencode
from vibe.vibe_packages import write_text_atomic

VAULT_NAME = "keys.json"
SESSION_NAME = "selected.json"
FILE_KEY_NAME = "vault.key"
ENV_KEY = "VIBE_KEYS_VAULT_KEY"
KEYRING_SERVICE = "vibe-keys"
KEYRING_USER = "vibe-key-manager"
KEYRING_LABEL = "Vibe Schlüsseltresor"
DEFAULT_AUTH_PATH = "~/.local/share/opencode/auth.json"
OPENCODE_BINARY = "opencode"
OPENCODE_TIMEOUT = 15
STORE_LABEL = "vibe"
STORE_IMPORT_HINT = "import credentials exported by auth export"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SUPPORTED_HARNESSES = ("opencode",)
FILE_MODE = 0o600
KEY_LENGTH = 32
NONCE_LENGTH = 12


# ---------------------------------------------------------------------------
# AES (FIPS-197) – rein rechnerisch, ohne externe Abhängigkeit
# ---------------------------------------------------------------------------


def _gf_mul(left, right):
    """Multiplikation zweier Bytes in GF(2^8) mit dem AES-Polynom."""
    result = 0
    for _ in range(8):
        if right & 1:
            result ^= left
        carry = left & 0x80
        left = (left << 1) & 0xFF
        if carry:
            left ^= 0x1B
        right >>= 1
    return result


def _gf_power(value, exponent):
    """Potenz in GF(2^8), für die Inversion im S-Box-Aufbau."""
    result = 1
    for _ in range(exponent):
        result = _gf_mul(result, value)
    return result


def _build_sbox():
    """Erzeugt die AES-S-Box aus Inversion und affiner Transformation."""
    box = bytearray(256)
    for value in range(256):
        inverse = _gf_power(value, 254) if value else 0
        transformed = inverse
        for shift in (1, 2, 3, 4):
            transformed ^= ((inverse << shift) | (inverse >> (8 - shift))) & 0xFF
        box[value] = transformed ^ 0x63
    return bytes(box)


S_BOX = _build_sbox()


def _expand_key(key):
    """Erweitert einen 128/192/256-Bit-Key auf Rundenschlüssel."""
    if len(key) not in (16, 24, 32):
        raise ValueError("AES-Schlüssel muss 16, 24 oder 32 Bytes lang sein")
    words = [list(key[offset : offset + 4]) for offset in range(0, len(key), 4)]
    columns = len(words)
    rounds = columns + 6
    rcon = 1
    for index in range(columns, 4 * (rounds + 1)):
        temp = words[index - 1][:]
        if index % columns == 0:
            temp = [S_BOX[byte] for byte in temp[1:] + temp[:1]]
            temp[0] ^= rcon
            rcon = _gf_mul(rcon, 2)
        elif columns > 6 and index % columns == 4:
            temp = [S_BOX[byte] for byte in temp]
        words.append([words[index - columns][pos] ^ temp[pos] for pos in range(4)])
    return [
        bytes(byte for word in words[round * 4 : round * 4 + 4] for byte in word)
        for round in range(rounds + 1)
    ]


def _shift_rows(state):
    """Dreht die Zeilen des Spalten-major-Zustands um 0..3 Positionen."""
    shifted = bytearray(16)
    for row in range(4):
        for column in range(4):
            shifted[row + 4 * column] = state[row + 4 * ((column + row) % 4)]
    return shifted


def _mix_columns(state):
    """Mischt jede Zustandsspalte mit der festen AES-Matrix."""
    mixed = bytearray(16)
    for column in range(4):
        pos = 4 * column
        a0, a1, a2, a3 = state[pos : pos + 4]
        mixed[pos] = _gf_mul(a0, 2) ^ _gf_mul(a1, 3) ^ a2 ^ a3
        mixed[pos + 1] = a0 ^ _gf_mul(a1, 2) ^ _gf_mul(a2, 3) ^ a3
        mixed[pos + 2] = a0 ^ a1 ^ _gf_mul(a2, 2) ^ _gf_mul(a3, 3)
        mixed[pos + 3] = _gf_mul(a0, 3) ^ a1 ^ a2 ^ _gf_mul(a3, 2)
    return mixed


def _encrypt_block(round_keys, block):
    """Verschlüsselt genau einen 16-Byte-Block mit AES."""
    state = bytearray(a ^ b for a, b in zip(block, round_keys[0]))
    for round_key in round_keys[1:-1]:
        state = bytearray(S_BOX[byte] for byte in state)
        state = _mix_columns(_shift_rows(state))
        state = bytearray(a ^ b for a, b in zip(state, round_key))
    state = bytearray(S_BOX[byte] for byte in state)
    state = _shift_rows(state)
    return bytes(a ^ b for a, b in zip(state, round_keys[-1]))


# ---------------------------------------------------------------------------
# GCM (NIST SP 800-38D)
# ---------------------------------------------------------------------------


def _gf128_mul(left, right):
    """Blockmultiplikation im GCM-Körper GF(2^128) (bitreflektiert)."""
    result = 0
    value = right
    reducer = 0xE1000000000000000000000000000000
    for bit in range(127, -1, -1):
        if (left >> bit) & 1:
            result ^= value
        value = (value >> 1) ^ reducer if value & 1 else value >> 1
    return result


def _ghash(hash_key, data):
    """GHASH über eine Folge von 16-Byte-Blöcken; liefert 16 Bytes."""
    state = 0
    for offset in range(0, len(data), 16):
        block = data[offset : offset + 16].ljust(16, b"\x00")
        state = _gf128_mul(state ^ int.from_bytes(block, "big"), hash_key)
    return state.to_bytes(16, "big")


def _pad16(data):
    """Füllt Daten auf ein Vielfaches von 16 Bytes auf."""
    remainder = len(data) % 16
    return bytes(16 - remainder) if remainder else b""


def _increment32(counter):
    """Erhöht nur das niedrigste 32-Bit-Wort eines GCM-Zählers."""
    value = int.from_bytes(counter, "big") if isinstance(counter, (bytes, bytearray)) else counter
    return (value & ~0xFFFFFFFF) | ((value + 1) & 0xFFFFFFFF)


def _gctr(round_keys, initial_counter, data):
    """GCM-Zählermodus: XOR der Daten mit E(K, INC32(Zähler))."""
    output = bytearray()
    counter = int.from_bytes(initial_counter, "big")
    for offset in range(0, len(data), 16):
        stream = _encrypt_block(round_keys, counter.to_bytes(16, "big"))
        chunk = data[offset : offset + 16]
        output.extend(a ^ b for a, b in zip(chunk, stream))
        counter = _increment32(counter)
    return bytes(output)


def _gcm_parts(key, nonce):
    """Liefert Rundenschlüssel, GHASH-Key und den Initialisierungsblock J0."""
    if not nonce:
        raise ValueError("GCM-Nonce darf nicht leer sein")
    round_keys = _expand_key(key)
    hash_block = _encrypt_block(round_keys, bytes(16))
    hash_key = int.from_bytes(hash_block, "big")
    if len(nonce) == NONCE_LENGTH:
        j0 = nonce + b"\x00\x00\x00\x01"
    else:
        j0 = _ghash(hash_key, _pad16(nonce) + bytes(8) + len(nonce).to_bytes(8, "big"))
    return round_keys, hash_block, j0


def _gcm_tag(round_keys, hash_block, j0, ciphertext, aad):
    """Berechnet das 16-Byte-Authentifizierungstag über AAD und Chiffretext."""
    lengths = (len(aad) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    authenticated = _ghash(
        int.from_bytes(hash_block, "big"),
        aad + _pad16(aad) + ciphertext + _pad16(ciphertext) + lengths,
    )
    return _gctr(round_keys, j0, authenticated)


def aes_gcm_encrypt(key, nonce, plaintext, aad=b""):
    """Verschlüsselt ``plaintext`` mit AES-GCM; liefert (Chiffretext, Tag)."""
    round_keys, hash_block, j0 = _gcm_parts(bytes(key), bytes(nonce))
    plaintext = bytes(plaintext)
    aad = bytes(aad)
    ciphertext = _gctr(round_keys, _increment32(j0).to_bytes(16, "big"), plaintext)
    return ciphertext, _gcm_tag(round_keys, hash_block, j0, ciphertext, aad)


def aes_gcm_decrypt(key, nonce, ciphertext, tag, aad=b""):
    """Prüft das GCM-Tag und entschlüsselt; bei Manipulation ``None``."""
    round_keys, hash_block, j0 = _gcm_parts(bytes(key), bytes(nonce))
    ciphertext = bytes(ciphertext)
    expected = _gcm_tag(round_keys, hash_block, j0, ciphertext, bytes(aad))
    if not hmac.compare_digest(expected, bytes(tag)):
        return None
    return _gctr(round_keys, _increment32(j0).to_bytes(16, "big"), ciphertext)


# ---------------------------------------------------------------------------
# Vault-Schlüssel und Datei-Zugriff
# ---------------------------------------------------------------------------


def _decode_key(raw, source):
    """Dekodiert einen Base64-Schlüssel und erzwingt genau 32 Bytes."""
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", errors="replace").strip()
    try:
        key = base64.b64decode(str(raw).strip(), validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError(f"{source} enthält keinen gültigen Base64-Schlüssel: {error}") from error
    if len(key) != KEY_LENGTH:
        raise ValueError(f"{source} muss genau {KEY_LENGTH} Bytes enthalten")
    return key


def _keyring_runner(command):
    """Führt secret-tool mit harter Zeitgrenze und ohne stdin aus."""
    return subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=5, stdin=subprocess.DEVNULL
    )


def _file_key_path(state_dir):
    return Path(state_dir) / FILE_KEY_NAME


def _read_file_key(state_dir):
    """Liest den lokalen Erststart-Schlüssel; ``None``, wenn er fehlt."""
    try:
        text = _file_key_path(state_dir).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ValueError(f"{FILE_KEY_NAME} kann nicht gelesen werden: {error}") from error
    return _decode_key(text.strip(), FILE_KEY_NAME)


def _restrict_dir(path):
    """Setzt ``path`` auf 0700, wenn möglich.

    Auf FUSE/NTFS können Unix-Rechte wirkungslos sein; ein OSError ist
    dort kein Schreibfehler (wie in vibe_packages.py).
    """
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _write_file_key(state_dir, key):
    """Schreibt den Erststart-Schlüssel atomar und ausschließlich mit 0600.

    Das Elternverzeichnis wird zusätzlich best effort auf 0700 beschränkt.
    """
    path = _file_key_path(state_dir)
    write_text_atomic(path, base64.b64encode(key).decode("ascii") + "\n")
    os.chmod(path, FILE_MODE)
    # Best effort: Elternverzeichnis 0700.
    _restrict_dir(path.parent)


def _keyring_store_available(environ, runner):
    """Darf ein Keyring-Eintrag angelegt werden?

    Ein explizit übergebenes ``environ`` ist eine Sandbox-Grenze: ohne
    injizierten ``runner`` werden dort keine externen Prozesse gestartet.
    """
    if environ is not None and runner is None:
        return False
    if not sys.platform.startswith("linux"):
        return False
    return bool(shutil.which("secret-tool"))


def _store_keyring_key(key, runner=None):
    """Legt den Vault-Key im OS-Keyring ab (Linux, secret-tool).

    Runner-Vertrag: Schreibzugriffe übergeben das Geheimnis wie
    ``subprocess.run`` als ``runner(command, input=secret)``; Lese- und
    Suchzugriffe (``vault_key``) rufen ``runner(command)`` ohne ``input`` auf.
    Ohne ``runner`` läuft der Produktionspfad über ``subprocess.run``.
    """
    command = [
        "secret-tool",
        "store",
        "--label",
        KEYRING_LABEL,
        "service",
        KEYRING_SERVICE,
        "user",
        KEYRING_USER,
    ]
    secret = base64.b64encode(key).decode("ascii")
    if runner is not None:
        runner(command, input=secret)
        return
    result = subprocess.run(
        command, input=secret, capture_output=True, text=True, check=False, timeout=5
    )
    if result.returncode != 0:
        raise ValueError("OS-Keyring konnte den Tresorschlüssel nicht speichern")


def ensure_vault_key(state_dir, environ=None, runner=None):
    """Legt bei Bedarf einmalig einen Tresorschlüssel an.

    Reihenfolge: vorhandener Schlüssel (Umgebung, Datei, Keyring) → neuer
    Keyring-Eintrag → lokale Datei ``<state>/vault.key`` (0600). Ein neuer
    Schlüssel wird nie angelegt, solange Einträge im Tresor liegen: sie wären
    danach nicht mehr lesbar. Rückgabe ist die Quelle: ``existing``,
    ``keyring`` oder ``file``.

    Ein gesetzter, aber ungültiger ``VIBE_KEYS_VAULT_KEY`` ist ein Fehler und
    wird nicht still durch einen neuen Schlüssel ersetzt: alle späteren
    Lesewege prüfen den Umgebungswert zuerst und würden ihn weiterhin
    ablehnen. Nur ohne konfigurierte Schlüsselquelle wird ein Schlüssel
    angelegt.

    Runner-Vertrag: Schreibzugriffe auf den Keyring laufen als
    ``runner(command, input=secret)``, Lesezugriffe als ``runner(command)``.
    """
    env = os.environ if environ is None else environ
    try:
        vault_key(environ=environ, runner=runner, state_dir=state_dir)
    except ValueError:
        # Ein konfigurierter, aber ungültiger Umgebungsschlüssel wird
        # weitergereicht (die Meldung nennt bereits die Variable), statt einen
        # neuen Schlüssel anzulegen, den kein Leseweg verwenden würde.
        if env.get(ENV_KEY):
            raise
    else:
        return "existing"
    if _read_vault(state_dir)["entries"]:
        raise ValueError(
            "Vorhandene Tresoreinträge benötigen den bisherigen Tresorschlüssel. "
            f"Setze {ENV_KEY} oder richte den OS-Schlüsselbund ein."
        )
    key = secrets.token_bytes(KEY_LENGTH)
    if _keyring_store_available(environ, runner):
        try:
            _store_keyring_key(key, runner)
            return "keyring"
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    _write_file_key(state_dir, key)
    return "file"


def vault_key(environ=None, runner=None, state_dir=None):
    """Liefert den 32-Byte-Vault-Key aus Umgebung, Datei oder OS-Keyring.

    Ein explizit übergebenes ``environ`` ist eine Sandbox-Grenze: ohne
    injizierten ``runner`` werden dort keine externen Prozesse gestartet.
    ``state_dir`` aktiviert den lokalen Erststart-Schlüssel ``vault.key``.
    """
    env = os.environ if environ is None else environ
    raw = env.get(ENV_KEY)
    if raw:
        return _decode_key(raw, ENV_KEY)
    if state_dir is not None:
        file_key = _read_file_key(state_dir)
        if file_key is not None:
            return file_key
    if environ is not None and runner is None:
        raise ValueError(f"{ENV_KEY} nicht gesetzt; Vault-Schlüssel nicht verfügbar")
    if not sys.platform.startswith("linux"):
        raise ValueError(f"{ENV_KEY} nicht gesetzt; OS-Keyring nicht verfügbar")
    if not shutil.which("secret-tool"):
        raise ValueError(f"{ENV_KEY} nicht gesetzt; secret-tool nicht verfügbar")
    command = ["secret-tool", "lookup", "service", KEYRING_SERVICE, "user", KEYRING_USER]
    try:
        result = (runner or _keyring_runner)(command)
        raw = result.stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"OS-Keyring nicht lesbar: {error}") from error
    if not raw:
        raise ValueError(f"{ENV_KEY} nicht gesetzt; OS-Keyring liefert keinen Schlüssel")
    return _decode_key(raw, "OS-Keyring")


def _vault_path(state_dir):
    return Path(state_dir) / VAULT_NAME


def _session_path(state_dir):
    return Path(state_dir) / SESSION_NAME


def _empty_vault():
    return {"version": 1, "entries": [], "selected": None}


def _read_json(path, default):
    """Liest JSON; fehlt die Datei, gilt ``default`` als leerer Stand."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    except OSError as error:
        raise ValueError(f"{Path(path).name} kann nicht gelesen werden: {error}") from error
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{Path(path).name} enthält kein gültiges JSON: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{Path(path).name} muss ein JSON-Objekt enthalten")
    return data


def _write_private_json(path, data):
    """Schreibt JSON atomar und anschließend ausschließlich mit 0600."""
    path = Path(path)
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    os.chmod(path, FILE_MODE)
    # Best effort: Elternverzeichnis 0700.
    _restrict_dir(path.parent)


def _read_vault(state_dir):
    vault = _read_json(_vault_path(state_dir), _empty_vault())
    vault.setdefault("entries", [])
    vault.setdefault("selected", None)
    if not isinstance(vault["entries"], list):
        raise ValueError("keys.json: entries muss eine Liste sein")
    return vault


def _write_vault(state_dir, vault):
    _write_private_json(_vault_path(state_dir), vault)


def _find_entry(state_dir, name):
    """Liefert den vollständigen Vault-Eintrag einschließlich Chiffretext."""
    vault = _read_vault(state_dir)
    return next((item for item in vault["entries"] if item["name"] == name), None)


def _aad(name, provider):
    """Bindet Name und Provider kryptografisch an den Geheimtext."""
    return f"vibe-keys:v1:{name}:{provider}".encode()


def _encrypted_bytes(entry, field):
    return base64.b64decode(entry[field], validate=True)


def _decrypt_entry(entry, key):
    """Entschlüsselt einen Vault-Eintrag; bei Manipulation ``None``."""
    if key is None:
        return None
    return aes_gcm_decrypt(
        key,
        _encrypted_bytes(entry, "nonce"),
        _encrypted_bytes(entry, "ciphertext"),
        _encrypted_bytes(entry, "tag"),
        aad=_aad(entry["name"], entry["provider"]),
    )


def _public_entry(entry):
    """Metadaten ohne Schlüsselmaterial für die Aufrufer."""
    return {
        "id": entry.get("id", ""),
        "name": entry["name"],
        "provider": entry["provider"],
        "created": entry.get("created", ""),
    }


def _mask(secret, entry):
    """Zeigt nur die ersten drei Zeichen und die Länge, nie den Wert."""
    length = len(secret) if secret is not None else len(_encrypted_bytes(entry, "ciphertext"))
    prefix = (secret or b"")[:3].decode("utf-8", errors="replace") or "???"
    return f"{prefix}… ({length} Zeichen)"


def _try_vault_key(environ, runner, state_dir=None):
    """Liefert den Key oder ``None``; der Aufrufer entscheidet über den Fehler."""
    try:
        return vault_key(environ=environ, runner=runner, state_dir=state_dir)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Vault-Einträge
# ---------------------------------------------------------------------------


def add_entry(state_dir, name, provider, value, environ=None, runner=None):
    """Speichert ein Secret verschlüsselt im Vault; Name muss eindeutig sein."""
    name = str(name).strip()
    provider = str(provider).strip() or "generic"
    if not name:
        raise ValueError("Der Name darf nicht leer sein")
    vault = _read_vault(state_dir)
    if any(entry["name"] == name for entry in vault["entries"]):
        raise ValueError(f"Eintrag '{name}' existiert bereits")
    secret = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    key = vault_key(environ=environ, runner=runner, state_dir=state_dir)
    nonce = secrets.token_bytes(NONCE_LENGTH)
    ciphertext, tag = aes_gcm_encrypt(key, nonce, secret, aad=_aad(name, provider))
    entry = {
        "id": uuid.uuid4().hex,
        "name": name,
        "provider": provider,
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    vault["entries"].append(entry)
    _write_vault(state_dir, vault)
    return _public_entry(entry)


def list_entries(state_dir, environ=None, runner=None):
    """Listet Name, Provider und Maske; ohne Key nur ohne Entschlüsselung."""
    vault = _read_vault(state_dir)
    key = _try_vault_key(environ, runner, state_dir) if vault["entries"] else None
    result = []
    for entry in vault["entries"]:
        masked = _mask(_decrypt_entry(entry, key), entry)
        result.append({**_public_entry(entry), "masked": masked})
    return result


def select_entry(state_dir, name, environ=None, runner=None):
    """Wählt einen Eintrag für den nächsten ``vibe run`` aus."""
    vault = _read_vault(state_dir)
    entry = next((item for item in vault["entries"] if item["name"] == name), None)
    if entry is None:
        raise ValueError(f"Eintrag '{name}' ist nicht vorhanden")
    vault["selected"] = entry["name"]
    _write_vault(state_dir, vault)
    key = _try_vault_key(environ, runner, state_dir)
    secret = _decrypt_entry(entry, key)
    session = _session_path(state_dir)
    if secret is None:
        session.unlink(missing_ok=True)
    else:
        _write_private_json(
            session,
            {
                "name": entry["name"],
                "provider": entry["provider"],
                "secret": base64.b64encode(secret).decode("ascii"),
            },
        )
    return _public_entry(entry)


def selected_entry(state_dir):
    """Liefert den ausgewählten Eintrag ohne Secret oder ``None``."""
    vault = _read_vault(state_dir)
    name = vault.get("selected")
    if not name:
        return None
    entry = next((item for item in vault["entries"] if item["name"] == name), None)
    return _public_entry(entry) if entry else None


def remove_entry(state_dir, name, environ=None, runner=None, opencode_runner=None):
    """Löscht einen Eintrag und bereinigt die Auswahl."""
    vault = _read_vault(state_dir)
    entry = next((item for item in vault["entries"] if item["name"] == name), None)
    if entry is None:
        return False, f"Eintrag '{name}' ist nicht vorhanden"
    vault["entries"] = [item for item in vault["entries"] if item["name"] != name]
    if vault.get("selected") == name:
        vault["selected"] = None
    _write_vault(state_dir, vault)
    session = _session_path(state_dir)
    if session.exists():
        if _read_json(session, {}).get("name") == name:
            session.unlink()
    message = f"Eintrag '{name}' entfernt"
    try:
        store_runner = opencode_runner or vibe_opencode.run_command
        store_ok, _removed = _store_remove_vibe_credentials(
            store_runner, integration=entry["provider"]
        )
    except Exception:  # pylint: disable=broad-exception-caught
        store_ok = False
    if not store_ok:
        message += "; Achtung: OpenCode meldet den Anbieter noch nicht ab"
    return True, message


# ---------------------------------------------------------------------------
# Harness-Sync
# ---------------------------------------------------------------------------


def _auth_path(auth_path):
    return (
        Path(os.path.expanduser(str(auth_path)))
        if auth_path
        else Path(os.path.expanduser(DEFAULT_AUTH_PATH))
    )


def _selected_secret(state_dir, entry, environ, runner):
    """Liefert das Secret der Auswahl, bevorzugt frisch aus dem Vault.

    Mit explizitem ``environ`` ist der Vault-Key Vertragsbestandteil: Fehlt er,
    wird der Fehler weitergegeben. Im CLI-/Läuferpfad (``environ is None``)
    dient die von ``select`` vorbereitete Sitzungsauswahl als Fallback.
    """
    key = None
    try:
        key = vault_key(environ=environ, runner=runner, state_dir=state_dir)
    except ValueError:
        if environ is not None:
            raise
    if key is not None:
        secret = _decrypt_entry(entry, key)
        if secret is not None:
            return secret
    if environ is None:
        session = _read_json(_session_path(state_dir), {})
        if session.get("name") == entry["name"] and session.get("provider") == entry["provider"]:
            return base64.b64decode(session["secret"], validate=True)
    return None


def _server_request(method, url, password, body):
    """Standard-Serveraufruf für Credential-Aktionen.

    Der optionale ``body`` kann das Secret enthalten; er wird nur an den
    HTTP-Client gereicht und nie protokolliert.
    """
    return opencode_client.request(method, url, password=password, body=body)


def _credential_url(server_url, suffix=""):
    return str(server_url).rstrip("/") + "/api/credential" + suffix


def _credential_entries(body):
    """Liest die Credential-Liste ohne den Antwortrumpf nach außen zu geben."""
    if isinstance(body, (bytes, bytearray)):
        text = bytes(body).decode("utf-8", errors="replace")
    else:
        text = str(body or "")
    text = text.strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        # Ältere Server oder Vorschalttexte liefern kein reines JSON. Ab dem
        # ersten Strukturzeichen wird gelesen; der Rest bleibt unberücksichtigt.
        start = min(
            (index for index in (text.find("["), text.find("{")) if index >= 0),
            default=-1,
        )
        if start < 0:
            raise ValueError("Serverantwort enthält keine Credential-Liste") from None
        try:
            data, _end = json.JSONDecoder().raw_decode(text[start:])
        except ValueError as error:
            raise ValueError("Serverantwort ist kein gültiges JSON") from error
    if isinstance(data, dict):
        for key in ("data", "credentials", "entries", "items"):
            value = data.get(key)
            if isinstance(value, list):
                data = value
                break
        else:
            return []
    if not isinstance(data, list):
        raise ValueError("Serverantwort enthält keine Credential-Liste")
    return [item for item in data if isinstance(item, dict)]


def _sync_server_credential(server_url, server_password, provider, secret, request):
    """Legt den Zugang über ``POST /api/credential`` im Server ab."""
    payload = json.dumps(
        {
            "integrationID": provider,
            "label": "vibe",
            "value": {"type": "key", "key": secret.decode("utf-8", errors="replace")},
            "activate": True,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    status, _body = request("POST", _credential_url(server_url), server_password, payload)
    if 200 <= status < 300:
        return True, "Zugang im opencode-Server gespeichert"
    if status in (404, 405):
        return (
            True,
            "Hinweis: Der opencode-Server kennt die Credential-API nicht "
            f"(HTTP {status}); auth.json bleibt",
        )
    return False, f"Server-Sync fehlgeschlagen (HTTP {status}); auth.json bleibt"


def _reset_server_credentials(server_url, server_password, provider, request):
    """Löscht ausschließlich die von vibe angelegten Server-Credentials."""
    status, body = request("GET", _credential_url(server_url), server_password, None)
    if status == 404:
        return True, "Hinweis: Der opencode-Server kennt die Credential-API nicht (HTTP 404)"
    if not 200 <= status < 300:
        return False, f"Server-Credential-Liste nicht lesbar (HTTP {status})"
    try:
        entries = _credential_entries(body)
    except ValueError:
        return False, "Server-Credential-Liste nicht lesbar"
    removed = 0
    for item in entries:
        if item.get("integrationID") != provider or item.get("label") != "vibe":
            continue
        credential_id = item.get("id") or item.get("credentialID")
        if not credential_id:
            continue
        delete_status, _body = request(
            "DELETE",
            _credential_url(server_url, "/" + quote(str(credential_id), safe="")),
            server_password,
            None,
        )
        if delete_status == 404:
            continue
        if not 200 <= delete_status < 300:
            return False, f"Server-Credential konnte nicht entfernt werden (HTTP {delete_status})"
        removed += 1
    return True, f"{removed} Vibe-Credential(s) im opencode-Server entfernt"


# ---------------------------------------------------------------------------
# OpenCode-Credential-Store
# ---------------------------------------------------------------------------


def _store_run(runner, argv, **kwargs):
    """Führt einen opencode-Store-Befehl aus; ``None`` bei Start-/Prozessfehler."""
    try:
        result = runner(argv, timeout=OPENCODE_TIMEOUT, **kwargs)
    except Exception:  # pylint: disable=broad-exception-caught
        return None
    if isinstance(result, tuple) and len(result) >= 2:
        return result[0], result[1]
    return None


def _store_supports_import(runner):
    """Erkennt ``opencode auth import`` an der Hilfeausgabe, nicht am Exit-Code."""
    result = _store_run(runner, [OPENCODE_BINARY, "auth", "import", "--help"])
    if result is None:
        return False
    return STORE_IMPORT_HINT in ANSI_RE.sub("", str(result[1] or ""))


def _store_credentials(output):
    """Liest Credential-Verbindungen aus ``opencode auth list --format json``.

    Liefert eine Liste von ``{"integration", "id", "label"}`` oder ``None``,
    wenn die Ausgabe nicht als Liste auswertbar ist.
    """
    text = ANSI_RE.sub("", str(output or "")).strip()
    if not text:
        return None
    decoder = json.JSONDecoder()
    data = None
    start = text.find("[")
    while start >= 0:
        try:
            data, _end = decoder.raw_decode(text[start:])
        except ValueError:
            start = text.find("[", start + 1)
            continue
        break
    if not isinstance(data, list):
        return None
    credentials = []
    for item in data:
        if not isinstance(item, dict):
            continue
        integration = item.get("id") or item.get("integrationID") or item.get("provider")
        if not isinstance(integration, str) or not integration:
            continue
        for connection in item.get("connections") or []:
            if not isinstance(connection, dict):
                continue
            credential_id = connection.get("id") or connection.get("credentialID")
            if not isinstance(credential_id, str) or not credential_id:
                continue
            credentials.append(
                {
                    "integration": integration,
                    "id": credential_id,
                    "label": str(connection.get("label") or ""),
                }
            )
    return credentials


def _store_list(runner):
    """Listet die Store-Credentials; ``None`` bei Fehler oder defekter Ausgabe."""
    result = _store_run(
        runner,
        [OPENCODE_BINARY, "auth", "list", "--standalone", "--format", "json"],
    )
    if result is None or result[0] != 0:
        return None
    return _store_credentials(result[1])


def _store_logout(runner, integration, credential_id):
    """Meldet genau eine Store-Credential ab; ``False`` bei Fehler."""
    result = _store_run(
        runner,
        [
            OPENCODE_BINARY,
            "auth",
            "logout",
            "--standalone",
            str(integration),
            str(credential_id),
        ],
    )
    return bool(result is not None and result[0] == 0)


def _store_remove_vibe_credentials(runner, integration=None):
    """Entfernt alle Vibe-Credentials, optional nur die eines Anbieters.

    Liefert ``(ok, removed)``; ``ok`` ist falsch, wenn die Liste nicht lesbar
    ist oder mindestens eine Abmeldung scheitert.
    """
    credentials = _store_list(runner)
    if credentials is None:
        return False, 0
    ok = True
    removed = 0
    for item in credentials:
        if item["label"] != STORE_LABEL:
            continue
        if integration is not None and item["integration"] != integration:
            continue
        if _store_logout(runner, item["integration"], item["id"]):
            removed += 1
        else:
            ok = False
    return ok, removed


def _store_import(runner, provider, secret):
    """Registriert den Schlüssel als Vibe-Credential; Secret nur auf stdin."""
    key = (
        secret.decode("utf-8", errors="replace")
        if isinstance(secret, (bytes, bytearray))
        else str(secret)
    )
    record = {
        "id": "cred_" + uuid.uuid4().hex,
        "integrationID": provider,
        "label": STORE_LABEL,
        "active": True,
        "value": {"type": "key", "key": key},
    }
    payload = json.dumps([record], ensure_ascii=False)
    result = _store_run(
        runner,
        [OPENCODE_BINARY, "auth", "import", "--standalone"],
        stdin=payload,
    )
    return bool(result is not None and result[0] == 0)


def _store_has_vibe_connection(runner, provider):
    """Wahr, wenn der Store den Anbieter mit einer Vibe-Verbindung meldet."""
    credentials = _store_list(runner)
    if credentials is None:
        return False
    return any(
        item["integration"] == provider and item["label"] == STORE_LABEL for item in credentials
    )


def _sync_store_credential(runner, provider, secret):
    """Registriert den Schlüssel im OpenCode-Store.

    Liefert ``(state, reason)`` mit ``state`` ``ok``, ``unsupported`` oder
    ``failed``; ``reason`` ist eine kurze Meldung ohne Geheimnis.
    """
    if not _store_supports_import(runner):
        return "unsupported", ""
    removed_ok, _removed = _store_remove_vibe_credentials(runner)
    if not removed_ok:
        return "failed", "alte Vibe-Credentials konnten nicht entfernt werden"
    if not _store_import(runner, provider, secret):
        return "failed", "Import in den opencode-Store fehlgeschlagen"
    if not _store_has_vibe_connection(runner, provider):
        return "failed", "opencode meldet den Anbieter nicht als verbunden"
    return "ok", f"Provider '{provider}' im opencode-Store registriert"


def sync(
    state_dir,
    harness,
    environ=None,
    runner=None,
    auth_path=None,
    server_url=None,
    server_password=None,
    server_request=None,
    opencode_runner=None,
):
    """Überträgt die Auswahl in auth.json, den OpenCode-Store und optional den Server.

    ``auth.json`` bleibt für ältere OpenCode-Versionen der Abwärtskompatibilität
    erhalten. Der Store-Import ist der bevorzugte Weg; mit ``server_url`` kommt
    der dokumentierte Credential-Endpunkt als Fallback hinzu. Das Secret steht
    nur im stdin-JSON bzw. POST-Rumpf, nie in einer Meldung.
    """
    if harness not in SUPPORTED_HARNESSES:
        return False, f"Harness '{harness}' wird für den Key-Sync nicht unterstützt (nur opencode)"
    entry = selected_entry(state_dir)
    if entry is None:
        return True, "Keine Auswahl vorhanden; Harness-Config unverändert"
    entry = _find_entry(state_dir, entry["name"])
    try:
        secret = _selected_secret(state_dir, entry, environ, runner)
    except ValueError as error:
        return False, f"Vault-Schlüssel nicht verfügbar: {error}"
    if secret is None:
        return False, "Vault-Schlüssel nicht verfügbar oder Eintrag nicht entschlüsselbar"
    path = _auth_path(auth_path)
    data = _read_json(path, {})
    data[entry["provider"]] = {"type": "api", "key": secret.decode("utf-8", errors="replace")}
    _write_private_json(path, data)
    message = f"Provider '{entry['provider']}' in {path} synchronisiert"
    store_runner = opencode_runner or vibe_opencode.run_command
    store_state, store_message = _sync_store_credential(store_runner, entry["provider"], secret)
    if store_state == "ok":
        return True, f"{message}; {store_message}"
    if store_state == "unsupported" and not server_url:
        return (
            True,
            f"{message}; Hinweis: Diese OpenCode-Version unterstützt keinen "
            "Store-Import; auth.json bleibt",
        )
    if server_url:
        request = server_request or _server_request
        ok, server_message = _sync_server_credential(
            server_url, server_password, entry["provider"], secret, request
        )
        if ok:
            return True, f"{message}; {server_message}"
        if store_state == "failed":
            return False, f"{message}; {store_message}; {server_message}"
        return False, f"{message}; {server_message}"
    return False, f"{message}; {store_message}"


def sync_reset(
    state_dir,
    harness,
    environ=None,
    runner=None,
    auth_path=None,
    server_url=None,
    server_password=None,
    server_request=None,
    keep_store=False,
    opencode_runner=None,
):
    """Entfernt den synchronisierten Provider, die Sitzungsauswahl und Server-Credentials."""
    if harness not in SUPPORTED_HARNESSES:
        return False, f"Harness '{harness}' wird für den Key-Sync nicht unterstützt (nur opencode)"
    if not keep_store:
        store_runner = opencode_runner or vibe_opencode.run_command
        _store_remove_vibe_credentials(store_runner)
    entry = selected_entry(state_dir)
    if entry is None:
        return True, "Keine Auswahl vorhanden; Harness-Config unverändert"
    path = _auth_path(auth_path)
    if path.exists():
        data = _read_json(path, {})
        data.pop(entry["provider"], None)
        _write_private_json(path, data)
    session = _session_path(state_dir)
    if session.exists() and _read_json(session, {}).get("name") == entry["name"]:
        session.unlink()
    message = f"Provider '{entry['provider']}' aus {path} entfernt"
    if not server_url or keep_store:
        # GH-419: Der Server-POST schreibt in dieselbe opencode.db; ``keep_store``
        # schützt die Registrierung auch gegen den Server-Reset.
        return True, message
    request = server_request or _server_request
    ok, server_message = _reset_server_credentials(
        server_url, server_password, entry["provider"], request
    )
    return ok, f"{message}; {server_message}"


# ---------------------------------------------------------------------------
# Kommandozeile (vom Läufer und direkt aufrufbar)
# ---------------------------------------------------------------------------


def _read_server_password(password_file):
    """Liest das Server-Kennwort ausschließlich aus der Datei.

    Fehlende, unlesbare oder leere Dateien sind ein Fehler; der Dateiinhalt
    erscheint nie in der Meldung.
    """
    if not password_file:
        return None
    try:
        text = Path(password_file).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError as error:
        raise ValueError("Server-Passwortdatei fehlt") from error
    except OSError as error:
        raise ValueError("Server-Passwortdatei ist nicht lesbar") from error
    password = text.rstrip("\r\n")
    if not password.strip():
        raise ValueError("Server-Passwortdatei ist leer")
    return password


def main(argv=None):
    """Führt sync bzw. sync-reset aus; 0 bei Erfolg, 2 bei Fehler."""
    parser = argparse.ArgumentParser(
        prog="vibe_keys.py", description="AP23: Secrets in die Harness-Config übernehmen"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("sync", "sync-reset"):
        command = commands.add_parser(name)
        command.add_argument("--state", required=True, help="Zustandsordner mit keys.json")
        command.add_argument("--harness", default="opencode", help="Ziel-Harness (nur opencode)")
        command.add_argument("--auth-path", default=None, help="Pfad zur auth.json")
        command.add_argument(
            "--server-url", default=None, help="URL des laufenden opencode-Servers"
        )
        command.add_argument(
            "--server-password-file",
            default=None,
            help="Datei mit dem Server-Kennwort (nie als Argument)",
        )
        if name == "sync":
            command.add_argument("--reset", action="store_true", help="sync-reset ausführen")
        command.add_argument(
            "--keep-store",
            action="store_true",
            help="OpenCode-Store-Credentials beim Reset behalten",
        )
    args = parser.parse_args(argv)
    reset = args.command == "sync-reset" or args.reset
    try:
        password = _read_server_password(args.server_password_file)
        if reset:
            ok, message = sync_reset(
                args.state,
                args.harness,
                auth_path=args.auth_path,
                server_url=args.server_url,
                server_password=password,
                keep_store=args.keep_store,
            )
        else:
            ok, message = sync(
                args.state,
                args.harness,
                auth_path=args.auth_path,
                server_url=args.server_url,
                server_password=password,
            )
    except (OSError, ValueError) as error:
        print(f"FEHLT: {error}", file=sys.stderr)
        return 2
    print(message)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
