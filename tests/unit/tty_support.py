"""CLI-Aufrufe auf einem echten PTY mit byte-genauer Ausgabe.

``isatty()`` steuert in der CLI die ANSI-Farben. Nur ein echter Terminal-
Deskriptor löst diesen Pfad aus; ``subprocess`` mit Pipes meldet immer
"kein TTY". Der Helfer setzt den Slave auf Raw-Modus, damit die Ausgabe
unverändert (ohne ``\\r\\n``-Umschreibung) verglichen werden kann.
"""

import os
import pty
import select
import subprocess
import tty


def run_in_pty(argv, env, cwd, timeout=90):
    """Startet ``argv`` mit dem PTY-Slave als stdin/stdout/stderr.

    Rückgabe ``(exitcode, ausgabe_bytes)``. Ein Timeout beendet das Kind und
    schlägt mit der bis dahin gelesenen Ausgabe fehl, statt hängen zu bleiben.
    """
    master, slave = pty.openpty()
    # Raw-Modus: keine Zeilenende-Umschreibung und kein Echo. isatty() bleibt
    # wahr, sodass die CLI weiterhin ihren TTY-Pfad nimmt.
    tty.setraw(slave)
    process = None
    slave_open = True
    try:
        process = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
        slave_open = False
        chunks = []
        while True:
            ready, _, _ = select.select([master], [], [], timeout)
            if not ready:
                process.kill()
                process.wait()
                raise AssertionError(
                    "CLI endete nicht innerhalb von %s s; bisherige Ausgabe: %r"
                    % (timeout, b"".join(chunks))
                )
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        return process.wait(timeout=timeout), b"".join(chunks)
    finally:
        if slave_open:
            try:
                os.close(slave)
            except OSError:
                pass
        try:
            os.close(master)
        except OSError:
            pass
