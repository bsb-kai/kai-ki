"""Modell tauschen (0.1.50): Laden → geprüft → von selbst benutzt; bis dahin arbeitet das alte. Abbruch, Fehler, zu wenig Platz, Neustart
während des Ladens. Dazu: was geladen wird (Hilfsmodell der Stimme), Wechsel im laufenden Betrieb, Übernahme aus 0.1.49."""
import json
import threading
import time

import pytest

from kai_ki import einstellungen, engine, katalog, modelle
from kai_ki.wechsel import Wechsel

KLEIN, GROSS = "llm:qwen35-9b", "llm:qwen35-35b-a3b"


class Lader:
    """Wie lader.Lader, aber von Hand gesteuert."""

    def __init__(self):
        self.stand = {}; self.halt = threading.Event(); self.hoerer = []; self.angestellt = []; self.fertig = self

    def connect(self, f):
        self.hoerer.append(f)

    def anstellen(self, mid):
        if mid not in self.stand:
            self.stand[mid] = {"prozent": 0}; self.angestellt.append(mid)

    def abbrechen(self, mid):
        self.ende(mid, "abgebrochen")

    def ende(self, mid, fehler=""):
        self.stand.pop(mid, None)
        for h in self.hoerer:
            h(mid, fehler)


@pytest.fixture()
def tausch(monkeypatch):
    da = {KLEIN, "qwen-klon", "whisper"}
    monkeypatch.setattr(modelle, "auf_dem_mac", lambda mid: mid in da)

    def bauen(cfg=None):
        lader, umgestellt, gespeichert = Lader(), [], []
        cfg = cfg if cfg is not None else {"modell": "qwen35-9b"}
        w = Wechsel(cfg, lambda c: gespeichert.append(json.loads(json.dumps(c))), lader, lambda *a: umgestellt.append(a), 64)
        w.umgestellt, w.gespeichert, w.da = umgestellt, gespeichert, da
        return w
    return bauen


def test_nehmen_gilt_sofort(tausch):
    w = tausch(); w.da.add(GROSS)
    w.nehmen("ki", GROSS)
    assert w.umgestellt == [("ki", GROSS, KLEIN)] and w.gespeichert[-1]["modell"] == "qwen35-35b-a3b" and w.arbeitet("ki") == GROSS


def test_laden_dann_von_selbst_benutzen(tausch):
    w = tausch()
    w.nehmen("ki", GROSS)
    assert w.lader.angestellt == [GROSS] and w.laedt("ki") == GROSS and w.arbeitet("ki") == KLEIN and not w.umgestellt      # altes arbeitet
    assert w.gespeichert[-1]["modell_wechsel"] == {"ki": GROSS} and w.gespeichert[-1]["modell"] == "qwen35-9b"
    w.da.add(GROSS); w.lader.ende(GROSS)
    assert w.umgestellt == [("ki", GROSS, KLEIN)] and w.arbeitet("ki") == GROSS and w.laedt("ki") is None and w.cfg["modell_wechsel"] == {}


def test_abbrechen_fehler_und_neuer_versuch(tausch):
    w = tausch()
    w.nehmen("ki", GROSS); w.abbrechen("ki")
    assert w.laedt("ki") is None and w.arbeitet("ki") == KLEIN and not w.fehler and not w.umgestellt
    w.nehmen("ki", GROSS); w.lader.ende(GROSS, "Zu wenig Platz auf dem Mac.")
    assert w.fehler["ki"] == (GROSS, "Zu wenig Platz auf dem Mac.") and w.arbeitet("ki") == KLEIN and not w.umgestellt
    w.nehmen("ki", GROSS); assert "ki" not in w.fehler                        # neuer Klick: Satz weg


def test_gleich_nach_abbrechen_wieder_laden(tausch):
    """„Abbrechen“ und sofort wieder „Laden“: der alte Lauf endet erst danach — es wird noch einmal angestellt, nicht vergessen."""
    w = tausch(); lader = w.lader
    w.nehmen("ki", GROSS)
    lader.abbrechen = lambda mid: None                                          # läuft noch aus
    w.abbrechen("ki"); w.nehmen("ki", GROSS); assert lader.angestellt == [GROSS]
    lader.ende(GROSS, "abgebrochen")
    assert lader.angestellt == [GROSS, GROSS] and w.laedt("ki") == GROSS


def test_ein_modell_fuer_zwei_karten(tausch):
    w = tausch()
    w.nehmen("vorlesen", "qwen-schnell"); w.nehmen("vertonen", "qwen-schnell"); assert w.lader.angestellt == ["qwen-schnell"]
    w.abbrechen("vorlesen"); assert "qwen-schnell" in w.lader.stand              # die andere Karte wartet noch darauf
    w.da.add("qwen-schnell"); w.lader.ende("qwen-schnell")
    assert w.umgestellt == [("vertonen", "qwen-schnell", "qwen-klon")] and w.arbeitet("vorlesen") == "qwen-klon"


