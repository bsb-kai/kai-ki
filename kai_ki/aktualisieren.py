"""„Nach neuer Version suchen“ (KAI KI 0.1.48, Peter 19.12. — wie in Protokoll KI 0.1.8): nur auf Knopfdruck ins Netz (GitHub bsb-kai/kai-ki, öffentliche
Veröffentlichungen). Gefunden → laden, Prüfsumme (GitHub assets[].digest, sha256) vergleichen, entpacken (ditto, behält die
App-Struktur), alte App in den Papierkorb, neue an dieselbe Stelle, neu starten. Darf die App dort nicht schreiben (kein Admin),
öffnet sie den Ordner mit der neuen Fassung — dann von Hand in „Programme“ ziehen.

Weil die App die Datei selbst lädt, trägt sie keine „aus dem Internet geladen“-Markierung — macOS fragt beim Update nicht nach."""
from __future__ import annotations

import hashlib
import os
import json
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

# ⚠️ Nach ersetzen() liegt an der Stelle der laufenden App schon die NEUE: was dann erst nachgeladen würde, käme aus der falschen Datei
# („incorrect header check“, Mac mini 31.12.2026 — getauscht, aber nicht neu gestartet). Deshalb hier und in fern.py KEINE Importe in Funktionen,
# die nach dem Austausch laufen (Prüfung: test_fern.py test_nach_dem_austausch_wird_nichts_nachgeladen).

from . import __version__, ausgabe

AGENT = "KAI-KI"
API = "https://api.github.com/repos/bsb-kai/kai-ki/releases/latest"


class UpdateFehler(Exception):
    pass


class FehltDatei(UpdateFehler):
    """GitHub antwortet, aber die neueste Veröffentlichung hat (noch) keine Datei für diese Ausgabe."""


def bau_pruefen(holen=None) -> str:
    """Bau-Prüfung (`--update-pruefen`): erreicht die FERTIGE App GitHub? Fehlt in der bisher neuesten Veröffentlichung nur die Datei
    DIESER Ausgabe (erste Partner-Fassung), ist das kein Fehler — die Verbindung steht."""
    try:
        return f"Update-Prüfung: ok {neueste(holen)['version']}"
    except FehltDatei:
        return f"Update-Prüfung: ok (GitHub erreichbar, noch keine Datei für {ausgabe.NAME})"


def zahlen(v: str) -> tuple:
    return tuple(int(x) for x in str(v).lstrip("vV").split(".") if x.isdigit())


def neuer(neu: str, jetzt: str = __version__) -> bool:
    return zahlen(neu) > zahlen(jetzt)


