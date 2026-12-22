"""Modelle der App: wofür es welche gibt, was auf dem Mac liegt, laden und entfernen (0.1.50, Seite Einstellungen → Modell).

Vier Rollen (`ROLLEN`), je Rolle genau EIN Modell (`gewaehlt`): KI-Modell (liest Belege, beantwortet Fragen — auch im Chat der App und
im Heimnetz), Stimme zum Vorlesen, Stimme für Erklärvideos, Mikrofon. Welche Modelle es gibt, steht in modelle.json (katalog.py);
gezeigt wird nur, was dieser Mac tragen kann. Geladen wird im Hintergrund (lader.py), geprüft (SHA-256) und erst dann benutzt."""
import errno
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import ausgabe, engine, katalog, netzwache, pruefung, sperre
from .einstellungen import GEMEINSAM, MODELLE, VORGABE_MODELL, geladen_merken, modelle_verfuegbar

GEMEINSAM_TEXT = engine.GEMEINSAM_TEXT        # 0.1.49: Partner-Ausgabe entfernt keine gemeinsamen Dateien
RESERVE_GB = 5                                # so viel Platz muss nach dem Laden frei bleiben
ENTWURF = "qwen-entwurf"                      # Hilfsmodell: erzeugt einmal die Männerstimme (lädt mit der ersten Stimme mit)

ROLLEN = (("ki", "KI-Modell", "liest Lieferscheine und Dokumente, beantwortet Fragen"),
          ("vorlesen", "Stimme zum Vorlesen (TTS)", "spricht die Antworten im Chat"),
          ("vertonen", "Stimme für Erklärvideos (TTS)", "spricht den Text der Filme"),
          ("mikrofon", "Mikrofon", "macht aus Sprache Text"))
FELD = {"ki": "modell", "vorlesen": "vorlese_modell", "vertonen": "vertonungs_modell", "mikrofon": "mikrofon_modell"}   # in den Einstellungen
VORGABE = {"ki": VORGABE_MODELL, "vorlesen": "qwen-klon", "vertonen": "qwen-klon", "mikrofon": "whisper"}


def _zeile(mid: str, m: dict, text: str) -> dict:
    return {"id": mid, "name": m["name"], "text": text, "gb": m.get("gb") or 0, "ram": m.get("ram"), "eigen": bool(m.get("datei")),
            "angeboten": m.get("angeboten", True), "llama_min": m.get("llama_min")}


def eintraege(rolle: str | None = None) -> list[dict]:
    """Alle bekannten Modelle einer Rolle (ohne Rolle: aller Rollen, jedes einmal) in der Reihenfolge der Liste."""
    raus = []
    if rolle in (None, "ki"):
        folge = {k: i for i, k in enumerate(katalog.reihenfolge())}
        raus += [_zeile(f"llm:{k}", m, m.get("text", "")) for k, m in
                 sorted(modelle_verfuegbar().items(), key=lambda km: folge.get(km[0], -1))]
    for k in katalog.reihenfolge():
        m = katalog.SPRACH.get(k)
        if m and k != ENTWURF and (rolle is None or rolle in m["texte"]):
            raus.append(_zeile(k, m, m["texte"].get(rolle) or next(iter(m["texte"].values()))))
    return raus


def eintrag(mid: str) -> dict | None:
    if mid == ENTWURF:
        return _zeile(mid, katalog.SPRACH[mid], "")
    return next((e for e in eintraege() if e["id"] == mid), None)


def name(mid: str) -> str:
    return (eintrag(mid) or {}).get("name", mid)


def passt(e: dict, ram: int | None) -> bool:
    """Kann dieser Mac das Modell benutzen (Arbeitsspeicher, Fassung des Rechenprogramms)?"""
    return (not e.get("ram") or (ram or 0) >= e["ram"]) and \
        pruefung.llama_nummer(e.get("llama_min")) <= pruefung.llama_nummer(pruefung.LLAMA["tag"])


def zur_auswahl(rolle: str, ram: int | None, benutzt: str | None = None, da=None) -> list[dict]:
    """Was die Seite „Modell“ zeigt: angebotene Modelle, die dieser Mac tragen kann — dazu, was schon auf dem Mac liegt oder benutzt
    wird (`nehmbar` = darf gewählt werden)."""
    da = da or auf_dem_mac
    raus = []
    for e in eintraege(rolle):
        p = passt(e, ram)
        if e["id"] == benutzt or (p and e["angeboten"]) or da(e["id"]):
            raus.append({**e, "nehmbar": p})
    return raus


