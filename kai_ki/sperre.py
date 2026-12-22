"""Sperrdatei im GEMEINSAMEN Ordner (0.1.49): beide Ausgaben (Firmen-App und Partner-App) laden Modelle und llama.cpp in denselben
Ordner. Wer lädt, hält die Sperre — die andere App wartet, schaut danach nach, ob die Datei inzwischen vollständig da ist, und lädt
dann nichts mehr. So entstehen weder zwei Kopien noch zwei Prozesse, die in dieselbe halbe Datei schreiben.

`fcntl.flock` gilt über Prozesse hinweg und wird vom Betriebssystem freigegeben, wenn der Prozess endet (auch bei einem Absturz) —
eine liegengebliebene Sperrdatei sperrt also nichts."""
import contextlib
import fcntl
import os
import threading
import time
from pathlib import Path

NAME = ".kai-ki-laden.lock"


class SperreBelegt(Exception):
    pass


def datei(ordner: Path) -> Path:
    return Path(ordner) / NAME


@contextlib.contextmanager
def laden(ordner: Path, warten=lambda: None, halt: threading.Event | None = None, hoechstens_s: float | None = None, takt_s: float = 1.0):
    """Sperre im Ordner halten. Ist sie belegt, ruft `warten()` (einmal, für den Hinweis „die andere App lädt gerade …“) und versucht
    es alle `takt_s` Sekunden wieder — bis `halt` gesetzt ist (→ SperreBelegt) oder `hoechstens_s` um ist (→ SperreBelegt)."""
    Path(ordner).mkdir(parents=True, exist_ok=True)
    fd = os.open(datei(ordner), os.O_RDWR | os.O_CREAT, 0o644)
    beginn, gemeldet = time.monotonic(), False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not gemeldet:
                    warten(); gemeldet = True
                if halt is not None and halt.is_set():
                    raise SperreBelegt("abgebrochen") from None
                if hoechstens_s is not None and time.monotonic() - beginn > hoechstens_s:
                    raise SperreBelegt("Die andere KAI-KI-App lädt gerade — später noch einmal versuchen.") from None
                time.sleep(takt_s)
        try:
            os.ftruncate(fd, 0); os.write(fd, f"{os.getpid()}\n".encode())
        except OSError:
            pass
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def belegt(ordner: Path) -> bool:
    """Hält gerade jemand die Sperre? (nur für Anzeige/Tests)"""
    p = datei(ordner)
    if not p.exists():
        return False
    fd = os.open(p, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
