"""Kein Text abgeschnitten (Peter 2026-12-10: „die Höhe der Kästen, wo das Modell ist, sind einfach zu klein … generell die Größen prüfen“).
Geprüft in allen Reitern der Einstellungen und in mehreren Fensterbreiten: jeder sichtbare, umbrechende Text bekommt mindestens die
Höhe, die er bei seiner Breite braucht (QLabel.heightForWidth)."""
import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin" and not os.environ.get("KAI_KI_FENSTER"), reason="Fensteraufbau nur im macOS-Stil prüfbar")


def abgeschnitten(f, app):
    from PySide6.QtWidgets import QLabel
    raus = []
    for lab in f.findChildren(QLabel):
        if not lab.isVisible() or not lab.wordWrap() or not lab.text().strip():
            continue
        brauch = lab.heightForWidth(lab.width())
        if brauch > 0 and lab.height() + 2 < brauch:
            raus.append((lab.text()[:60], lab.width(), lab.height(), brauch))
    return raus


@pytest.mark.parametrize("breite, rechner", [(760, None), (900, None), (1100, None), (1300, None), (760, "ein-sehr-langer-rechnername-mit-vielen-teilen-0123456789ab-cdef")])
def test_kein_text_abgeschnitten(tmp_path, monkeypatch, breite, rechner):
    if rechner:                                             # Mac mit langem Namen (22.12.: Bau auf einem anderen Mac scheiterte daran)
        from kai_ki import heimnetz
        monkeypatch.setattr(heimnetz, "rechnername", lambda: rechner + ".local")
    monkeypatch.setenv("KAI_KI_ORDNER", str(tmp_path))
    from kai_ki import einstellungen
    monkeypatch.setattr(einstellungen, "ORDNER", tmp_path)
    monkeypatch.setattr(einstellungen, "DATEI", tmp_path / "einstellungen.json")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    from kai_ki.app import Fenster
    f = Fenster(); f.resize(breite, 800); f.show(); app.processEvents()
    f.reiter.setCurrentIndex(f.einstellungen_index); app.processEvents()
    fehler = {}
    for i in range(f.reiter.count()):
        f.reiter.setCurrentIndex(i)
        for _ in range(3): app.processEvents()
        r = abgeschnitten(f, app)
        if r: fehler[f'reiter{i}'] = r
    f.reiter.setCurrentIndex(f.einstellungen_index); app.processEvents()
    for name, idx in f.einst_index.items():
        f.einst_reiter.setCurrentIndex(idx)
        for _ in range(3): app.processEvents()
        r = abgeschnitten(f, app)
        if r: fehler[name] = r
        # und nichts ragt seitlich hinaus (die Seite rollt nur senkrecht)
        s = f.einstellungen_seite
        if s.widget().minimumSizeHint().width() > s.viewport().width() + 2: fehler[name + " breit"] = s.widget().minimumSizeHint().width()
    f.tray.hide(); f.hide(); f.deleteLater(); app.processEvents()
    assert not fehler, fehler


def test_adressen_kurz():
    from kai_ki.heimnetzfenster import adressen_kurz
    assert adressen_kurz(["http://Mac.local:8080", "http://192.168.1.5:8080"]) == ["http://Mac.local:8080", "http://192.168.1.5:8080"]
    a = adressen_kurz(["http://" + "x" * 60 + ".local:8080", "http://192.168.1.5:8080"])
    assert a[0] == "http://192.168.1.5:8080" and len(a[1]) < 41 and a[1].endswith(".local:8080")
    assert adressen_kurz([]) == []