def test_anderes_nehmen_waehrend_geladen_wird(tausch):
    w = tausch(); w.nehmen("ki", GROSS); w.nehmen("ki", KLEIN)
    assert w.laedt("ki") is None and GROSS not in w.lader.stand and w.arbeitet("ki") == KLEIN


def test_neustart_waehrend_des_ladens(tausch):
    w = tausch(); w.nehmen("ki", GROSS)
    w.lader.halt.set(); w.lader.ende(GROSS, "abgebrochen")                        # App wird beendet: der Wunsch bleibt
    cfg = w.gespeichert[-1]; assert cfg["modell_wechsel"] == {"ki": GROSS}
    w2 = tausch(cfg); w2.fortsetzen(); assert w2.lader.angestellt == [GROSS]       # nächster Start: weiter
    w2.da.add(GROSS); w3 = tausch(dict(cfg)); w3.fortsetzen()                      # inzwischen da (andere App): benutzen
    assert w3.umgestellt == [("ki", GROSS, KLEIN)] and not w3.lader.angestellt
    w4 = tausch({"modell_wechsel": {"ki": "llm:gibts-nicht", "quatsch": "x"}}); w4.fortsetzen()
    assert w4.cfg["modell_wechsel"] == {} and not w4.lader.angestellt


def test_startet_nicht_dann_wieder_das_alte(tausch):
    w = tausch(); w.da.add(GROSS); w.nehmen("ki", GROSS)
    w.gescheitert("ki", GROSS, KLEIN, "Ließ sich nicht starten: Prüfsumme")
    assert w.arbeitet("ki") == KLEIN and w.gespeichert[-1]["modell"] == "qwen35-9b" and w.fehler["ki"][0] == GROSS


# ---------- modelle.laden ----------
def test_zu_wenig_platz_und_angefangenes_zaehlt(monkeypatch, tmp_path):
    monkeypatch.setattr(modelle, "GEMEINSAM", tmp_path / "noch" / "nicht" / "da"); monkeypatch.setattr(engine, "MODELL_ORDNER", tmp_path)
    with pytest.raises(engine.EngineFehler, match="Zu wenig Platz auf dem Mac: 20,0 GB frei, gebraucht werden 27,9 GB."):
        modelle.platz_pruefen([GROSS], frei=20_000_000_000)
    teil = tmp_path / "unsloth_Qwen3.5-35B-A3B-GGUF_Qwen3.5-35B-A3B-Q4_K_M.gguf.downloadInProgress"
    with open(teil, "wb") as f:
        f.truncate(15_000_000_000)
    modelle.platz_pruefen([GROSS], frei=20_000_000_000)                             # 15 GB liegen schon da
    assert modelle.fehler_text(OSError(28, "No space left on device")) == "Zu wenig Platz auf dem Mac."
    assert "Verbindung" in modelle.fehler_text(engine.EngineFehler("Download x unterbrochen: Timeout"))


def test_erste_stimme_laedt_das_hilfsmodell_mit(monkeypatch, tmp_path):
    from kai_ki import sprecher_qwen as q
    da, geladen, staende = set(), [], []
    monkeypatch.setattr(modelle, "auf_dem_mac", lambda mid: mid in da)
    monkeypatch.setattr(modelle, "platz_pruefen", lambda ids: None)
    monkeypatch.setattr(q, "einrichten", lambda m: None); monkeypatch.setattr(q, "gewichte_pruefen", lambda hf, repo: geladen.append(("geprüft", repo)))
    monkeypatch.setattr(q, "HF", tmp_path); monkeypatch.setattr(q, "referenz_da", lambda art="maennlich": False)
    monkeypatch.setattr(modelle, "geladen_merken", lambda *a: None)

    def snapshot(py, hf, repo, fortschritt, gb, halt, log):
        fortschritt("…", 100); geladen.append(repo); da.add(next(k for k, v in katalog.SPRACH.items() if v["repo"] == repo))
    monkeypatch.setattr(modelle, "_snapshot", snapshot)
    modelle.laden("qwen-schnell", lambda t, p: staende.append(p))
    repos = [katalog.SPRACH[k]["repo"] for k in ("qwen-schnell", "qwen-entwurf")]
    assert geladen[:2] == repos and {x for x in geladen[2:]} == {("geprüft", r) for r in repos}
    assert [p for p in staende if p is not None] == [30, 99]                         # EIN Fortschritt über beide (2,0 von 6,5 GB)
    # falsche Prüfsumme: verworfen, gilt nicht als geladen
    da.clear(); hub = tmp_path / "hub" / ("models--" + repos[0].replace("/", "--")); hub.mkdir(parents=True)

    def falsch(hf, repo):
        raise q.SprecherFehler("Prüfsumme stimmt nicht")
    monkeypatch.setattr(q, "gewichte_pruefen", falsch)
    with pytest.raises(q.SprecherFehler):
        modelle.laden("qwen-schnell")
    assert not hub.exists()


