"""Ausgabe der App (0.1.49): EINE Codebasis, zwei Ausgaben, beim Bau gewählt.

- „bsb“ (Vorgabe): die bisherige App „KAI KI“ — unverändert (Name, Kennung, Ordner, Anschlüsse).
- „partner“: „KAI KI Partner“ für die Partner-Instanzen von KAI. Läuft auf demselben Mac PARALLEL zur Firmen-App und darf sie nicht
  behindern: eigener Name, eigene Bundle-ID, eigener Datenordner (Einstellungen, Kopplungen, Gespräche, Aktivität, Verbindungsprotokoll),
  eigener LaunchAgent, eigene Anschlüsse für llama-server und Heimnetz. Nichts aus dem Partner-Betrieb landet im Ordner der Firmen-App.
  GEMEINSAM sind nur die großen, unveränderlichen Dateien: Antwort-Modelle (geprüft per SHA-256, pruefung.py), llama.cpp und die
  Gewichte von Whisper/Qwen3-TTS — beide Apps sehen denselben Ordner, geladen wird nur, was fehlt, nie zwei Kopien (Sperrdatei in
  sperre.py). Training ist in der Partner-Ausgabe ausgeblendet, das eigene Modell der Firmen-App wird dort nie angeboten.

Gewählt wird über die Datei `ausgabe.txt` neben diesem Modul (der Bau legt sie ins Bündel) oder — für Tests und Starten aus der Quelle —
über die Umgebung `KAI_KI_AUSGABE`. Ohne beides: „bsb“."""
import os
import sys
from pathlib import Path

AUSGABEN = {
    "bsb": {
        "name": "KAI KI",
        "kennung": "de.bsb.kai-ki",
        "ordner": "KAI-KI",
        "port_kai": 18737, "port_chat": 18738, "port_laden": 18739,
        "port_heimnetz": 8080,
        "datei": "KAI-KI-macOS-",                 # Name der Dateien im Release (Update holt nur die eigenen)
        "update_endung": ".zip",
        "farbe": "#1F6E5C",                       # Symbol der App
        "plaetze_max": None,                      # Fragen gleichzeitig: nach Arbeitsspeicher (engine.parallel_plaetze)
        "vorlesen_vorgabe": True,                 # Vorlesen/Vertonen, solange nichts gewählt ist
        "training": True,
        "partner": False,
    },
    "partner": {
        "name": "KAI KI Partner",
        "kennung": "de.bsb.kai-ki-partner",
        "ordner": "KAI KI Partner",
        "port_kai": 18747, "port_chat": 18748, "port_laden": 18749,
        "port_heimnetz": 8081,
        "datei": "KAI-KI-Partner-macOS-",
        # NICHT „.zip“: die Firmen-App bis 0.1.48 nimmt im Release die ERSTE Datei mit „.zip“ — sie darf nie die Partner-App ziehen.
        # Inhalt ist ein ganz normales ZIP (ditto), nur die Endung ist anders.
        "update_endung": ".partner-zip",
        "farbe": "#8A3FA0",
        # Rücksicht auf die Firmen-App auf demselben Mac: höchstens zwei Fragen gleichzeitig, kein zweites Antwortmodell für den Chat,
        # Stimme standardmäßig aus, kein Training (Daten der Partner gehören nie in ein Training)
        "plaetze_max": 2,
        "vorlesen_vorgabe": False,
        "training": False,
        "partner": True,
    },
}
VORGABE = "bsb"


def _aus_datei() -> str:
    """ausgabe.txt neben diesem Modul (Quelle bzw. PyInstaller: <_MEIPASS>/kai_ki/ausgabe.txt)."""
    orte = [Path(__file__).with_name("ausgabe.txt")]
    if getattr(sys, "_MEIPASS", None):
        orte.append(Path(sys._MEIPASS) / "kai_ki" / "ausgabe.txt")
    for p in orte:
        try:
            return p.read_text("utf-8").strip().lower()
        except OSError:
            continue
    return ""


def schluessel() -> str:
    """„bsb“ oder „partner“ — Umgebung vor Datei im Bündel, Unbekanntes → Vorgabe."""
    k = (os.environ.get("KAI_KI_AUSGABE") or _aus_datei() or VORGABE).strip().lower()
    return k if k in AUSGABEN else VORGABE


KEY = schluessel()
A = AUSGABEN[KEY]
NAME = A["name"]
KENNUNG = A["kennung"]
PARTNER = A["partner"]
VORLESEN_VORGABE = A["vorlesen_vorgabe"]
TRAINING = A["training"]

_SUPPORT = Path.home() / "Library" / "Application Support"


def ordner() -> Path:
    """Eigener Datenordner dieser Ausgabe (KAI_KI_ORDNER überschreibt — Tests)."""
    return Path(os.environ.get("KAI_KI_ORDNER") or _SUPPORT / A["ordner"])


def gemeinsam() -> Path:
    """Ordner der GEMEINSAMEN Dateien (Modelle, llama.cpp, Gewichte von Stimme/Mikrofon). Firmen-App: ihr eigener Ordner (wie bisher,
    nichts zieht um). Partner-Ausgabe: der Ordner der Firmen-App (KAI_KI_GEMEINSAM überschreibt — Tests)."""
    if os.environ.get("KAI_KI_GEMEINSAM"):
        return Path(os.environ["KAI_KI_GEMEINSAM"])
    if not PARTNER:
        return ordner()
    return _SUPPORT / AUSGABEN["bsb"]["ordner"]


def update_datei(name: str) -> bool:
    """Gehört eine Release-Datei zum Update DIESER Ausgabe?"""
    return name.startswith(A["datei"]) and name.endswith(A["update_endung"])