def neueste(holen=None) -> dict:
    """→ {version, zip_url, sha256, groesse, seite} der neuesten Veröffentlichung."""
    from . import netzwache
    with netzwache.freigabe("Nach neuer Version suchen", "Update"):
        if holen:
            roh = holen(API)
        else:                     # requests bringt die Zertifikate mit (certifi) — urllib fand sie in der gebauten App nicht (Peter 19.12.)
            import requests
            r = requests.get(API, headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json"}, timeout=20)
            if r.status_code != 200:
                raise UpdateFehler(f"GitHub antwortet mit {r.status_code}.")
            roh = r.content
    d = json.loads(roh)
    # 0.1.49: im Release liegen beide Ausgaben — jede holt NUR ihre eigene Datei (ausgabe.update_datei)
    z = next((a for a in d.get("assets", []) if ausgabe.update_datei(a.get("name", ""))), None)
    if not z:
        raise FehltDatei("In der neuesten Veröffentlichung fehlt die App-Datei.")
    digest = str(z.get("digest") or "")
    return {"version": str(d.get("tag_name", "")).lstrip("vV"), "zip_url": z["browser_download_url"],
            "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else "", "groesse": int(z.get("size") or 0),
            "seite": d.get("html_url", "")}


def laden(info: dict, fortschritt=lambda p: None) -> Path:
    """Zip laden und prüfen → Pfad der entpackten neuen App (in einem Zwischenordner)."""
    from . import netzwache
    if not info.get("sha256"):
        raise UpdateFehler("Für diese Fassung gibt es keine Prüfsumme — aus Sicherheitsgründen nicht automatisch installiert.")
    tmp = Path(tempfile.mkdtemp(prefix="kai-ki-update-"))
    zipf = tmp / "neu.zip"
    h = hashlib.sha256()
    with netzwache.freigabe("Neue Version laden", "Update"):
        import requests
        with requests.get(info["zip_url"], headers={"User-Agent": AGENT}, timeout=60, stream=True) as r, open(zipf, "wb") as f:
            if r.status_code != 200:
                raise UpdateFehler(f"Laden ging nicht (GitHub antwortet mit {r.status_code}).")
            gesamt, n = info.get("groesse") or 0, 0
            for b in r.iter_content(1 << 20):
                if not b:
                    continue
                f.write(b); h.update(b); n += len(b)
                if gesamt:
                    fortschritt(min(99, n * 100 // gesamt))
    if h.hexdigest() != info["sha256"]:
        raise UpdateFehler("Die geladene Datei stimmt nicht mit der Prüfsumme überein — nicht installiert.")
    r = subprocess.run(["ditto", "-x", "-k", str(zipf), str(tmp / "app")], capture_output=True, text=True)
    if r.returncode != 0:
        raise UpdateFehler("Entpacken ging nicht: " + (r.stderr or "").strip())
    app = next((tmp / "app").glob("*.app"), None)
    if not app:
        raise UpdateFehler("In der geladenen Datei ist keine App.")
    fortschritt(100)
    return app


def in_papierkorb(p: Path, papierkorb: Path | None = None) -> bool:
    """In den Papierkorb des Benutzers (nie gelöscht, nie überschrieben: „KAI KI 2.app“ …)."""
    korb = Path(papierkorb or Path.home() / ".Trash")
    try:
        korb.mkdir(exist_ok=True)
        ziel = korb / p.name
        i = 2
        while ziel.exists():
            ziel = korb / f"{p.stem} {i}{p.suffix}"; i += 1
        shutil.move(str(p), str(ziel))
        return True
    except OSError:
        return False


def schreibrecht_pruefen(alt: Path) -> None:
    ordner = Path(alt).parent
    if not ordner.exists() or not os.access(ordner, os.W_OK):
        raise UpdateFehler(f"Keine Berechtigung für „{ordner}“ — bitte die neue App von Hand nach „Programme“ ziehen.")


def ersetzen(neu: Path, alt: Path) -> Path:
    """Alte App in den Papierkorb, neue an dieselbe Stelle → Pfad der neuen App. Kein Schreibrecht → UpdateFehler (Aufrufer zeigt die
    neue App im Finder). 0.1.52: die neue App liegt zuerst fertig NEBEN der alten — scheitert das Kopieren (Platte voll), ist die alte noch da."""
    ziel = Path(alt)
    schreibrecht_pruefen(ziel)
    bereit = ziel.with_name(f".{ziel.stem}-neu{ziel.suffix}")
    try:
        if bereit.exists():
            shutil.rmtree(bereit)
        shutil.move(str(neu), str(bereit))
    except OSError as e:
        shutil.rmtree(bereit, ignore_errors=True)
        raise UpdateFehler(f"Die neue App ließ sich nicht ablegen: {e}") from e
    if ziel.exists() and not in_papierkorb(ziel):
        shutil.rmtree(bereit, ignore_errors=True)
        raise UpdateFehler("Die alte App ließ sich nicht in den Papierkorb legen.")
    os.rename(bereit, ziel)
    return ziel


def neustart_befehl(app: Path, pid: int) -> str:
    """Wartet, bis diese App beendet ist (höchstens 60 s, dann hart — sie könnte hängen), und öffnet sie neu."""
    return (f"i=0; while kill -0 {pid} 2>/dev/null && [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done; "
            f"kill -9 {pid} 2>/dev/null; sleep 1; open -n {shlex.quote(str(app))}")


def neu_starten(app: Path) -> None:
    """Neue App öffnen, sobald diese beendet ist (kleines Hilfsskript)."""
    befehl = ["/bin/sh", "-c", neustart_befehl(app, os.getpid())]
    try:
        subprocess.Popen(befehl, start_new_session=True)
    except OSError:                       # „Too many open files“: Popen braucht selbst freie Dateien, posix_spawn nicht
        os.posix_spawn("/bin/sh", befehl, dict(os.environ), setpgroup=0)
