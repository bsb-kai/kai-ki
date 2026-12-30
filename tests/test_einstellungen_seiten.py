"""Einstellungen (0.1.50): vier Seiten Allgemein · Modell · KAI · Heimnetz — Wort für Wort und in dieser Reihenfolge wie im abgestimmten
Klick-Dummy, für beide Ausgaben; jede Änderung gilt sofort. Fenster ohne Bildschirm (Qt „offscreen“)."""
import json
import os
import shutil
import socket
import sys

import pytest

from kai_ki import __version__
from test_ausgabe import lauf

pytestmark = pytest.mark.skipif(sys.platform != "darwin" and not os.environ.get("KAI_KI_FENSTER"), reason="Fenster nur mit Qt prüfbar")

KI, KLEIN = "llm:qwen35-35b-a3b", "llm:qwen35-9b"
DA = {KI, KLEIN, "qwen-klon", "whisper"}

# ---------- Wortlaut beider Ausgaben (eigener Prozess: die Ausgabe steht beim Import fest) ----------
TEXTE = """
    import json, os
    from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QLineEdit
    app = QApplication([]); app.setQuitOnLastWindowClosed(False)
    from kai_ki import app as A, autostart, einstellungen as E, heimnetz as H, modelle as M
    da = set(json.loads(os.environ["DA"])); M.auf_dem_mac = lambda m: m in da
    A.ram_gb = lambda: 64; H.lan_ips = lambda: ["192.168.1.20"]; H.rechnername = lambda: "mac-mini.local"
    alle = M.zur_auswahl                              # die Vorlage zeigt drei KI-Modelle, die Liste hat mehr
    M.zur_auswahl = lambda r, *a, **k: [e for e in alle(r, *a, **k) if r != "ki" or e["id"] in ("llm:qwen35-35b-a3b", "llm:qwen35-9b", "llm:qwen35-27b")]
    E.speichern({"modell": "qwen35-35b-a3b", "vorlese_modell": "qwen-klon", "verbindungen": [{"kai_url": "https://kai.beispiel.de", "token": "x", "name": "Mac"}]})
    A.Fenster.starten = lambda self: None
    f = A.Fenster(); f.heimnetz.zugaenge.benutzer_setzen("Büro", "geheim123")
    f.lader._laden = lambda *a, **k: __import__("time").sleep(30)
    f.ablaeufe = [type("L", (), {"is_alive": lambda s: True, "stoppen": lambda s: None, "hallo_jetzt": lambda s: None})()]
    f.stati["kai.beispiel.de"] = "bereit"; f.status_setzen("", "bereit"); f.heimnetzseite.zeichnen()
    f.show(); f.reiter.setCurrentIndex(f.einstellungen_index); app.processEvents()
    import re
    def texte(w):
        teile = []
        for x in w.findChildren(QLabel) + w.findChildren(QAbstractButton) + w.findChildren(QLineEdit):
            t = re.sub("<[^>]+>", "", x.text()).strip() or (x.accessibleName() and "[" + x.accessibleName() + "]")
            if t and x.isVisible():
                p = x.mapTo(w, x.rect().topLeft()); teile.append((p.y() // 1, p.x(), t))
        return teile
    raus = {"seiten": [f.reiter.tabText(i) for i in range(f.reiter.count())], "reiter": [f.einst_reiter.tabText(i) for i in range(f.einst_reiter.count())],
            "offen": f.einst_reiter.currentIndex()}
    for name, i in f.einst_index.items():
        f.einst_reiter.setCurrentIndex(i); app.processEvents(); app.processEvents()
        # links von oben nach unten (Texte), rechts dazu (Knöpfe, Schalter) — beides für sich geordnet
        t = sorted(texte(f.einst_reiter.widget(i))); mitte = 300
        raus[name] = [x[2] for x in t if x[1] < mitte]; raus[name + "_rechts"] = [x[2] for x in t if x[1] >= mitte]
    f.einst_reiter.setCurrentIndex(1); f.wechsel.nehmen("ki", "llm:qwen35-27b"); f.lader.stand["llm:qwen35-27b"]["prozent"] = 40
    f.modellseite.zeichnen(); app.processEvents()
    z = f.modellseite.zeilen[("ki", "llm:qwen35-27b")]
    raus["laedt"] = [x.text() for x in z["zeile"].findChildren(QLabel)] + list(z["knoepfe"]) + [z["balken"].value()]
    print(json.dumps(raus), flush=True); os._exit(0)
"""