# ---------- Welches Modell arbeitet in welcher Rolle ----------
def gewaehlt(cfg: dict, rolle: str) -> str:
    """Gewähltes Modell einer Rolle (Modell-ID) — ohne gültige Wahl die Vorgabe."""
    v = cfg.get(FELD[rolle])
    if rolle == "ki":
        return f"llm:{v if v in MODELLE else VORGABE['ki']}"
    return v if isinstance(v, str) and rolle in (katalog.SPRACH.get(v) or {}).get("texte", {}) else VORGABE[rolle]


def waehlen(cfg: dict, rolle: str, mid: str) -> None:
    cfg[FELD[rolle]] = mid[4:] if rolle == "ki" else mid


def sprech_modell(cfg: dict, zweck: str) -> str:
    """Modell für einen Sprechauftrag: das gewählte; liegt es (noch) nicht auf dem Mac, aber ein anderes für diesen Zweck, das."""
    m = gewaehlt(cfg, zweck)
    if auf_dem_mac(m):
        return m
    return next((e["id"] for e in eintraege(zweck) if auf_dem_mac(e["id"])), m)


def benutzt(cfg: dict) -> set[str]:
    """Alle gerade gewählten Modelle — sie lassen sich nicht entfernen."""
    return {gewaehlt(cfg, r) for r, _t, _w in ROLLEN}


def uebernehmen(cfg: dict) -> bool:
    """Einmal nach dem Update auf 0.1.50: die Wahl ausdrücklich machen, die bis 0.1.49 die App selbst traf („Qwen3-TTS schnell“ liest
    vor, sobald es auf dem Mac liegt), und den Schalter „Stimme geladen halten“ übersetzen: war er ausdrücklich aus, ging Vorlesen
    nicht — dann bleibt „Antworten vorlesen“ aus. Alles andere (Kopplungen, Modell, Heimnetz, Umschalten …) bleibt, wie es ist."""
    if cfg.get("stand_0150"):
        return False
    cfg["stand_0150"] = True
    if not cfg.get(FELD["vorlesen"]):
        cfg[FELD["vorlesen"]] = next((m for m in ("qwen-schnell", "qwen-klon") if auf_dem_mac(m)), VORGABE["vorlesen"])
    if not cfg.get(FELD["vertonen"]):
        cfg[FELD["vertonen"]] = VORGABE["vertonen"]
    if cfg.get("vorlesen_vorladen") is False:
        from .sprecher_wahl import kai_aufgaben
        cfg["kai_aufgaben"] = {**kai_aufgaben(cfg), "vorlesen": False}
        if isinstance(cfg.get("heimnetz"), dict):
            cfg["heimnetz"] = {**cfg["heimnetz"], "vorlesen": False}
    return True


# ---------- Was auf dem Mac liegt ----------
def _ablage(mid: str) -> tuple[Path, Path, object, Path]:
    """Stimme/Mikrofon: (Ordner der Gewichte, Python der Umgebung, Modul, Protokoll des Ladens)."""
    if "mikrofon" in katalog.SPRACH[mid]["texte"]:
        from . import hoerer as h
        return h.HF, h.PYTHON, h, h.HOERER / "laden.log"
    from . import sprecher_qwen as q
    return q.HF, q.PYTHON, q, q.QWEN / "laden.log"


def auf_dem_mac(mid: str) -> bool:
    """Liegt das Modell vollständig auf dem Mac (alle Dateien in voller Größe)?"""
    if mid.startswith("llm:"):
        return engine.auf_dem_mac(mid[4:])
    if mid == "chatterbox":
        from . import umgebung
        return umgebung.chatterbox_da()
    if mid not in katalog.SPRACH:
        return False
    return pruefung.hub_vollstaendig(_ablage(mid)[0], katalog.SPRACH[mid]["repo"])


def gb_text(b: float) -> str:
    """1.234.567.890 Bytes → „1,2“ (nur die Zahl, deutsch)."""
    return f"{b / 1e9:.1f}".replace(".", ",")


STILL_S = 180                        # so lange ohne neue Bytes → „hängt“ melden (Peter 02.12.: „lädt, aber kein Fortschritt“)


