"""App aus der Ferne (0.1.52): höchstens einmal ausführen, laufende Aufträge fertig machen, bei Fehlern weiterarbeiten."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from kai_ki import aktualisieren as akt
from kai_ki import fern
from kai_ki.arbeiter import Arbeiter
from kai_ki.kai import KaiFehler


class KaiAttrappe:
    def __init__(self, befehl=None, annehmen=True):
        self.befehl, self.annehmen, self.schritte = befehl, annehmen, []

    def _post(self, pfad, daten, timeout=30):
        assert pfad == "fern" and daten["start"] == fern.START
        if "nr" not in daten:
            return {"fern": self.befehl}
        if daten["schritt"] == "angenommen" and not self.annehmen:
            raise KaiFehler("Auftrag gilt nicht mehr")
        self.schritte.append(daten["schritt"])
        return {"ok": True}


class Akt:
    UpdateFehler = akt.UpdateFehler

    def __init__(self, version="9.9.9", fehler=None):
        self.version, self.fehler, self.getan = version, fehler, []

    def schreibrecht_pruefen(self, app): self.getan.append("recht")
    def neueste(self): return {"version": self.version}
    def neuer(self, v): return akt.neuer(v)

    def laden(self, info):
        if self.fehler:
            raise akt.UpdateFehler(self.fehler)
        self.getan.append("laden"); return Path("/neu.app")

    def ersetzen(self, neu, alt): self.getan.append("ersetzen"); return alt
    def neu_starten(self, app): self.getan.append("start")


class Ablauf:
    def __init__(self, taetig=0): self.pause, self.taetig = threading.Event(), taetig


def bauen(a, ablaeufe=(), **k):
    beendet = []
    return fern.Fern(lambda: list(ablaeufe), lambda: beendet.append(1), lambda t: None, akt=a, app_pfad=lambda: Path("/Applications/X.app"), **k), beendet


def test_update_in_der_richtigen_reihenfolge():
    k, a = KaiAttrappe({"nr": 3, "art": "update", "version": "9.9.9"}), Akt()
    f, beendet = bauen(a, [Ablauf()])
    assert f.einmal(k) == fern.TAKT_S
    assert k.schritte == ["angenommen", "auftrag_fertig", "geladen", "neustart"]
    assert a.getan == ["recht", "laden", "ersetzen", "start"] and beendet == [1]


def test_neustart_laedt_nichts():
    k, a = KaiAttrappe({"nr": 1, "art": "neustart"}), Akt()
    f, beendet = bauen(a)
    f.einmal(k)
    assert k.schritte == ["angenommen", "auftrag_fertig", "neustart"] and a.getan == ["start"] and beendet == [1]


def test_ohne_bestaetigung_oder_unbekannt_passiert_nichts():
    for befehl, annehmen, kann in (({"nr": 1, "art": "neustart"}, False, True), ({"nr": 1, "art": "loeschen"}, True, True), ({"nr": 1, "art": "neustart"}, True, False)):
        a = Akt(); f, beendet = bauen(a, kann=kann)
        f.einmal(KaiAttrappe(befehl, annehmen))
        assert a.getan == [] and beendet == []


def test_fehler_beim_laden_arbeitet_weiter():
    k, a, ab = KaiAttrappe({"nr": 1, "art": "update"}), Akt(fehler="Prüfsumme"), Ablauf()
    f, beendet = bauen(a, [ab])
    f.einmal(k)
    assert k.schritte[-1] == "fehler" and beendet == [] and not ab.pause.is_set() and "start" not in a.getan


def test_haengender_auftrag_haelt_nicht_ewig_auf():
    k = KaiAttrappe({"nr": 1, "art": "neustart"})
    f, beendet = bauen(Akt(), [Ablauf(taetig=1)], warten_s=0.3)
    f.einmal(k)
    assert k.schritte == ["angenommen", "abgebrochen", "neustart"] and beendet == [1]


def test_altes_kai_wird_selten_gefragt():
    class Alt:
        def _post(self, *a, **k): raise KaiFehler("KAI antwortet mit 404")
    assert bauen(Akt())[0].einmal(Alt()) == fern.TAKT_ALT_S


def test_arbeiter_pause_macht_fertig_und_holt_nichts_neues():
    a = Arbeiter(None, None, sprecher=object(), hoerer=object())
    with a._arbeit() as darf:
        assert darf and a.taetig == 1
        a.pause.set()
        with a._arbeit() as zweites:
            assert not zweites and a.taetig == 1
    assert a.taetig == 0


def test_ersetzen_laesst_die_alte_app_bei_fehler_stehen(tmp_path, monkeypatch):
    alt, neu = tmp_path / "P" / "X.app", tmp_path / "n" / "X.app"
    for p, t in ((alt, "alt"), (neu, "neu")):
        p.mkdir(parents=True); (p / "a").write_text(t)
    monkeypatch.setattr(akt, "in_papierkorb", lambda p: False)
    with pytest.raises(akt.UpdateFehler):
        akt.ersetzen(neu, alt)
    assert (alt / "a").read_text() == "alt" and [p.name for p in alt.parent.iterdir()] == ["X.app"]
    neu.mkdir(parents=True); (neu / "a").write_text("neu")
    monkeypatch.setattr(akt, "in_papierkorb", lambda p: p.rename(tmp_path / "korb.app") is not None)
    assert (akt.ersetzen(neu, alt) / "a").read_text() == "neu"


def test_neustart_wartet_auf_das_ende(tmp_path):
    offen = tmp_path / "open"; offen.write_text(f'#!/bin/sh\necho "$2" > "{tmp_path}/gestartet"\n'); offen.chmod(0o755)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
    threading.Thread(target=p.wait, daemon=True).start()
    s = subprocess.Popen(["/bin/sh", "-c", akt.neustart_befehl(Path("/Applications/KAI KI.app"), p.pid)], env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    time.sleep(0.8); assert not (tmp_path / "gestartet").exists()
    s.wait(20); assert (tmp_path / "gestartet").read_text().strip() == "/Applications/KAI KI.app"


def test_nach_dem_austausch_wird_nichts_nachgeladen(tmp_path):
    """Mac mini 31.12.2026: die App war schon getauscht, der Neustart lud ein Modul aus der neuen Datei nach und brach ab."""
    prog = f"""