def test_auswahl_nur_was_der_mac_tragen_kann(monkeypatch):
    ids = lambda rolle, ram, **k: [e["id"] for e in modelle.zur_auswahl(rolle, ram, **k)]  # noqa: E731
    monkeypatch.setattr(modelle, "auf_dem_mac", lambda mid: False)
    assert ids("ki", 64)[:3] == [GROSS, KLEIN, "llm:qwen35-27b"] and GROSS not in ids("ki", 16) and KLEIN in ids("ki", 16)
    assert ids("vorlesen", 16) == ids("vertonen", 16) == ["qwen-klon", "qwen-schnell"] and ids("mikrofon", 16) == ["whisper"]
    monkeypatch.setitem(katalog.MODELLE["qwen4-35b-a3b"], "llama_min", "b99999"); assert "llm:qwen4-35b-a3b" not in ids("ki", 64)
    monkeypatch.setitem(katalog.MODELLE["qwen35-9b"], "angeboten", False)
    assert KLEIN not in ids("ki", 64) and KLEIN in ids("ki", 64, benutzt=KLEIN)      # benutzt bzw. auf dem Mac: bleibt sichtbar


# ---------- Wechsel im laufenden Betrieb ----------
def test_engine_wechselt_erst_nach_laufenden_auftraegen(monkeypatch):
    e = engine.Engine("qwen35-9b", melden=lambda t: None, plaetze=2); lauf = []
    monkeypatch.setattr(e, "stoppen", lambda: lauf.append("stopp")); monkeypatch.setattr(e, "starten", lambda **k: lauf.append(e.modell_key))
    frei = threading.Event(); drin = threading.Event()

    def auftrag():
        with e.benutzen("qwen35-9b"):
            drin.set(); frei.wait(5); lauf.append("Auftrag fertig")
    t = threading.Thread(target=auftrag); t.start(); drin.wait(5)
    w = threading.Thread(target=e.standard_setzen, args=("qwen35-35b-a3b",)); w.start(); time.sleep(0.1)
    assert lauf == []                                                               # wartet auf den laufenden Auftrag
    frei.set(); t.join(5); w.join(5)
    assert lauf == ["Auftrag fertig", "stopp", "qwen35-35b-a3b"] and e.standard_key == "qwen35-35b-a3b" and e.standard_name == "Qwen3.5 35B"

    def kaputt(**k):
        if e.modell_key == "qwen35-9b":
            raise engine.PruefFehler("Prüfsumme stimmt nicht")
    monkeypatch.setattr(e, "starten", kaputt)
    with pytest.raises(engine.PruefFehler):
        e.standard_setzen("qwen35-9b")
    assert e.standard_key == e.modell_key == "qwen35-35b-a3b"                        # wieder das vorige


# ---------- Übernahme aus 0.1.49 ----------
ALT = {"verbindungen": [{"kai_url": "https://kai.beispiel.de", "token": "t1", "name": "Mac mini"},
                        {"kai_url": "https://test.kai.beispiel.de", "token": "t2", "name": "Mac mini"}],
       "aussehen": "dunkel", "modell": "qwen35-35b-a3b", "chat_modell": None, "chat_vorlesen": True, "chat_mikro": True, "vorlesen_vorladen": True,
       "kai_aufgaben": {"lesen": True, "chat": True, "hoeren": False, "vorlesen": True, "vertonen": True, "sprechen": True},
       "kai_modell_umschalten": True, "heimnetz": {"an": True, "anmeldung": "ohne", "port": 8090, "https": False, "vorlesen": True}}


def test_uebernahme_laesst_alles_stehen(monkeypatch):
    monkeypatch.setattr(modelle, "auf_dem_mac", lambda mid: mid in {GROSS, "qwen-klon", "qwen-schnell", "whisper"})
    cfg = json.loads(json.dumps(ALT))
    assert modelle.uebernehmen(cfg) and not modelle.uebernehmen(cfg)                 # genau einmal
    assert {k: cfg[k] for k in ALT} == ALT
    assert cfg["vorlese_modell"] == "qwen-schnell" and cfg["vertonungs_modell"] == "qwen-klon"      # wer bisher sprach, spricht weiter
    aus = {**json.loads(json.dumps(ALT)), "vorlesen_vorladen": False}; modelle.uebernehmen(aus)
    assert aus["kai_aufgaben"] == {**{k: v for k, v in ALT["kai_aufgaben"].items() if k != "sprechen"}, "vorlesen": False}
    assert aus["heimnetz"] == {**ALT["heimnetz"], "vorlesen": False}                 # war ausdrücklich aus → bleibt aus
    leer = {}; modelle.uebernehmen(leer)
    assert "kai_aufgaben" not in leer and leer["vorlese_modell"] == "qwen-schnell"


def test_unbekanntes_modell_faellt_auf_die_vorgabe_zurueck():
    assert modelle.gewaehlt({"modell": "gibts-nicht"}, "ki") == KLEIN == f"llm:{einstellungen.VORGABE_MODELL}"
    assert modelle.gewaehlt({"vorlese_modell": "whisper"}, "vorlesen") == "qwen-klon"
    assert engine.Engine("gibts-nicht").modell_key == "qwen35-9b"