def _snapshot(python: Path, hf_home: Path, repo: str, fortschritt, erwartet_gb: float, halt: threading.Event, log: Path) -> None:
    """Modell eines Sprechers/Hörers mit dessen eigener Python-Umgebung herunterladen (huggingface_hub — genau der Zwischenspeicher,
    den mlx-audio bzw. mlx-whisper beim Start benutzt). Ausgaben gehen in `log` (nie in eine ungelesene Leitung); steht der Download
    STILL_S Sekunden, sagt der Stand das, statt bei 0 % zu bleiben."""
    # Feste Revision, kein ausführbarer Inhalt; refs/main (danach sucht der Dienst ohne Netz) erst schreiben, wenn alles da ist
    code = ("import sys\nfrom pathlib import Path\nfrom huggingface_hub import snapshot_download\n"
            "p = Path(snapshot_download(sys.argv[1], revision=sys.argv[2], ignore_patterns=['*.py', '*.bin', '*.pt', '*.pth', '*.pkl']))\n"
            "r = p.parent.parent / 'refs'; r.mkdir(exist_ok=True); (r / 'main').write_text(p.name)\nprint(p, flush=True)\n")
    revision = (pruefung.SPRACH_QUELLEN.get(repo) or {}).get("revision") or "main"
    hf_home.mkdir(parents=True, exist_ok=True)
    anfang = engine.ordner_bytes(hf_home)
    # 0.1.46: der EINE ausdrückliche Weg, der Sprach-/Hörmodelle holt — deshalb mit Netz (ohne Offline-Schalter), protokolliert als
    # erlaubter Vorgang „Laden (Modelle)“
    env = netzwache.kind_env({**os.environ, "HF_HOME": str(hf_home), "HF_HUB_DISABLE_PROGRESS_BARS": "1"}, teil="Lader",
                             freigabe="Laden (Modelle)", offline=False)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} Laden {repo} nach {hf_home}\n"); f.flush()
        proc = subprocess.Popen([str(python), "-c", code, repo, revision], env=env, stdout=f, stderr=subprocess.STDOUT)
        vorher, geaendert, beginn = anfang, time.time(), time.time()
        try:
            while proc.poll() is None:
                if halt.is_set():
                    proc.terminate(); raise RuntimeError("abgebrochen")
                jetzt = engine.ordner_bytes(hf_home)
                if jetzt != vorher:
                    vorher, geaendert = jetzt, time.time()
                neu = max(0, jetzt - anfang)
                pz = min(99, int(neu * 100 / (erwartet_gb * 1e9))) if erwartet_gb else 0
                text = (f"Download {gb_text(neu)} von ca. {gb_text(erwartet_gb * 1e9)} GB ({pz} %)"
                        + engine.tempo_text(neu, int(erwartet_gb * 1e9), time.time() - beginn))
                still = int(time.time() - geaendert)
                if still >= STILL_S:
                    text += f" — seit {still // 60} min kein Fortschritt (Netz? Protokoll: {log.name})"
                fortschritt(text, pz)
                time.sleep(1)
            if proc.returncode != 0:
                f.flush()
                raise RuntimeError(f"Download fehlgeschlagen (Code {proc.returncode}) — " + _ende(log))
        finally:
            if proc.poll() is None:
                proc.kill()


def _ende(log: Path, n: int = 300) -> str:
    try:
        return log.read_text("utf-8", errors="replace")[-n:].strip()
    except OSError:
        return f"siehe {log}"


def _mit_laden(mid: str) -> list[str]:
    """Was zu diesem Modell gehört und noch fehlt. Die erste Stimme bringt das Hilfsmodell mit, das einmal die Männerstimme erzeugt."""
    ids = [mid]
    if any(z in (katalog.SPRACH.get(mid) or {}).get("texte", {}) for z in katalog.SPRACHE):
        from .sprecher_wahl import _referenz_da
        if not _referenz_da() and ENTWURF in katalog.SPRACH:
            ids.append(ENTWURF)
    return [i for i in ids if not auf_dem_mac(i)]


def _gb(mid: str) -> float:
    return (MODELLE.get(mid[4:]) if mid.startswith("llm:") else katalog.SPRACH.get(mid) or {}).get("gb") or 0


def platz_pruefen(ids: list[str], frei: int | None = None) -> None:
    """Reicht der Platz? (Angefangenes zählt als schon belegt) — sonst EngineFehler mit klarem Satz."""
    ordner = GEMEINSAM
    while not ordner.exists():
        ordner = ordner.parent
    frei = shutil.disk_usage(ordner).free if frei is None else frei
    schon = sum(engine.teil_bytes_modell(i[4:]) for i in ids if i.startswith("llm:"))
    noetig = max(0, sum(_gb(i) for i in ids) * 1e9 - schon) + RESERVE_GB * 1e9
    if frei < noetig:
        raise engine.EngineFehler(f"Zu wenig Platz auf dem Mac: {gb_text(frei)} GB frei, gebraucht werden {gb_text(noetig)} GB.")


