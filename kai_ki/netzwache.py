"""Verbindungen nach außen (0.1.46, Peter 2026-12-14): die App auf dem Mac mini soll nachweislich nur mit KAI sprechen.

Zwei Teile:
1. **Kein stilles Nachfragen:** die Sprach-, Stimm- und Modellbibliotheken (huggingface_hub, mlx-lm, mlx-whisper, mlx-audio,
   transformers) fragen beim Start eines Modells bei Hugging Face nach neueren Fassungen, auch wenn das Modell schon auf dem Mac liegt.
   `OFFLINE` schaltet das ab — für die App selbst und jeden Hilfsprozess, der ein Modell lädt oder startet (`kind_env(offline=True)`).
   Ausnahme: der ausdrückliche Ladevorgang unter Einstellungen → Modell (und der Vorab-Download im Training) — der
   holt die Dateien und läuft deshalb mit Netz (`kind_env(offline=False, freigabe=…)`).
   Ebenfalls ausdrücklich erlaubt: die Modellliste (`modelle.json` aus dem öffentlichen Repository der App, katalog.py) — sie wird beim
   Start und beim Öffnen von Einstellungen → Modell geholt, es wird nichts mitgeschickt.
2. **Protokoll:** der Netz-Haken (netzhaken.py) schreibt jede ausgehende Verbindung der App und ihrer Python-Hilfsprozesse nach
   `verbindungen/verbindungen.jsonl` (gemeinsam, je Ziel/Teil gesammelt, ab 5 MB rotiert, Einträge älter als 30 Tage fallen beim
   Start weg). `eintraege()` liest es für die Aktivität, `zusammenfassung()` für das Lebenszeichen an KAI (`info.verbindungen`).
Keine Sperre: der Haken verhindert und verzögert nichts."""
import json
import os
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlparse

from . import netzhaken
from . import einstellungen

OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
           "DO_NOT_TRACK": "1", "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1", "LLAMA_OFFLINE": "1"}
AUFBEWAHREN_TAGE = 30
ZUSAMMENFASSUNG_TAGE = 7
MAX_ZIELE = 50


def ordner() -> Path:
    return einstellungen.ORDNER / "verbindungen"


def protokoll_datei() -> Path:
    return ordner() / "verbindungen.jsonl"


def erlaubt_datei() -> Path:
    return ordner() / "kai-adressen.json"


def haken_ordner() -> Path:
    return ordner() / "haken"


def haken():
    return netzhaken.laden()


def freigabe(grund: str, teil: str | None = None):
    """Ausdrücklicher Vorgang in diesem Faden (z. B. „Laden (Modelle)“) — Verbindungen gelten dann als erlaubt, mit diesem Grund."""
    try:
        return haken().freigabe(grund, teil)
    except Exception:  # noqa: BLE001
        return nullcontext()


def kai_hosts(verbindungen: list) -> list[str]:
    """Rechnernamen der gekoppelten KAI-Adressen (Produktion, Test): „https://kai.beispiel.de/test“ → „kai.beispiel.de“."""
    raus = []
    for v in verbindungen or []:
        url = v.get("kai_url") if isinstance(v, dict) else v
        h = (urlparse(str(url or "")).hostname or "").lower()
        if h and h not in raus:
            raus.append(h)
    return raus


def kai_adressen_setzen(verbindungen: list) -> None:
    """Die erlaubten KAI-Rechner ablegen — App und Hilfsprozesse lesen sie (der Haken prüft alle 10 s, ob sich die Datei geändert hat)."""
    try:
        try:   # im eigenen Prozess sofort gültig (nicht erst nach dem nächsten Blick in die Datei)
            haken().kai_setzen(kai_hosts(verbindungen))
        except Exception:  # noqa: BLE001
            pass
        ordner().mkdir(parents=True, exist_ok=True)
        p = erlaubt_datei(); tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"hosts": kai_hosts(verbindungen), "stand": time.strftime("%Y-%m-%d %H:%M:%S")}), "utf-8")
        tmp.replace(p)
    except OSError:
        pass


