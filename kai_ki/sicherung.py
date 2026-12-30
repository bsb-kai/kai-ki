"""Tägliche Datensicherung von KAI auf diesen Mac (0.1.53) und Schalter aus KAI.

- Die App HOLT nachts den fertigen Stand, den der KAI-Server bereitgelegt hat (Liste mit Größe und SHA-256 je Datei); der Server kommt nie
  auf den Mac. Erlaubt wird das je Gerät in KAI (Administration → KI → Geräte) durch einen Administrator.
- Je Tag ein vollständiger Ordner `<Ablage>/<System>/<JJJJ-MM-TT>/…` — man kann ihn ohne die App ansehen und kopieren. Unveränderte Dateien
  werden verlinkt statt kopiert (brauchen keinen Platz). Gebaut wird in `.unfertig`; erst nach der Prüfung bekommt der Tag seinen Namen.
  Ein abgebrochener Lauf macht dort weiter.
- Geprüft wird jede Datei (SHA-256 beim Laden bzw. beim Übernehmen aus dem Vortag) und jede Datenbank: vollständig auspacken, SQLite
  öffnen und mit quick_check prüfen. Erst dann heißt es „in Ordnung“.
- Aufräumen löscht nur eigene Tagesordner (Name = Datum, mit fertig.json), nie die neueste gute Sicherung.
- Mit Kennwort liegt alles in einem verschlüsselten Speicherbild von macOS (AES-256, hdiutil); das Kennwort steht im Schlüsselbund.
- `POST /api/ki-geraet/steuerung` alle 30 s, eigener Faden je Verbindung: Stand melden, Schalter abholen. Ältere KAI (404): alle 10 Minuten."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

TAKT_S, TAKT_ALT_S = 30, 600
WIEDER_S = 1800                                    # nach einem Fehler: halbe Stunde warten, dann neuer Versuch
RESERVE = 20 * 10 ** 9                             # so viel bleibt auf dem Mac immer frei
PRUEF_RESERVE = 12                                 # gepackte Datenbank → ausgepackt höchstens etwa das Zwölffache
TAG = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TAGE = (7, 14, 30, 60)
KONTO = "sicherung/kennwort"


class SicherungFehler(Exception):
    pass


class Gestoppt(Exception):
    pass


def ordner_vorgabe(home: Path | None = None) -> Path:
    from . import ausgabe
    return (home or Path.home()) / ("Partner-Sicherung" if ausgabe.PARTNER else "KAI-Sicherung")


def sauber(name: str) -> str:
    """Systemname aus KAI → ein einzelner, harmloser Ordnername."""
    return re.sub(r"[^A-Za-z0-9ÄÖÜäöüß_-]+", "-", str(name or "")).strip("-")[:40] or "KAI"


def pfad_in(basis: Path, rel: str) -> Path:
    """Dateiname aus der Liste → Pfad unterhalb von `basis`; alles, was hinausführt, ist ein Fehler."""
    teile = str(rel).split("/")
    if not rel or "\\" in rel or "\0" in rel or any(t in ("", ".", "..") for t in teile):
        raise SicherungFehler(f"Ungültiger Dateiname in der Liste: {rel!r}")
    return basis.joinpath(*teile)


def sha_datei(p: Path, stopp=None) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while t := f.read(1 << 20):
            h.update(t)
            if stopp and stopp():
                raise Gestoppt
    return h.hexdigest()


def tage_da(basis: Path) -> list[str]:
    """Fertige Sicherungstage, älteste zuerst."""
    try:
        return sorted(d.name for d in basis.iterdir() if TAG.match(d.name) and d.is_dir() and (d / "fertig.json").is_file())
    except OSError:
        return []


def aufraeumen(basis: Path, tage: int, heute: date) -> list[str]:
    """Tage älter als `tage` löschen — die neueste gute Sicherung bleibt immer, Fremdes wird nie angefasst."""
    da, weg = tage_da(basis), []
    for t in da[:-1]:
        try:
            alt = date.fromisoformat(t) <= heute - timedelta(days=tage)
        except ValueError:
            continue
        if alt:
            shutil.rmtree(basis / t); weg.append(t)
    return weg


def belegt(basis: Path) -> int:
    """Wirklich belegter Platz: verlinkte Dateien zählen einmal."""
    n, gesehen = 0, set()
    for w, _o, dateien in os.walk(basis):
        for d in dateien:
            try:
                s = os.lstat(os.path.join(w, d))
            except OSError:
                continue
            if s.st_ino not in gesehen:
                gesehen.add(s.st_ino); n += s.st_size
    return n


def datenbank_pruefen(gepackt: Path, tmp: Path, stopp=None) -> str:
    """Gepackte Datei vollständig auspacken (jede Beschädigung fällt auf); ist es eine SQLite-Datenbank, öffnen und prüfen."""
    import zstandard
    tmp.mkdir(parents=True, exist_ok=True); roh = tmp / "pruefung.sqlite"
    for alt in tmp.glob("pruefung.sqlite*"):
        alt.unlink()
    try:
        kopf, offen_, d = b"", False, None
        with open(gepackt, "rb") as f, open(roh, "wb") as z:
            while t := f.read(1 << 20):
                while t:
                    if d is None:
                        d = zstandard.ZstdDecompressor(max_window_size=2 ** 31).decompressobj()
                    aus = d.decompress(t); offen_ = not d.eof
                    if len(kopf) < 16:
                        kopf += aus[:16 - len(kopf)]
                    if kopf[:16] == b"SQLite format 3\0" or len(kopf) < 16:
                        z.write(aus)
                    t = d.unused_data if d.eof else b""             # mehrere gepackte Teile hintereinander sind erlaubt
                    if d.eof:
                        d = None
                if stopp and stopp():
                    raise Gestoppt
        if offen_ or not kopf:                                       # Ende fehlt: abgeschnitten — das meldet zstd nicht von selbst
            raise SicherungFehler(f"{gepackt.name} lässt sich nicht vollständig auspacken (abgeschnitten)")
        ist_db = kopf == b"SQLite format 3\0"
        if not ist_db:
            return "ausgepackt"
        db = sqlite3.connect(f"file:{roh}?mode=ro&immutable=1", uri=True)
        try:
            erg = db.execute("PRAGMA quick_check(1)").fetchone()[0]
        finally:
            db.close()
        if erg != "ok":
            raise SicherungFehler(f"{gepackt.name}: Datenbank ist beschädigt ({str(erg)[:120]})")
        return "Datenbank geprüft"
    except zstandard.ZstdError as e:
        raise SicherungFehler(f"{gepackt.name} lässt sich nicht auspacken ({e})") from e
    except sqlite3.Error as e:
        raise SicherungFehler(f"{gepackt.name} lässt sich nicht öffnen ({e})") from e
    finally:
        for rest in tmp.glob("pruefung.sqlite*"):
            rest.unlink()


class Speicherbild:
    """Verschlüsselte Ablage: ein mitwachsendes Speicherbild von macOS. Das Kennwort geht über die Standardeingabe, nie in die Befehlszeile."""

    def __init__(self, ordner: Path, ausfuehren=subprocess.run):
        self.bild, self.punkt, self.ausfuehren = ordner / "Sicherung.sparsebundle", ordner / "offen", ausfuehren

    def _hdiutil(self, *a, kennwort: str | None = None, wer: str = ""):
        r = self.ausfuehren(["/usr/bin/hdiutil", *a], input=(kennwort or "").encode() if kennwort is not None else None, capture_output=True, timeout=600)
        if r.returncode:
            raise SicherungFehler(f"{wer} ({r.stderr.decode(errors='replace').strip()[:160]})")

    def anlegen(self, kennwort: str, gross_gb: int = 4000) -> None:
        self.bild.parent.mkdir(parents=True, exist_ok=True)
        if self.bild.exists():
            raise SicherungFehler("In diesem Ordner gibt es schon eine verschlüsselte Sicherung.")
        self._hdiutil("create", "-size", f"{gross_gb}g", "-type", "SPARSEBUNDLE", "-fs", "APFS", "-encryption", "AES-256", "-stdinpass", "-volname", "Sicherung",
                      str(self.bild), kennwort=kennwort, wer="Verschlüsselte Ablage ließ sich nicht anlegen")

    def offen(self) -> bool:
        return os.path.ismount(self.punkt)

    def oeffnen(self, kennwort: str) -> Path:
        if not self.offen():
            self.punkt.mkdir(parents=True, exist_ok=True)
            self._hdiutil("attach", str(self.bild), "-stdinpass", "-nobrowse", "-owners", "on", "-mountpoint", str(self.punkt), kennwort=kennwort,
                          wer="Die verschlüsselte Ablage lässt sich nicht öffnen — stimmt das Kennwort?")
        return self.punkt

    def schliessen(self) -> None:
        if self.offen():
            self._hdiutil("detach", str(self.punkt), wer="Ablage ließ sich nicht schließen")

    def kennwort_aendern(self, alt: str, neu: str) -> None:
        self._hdiutil("chpass", "-oldstdinpass", "-newstdinpass", str(self.bild), kennwort=f"{alt}\0{neu}\0", wer="Kennwort ließ sich nicht ändern")


class Lauf:
    """Ein Sicherungslauf für eine Verbindung. `kai` braucht liste() und laden(nr, stand, ab) → Bytes-Stücke."""

    def __init__(self, kai, basis: Path, tage: int, stopp=None, fortschritt=None, heute: date | None = None, frei=None):
        self.kai, self.basis, self.tage = kai, basis, tage
        self.stopp, self.fortschritt = stopp or (lambda: False), fortschritt or (lambda p: None)
        self.heute, self.frei = heute or date.today(), frei or (lambda p: shutil.disk_usage(p).free)
        self.neu_bytes = 0

    def _vortag(self) -> tuple[Path | None, dict]:
        """Neueste gute Sicherung: Prüfsumme → Datei, damit Unverändertes nicht noch einmal übertragen wird (auch nach Umbenennen)."""
        da = tage_da(self.basis)
        if not da:
            return None, {}
        p = self.basis / da[-1]
        try:
            f = json.loads((p / "fertig.json").read_text("utf-8"))
            return p, {d["s"]: d["p"] for d in f["dateien"]}
        except (OSError, ValueError, KeyError, TypeError):
            return p, {}

    def _holen(self, nr: int, d: dict, ziel: Path, stand: str) -> None:
        teil = ziel.with_name(ziel.name + ".teil"); teil.parent.mkdir(parents=True, exist_ok=True)
        for versuch in range(4):
            ab = teil.stat().st_size if teil.exists() else 0
            if ab > d["g"]:
                teil.unlink(); ab = 0
            try:
                if ab < d["g"] or d["g"] == 0:
                    with open(teil, "ab") as f:
                        for t in self.kai.laden(nr, stand, ab):
                            f.write(t); self.neu_bytes += len(t); self._da += len(t); self._melden()
                            if self.stopp():
                                raise Gestoppt
                        f.flush(); os.fsync(f.fileno())
            except (OSError, ConnectionError) as e:
                if getattr(e, "errno", None) == 28 or versuch == 3:
                    raise SicherungFehler("Kein Platz mehr auf dem Mac" if getattr(e, "errno", None) == 28 else f"Verbindung abgebrochen bei {d['p']}") from e
                time.sleep(min(30, 2 ** versuch * self.kai_pause)); continue
            if teil.stat().st_size == d["g"] and sha_datei(teil, self.stopp) == d["s"]:
                os.replace(teil, ziel); return
            teil.unlink()                                       # unvollständig oder verfälscht: von vorn
        raise SicherungFehler(f"{d['p']} kam mehrmals beschädigt an")

    kai_pause = 1.0

    def _melden(self) -> None:
        p = min(99, int(self._da * 100 / self._ganz)) if self._ganz else 0
        if p != self._zuletzt:
            self._zuletzt = p; self.fortschritt(p)

    def ausfuehren(self) -> dict:
        t0 = time.monotonic(); l = self.kai.liste()
        dateien, stand = l["dateien"], l["stand"]
        if not dateien:
            raise SicherungFehler("Die Liste vom Server ist leer")
        self.basis.mkdir(parents=True, exist_ok=True); os.chmod(self.basis, 0o700)
        self._ganz, self._da, self._zuletzt = sum(d["g"] for d in dateien), 0, -1
        vor, alt = self._vortag()
        fehlen = sum(d["g"] for d in dateien if d["s"] not in alt)
        gepackt = [d for d in dateien if d["p"].endswith(".sqlite.zst")]
        bau = self.basis / ".unfertig"
        # Platz: Neues + größte Datenbank ausgepackt + Reserve; reicht er nicht, zuerst alte Tage, sonst gar nicht erst anfangen
        noetig = fehlen + max([d["g"] for d in gepackt], default=0) * PRUEF_RESERVE + RESERVE
        if self.frei(self.basis) < noetig:
            aufraeumen(self.basis, self.tage, self.heute)
            if self.frei(self.basis) < noetig:
                raise SicherungFehler(f"Zu wenig Platz: {self.frei(self.basis) / 1e9:.0f} GB frei, {noetig / 1e9:.0f} GB nötig")
        ziele = set()
        for nr, d in enumerate(dateien):
            if self.stopp():
                raise Gestoppt
            z = pfad_in(bau, d["p"]); ziele.add(z)
            if z.is_file() and z.stat().st_size == d["g"] and sha_datei(z, self.stopp) == d["s"]:   # Rest eines abgebrochenen Laufs
                self._da += d["g"]; self._melden(); continue
            if z.exists():
                z.unlink()
            q = pfad_in(vor, alt[d["s"]]) if vor and d["s"] in alt else None
            if q and q.is_file() and q.stat().st_size == d["g"] and sha_datei(q, self.stopp) == d["s"]:
                z.parent.mkdir(parents=True, exist_ok=True); os.link(q, z)
                self._da += d["g"]; self._melden(); continue
            self._holen(nr, d, z, stand)
        for w, _o, fs in os.walk(bau, topdown=False):            # Reste früherer Versuche, die nicht (mehr) in der Liste stehen
            for f in fs:
                if Path(w, f) not in ziele:
                    os.unlink(Path(w, f))
            if not os.listdir(w) and Path(w) != bau:
                os.rmdir(w)
        vorige = {}
        if vor:
            try:
                vorige = json.loads((vor / "fertig.json").read_text("utf-8")).get("geprueft", {})
            except (OSError, ValueError):
                pass
        geprueft = {}
        for d in gepackt:                                        # dieselbe Datei wie gestern (Prüfsumme stimmt): schon geprüft
            geprueft[d["s"]] = vorige.get(d["s"]) or datenbank_pruefen(pfad_in(bau, d["p"]), self.basis / ".pruefen", self.stopp)
        erg = {"stand": stand, "system": l.get("system"), "fertig": datetime.now().isoformat(timespec="seconds"), "bytes": self._ganz,
               "neu_bytes": self.neu_bytes, "dauer_s": round(time.monotonic() - t0), "dateien": dateien, "geprueft": geprueft}
        (bau / "fertig.json").write_text(json.dumps(erg, ensure_ascii=False), "utf-8")
        ziel = self.basis / self.heute.isoformat()
        if ziel.exists():                                        # zweiter Lauf am selben Tag ersetzt den ersten erst, wenn er gut ist
            weg = self.basis / f".alt-{uuid.uuid4().hex[:6]}"; os.replace(ziel, weg); os.replace(bau, ziel); shutil.rmtree(weg)
        else:
            os.replace(bau, ziel)
        shutil.rmtree(self.basis / ".pruefen", ignore_errors=True)
        aufraeumen(self.basis, self.tage, self.heute)
        return erg


class KaiQuelle:
    """Liste und Dateien über die Kopplung (nur HTTPS, Schlüssel dieses Geräts)."""

    def __init__(self, kai):
        self.kai = kai

    def _get(self, pfad: str, **kw):
        import requests
        try:
            r = self.kai.s.get(f"{self.kai.adresse}/api/ki-geraet/sicherung/{pfad}", headers={"X-KI-Geraet": self.kai.token, **kw.pop("kopf", {})}, timeout=(20, 120), **kw)
        except requests.RequestException as e:
            raise ConnectionError(str(e)[:200]) from e
        if r.status_code >= 400:
            try:
                satz = r.json().get("error")
            except ValueError:
                satz = None
            r.close(); raise SicherungFehler(satz or f"KAI antwortet mit {r.status_code}")
        return r

    def liste(self) -> dict:
        try:
            return self._get("liste").json()
        except ConnectionError as e:
            raise SicherungFehler("KAI ist nicht erreichbar") from e

    def laden(self, nr: int, stand: str, ab: int):
        import requests
        r = self._get("datei", params={"nr": nr, "stand": stand}, stream=True, kopf={"Range": f"bytes={ab}-", "Accept-Encoding": "identity"} if ab else {"Accept-Encoding": "identity"})
        if ab and r.status_code != 206:
            r.close(); raise SicherungFehler("KAI liefert die Datei nicht ab der gewünschten Stelle")
        try:
            yield from r.iter_content(1 << 20)
        except requests.RequestException as e:
            raise ConnectionError(str(e)[:200]) from e
        finally:
            r.close()


class Sicherung:
    """Dienst der App: je Verbindung ein Faden, es sichert immer nur einer. `cfg['sicherung']` = {ordner, kennwort}; an/aus und Tage führt KAI."""

    def __init__(self, cfg: dict, speichern, aufgaben_setzen=None, melden=print, geaendert=None, bund=None, uhr=time.time):
        from . import schluesselbund
        self.cfg, self.speichern, self.aufgaben_setzen, self.melden = cfg, speichern, aufgaben_setzen or (lambda a: None), melden
        self.geaendert, self.bund, self.uhr = geaendert or (lambda: None), bund or schluesselbund.standard(), uhr
        self.e = cfg.setdefault("sicherung", {})
        self.e.setdefault("ordner", str(ordner_vorgabe())); self.e.setdefault("kennwort", False)
        self.staende: dict[str, dict] = {}                        # Adresse → {soll: Antwort aus KAI, stand: Meldung an KAI}
        self._halt, self._einer, self._wecken = threading.Event(), threading.Lock(), threading.Event()
        self._wunsch: dict[str, dict] = {}                        # am Mac geschaltet, noch nicht an KAI gemeldet

    # ---------- Ablage ----------
    def ordner(self) -> Path:
        return Path(self.e["ordner"])

    def _ablage(self) -> Path:
        o = self.ordner()
        if not self.e.get("kennwort"):
            o.mkdir(parents=True, exist_ok=True); return o
        k = self.bund.lesen(KONTO)
        if not k:
            raise SicherungFehler("Das Kennwort der Sicherung fehlt im Schlüsselbund dieses Macs.")
        return Speicherbild(o).oeffnen(k)

    def kennwort_setzen(self, neu: str) -> None:
        """Erstes Kennwort (verschlüsselte Ablage anlegen) oder Kennwort ändern. Vorhandene unverschlüsselte Tage bleiben unberührt."""
        if len(neu) < 12:
            raise SicherungFehler("Das Kennwort braucht mindestens 12 Zeichen.")
        if not self._einer.acquire(blocking=False):
            raise SicherungFehler("Gerade läuft eine Sicherung – bitte danach noch einmal.")
        try:
            b, alt = Speicherbild(self.ordner()), self.bund.lesen(KONTO)
            if b.bild.exists():
                if not alt:
                    raise SicherungFehler("In diesem Ordner liegt schon eine verschlüsselte Sicherung mit einem anderen Kennwort. Bitte einen anderen Ordner wählen.")
                b.schliessen(); b.kennwort_aendern(alt, neu)
            else:
                b.anlegen(neu)
            self.bund.speichern(KONTO, neu)
            self.e.update(kennwort=True, kennwort_am=date.today().isoformat()); self.speichern(self.cfg)
        finally:
            self._einer.release()

    def ohne_kennwort(self) -> None:
        self.e["kennwort"] = False; self.speichern(self.cfg)

    def ordner_setzen(self, pfad: str) -> None:
        if not self._einer.acquire(blocking=False):
            raise SicherungFehler("Gerade läuft eine Sicherung – bitte danach noch einmal.")
        try:
            p = Path(pfad); p.mkdir(parents=True, exist_ok=True); probe = p / f".probe-{uuid.uuid4().hex[:6]}"
            probe.write_text("x"); probe.unlink()
            self.e["ordner"] = str(p); self.speichern(self.cfg)
        except OSError as e:
            raise SicherungFehler(f"In diesen Ordner kann die App nicht schreiben ({e.strerror}).") from e
        finally:
            self._einer.release()

    def tage(self) -> list[tuple[str, str]]:
        """Alle vorhandenen Sicherungen: [(System, Tag)], neueste zuerst."""
        a = self._ablage()
        return sorted(((s.name, t) for s in a.iterdir() if s.is_dir() and not s.name.startswith(".") for t in tage_da(s)), key=lambda x: (x[1], x[0]), reverse=True)

    def zurueckholen(self, system: str, tag: str, ziel: Path) -> Path:
        """Einen Tag als eigenen Ordner nach `ziel` kopieren (echte Kopie, keine Verweise in die Sicherung)."""
        q = self._ablage() / sauber(system) / tag
        if not TAG.match(tag) or not (q / "fertig.json").is_file():
            raise SicherungFehler("Diese Sicherung gibt es nicht.")
        z = Path(ziel) / f"{sauber(system)} {tag}"
        if z.exists():
            raise SicherungFehler(f"Der Ordner „{z.name}“ ist dort schon vorhanden.")
        if shutil.disk_usage(ziel).free < json.loads((q / "fertig.json").read_text("utf-8"))["bytes"] + 10 ** 9:
            raise SicherungFehler("Dort ist zu wenig Platz.")
        shutil.copytree(q, z); return z

    # ---------- Verbindungen ----------
    def verbindungen_setzen(self, kais: list) -> None:
        self._halt.set(); self._halt = threading.Event()
        self.staende = {k.adresse: self.staende.get(k.adresse, {}) for k in kais}
        for k in kais:
            threading.Thread(target=self._horchen, args=(k, self._halt), name="sicherung", daemon=True).start()

    def stoppen(self) -> None:
        self._halt.set(); self._wecken.set()

    def _horchen(self, kai, halt: threading.Event) -> None:
        while not halt.is_set():
            w = self.einmal(kai, halt)
            self._wecken.wait(w); self._wecken.clear()

    def schalten(self, adresse: str, an: bool | None = None, tage: int | None = None, jetzt: bool = False) -> None:
        """Am Mac geschaltet: merken und gleich an KAI melden."""
        w = self._wunsch.setdefault(adresse, {})
        w.update({k: v for k, v in (("an", an), ("tage", tage)) if v is not None})
        if jetzt:
            self.staende.setdefault(adresse, {})["jetzt"] = True
        self._wecken.set()

    def _fragen(self, kai) -> dict:
        s = self.staende.setdefault(kai.adresse, {}); w = self._wunsch.pop(kai.adresse, {})
        try:
            r = kai._post("steuerung", {"soll_nr": self._soll(kai.adresse), "sicherung": s.get("stand"), **w}, timeout=20)
        except Exception:
            if w:
                self._wunsch[kai.adresse] = {**w, **self._wunsch.get(kai.adresse, {})}
            raise
        s["soll"] = r.get("sicherung") or {}
        a = r.get("aufgaben")
        if a and a.get("nr", 0) > self._soll(kai.adresse):       # erst merken, dann schalten — jede Nummer gilt genau einmal
            self.e.setdefault("soll_nr", {})[kai.adresse] = a["nr"]; self.speichern(self.cfg)
            self.aufgaben_setzen(a.get("aufgaben") or {})
        self.geaendert(); return s["soll"]

    def _soll(self, adresse: str) -> int:
        return int((self.e.get("soll_nr") or {}).get(adresse, 0))

    def einmal(self, kai, halt: threading.Event | None = None) -> float:
        """Einmal melden und nachsehen, ggf. sichern → Sekunden bis zum nächsten Mal."""
        halt = halt or self._halt; s = self.staende.setdefault(kai.adresse, {})
        try:
            soll = self._fragen(kai)
        except Exception as e:  # noqa: BLE001 — nie den Faden verlieren
            s["verbindung"] = str(e)[:200]
            return TAKT_ALT_S if "404" in str(e) or "nicht vorhanden" in str(e) else TAKT_S
        s["verbindung"] = None
        if self.faellig(kai.adresse, soll) and self._einer.acquire(blocking=False):
            try:
                self._sichern(kai, soll, halt)
            finally:
                self._einer.release()
        return TAKT_S

    def faellig(self, adresse: str, soll: dict) -> bool:
        s, m = self.staende.setdefault(adresse, {}), self.e.setdefault("laeufe", {}).setdefault(adresse, {})
        if not soll.get("an"):
            s.pop("jetzt", None); m["jetzt"] = soll.get("jetzt", 0); return False
        if s.get("jetzt") or soll.get("jetzt", 0) > m.get("jetzt", 0):
            return True
        if not soll.get("stand") or soll["stand"] == m.get("stand"):
            return False
        return self.uhr() >= m.get("wieder", 0)

    def _sichern(self, kai, soll: dict, halt: threading.Event) -> None:
        adresse, s = kai.adresse, self.staende[kai.adresse]; m = self.e["laeufe"][adresse]
        s.pop("jetzt", None); m["jetzt"] = soll.get("jetzt", 0); self.speichern(self.cfg)
        lauf = uuid.uuid4().hex[:12]; system = sauber(soll.get("system"))
        stopp = lambda: halt.is_set() or not (s.get("soll") or {}).get("an", True)  # noqa: E731 — in KAI ausgeschaltet: aufhören
        s["stand"] = {"phase": "laeuft", "lauf": lauf, "prozent": 0, **self._angaben(system)}
        self.melden(f"Sicherung {system}: beginnt"); fertig = threading.Event()

        def lebenszeichen():
            while not fertig.wait(TAKT_S):
                try:
                    self._fragen(kai)
                except Exception:  # noqa: BLE001
                    pass
        threading.Thread(target=lebenszeichen, name="sicherung-stand", daemon=True).start()
        try:
            basis = self._ablage() / system
            erg = Lauf(KaiQuelle(kai), basis, int(soll.get("tage") or 30), stopp, lambda p: (s["stand"].update(prozent=p), self.geaendert())).ausfuehren()
            m.update(stand=erg["stand"], wieder=0, ok=erg["fertig"], bytes=erg["bytes"], fehler=None)
            s["stand"] = {"phase": "ok", "lauf": lauf, "stand": erg["stand"], "bytes": erg["bytes"], "neu_bytes": erg["neu_bytes"], "dateien": len(erg["dateien"]),
                          "dauer_s": erg["dauer_s"], **self._angaben(system)}
            self.melden(f"Sicherung {system}: in Ordnung ({erg['bytes'] / 1e9:.1f} GB, davon neu {erg['neu_bytes'] / 1e9:.1f} GB)")
        except Gestoppt:
            s["stand"] = {"phase": "ruht", **self._angaben(system)}; self.melden(f"Sicherung {system}: angehalten, macht später weiter")
        except Exception as e:  # noqa: BLE001 — jeder Grund muss nach KAI
            satz = str(e)[:380] if isinstance(e, SicherungFehler) else f"{e.__class__.__name__}: {e}"[:380]
            m.update(wieder=self.uhr() + WIEDER_S, fehler=satz)
            s["stand"] = {"phase": "fehler", "lauf": lauf, "fehler": satz, **self._angaben(system)}; self.melden(f"Sicherung {system}: ging nicht – {satz}")
        finally:
            fertig.set(); self.speichern(self.cfg)
            try:
                self._fragen(kai)
            except Exception:  # noqa: BLE001 — wird beim nächsten Takt gemeldet
                pass

    def _angaben(self, system: str) -> dict:
        a = {"ordner": self.e["ordner"], "kennwort": bool(self.e.get("kennwort"))}
        try:
            basis = self._ablage() / system
            a.update(tage_da=len(tage_da(basis)), belegt=belegt(basis), frei=shutil.disk_usage(self.ordner()).free)
        except (OSError, SicherungFehler):
            pass
        return a


def auf_dem_mac() -> bool:
    return sys.platform == "darwin"
