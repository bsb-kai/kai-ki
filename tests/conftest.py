"""Gemeinsam für alle Prüfungen: nie die Modellliste aus dem Netz holen, nie die echte ~/Library anfassen."""
import os

os.environ.setdefault("KAI_KI_OHNE_LISTE", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# 0.1.53: Prüfungen gehen NIE ins Internet. „beispiel.de“ gibt es dort wirklich — die Hintergrund-Abläufe der App (Aufträge, Fernbedienung,
# Sicherung) riefen die erfundene Adresse tatsächlich an und standen danach als „1 unerwartet“ in der Aktivität. Namen werden nicht aufgelöst.
import socket  # noqa: E402

_aufloesen = socket.getaddrinfo


def _nur_dieser_rechner(host, *a, **k):
    h = host.decode("ascii", "replace") if isinstance(host, bytes) else host
    if h and not h.replace(".", "").isdigit() and ":" not in h and h.lower() not in ("localhost", socket.gethostname().lower()):
        raise socket.gaierror(socket.EAI_NONAME, "Prüfung ohne Internet")
    return _aufloesen(host, *a, **k)


socket.getaddrinfo = _nur_dieser_rechner
