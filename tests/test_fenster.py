"""Fensteraufbau im echten macOS-Stil (läuft beim Bauen auf dem Mac-Runner von GitHub).

Peter 2026-11-18: „Anmeldefenster zu klein“ — in 0.1.14 standen KAI-Adresse und Code schmal in der Mitte und wurden in
der Höhe gestaucht, bis der Text abgeschnitten war. Geprüft wird: kein Eingabefeld/Knopf ist niedriger als nötig, die
Felder nutzen die Breite — auch in einem kleinen Fenster (dort scrollt die Seite statt zu stauchen)."""
import os
import sys

import pytest

# Auf dem Mac immer; anderswo mit KAI_KI_FENSTER=1 (Qt „offscreen“) — seit 0.1.25 Fusion-Stil, also überall gleich gezeichnet
pytestmark = pytest.mark.skipif(sys.platform != "darwin" and not os.environ.get("KAI_KI_FENSTER"), reason="Fensteraufbau nur im macOS-Stil prüfbar")


@pytest.fixture()
def fenster(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_KI_ORDNER", str(tmp_path))
    from kai_ki import einstellungen
    monkeypatch.setattr(einstellungen, "ORDNER", tmp_path)
    monkeypatch.setattr(einstellungen, "DATEI", tmp_path / "einstellungen.json")   # leer = keine Verbindung, nichts startet
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    from kai_ki.app import Fenster
    f = Fenster(); f.show(); app.processEvents()
    f.reiter.setCurrentIndex(f.einstellungen_index); app.processEvents()      # Koppeln, Modell und Start stehen in den Einstellungen
    f.einst_reiter.setCurrentIndex(f.einst_index["kai"]); app.processEvents()  # … unter „KAI“ (0.1.35)
    yield f, app
    f.tray.hide(); f.hide(); f.deleteLater(); app.processEvents()


def _nicht_gestaucht(f):
    # 0.1.35: Einstellungen → Reiter „KAI“ (Verbindungen, Antwortmodell, Aufgaben mit „Alles anhalten/starten“)
    assert f.einst_reiter.currentIndex() == f.einst_index["kai"]
    for name in ("adresse", "code", "koppeln_knopf", "entfernen_knopf", "modell", "speichern_knopf", "alles_knopf"):
        w = getattr(f, name)
        assert w.height() >= w.minimumSizeHint().height(), f"{name} gestaucht: {w.height()} < {w.minimumSizeHint().height()}"


def test_koppeln_felder_breit_und_lesbar(fenster):
    f, app = fenster
    _nicht_gestaucht(f)
    assert f.adresse.width() >= 350, f"KAI-Adresse zu schmal: {f.adresse.width()}"
    assert f.code.width() == f.adresse.width()


def test_kleines_fenster_scrollt_statt_zu_stauchen(fenster):
    f, app = fenster
    f.resize(560, 480); app.processEvents()
    _nicht_gestaucht(f)


def test_reiter_training_ohne_kopplung(fenster):
    """Reiter „Training“ (0.1.18): ohne Kopplung und ohne Daten ist nur „Einrichten“ möglich, nichts ist gestaucht."""
    f, app = fenster
    reiter = f.centralWidget()
    namen = [reiter.tabText(i) for i in range(reiter.count())]
    assert namen == ["Chat", "Aktivität", "Training", "Einstellungen"]
    reiter.setCurrentIndex(2); app.processEvents()
    t = f.training
    assert not t.holen_knopf.isEnabled() and not t.start_knopf.isEnabled() and not t.abbruch_knopf.isEnabled()
    assert "koppeln" in t.daten_text.text()
    for w in (t.einricht_knopf, t.holen_knopf, t.start_knopf, t.quelle):
        assert w.height() >= w.minimumSizeHint().height()


def test_start_mit_eigenem_chat_modell(tmp_path, monkeypatch):
    """0.1.40 startete nicht (AttributeError 'Fenster' has no attribute 'modellliste'), sobald unter Chat ein eigenes Modell gewählt war:
    die Modellliste fragt beim Aufbau schon nach dem Chat-Modell (Mac mini 10.12.2026). Fenster muss mit dieser Einstellung starten."""
    import json
    monkeypatch.setenv("KAI_KI_ORDNER", str(tmp_path))
    from kai_ki import einstellungen
    monkeypatch.setattr(einstellungen, "ORDNER", tmp_path)
    datei = tmp_path / "einstellungen.json"
    datei.write_text(json.dumps({"chat_modell": "qwen35-27b", "modell": "qwen35-9b"}))
    monkeypatch.setattr(einstellungen, "DATEI", datei)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    from kai_ki.app import Fenster
    f = Fenster(); f.show(); app.processEvents()
    assert f.chat_modell_key() == "qwen35-9b"   # das eigene Modell liegt nicht auf dem Mac → Modell des KAI-Dienstes
    f.tray.hide(); f.hide(); f.deleteLater(); app.processEvents()


def test_ohne_aufraeumen_mit_version_und_zwei_mikrofonen(fenster):
    """0.1.48: kein Reiter „Aufräumen“ mehr, Karte „Version“ mit „Nach neuer Version suchen“, im Chat zwei Mikrofone (Diktat von macOS
    nur auf dem Mac sichtbar, Whisper wie bisher)."""
    import sys
    f, app = fenster
    r = f.centralWidget()
    assert "Aufräumen" not in [r.tabText(i) for i in range(r.count())]
    assert f.version_karte.knopf.text() == "Nach neuer Version suchen"
    assert hasattr(f.chat, "diktat") and f.chat.mikro.toolTip().startswith("Genau diktieren")
    assert f.chat.diktat.isVisibleTo(f.chat) == (f.chat.mikro_an() and sys.platform == "darwin")


def test_postfach_reste_aus_schluesselbund(tmp_path):
    import json
    from kai_ki import postfach_reste, schluesselbund as sb
    speicher = sb.Arbeitsspeicher()
    speicher.speichern(sb.schluessel("k1", "passwort"), "geheim"); speicher.speichern(sb.schluessel("k2", "refresh"), "token")
    d = tmp_path / "aufraeumen" / "postfach"; d.mkdir(parents=True)
    (d / "konten.json").write_text(json.dumps([{"id": "k1"}, {"id": "k2"}]))
    (tmp_path / "aufraeumen" / "lauf-1.json").write_text("{}")
    assert postfach_reste.entfernen(tmp_path / "aufraeumen", speicher) == 2
    assert speicher.werte == {} and not (tmp_path / "aufraeumen").exists()           # alles weg, auch die alten Protokolle
    assert postfach_reste.entfernen(tmp_path / "aufraeumen", speicher) == 0


def test_update_neueste_und_papierkorb(tmp_path):
    import json
    from kai_ki import aktualisieren as akt
    assert akt.neuer("0.1.48", "0.1.47") and not akt.neuer("0.1.47", "0.1.47")
    roh = json.dumps({"tag_name": "v0.1.48", "assets": [{"name": "KAI-KI-macOS-0.1.48.zip", "browser_download_url": "z", "size": 3,
                                                         "digest": "sha256:ab"}]})
    assert akt.neueste(holen=lambda u: roh)["sha256"] == "ab"
    alt = tmp_path / "KAI KI.app"; alt.mkdir(); korb = tmp_path / "korb"; korb.mkdir(); (korb / "KAI KI.app").mkdir()
    assert akt.in_papierkorb(alt, korb) and (korb / "KAI KI 2.app").is_dir() and not alt.exists()
