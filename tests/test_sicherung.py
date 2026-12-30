"""Tägliche Sicherung (0.1.53): vollständige Tage, nichts doppelt, Beschädigtes nie als gut, Aufräumen nur Eigenes, Schalter je einmal."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import date

import pytest

zstandard = pytest.importorskip("zstandard")
from kai_ki import sicherung as S  # noqa: E402

TAG1, TAG2 = date(2026, 12, 30), date(2026, 12, 31)


def sha(b): return hashlib.sha256(b).hexdigest()


def db_zst(tmp_path, wert="a", kaputt=False):
    p = tmp_path / f"quelle-{wert}.sqlite"; c = sqlite3.connect(p); c.execute("create table t(x)"); c.executemany("insert into t values(?)", [(wert * 200,)] * 500); c.commit(); c.close()
    roh = bytearray(p.read_bytes()); p.unlink()
    if kaputt:
        roh[4096:8192] = b"\xff" * 4096
    return zstandard.ZstdCompressor().compress(bytes(roh))


class Quelle:
    """KAI-Ersatz: Liste + Dateien, zählt Übertragenes, kann stören."""
    def __init__(self, dateien, stand="s1", stoerung=None):
        self.d, self.stand, self.stoerung, self.geholt = dateien, stand, stoerung or {}, []
    def liste(self):
        return {"stand": self.stand, "system": "KAI", "dateien": [{"p": p, "g": len(b), "s": sha(b)} for p, b in self.d.items()]}
    def laden(self, nr, stand, ab):
        p, b = list(self.d.items())[nr]; self.geholt.append((p, ab)); art = self.stoerung.get(p)
        if art == "falsch":
            yield b"x" * (len(b) - ab); return
        if art == "abbruch":
            self.stoerung.pop(p); yield b[ab:ab + 5]; raise ConnectionError("weg")
        yield b[ab:]


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    monkeypatch.setattr(S.Lauf, "kai_pause", 0)


def lauf(q, basis, heute=TAG1, **kw):
    kw.setdefault("frei", lambda p: 10 ** 15)
    return S.Lauf(q, basis, kw.pop("tage", 30), heute=heute, **kw)


def test_zwei_tage_vollstaendig_und_unveraendertes_nur_einmal(tmp_path):
    b = tmp_path / "KAI"; d = {"datenbank/data.sqlite.zst": db_zst(tmp_path), "dokumente/ü 1.pdf": b"eins", "dokumente/leer.txt": b""}
    e = lauf(Quelle(d), b).ausfuehren()
    assert e["neu_bytes"] == sum(map(len, d.values())) and list(e["geprueft"].values()) == ["Datenbank geprüft"]
    d2 = {**d, "dokumente/neu.pdf": b"zwei"}; d2.pop("dokumente/leer.txt"); q = Quelle(d2, "s2")
    e = lauf(q, b, TAG2).ausfuehren()
    assert e["neu_bytes"] == 4 and [p for p, _ in q.geholt] == ["dokumente/neu.pdf"]
    assert S.tage_da(b) == ["2026-12-30", "2026-12-31"]
    assert os.stat(b / "2026-12-30/dokumente/ü 1.pdf").st_ino == os.stat(b / "2026-12-31/dokumente/ü 1.pdf").st_ino
    assert (b / "2026-12-30/dokumente/leer.txt").exists() and not (b / "2026-12-31/dokumente/leer.txt").exists()
    assert not (b / ".unfertig").exists() and not (b / ".pruefen").exists()


def test_abbruch_macht_an_der_stelle_weiter(tmp_path):
    q = Quelle({"a.bin": b"0123456789"}, stoerung={"a.bin": "abbruch"})
    lauf(q, tmp_path / "KAI").ausfuehren()
    assert q.geholt == [("a.bin", 0), ("a.bin", 5)] and (tmp_path / "KAI/2026-12-30/a.bin").read_bytes() == b"0123456789"


def test_beschaedigtes_wird_nie_eine_gute_sicherung(tmp_path):
    b = tmp_path / "KAI"
    with pytest.raises(S.SicherungFehler, match="beschädigt an"):
        lauf(Quelle({"a.bin": b"0123456789"}, stoerung={"a.bin": "falsch"}), b).ausfuehren()
    with pytest.raises(S.SicherungFehler):
        lauf(Quelle({"d/data.sqlite.zst": db_zst(tmp_path, "b", kaputt=True)}), b).ausfuehren()
    with pytest.raises(S.SicherungFehler, match="auspacken"):
        lauf(Quelle({"d/data.sqlite.zst": db_zst(tmp_path, "c")[:-40]}), b).ausfuehren()
    assert S.tage_da(b) == []


def test_mehrere_gepackte_teile_hintereinander(tmp_path):
    z = zstandard.ZstdCompressor(); p = tmp_path / "x.sqlite.zst"; p.write_bytes(z.compress(b"a" * 3000000) + z.compress(b"b"))
    assert S.datenbank_pruefen(p, tmp_path / "t") == "ausgepackt"


def test_auf_dem_mac_veraenderte_datei_wird_neu_geholt(tmp_path):
    b = tmp_path / "KAI"; lauf(Quelle({"a.bin": b"gut"}), b).ausfuehren()
    (b / "2026-12-30/a.bin").write_bytes(b"alt")
    q = Quelle({"a.bin": b"gut"}, "s2"); lauf(q, b, TAG2).ausfuehren()
    assert q.geholt and (b / "2026-12-31/a.bin").read_bytes() == b"gut"


@pytest.mark.parametrize("name", ["../raus", "/etc/x", "a/../../x", "a\\b", "", "a//b"])
def test_namen_fuehren_nicht_hinaus(tmp_path, name):
    with pytest.raises(S.SicherungFehler):
        lauf(Quelle({name: b"x"}), tmp_path / "KAI").ausfuehren()
    assert not (tmp_path / "raus").exists()


def test_zu_wenig_platz_faengt_gar_nicht_an(tmp_path):
    q = Quelle({"a.bin": b"x"})
    with pytest.raises(S.SicherungFehler, match="Zu wenig Platz"):
        lauf(q, tmp_path / "KAI", frei=lambda p: 10 ** 9).ausfuehren()
    assert not q.geholt


def test_aufraeumen_nur_eigene_alte_tage_neueste_bleibt(tmp_path):
    for t in ("2026-01-01", "2026-11-30", "2026-12-01", "2026-12-20"):
        (tmp_path / t).mkdir(); (tmp_path / t / "fertig.json").write_text("{}")
    (tmp_path / "2026-01-02").mkdir(); (tmp_path / "Urlaub").mkdir()                # ohne fertig.json / fremd
    assert S.aufraeumen(tmp_path, 30, date(2026, 12, 31)) == ["2026-01-01", "2026-11-30", "2026-12-01"]
    assert S.aufraeumen(tmp_path, 7, date(2027, 6, 1)) == []                         # die neueste gute bleibt immer
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-01-02", "2026-12-20", "Urlaub"]


class Bund:
    def __init__(self): self.w = {}
    def lesen(self, k): return self.w.get(k)
    def speichern(self, k, v): self.w[k] = v


class Kai:
    adresse = "https://kai.beispiel.de"
    def __init__(self): self.soll, self.aufgaben, self.post = {"erlaubt": True, "an": True, "tage": 14, "jetzt": 0, "stand": "s1", "system": "KAI Test"}, None, []
    def _post(self, pfad, daten, timeout=0):
        assert pfad == "steuerung"; self.post.append(json.loads(json.dumps(daten)))
        if isinstance(daten.get("an"), bool): self.soll = {**self.soll, "an": daten["an"]}
        return {"sicherung": self.soll, "aufgaben": self.aufgaben}


@pytest.fixture
def dienst(tmp_path, monkeypatch):
    kai, geschaltet, jetzt = Kai(), [], [1000.0]
    kai.quelle = Quelle({"a.bin": b"gut"}); monkeypatch.setattr(S, "KaiQuelle", lambda k: k.quelle); monkeypatch.setattr(S.shutil, "disk_usage", lambda p: type("U", (), {"free": 10 ** 15})())
    d = S.Sicherung({"sicherung": {"ordner": str(tmp_path / "ab")}}, lambda c: None, geschaltet.append, bund=Bund(), uhr=lambda: jetzt[0])
    d.kai, d.geschaltet, d.jetzt = kai, geschaltet, jetzt
    return d


def test_neuer_stand_genau_einmal_und_jetzt_sichern(dienst):
    d = dienst; d.einmal(d.kai); d.einmal(d.kai)
    assert len(d.kai.quelle.geholt) == 1 and d.kai.post[-1]["sicherung"]["phase"] == "ok" and len(S.tage_da(d.ordner() / "KAI-Test")) == 1
    lauf1 = d.kai.post[-1]["sicherung"]["lauf"]; d.kai.soll["jetzt"] = 1; d.einmal(d.kai); d.einmal(d.kai)
    assert d.kai.post[-1]["sicherung"]["lauf"] != lauf1 and len({p["sicherung"]["lauf"] for p in d.kai.post if p["sicherung"]}) == 2


def test_fehler_wird_gemeldet_und_erst_spaeter_wiederholt(dienst):
    d = dienst; d.kai.quelle.stoerung = {"a.bin": "falsch"}; d.einmal(d.kai)
    assert d.kai.post[-1]["sicherung"]["phase"] == "fehler" and "beschädigt" in d.kai.post[-1]["sicherung"]["fehler"]
    n = len(d.kai.quelle.geholt); d.einmal(d.kai); assert len(d.kai.quelle.geholt) == n
    d.kai.quelle.stoerung = {}; d.jetzt[0] += S.WIEDER_S; d.einmal(d.kai)
    assert d.kai.post[-1]["sicherung"]["phase"] == "ok"


def test_ohne_erlaubnis_passiert_nichts_und_am_mac_geschaltet_geht_an_kai(dienst):
    d = dienst; d.kai.soll.update(erlaubt=False, an=False); d.schalten(d.kai.adresse, jetzt=True); d.einmal(d.kai)
    assert not d.kai.quelle.geholt and not d.ordner().exists()
    d.kai.soll["erlaubt"] = True; d.schalten(d.kai.adresse, an=True, tage=7); d.einmal(d.kai)
    assert any(p.get("an") is True and p.get("tage") == 7 for p in d.kai.post) and d.kai.quelle.geholt


def test_schalter_aus_kai_je_nummer_einmal(dienst):
    d = dienst; d.kai.aufgaben = {"nr": 3, "aufgaben": {"chat": False}}; d.einmal(d.kai); d.einmal(d.kai)
    assert d.geschaltet == [{"chat": False}] and d.kai.post[-1]["soll_nr"] == 3


def test_zurueckholen_ist_eine_echte_kopie(dienst, tmp_path):
    d = dienst; d.einmal(d.kai); (system, tag), = d.tage(); ziel = tmp_path / "ziel"; ziel.mkdir()
    z = d.zurueckholen(system, tag, ziel); (z / "a.bin").write_bytes(b"anders")
    assert (d.ordner() / system / tag / "a.bin").read_bytes() == b"gut"
    with pytest.raises(S.SicherungFehler): d.zurueckholen(system, tag, ziel)
    with pytest.raises(S.SicherungFehler): d.zurueckholen(system, "../..", ziel)


def test_alte_kai_ohne_den_weg(dienst):
    def alt(*a, **k): raise RuntimeError("KAI antwortet mit 404")
    dienst.kai._post = alt; assert dienst.einmal(dienst.kai) == S.TAKT_ALT_S


@pytest.mark.skipif(sys.platform != "darwin", reason="hdiutil gibt es nur auf dem Mac")
def test_verschluesselte_ablage_auf_dem_mac(dienst, monkeypatch):
    d = dienst; b = S.Speicherbild(d.ordner())
    anlegen = S.Speicherbild.anlegen; monkeypatch.setattr(S.Speicherbild, "anlegen", lambda s, k, gross_gb=1: anlegen(s, k, 1))
    try:
        with pytest.raises(S.SicherungFehler): d.kennwort_setzen("kurz")
        d.kennwort_setzen("Bodensee-Möwe-2026"); d.einmal(d.kai)
        assert d.kai.post[-1]["sicherung"]["phase"] == "ok", d.kai.post[-1]
        assert len(d.tage()) == 1 and b.offen()
        assert os.stat(b.punkt).st_dev != os.stat(d.ordner()).st_dev
        d.kennwort_setzen("Neues-Kennwort-2027"); assert not b.offen()
        with pytest.raises(S.SicherungFehler): b.oeffnen("Bodensee-Möwe-2026")
        assert len(d.tage()) == 1
        b.schliessen()                                                                # isencrypted geht nur bei geschlossenem Speicherbild
        r = subprocess.run(["hdiutil", "isencrypted", str(b.bild)], capture_output=True, text=True); assert "encrypted: YES" in r.stdout + r.stderr
    finally:
        b.schliessen()