import sys, builtins
from pathlib import Path
from kai_ki import aktualisieren as akt, fern
alt, neu = Path({str(tmp_path / 'KAI KI.app')!r}), Path({str(tmp_path / 'neu.app')!r}); alt.mkdir(); neu.mkdir()
akt.neueste = lambda: {{'version': '99.0.0'}}; akt.laden = lambda info: neu
akt.in_papierkorb = lambda p, papierkorb=None: (p.rename(p.with_name('alt.app')), True)[1]
echt, ersetzen = builtins.__import__, akt.ersetzen
def nur_geladen(name, g=None, l=None, von=(), ebene=0):
    if ebene == 0 and name not in sys.modules: raise RuntimeError('nachgeladen: ' + name)
    return echt(name, g, l, von, ebene)
def tauschen(a, b): z = ersetzen(a, b); builtins.__import__ = nur_geladen; return z
akt.ersetzen = tauschen
gestartet, schritte, ende = [], [], []
akt.subprocess.Popen = lambda b, **k: gestartet.append(b[2])
class Kai:
    def _post(self, pfad, daten, timeout=30): schritte.append((daten.get('schritt'), daten.get('text'))); return {{'ok': True}}
f = fern.Fern(lambda: [], lambda: ende.append(1), melden=lambda t: None, akt=akt, app_pfad=lambda: alt)
ok = f.ausfuehren(Kai(), {{'nr': 1, 'art': 'update'}}); builtins.__import__ = echt
print(schritte); assert ok and ende and gestartet and 'open -n' in gestartet[0] and schritte[-1][0] == 'neustart'
"""
    r = subprocess.run([sys.executable, "-c", prog], capture_output=True, text=True, cwd=Path(__file__).parent.parent)
    assert r.returncode == 0, r.stdout + r.stderr