def haken_ablegen() -> Path:
    """sitecustomize.py für die Hilfsprozesse (nur schreiben, wenn sie abweicht)."""
    d = haken_ordner(); d.mkdir(parents=True, exist_ok=True)
    f = d / "sitecustomize.py"
    try:
        alt = f.read_text("utf-8")
    except OSError:
        alt = None
    if alt != netzhaken.QUELLE:
        tmp = f.with_suffix(".tmp"); tmp.write_text(netzhaken.QUELLE, "utf-8"); tmp.replace(f)
    return d


def einrichten(verbindungen: list | None = None) -> None:
    """Beim Start der App: Haken ablegen und im eigenen Prozess einschalten, Offline-Schalter setzen, alte Einträge aufräumen."""
    try:
        ordner().mkdir(parents=True, exist_ok=True)
        haken_ablegen()
        kai_adressen_setzen(verbindungen or [])
        aufraeumen()
        os.environ.update(OFFLINE)                  # Vorgabe für alles, was die App startet; Laden nimmt sie ausdrücklich heraus
        h = haken()
        h.konfigurieren(str(protokoll_datei()), str(erlaubt_datei()), "App", "", kai_hosts=kai_hosts(verbindungen or []))
        h.installieren()
        beginn = ordner() / "beginn.txt"
        if not beginn.exists():
            beginn.write_text(str(int(time.time())), "utf-8")
    except Exception:  # noqa: BLE001 — Protokollieren darf die App nie aufhalten
        pass


def kind_env(env: dict | None = None, teil: str = "Hilfsprozess", freigabe: str | None = None, offline: bool = True) -> dict:
    """Umgebung für einen Python-Hilfsprozess: Haken per PYTHONPATH (sitecustomize.py), Teil, ggf. Freigabe, Offline-Schalter."""
    e = dict(os.environ if env is None else env)
    try:
        d = str(haken_ablegen())
    except OSError:
        d = str(haken_ordner())
    alt = e.get("PYTHONPATH", "")
    e["PYTHONPATH"] = d + (os.pathsep + alt if alt and d not in alt.split(os.pathsep) else "")
    e["KAI_KI_NETZ_PROTOKOLL"] = str(protokoll_datei())
    e["KAI_KI_NETZ_ERLAUBT"] = str(erlaubt_datei())
    e["KAI_KI_TEIL"] = teil
    if freigabe:
        e["KAI_KI_FREIGABE"] = freigabe
    else:
        e.pop("KAI_KI_FREIGABE", None)
    if offline:
        e.update(OFFLINE)
    else:
        for k in OFFLINE:
            e.pop(k, None)
    return e


def jetzt_schreiben() -> None:
    try:
        haken().schreiben()
    except Exception:  # noqa: BLE001
        pass


# ---------- Lesen (Aktivität, Lebenszeichen) ----------
def _zeilen(pfade) -> list[dict]:
    raus = []
    for p in pfade:
        try:
            with open(p, encoding="utf-8") as f:
                for z in f:
                    try:
                        d = json.loads(z)
                    except ValueError:
                        continue
                    if isinstance(d, dict) and d.get("ziel"):
                        raus.append(d)
        except OSError:
            continue
    return raus


def _dateien() -> list[Path]:
    p = protokoll_datei()
    return [p.with_name(p.name + ".1"), p]


def aufraeumen(tage: int = AUFBEWAHREN_TAGE, jetzt: float | None = None) -> int:
    """Einträge älter als `tage` entfernen (beim Start der App) → Zahl entfernter Zeilen."""
    grenze = (jetzt or time.time()) - tage * 86400
    weg = 0
    for p in _dateien():
        if not p.exists():
            continue
        alle = _zeilen([p])
        bleiben = [d for d in alle if (d.get("zuletzt") or 0) >= grenze]
        if len(bleiben) == len(alle):
            continue
        weg += len(alle) - len(bleiben)
        try:
            tmp = p.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in bleiben), "utf-8"); tmp.replace(p)
        except OSError:
            pass
    return weg


