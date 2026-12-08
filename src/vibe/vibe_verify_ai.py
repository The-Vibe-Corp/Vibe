#!/usr/bin/env python3
"""KI-Hilfe für Prüf-Makros: startet den Vibe-Agenten und verfolgt den Auftrag.

Der Auftrag läuft als eigener opencode-Prozess im Projektordner. Das Ergebnis
wird nie automatisch gespeichert: Die Oberfläche zeigt Vorschlag und Diff, der
Nutzer übernimmt ihn bewusst. Zustände sind ``running``, ``done``, ``error``
und ``cancelled``; Zeitüberschreitung, Fehlerexit und Abbruch enden nie in
einem hängenden Auftrag.
"""

import os
import signal
import subprocess
import threading
import time
import uuid

from vibe import vibe_agents, vibe_verify_scripts

JOB_TIMEOUT = 120
JOBS = {}
LOCK = threading.Lock()


def _public(job):
    return {
        "id": job["id"],
        "state": job["state"],
        "script": job["script"],
        "message": job["message"],
    }


def _stop(proc):
    """Beendet den Agentenprozess samt Gruppe, ohne fremde Prozesse zu treffen."""
    pid = getattr(proc, "pid", None)
    if os.name == "posix" and pid:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            return
        except (OSError, ProcessLookupError):
            pass
    try:
        proc.terminate()
    except (OSError, ProcessLookupError):
        pass


def _finish(job, state, script, message):
    with LOCK:
        job["state"] = state
        job["script"] = script
        job["message"] = message
        job["ended"] = time.time()


def _monitor(job):
    proc = job["proc"]
    output = ""
    try:
        output, _ = proc.communicate(timeout=job["timeout"])
    except subprocess.TimeoutExpired:
        _stop(proc)
        try:
            output, _ = proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            try:
                proc.kill()
            except (OSError, ProcessLookupError):
                pass
            output = ""
        _finish(
            job,
            "error",
            "",
            "Zeitüberschreitung: Der Agent hat nicht innerhalb von "
            + str(job["timeout"])
            + " Sekunden geantwortet.",
        )
        return
    except (OSError, ValueError) as error:
        _finish(job, "error", "", "Der Agentenprozess ist fehlgeschlagen: " + str(error))
        return
    script = vibe_verify_scripts.extract_script(output or "")
    if job.get("cancelled"):
        _finish(job, "cancelled", script, "Abgebrochen.")
        return
    code = getattr(proc, "returncode", 0)
    if code:
        _finish(
            job,
            "error",
            script,
            "Der Agent endete mit Fehler (Exit " + str(code) + ").",
        )
        return
    if not script:
        _finish(job, "error", "", "Der Agent hat keinen Befehl geliefert.")
        return
    _finish(job, "done", script, "")


def _command(agent, model, title, prompt):
    """Argumentliste des einmaligen Agentenlaufs; das Kennwort kommt nie darin vor."""
    argv = [
        "opencode",
        "run",
        "--standalone",
        "--auto",
        "--thinking",
        "--agent",
        agent,
    ]
    if model:
        argv.extend(["--model", model])
    argv.extend(["--title", title, prompt])
    return argv


def _spawn(argv, project, popen):
    """Startet den Agenten als eigene Prozessgruppe mit erfasster Ausgabe."""
    spawn = popen or subprocess.Popen
    return spawn(
        argv,
        cwd=project,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )


def start(project, key, user_text, timeout=JOB_TIMEOUT, popen=None):
    """Startet einen Agentenauftrag und liefert dessen Kennung.

    Ohne konfigurierten Vibe-Agenten gibt es keinen stillen Ersatz: Der Aufruf
    bricht mit ``ValueError`` ab. ``popen`` ist für Tests austauschbar.
    """
    project = str(project)
    prompt = vibe_verify_scripts.build_prompt(project, key, user_text)
    agent = vibe_agents.vibe_agent_name()
    if not agent:
        raise ValueError(
            "Kein Vibe-Agent konfiguriert: Ordne einem globalen Agenten die Rolle "
            "'vibe' zu, bevor du die KI-Hilfe verwendest."
        )
    agent_status = vibe_agents.vibe_agent_status()
    model = str(agent_status.get("model") or "")
    title = "Verifikation " + vibe_verify_scripts.ENV_KEYS[key]
    argv = _command(agent, model, title, prompt)
    proc = _spawn(argv, project, popen)
    job_id = "vs_" + uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "project": project,
        "key": key,
        "state": "running",
        "script": "",
        "message": "",
        "cancelled": False,
        "timeout": max(1, int(timeout)),
        "started": time.time(),
        "ended": 0,
        "proc": proc,
    }
    with LOCK:
        JOBS[job_id] = job
    thread = threading.Thread(target=_monitor, args=(job,), daemon=True)
    thread.start()
    return job_id


def status(job_id):
    """Öffentlicher Zustand eines Auftrags; unbekannte Kennungen sind ein Fehler."""
    with LOCK:
        job = JOBS.get(str(job_id))
        if job is None:
            return {
                "id": str(job_id),
                "state": "error",
                "script": "",
                "message": "Unbekannter Auftrag.",
            }
        return _public(job)


def cancel(job_id):
    """Bricht einen laufenden Auftrag ab; beendete Aufträge bleiben unverändert."""
    with LOCK:
        job = JOBS.get(str(job_id))
        if job is None:
            return {
                "id": str(job_id),
                "state": "error",
                "script": "",
                "message": "Unbekannter Auftrag.",
            }
        if job["state"] != "running":
            return _public(job)
        job["cancelled"] = True
        proc = job["proc"]
    _stop(proc)
    with LOCK:
        if job["state"] == "running":
            job["state"] = "cancelled"
            job["message"] = "Abgebrochen."
            job["ended"] = time.time()
        return _public(job)