@pytest.mark.parametrize("ausgabe", ["bsb", "partner"])
def test_wortlaut_wie_im_dummy(tmp_path, ausgabe):
    r = lauf(tmp_path, ausgabe, TEXTE, DA=json.dumps(sorted(DA)))
    p = ausgabe == "partner"
    port, da = "8081" if p else "8080", "auf dem Mac, gemeinsam mit KAI KI" if p else "auf dem Mac"
    assert r["seiten"] == ["Chat", "Aktivität"] + ([] if p else ["Training"]) + ["Einstellungen"]
    assert r["reiter"] == ["Allgemein", "Modell", "KAI", "Heimnetz", "Sicherung"] and r["offen"] == 0
    assert r["allgemein"] == ["Beim Anmelden starten", "Die App startet von selbst, wenn der Mac hochfährt und sich jemand anmeldet.",
                              f"Version {__version__}", "Neue Versionen holst du mit einem Klick."]
    assert r["allgemein_rechts"] == ["[Beim Anmelden starten]", "Nach neuer Version suchen"]
    assert r["modell"] == [
        "So tauschst du ein Modell: auf „Nehmen“ drücken. Liegt es noch nicht auf dem Mac, auf „Laden“. Danach wird es von selbst benutzt.",
        "KI-Modell", "liest Lieferscheine und Dokumente, beantwortet Fragen",
        "Qwen3.5 35B", f"groß, aber schnell · 22,9 GB · {da}", "Qwen3.5 9B", f"klein · 6,6 GB · {da}",
        "Qwen3.5 27B", "genauer, langsamer · 17,6 GB · noch nicht auf dem Mac",
        "Umschalten erlauben", "KAI darf beim Systemcheck kurz ein anderes Modell testen. Danach arbeitet wieder das gewählte.",
        "Stimme zum Vorlesen (TTS)", "spricht die Antworten im Chat", "Qwen3-TTS", f"klingt am besten, beginnt später · 4,5 GB · {da}",
        "Qwen3-TTS schnell", "beginnt sofort · 2,0 GB · noch nicht auf dem Mac",
        "Stimme für Erklärvideos (TTS)", "spricht den Text der Filme", "Qwen3-TTS", f"klingt am besten · 4,5 GB · {da}",
        "Qwen3-TTS schnell", "schneller fertig · 2,0 GB · noch nicht auf dem Mac",
        "Mikrofon", "macht aus Sprache Text", "Whisper", f"Deutsch und Englisch · 1,6 GB · {da}",
        "Neue Modelle erscheinen hier in der Liste." + (" Gelöscht wird nur in KAI KI, weil beide Apps dieselben Dateien benutzen." if p else "")]
    assert r["modell_rechts"] == ["✓ wird benutzt"] + ([] if p else ["Entfernen"]) + ["Nehmen", "Laden", "[Umschalten erlauben]", "✓ wird benutzt", "Laden",
                                  "✓ wird benutzt", "Laden", "✓ wird benutzt"]
    assert r["laedt"] == ["Qwen3.5 27B", "genauer, langsamer · 17,6 GB · wird geladen, 40 %", "Bis es fertig ist, arbeitet Qwen3.5 35B weiter.",
                          "Abbrechen", 40]
    assert r["kai"] == ["Verbunden mit", "kai.beispiel.de", "Dieser Mac macht für KAI", "Belege und Dokumente lesen",
                        "Lieferscheine, Rechnungen und andere Unterlagen", "KI-Chat beantworten", "Fragen und angehängte Dokumente", "Mikrofon",
                        "macht aus Sprache Text", "Antworten vorlesen", "liest Antworten laut vor", "Erklärvideos vertonen", "spricht den Text der Filme",
                        "Alles anhalten", "Angehalten nimmt der Mac keine Aufträge aus KAI an."]
    assert sorted(r["kai_rechts"][:2]) == ["Trennen", "✓ verbunden"] and r["kai_rechts"][2:] == [
        "Weitere Verbindung koppeln" if p else "Weiteres KAI koppeln", "[Belege und Dokumente lesen]", "[KI-Chat beantworten]", "[Mikrofon]",
        "[Antworten vorlesen]", "[Erklärvideos vertonen]", "Anhalten"]
    assert r["heimnetz"] == ["Erreichbar unter", f"http://mac-mini.local:{port}", f"oder http://192.168.1.20:{port}", "Anschluss",
                             "Nur ändern, wenn ein anderes Programm ihn belegt.", "Anmeldung", "Benutzer mit Kennwort", "Ohne Kennwort", "Benutzer: Büro",
                             "Dieser Mac macht für das Heimnetz", "KI-Chat beantworten", "Fragen aus dem Browser anderer Geräte im eigenen Netz", "Mikrofon",
                             "macht aus Sprache Text. Aus: Sprechen geht über die Diktiertaste des Geräts.", "Antworten vorlesen", "liest Antworten laut vor",
                             "Es antwortet das KI-Modell Qwen3.5 35B, bis zu 4 Fragen gleichzeitig."]
    assert r["heimnetz_rechts"] == ["ausgeschaltet", port, "Ändern", "[KI-Chat beantworten]", "[Mikrofon]", "[Antworten vorlesen]"]