def fehler_text(e: BaseException) -> str:
    """Kurzer deutscher Satz zu einem Fehler beim Laden (steht in der Zeile des Modells)."""
    import requests
    t = str(e) or e.__class__.__name__
    if (isinstance(e, OSError) and e.errno == errno.ENOSPC) or "No space left" in t:
        return "Zu wenig Platz auf dem Mac."
    if isinstance(e, requests.RequestException) or "unterbrochen" in t or "ConnectionError" in t or "Max retries" in t:
        return "Die Verbindung zum Netz ist abgerissen. „Laden“ macht dort weiter."
    return t


def laden(mid: str, fortschritt=lambda text, prozent: None, halt: threading.Event | None = None) -> None:
    """Ein Modell auf den Mac holen und prüfen — ohne es zu starten (im Hintergrund)."""
    halt = halt or threading.Event()
    melden = lambda t: fortschritt(t, None)  # noqa: E731
    if mid == "chatterbox" or not (mid[4:] in MODELLE if mid.startswith("llm:") else mid in katalog.SPRACH):
        raise ValueError(f"Unbekanntes Modell: {mid}")
    ids = _mit_laden(mid)
    if ids:
        platz_pruefen(ids)
    gesamt, vorher = sum(_gb(i) for i in ids) or 1, 0.0
    for i in ids:
        anteil = _gb(i)

        def stand(text, prozent, davor=vorher, anteil=anteil):
            fortschritt(text, None if prozent is None else min(99, int((davor + anteil * prozent / 100) * 100 / gesamt)))
        if i.startswith("llm:"):
            engine.herunterladen(i[4:], fortschritt=stand, halt=halt, melden=melden)
        else:
            hf, python, modul, log = _ablage(i)
            modul.einrichten(melden)
            with sperre.laden(hf, halt=halt, warten=lambda: fortschritt("Die andere KAI-KI-App lädt gerade — wartet …", None)):
                if not auf_dem_mac(i):                    # inzwischen von der anderen App geladen → nichts mehr zu tun
                    _snapshot(python, hf, katalog.SPRACH[i]["repo"], stand, anteil, halt, log)
        vorher += anteil
    # Erst geprüft gilt es: Antwortmodelle prüft herunterladen() beim Laden, hier (auch für schon Vorhandenes) noch einmal alle Dateien —
    # aus dem Zwischenspeicher der Prüfsummen, liest also nichts doppelt
    if mid.startswith("llm:"):
        if mid[4:] in pruefung.QUELLEN:
            pruefung.modell_pruefen(mid[4:], engine.MODELL_ORDNER, lambda t, _p: melden(t))
    else:
        for i in dict.fromkeys([mid, *ids]):
            hf, _python, modul, _log = _ablage(i)
            try:
                modul.gewichte_pruefen(hf, katalog.SPRACH[i]["repo"])
            except Exception:                          # falsche Prüfsumme: verwerfen, sonst gälte es als „auf dem Mac“
                if not ausgabe.PARTNER or i in ids:
                    shutil.rmtree(hf / "hub" / ("models--" + katalog.SPRACH[i]["repo"].replace("/", "--")), ignore_errors=True)
                raise
    geladen_merken(mid)


def entfernen(mid: str) -> int:
    """Modell vom Mac löschen → freigegebene Bytes. Ob es gerade benutzt wird, prüft der Aufrufer."""
    if ausgabe.PARTNER and mid != "chatterbox":
        raise engine.EngineFehler(GEMEINSAM_TEXT)
    if mid.startswith("llm:"):
        return engine.entfernen(mid[4:])
    geladen_merken(mid, False)
    if mid == "chatterbox":                       # ganz: Modell, eigene Umgebung, Marke, Protokoll, nur-eigene Pakete (umgebung.py)
        from . import umgebung
        return umgebung.chatterbox_entfernen()
    if mid not in katalog.SPRACH:
        return 0

    def weg(d: Path) -> int:
        n = engine.ordner_bytes(d) if d.exists() else 0
        shutil.rmtree(d, ignore_errors=True)
        return n
    hub = _ablage(mid)[0] / "hub"
    frei = weg(hub / ("models--" + katalog.SPRACH[mid]["repo"].replace("/", "--")))
    if mid == "qwen-klon" and ENTWURF in katalog.SPRACH:      # das Hilfsmodell braucht danach niemand mehr (die Stimme ist erzeugt)
        from .sprecher_wahl import _referenz_da
        if _referenz_da():
            frei += weg(hub / ("models--" + katalog.SPRACH[ENTWURF]["repo"].replace("/", "--")))
    return frei
