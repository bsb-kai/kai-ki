"""Einstellungen und Ablage der App (~/Library/Application Support/KAI-KI bzw. „KAI KI Partner“, s. ausgabe.py)."""
import json
import os
from pathlib import Path

from . import ausgabe, katalog

ORDNER = ausgabe.ordner()                      # eigene Ablage dieser Ausgabe
GEMEINSAM = ausgabe.gemeinsam()                # Modelle, llama.cpp, Gewichte von Stimme/Mikrofon — bei der Firmen-App = ORDNER
DATEI = ORDNER / "einstellungen.json"

# Antwortmodelle (Bildmodelle im GGUF-Format): Angaben aus modelle.json (katalog.py) — eingebaut, ergänzt um die zuletzt geholte Liste.
# „bytes“ = Downloadgröße (Modell + Bildteil), „ram“ = Mindestspeicher des Macs in GB, „args“ = zusätzliche Schalter für llama-server,
# „denken_aus“ = Modell denkt sonst erst nach → für Belege und Chat abgeschaltet. Alle Module halten dieses eine Wörterbuch fest.
katalog.starten(ORDNER)
MODELLE = katalog.MODELLE
# Eigenes, auf KAI nachtrainiertes Modell („Weg 3“, Ordner training/): liegt als Datei im Modell-Ordner, kein Download.
# Erscheint in der Auswahl erst, wenn das Training (Reiter „Training“) die Datei abgelegt hat. Den Bildteil (mmproj) nimmt es vom Grundmodell.
MODELLE["kai-eigen"] = {"name": "KAI angepasst", "text": "eigenes Training", "datei": "kai-eigen.gguf", "basis": "qwen35-9b",
                        "groesse": "liegt auf dem Mac", "angeboten": True, "bytes": 0, "args": ["--reasoning", "off"], "denken_aus": True}
if ausgabe.PARTNER:     # das eigene, auf Daten der Firmen-KAI trainierte Modell gibt es in der Partner-Ausgabe nicht (auch nicht aus KAI)
    MODELLE.pop("kai-eigen")
VORGABE_MODELL = "qwen35-9b"   # Vergleich 17.11.: so genau wie Q8, rund 30 % schneller
PARTNER_START = "qwen35-35b-a3b"   # 0.1.50: Partner-Ausgabe nimmt es von selbst, wenn es auf dem Mac liegt und noch nichts gewählt ist


def startmodell_festlegen(cfg: dict, auf_dem_mac, ram: int | None = None, partner: bool | None = None) -> bool:
    """Antwortmodell beim Start, solange noch keine eigene Wahl gespeichert ist: in der Partner-Ausgabe „Qwen3.5 35B-A3B“, wenn es auf
    dem Mac liegt und der Arbeitsspeicher reicht (cfg bekommt dann „modell“, True = speichern) — sonst bleibt alles wie bisher (Vorgabe 9B).
    Eine Wahl bleibt immer."""
    partner = ausgabe.PARTNER if partner is None else partner
    if not partner or cfg.get("modell") or PARTNER_START not in MODELLE:
        return False
    if not auf_dem_mac(f"llm:{PARTNER_START}") or (ram or 0) < (MODELLE[PARTNER_START].get("ram") or 0):
        return False
    cfg["modell"] = PARTNER_START
    return True
EIGEN_ORDNER = GEMEINSAM / "modelle"


def eigenes_modell(key: str) -> Path | None:
    """Datei eines eigenen Modells (nur Einträge mit „datei“), sonst None."""
    m = MODELLE.get(key) or {}
    return EIGEN_ORDNER / m["datei"] if m.get("datei") else None


def eigenes_info() -> dict:
    """Angaben des Trainings zum eigenen Modell (Datum, Beispiele, Grundmodell) — leer, wenn keine."""
    try:
        return json.loads((EIGEN_ORDNER / "kai-eigen.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def modelle_verfuegbar() -> dict:
    """Modelle für die Auswahl: alle zum Herunterladen + eigene, sofern die Datei schon da ist."""
    raus = {}
    for k, m in MODELLE.items():
        if m.get("datei"):
            f = eigenes_modell(k)
            if not (f and f.is_file()):
                continue
            stand = eigenes_info().get("datum", "")
            m = {**m, "text": f"{m.get('text', '')}{', Stand ' + stand if stand else ''}"}
        raus[k] = m
    return raus


def verbindungen(cfg: dict) -> list:
    """Verbindungen zu KAI (z. B. Test und Produktion) — ältere Einstellungen mit nur einer werden übernommen."""
    v = cfg.get("verbindungen")
    if v is None and cfg.get("token") and cfg.get("kai_url"):
        v = [{"kai_url": cfg["kai_url"], "token": cfg["token"], "name": cfg.get("name", "")}]
    return [x for x in (v or []) if x.get("kai_url") and x.get("token")]


def bezeichnung(url: str) -> str:
    """Kurzname einer Verbindung: „Test“ für …/test, sonst der Rechnername der Adresse (0.1.50: keine feste Adresse mehr im Code)."""
    from urllib.parse import urlparse
    u = urlparse(url or "")
    if u.path.rstrip("/").lower().endswith("/test"):
        return "Test"
    return u.netloc or url


def _geladen_datei() -> Path:
    return ORDNER / "modelle-geladen.json"


def geladen_liste() -> dict:
    """Modelle, die schon einmal vollständig geladen oder gestartet wurden (0.1.27) — Rückhalt, falls die Dateisuche ein Modell nicht
    erkennt (andere llama.cpp-Ablage): {id: Zeitpunkt}."""
    try:
        return json.loads(_geladen_datei().read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def geladen_merken(mid: str, ja: bool = True) -> None:
    import time
    d = geladen_liste()
    if ja:
        d[mid] = time.strftime("%Y-%m-%d %H:%M:%S")
    else:
        d.pop(mid, None)
    try:
        ORDNER.mkdir(parents=True, exist_ok=True)
        _geladen_datei().write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
    except OSError:
        pass


def laden() -> dict:
    try:
        return json.loads(DATEI.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def speichern(daten: dict) -> None:
    ORDNER.mkdir(parents=True, exist_ok=True)
    tmp = DATEI.with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, ensure_ascii=False, indent=2), "utf-8")
    os.chmod(tmp, 0o600)          # enthält den Geräte-Schlüssel
    tmp.replace(DATEI)