# ---------- Verhalten ----------
_BEHALTEN = []          # Fenster bis zum Ende behalten (halb zerstörte Fenster stürzten sonst im nächsten Test ab)


def freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def bauen(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_KI_ORDNER", str(tmp_path)); monkeypatch.setenv("KAI_KI_HEIM", str(tmp_path))
    from kai_ki import einstellungen, modelle
    monkeypatch.setattr(einstellungen, "ORDNER", tmp_path)
    monkeypatch.setattr(einstellungen, "DATEI", tmp_path / "einstellungen.json")
    da = set(DA); monkeypatch.setattr(modelle, "auf_dem_mac", lambda mid: mid in da)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([]); app.setQuitOnLastWindowClosed(False)
    from kai_ki import app as kapp
    monkeypatch.setattr(kapp.SprecherWahl, "vorladen_im_hintergrund", lambda self, *a: None)
    fenster = []

    def neu(ram=64, cfg=None, seite="allgemein"):
        monkeypatch.setattr(kapp, "ram_gb", lambda: ram)
        if cfg:
            einstellungen.speichern(cfg)
        f = kapp.Fenster(); f.show(); f.reiter.setCurrentIndex(f.einstellungen_index); f.einst_reiter.setCurrentIndex(f.einst_index[seite])
        app.processEvents(); fenster.append(f)
        return f
    neu.app, neu.da, neu.laden = app, da, einstellungen.laden
    yield neu
    for f in fenster:
        f.heimnetz.stoppen(); f.tray.hide(); f.hide()
    _BEHALTEN.extend(fenster); app.processEvents()


def test_modell_nehmen_laden_entfernen(bauen, monkeypatch):
    from kai_ki import ausgabe, modelle
    f = bauen(seite="modell", cfg={"modell": "qwen35-35b-a3b", "vorlese_modell": "qwen-klon"}); s = f.modellseite
    knopf = lambda r, m, t: s.zeilen[(r, m)]["knoepfe"][t]  # noqa: E731
    assert not s.zeilen[("vorlesen", "qwen-klon")]["knoepfe"]                       # wird benutzt: nichts zu drücken
    knopf("ki", KLEIN, "Nehmen").click()
    assert bauen.laden()["modell"] == "qwen35-9b" and s.zeilen[("ki", KLEIN)]["zustand"].text() == "✓ wird benutzt"
    assert set(s.zeilen[("ki", KI)]["knoepfe"]) == ({"Nehmen"} if ausgabe.PARTNER else {"Entfernen", "Nehmen"})
    import time
    ende = time.time() + 20                               # der Wechsel läuft in einem eigenen Faden (auf dem Bau-Mac spürbar später)
    while "Qwen3.5 9B" not in f.heimnetzseite.dienst.quelle_text() and time.time() < ende:
        time.sleep(0.02)
    assert "Qwen3.5 9B" in f.heimnetzseite.dienst.quelle_text() and f.chat_engine().standard_key == "qwen35-9b"      # Chat und Heimnetz ziehen mit
    # Entfernen nur nach Rückfrage; ein benutztes nie
    fragen, weg = [], []
    monkeypatch.setattr(modelle, "entfernen", lambda m: (weg.append(m), bauen.da.discard(m)))
    s.frage = lambda *a: fragen.append(a[1:]) or False
    if ausgabe.PARTNER:                                   # gemeinsame Dateien: hier wird nie gelöscht
        s.entfernen = None; bauen.da.discard(KI); s.zeichnen(); return
    knopf("ki", KI, "Entfernen").click(); assert not weg
    assert fragen == [("Modell entfernen?", "Qwen3.5 35B gibt 22,9 GB frei. Du kannst es später wieder laden.", "Entfernen")]
    s.frage = lambda *a: True
    knopf("ki", KI, "Entfernen").click(); assert weg == [KI] and set(s.zeilen[("ki", KI)]["knoepfe"]) == {"Laden"}
    # Laden: Balken, der Knopf „Abbrechen“ bleibt beim Fortschritt derselbe (ein Klick geht nicht verloren)
    monkeypatch.setattr(f.lader, "anstellen", lambda m: f.lader.stand.update({m: {"prozent": 0}}))
    knopf("ki", KI, "Laden").click(); ab = knopf("ki", KI, "Abbrechen")
    f.lader.stand[KI]["prozent"] = 55; s.zeichnen()
    assert s.zeilen[("ki", KI)]["balken"].value() == 55 and knopf("ki", KI, "Abbrechen") is ab
    f.lader.stand.pop(KI); bauen.da.add(KI); f.lader.fertig.emit(KI, "")
    assert bauen.laden()["modell"] == "qwen35-35b-a3b" and s.zeilen[("ki", KI)]["zustand"].text() == "✓ wird benutzt"
    # Fehler: der Satz steht in der Zeile, das alte arbeitet weiter
    knopf("ki", "llm:qwen35-27b", "Laden").click(); f.lader.stand.clear(); f.lader.fertig.emit("llm:qwen35-27b", "Zu wenig Platz auf dem Mac.")
    from PySide6.QtWidgets import QLabel
    assert "Zu wenig Platz auf dem Mac." in [x.text() for x in s.zeilen[("ki", "llm:qwen35-27b")]["zeile"].findChildren(QLabel)]
    assert f.wechsel.arbeitet("ki") == KI


def test_umschalten_und_aufgaben_an_kai(bauen, monkeypatch):
    f = bauen(seite="kai"); gemeldet = []
    monkeypatch.setattr(f, "kai_melden", lambda: gemeldet.append(f.kai_zusatz()))
    assert f.kai_zusatz() == {"aufgaben": {"lesen": True, "chat": True, "hoeren": True, "vorlesen": True, "vertonen": True, "sprechen": True},
                              "stimme_an": True, "umschalten": False}
    f.modellseite.schalter.click(); assert bauen.laden()["kai_modell_umschalten"] is True and gemeldet[-1]["umschalten"] is True
    f.kaiseite.schalter["vorlesen"].click()
    assert bauen.laden()["kai_aufgaben"]["vorlesen"] is False and gemeldet[-1]["stimme_an"] is False
    assert gemeldet[-1]["aufgaben"]["sprechen"] is True and gemeldet[-1]["aufgaben"]["vertonen"] is True
    f.kaiseite.schalter["vertonen"].click(); assert gemeldet[-1]["aufgaben"]["sprechen"] is False


def test_koppeln_trennen_anhalten(bauen, monkeypatch):
    from kai_ki import app as kapp
    from kai_ki.kai import KaiFehler
    lauf_ = []
    monkeypatch.setattr(kapp.Fenster, "starten", lambda self: lauf_.append("start"))
    f = bauen(seite="kai"); k = f.kaiseite
    assert [x.text() for x in k.liste.findChildren(type(k.fehler))] == ["Noch nicht verbunden."] and not k.alles_knopf.isEnabled()
    k.neu_knopf.click(); bauen.app.processEvents()
    assert k.block.isVisible() and not k.neu_knopf.isVisible() and k.adresse.placeholderText() == "https://kai.beispiel.de" and not k.adresse.text()
    k.koppeln_knopf.click(); assert k.fehler.text() == "Bitte Adresse und Code eintragen."

    class KaiAttrappe:
        def __init__(self, adresse, token=None): self.adresse = adresse
        def koppeln(self, code):
            if code != "ABCD-EFGH":
                raise KaiFehler("Der Code gilt nicht mehr.")
            return {"token": "geheim", "name": "Mac mini"}
    monkeypatch.setattr(kapp, "Kai", KaiAttrappe)
    k.adresse.setText("kai.beispiel.de/"); k.code.setText("xxxx"); k.koppeln_knopf.click(); assert k.fehler.text() == "Der Code gilt nicht mehr."
    k.code.setText("abcd-efgh"); k.koppeln_knopf.click(); bauen.app.processEvents()
    assert bauen.laden()["verbindungen"] == [{"kai_url": "https://kai.beispiel.de", "token": "geheim", "name": "Mac mini"}]
    assert lauf_ and not k.block.isVisible() and len(k.trennen_knoepfe) == 1 and k.alles_knopf.text() == "Wieder starten"
    assert k.alles_text.text() == "Alles ist angehalten"
    fragen = []; k.frage = lambda *a: fragen.append(a[1:]) or True
    k.trennen_knoepfe[0].click()
    assert fragen == [("Verbindung trennen?", "kai.beispiel.de schickt diesem Mac dann keine Aufträge mehr. Zum Verbinden brauchst du wieder einen Code.",
                       "Trennen")] and bauen.laden()["verbindungen"] == []


def test_heimnetz_gilt_sofort(bauen):
    import requests
    from kai_ki.heimnetzfenster import MIKROFON, WARNUNG
    port = freier_port()
    f = bauen(seite="heimnetz", ram=16, cfg={"modell": "qwen35-9b", "heimnetz": {"port": port}}); h = f.heimnetzseite; app = bauen.app
    assert "bis zu 1 Frage gleichzeitig." in h.antwortet.text() and h.benutzer_text.text() == "Noch kein Benutzer festgelegt" and h.benutzer_knopf.text() == "Festlegen"
    d = h.dialog_bauen(h, ""); d.setzen = h._benutzer_setzen; d.name.setText("Büro"); d.kennwort.setText("kurz"); d.bestaetigen()
    assert "mindestens" in d.meldung.text() and not d.result()
    d.kennwort.setText("geheim123"); d.bestaetigen(); assert d.result() == 1
    h.zeichnen(); assert h.benutzer_text.text() == "Benutzer: <b>Büro</b>" and h.benutzer_knopf.text() == "Ändern"
    h.an.click(); app.processEvents()
    assert f.heimnetz.laeuft() and h.stand.text() == "✓ läuft" and bauen.laden()["heimnetz"]["an"] is True
    assert requests.get(f"http://127.0.0.1:{port}/api/stand", timeout=5).json()["anmeldung"] == "benutzer"
    h.anmeldung["ohne"].click(); app.processEvents()
    assert h.warnung.isVisible() and h.warnung.text() == WARNUNG and not h.benutzer_zeile.isVisible()
    h.vorlesen.click(); assert bauen.laden()["heimnetz"]["vorlesen"] is False
    neu = freier_port(); h.port.setText(str(neu)); h.port.editingFinished.emit()
    assert h.adresse.text().endswith(f":{neu}") and requests.get(f"http://127.0.0.1:{neu}/api/stand", timeout=5).json()["anmeldung"] == "ohne"
    h.port.setText("99999"); h.port.editingFinished.emit(); assert h.port.text() == str(neu)
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0)); s.listen(1); belegt = s.getsockname()[1]
        h.port.setText(str(belegt)); h.port.editingFinished.emit()
        assert h.stand.text() == "läuft nicht" and "belegt" in h.fehler.text() and h.fehler.isVisible()
    h.port.setText(str(neu)); h.port.editingFinished.emit(); assert h.stand.text() == "✓ läuft"
    if shutil.which("openssl"):
        h.https.click(); app.processEvents()
        assert f.heimnetz.laeuft() and h.adresse.text().startswith("https://") and h.https_text.text() == MIKROFON[True]
    h.an.click(); assert h.stand.text() == "ausgeschaltet" and not f.heimnetz.laeuft()


