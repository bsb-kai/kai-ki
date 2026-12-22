"""„Nach neuer Version suchen“ (KAI KI 0.1.48, Peter 19.12. — wie in Protokoll KI 0.1.8): nur auf Knopfdruck ins Netz (GitHub surfer2005/kai-ki, öffentliche
Veröffentlichungen). Gefunden → laden, Prüfsumme (GitHub assets[].digest, sha256) vergleichen, entpacken (ditto, behält die
App-Struktur), alte App in den Papierkorb, neue an dieselbe Stelle, neu starten. Darf die App dort nicht schreiben (kein Admin),
öffnet sie den Ordner mit der neuen Fassung — dann von Hand in „Programme“ ziehen.

Weil die App die Datei selbst lädt, trägt sie keine „aus dem Internet geladen“-Markierung — macOS fragt beim Update nicht nach."""
from __future__ import annotations

import hashlib
import os
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import __version__, ausgabe

AGENT = "KAI-KI"
API = "https://api.github.com/repos/surfer2005/kai-ki/releases/latest"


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


def ersetzen(neu: Path, alt: Path) -> Path:
    """Alte App in den Papierkorb, neue an dieselbe Stelle → Pfad der neuen App. Kein Schreibrecht → UpdateFehler (Aufrufer zeigt die
    neue App im Finder)."""
    ziel = Path(alt)
    if not ziel.parent.exists() or not os.access(ziel.parent, os.W_OK):
        raise UpdateFehler(f"Keine Berechtigung für „{ziel.parent}“ — bitte die neue App von Hand nach „Programme“ ziehen.")
    if ziel.exists():
        if not in_papierkorb(ziel):
            raise UpdateFehler("Die alte App ließ sich nicht in den Papierkorb legen.")
    shutil.move(str(neu), str(ziel))
    return ziel


def neu_starten(app: Path) -> None:
    """Neue App öffnen, sobald diese beendet ist (kleines Hilfsskript wartet 2 s)."""
    subprocess.Popen(["/bin/sh", "-c", f'sleep 2; open -n "{app}"'], start_new_session=True)