def eintraege(tage: int = ZUSAMMENFASSUNG_TAGE, jetzt: float | None = None) -> list[dict]:
    """Je Ziel, Port, Teil und Einstufung zusammengefasst (neueste zuerst, unerwartete vorn):
    [{ziel, ip, port, teil, erlaubt, grund, anzahl, erst, zuletzt}]."""
    grenze = (jetzt or time.time()) - tage * 86400
    sammel: dict = {}
    for d in _zeilen(_dateien()):
        if (d.get("zuletzt") or 0) < grenze:
            continue
        k = (str(d.get("ziel")), int(d.get("port") or 0), str(d.get("teil") or ""), bool(d.get("erlaubt")), str(d.get("grund") or ""))
        e = sammel.get(k)
        if e is None:
            sammel[k] = {"ziel": k[0], "ip": d.get("ip") or "", "port": k[1], "teil": k[2], "erlaubt": k[3], "grund": k[4],
                         "anzahl": int(d.get("anzahl") or 0), "erst": d.get("erst") or 0, "zuletzt": d.get("zuletzt") or 0}
        else:
            e["anzahl"] += int(d.get("anzahl") or 0)
            e["erst"] = min(e["erst"], d.get("erst") or e["erst"])
            if (d.get("zuletzt") or 0) > e["zuletzt"]:
                e["zuletzt"] = d.get("zuletzt"); e["ip"] = d.get("ip") or e["ip"]
    return sorted(sammel.values(), key=lambda e: (e["erlaubt"], -e["zuletzt"]))


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) if t else ""


def seit(jetzt: float | None = None, tage: int = ZUSAMMENFASSUNG_TAGE) -> float:
    """Ab wann die Zahlen gelten: Beginn des Fensters, frühestens seit die App protokolliert."""
    grenze = (jetzt or time.time()) - tage * 86400
    try:
        beginn = float((ordner() / "beginn.txt").read_text("utf-8").strip())
    except (OSError, ValueError):
        beginn = jetzt or time.time()
    return max(grenze, beginn)


def zusammenfassung(tage: int = ZUSAMMENFASSUNG_TAGE, max_ziele: int = MAX_ZIELE, jetzt: float | None = None) -> dict:
    """Für das Lebenszeichen an KAI (`info.verbindungen`): {seit, tage, unerwartet, ziele: [{ziel, port, teil, anzahl, zuletzt, erlaubt,
    grund}]} — die letzten `tage` Tage, höchstens `max_ziele` Ziele (unerwartete zuerst). `unerwartet` = Zahl der unerwarteten Ziele
    (Ziel + Port), auch wenn die Liste gekürzt ist."""
    alle = eintraege(tage, jetzt)
    unerwartet = {(e["ziel"], e["port"]) for e in alle if not e["erlaubt"]}
    ziele = [{"ziel": e["ziel"], "port": e["port"], "teil": e["teil"], "anzahl": e["anzahl"], "zuletzt": _iso(e["zuletzt"]),
              "erlaubt": e["erlaubt"], "grund": e["grund"]} for e in alle[:max_ziele]]
    return {"seit": _iso(seit(jetzt, tage)), "tage": tage, "unerwartet": len(unerwartet), "ziele": ziele,
            "gekuerzt": len(alle) > max_ziele}


_cache = {"zeit": 0.0, "wert": None}


def zusammenfassung_zwischengespeichert(alter_s: float = 60) -> dict | None:
    """Das Lebenszeichen geht alle 30 s je Verbindung — gelesen wird höchstens jede Minute. Fehler → None (Feld fehlt dann)."""
    try:
        if _cache["wert"] is None or time.time() - _cache["zeit"] > alter_s:
            jetzt_schreiben()
            _cache["wert"] = zusammenfassung(); _cache["zeit"] = time.time()
        return _cache["wert"]
    except Exception:  # noqa: BLE001
        return None