def test_start_mit_einstellungen_aus_0149(bauen, tmp_path):
    """Update: Kopplungen, Modell, Heimnetz („Ohne Kennwort“ bleibt), Autostart, Umschalten stehen danach wie vorher."""
    from kai_ki import autostart
    from test_wechsel import ALT
    alt = json.loads(json.dumps(ALT)); alt["heimnetz"]["port"] = freier_port(); alt["verbindungen"] = []       # nichts starten
    autostart.setzen(True); (tmp_path / "heimnetz").mkdir()
    f = bauen(cfg=alt, seite="heimnetz")
    neu = bauen.laden(); assert {k: neu[k] for k in alt} == alt
    assert f.allgemein.autostart.isChecked() and f.modellseite.schalter.isChecked() and f.wechsel.arbeitet("ki") == KI
    h = f.heimnetzseite; assert h.an.isChecked() and f.heimnetz.laeuft() and h.anmeldung["ohne"].isChecked() and h.warnung.isVisible()
    assert not f.kaiseite.schalter["hoeren"].isChecked() and f.kaiseite.schalter["lesen"].isChecked()


def test_dienst_wartet_auf_das_erste_modell(bauen, monkeypatch):
    """Neuer Mac: noch kein Modell — nach dem Koppeln lädt das KI-Modell, danach startet der Dienst von selbst."""
    bauen.da.clear()
    from kai_ki import app as kapp
    monkeypatch.setattr(kapp.Lader, "anstellen", lambda self, m: self.stand.update({m: {"prozent": 0}}))
    f = bauen(seite="kai", cfg={"verbindungen": [{"kai_url": "https://kai.beispiel.de", "token": "x", "name": "M"}]})
    assert f._start_wartet and f.wechsel.laedt("ki") == KLEIN and not f.ablaeufe and "geladen" in f.status_text
    assert f.kaiseite.alles_knopf.text() == "Anhalten"
    gestartet = []; monkeypatch.setattr(f, "starten", lambda: gestartet.append(1))
    f.lader.stand.clear(); bauen.da.add(KLEIN); f.lader.fertig.emit(KLEIN, ""); bauen.app.processEvents()
    assert gestartet == [1] and not f._start_wartet and f.wechsel.arbeitet("ki") == KLEIN


def test_sicherung_seite(bauen, monkeypatch, tmp_path):
    """Ohne Erlaubnis nur der Hinweis; mit Erlaubnis Stand, Jetzt sichern, Aufbewahren; Schalten geht über den Dienst an KAI."""
    from kai_ki import sicherung
    monkeypatch.setattr(sicherung.Sicherung, "verbindungen_setzen", lambda self, kais: setattr(self, "staende", {k.adresse: {} for k in kais}))
    u = "https://kai.beispiel.de"
    f = bauen(cfg={"verbindungen": [{"kai_url": u, "token": "t" * 30, "name": "Mac"}]}, seite="sicherung"); s, d = f.sicherungseite, f.sicherung
    w = s.je[u]; assert not w["an"].isEnabled() and "Wartet auf KAI" in w["satz"].text() and not w["zeilen"][0].isVisible()
    d.staende[u]["soll"] = {"erlaubt": False, "an": False}; s.zeichnen(); assert "Administration → KI → Geräte" in w["satz"].text()
    d.staende[u] = {"soll": {"erlaubt": True, "an": True, "tage": 14}, "stand": {"phase": "ok", "frei": 9 * 10 ** 11, "belegt": 11 * 10 ** 9}}
    d.e["laeufe"] = {u: {"ok": "2026-12-30T05:12:00", "bytes": 11 * 10 ** 9}}; s.zeichnen()
    assert w["an"].isChecked() and w["jetzt"].isEnabled() and w["tage"].currentText() == "14 Tage" and "in Ordnung" in w["stand"].text() and "900 GB frei" in s.platz.text()
    gerufen = []; monkeypatch.setattr(d, "schalten", lambda *a, **k: gerufen.append((a, k)))
    w["jetzt"].click(); w["an"].click(); w["tage"].activated.emit(0)
    assert gerufen == [((u,), {"jetzt": True}), ((u,), {"an": False}), ((u,), {"tage": 7})]
    d.e["laeufe"][u]["fehler"] = "Zu wenig Platz"; s.zeichnen(); assert w["stand"].text() == "ging nicht" and "Zu wenig Platz" in w["letzte"].text()
    from kai_ki.sicherungseite import KennwortDialog
    k = KennwortDialog(s, d.kennwort_setzen); k.k1.setText("kurz"); k.k2.setText("anders"); k.bestaetigen(); assert "nicht gleich" in k.fehler.text()
    k.k2.setText("kurz"); k.bestaetigen(); assert "12 Zeichen" in k.fehler.text() and not d.e["kennwort"]


def test_schalter_aus_kai(bauen):
    f = bauen(cfg={"verbindungen": []}); f.aufgaben_aus_kai({"chat": False, "quatsch": True, "sprechen": False})
    assert f.aufgaben()["chat"] is False and f.aufgaben()["vorlesen"] is True and "quatsch" not in f.cfg["kai_aufgaben"]
