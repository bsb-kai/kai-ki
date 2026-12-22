"""Bausteine der Einstellungen (0.1.50, nach dem Klick-Dummy): Reiterleiste, Karte mit Zeilen (links Text und kleine Zeile darunter,
rechts Schalter, Knopf oder Zustand), Schalter, Rückfrage. Alle vier Seiten — Allgemein, Modell, KAI, Heimnetz — benutzen nur diese.
Farben und Größen stehen in aussehen.py (hell und dunkel)."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from .aussehen import FARBEN, aktuell, farbe, primaer, ton


class Schalter(QAbstractButton):
    """Ein/Aus-Schalter (52 × 30): grün = an. Gezeichnet mit den Farben des aktuellen Modus."""

    def __init__(self, name: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True); self.setCursor(Qt.PointingHandCursor); self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(54, 32)

    def minimumSizeHint(self) -> QSize:
        return QSize(54, 32)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, 52, 30); an = self.isChecked(); f = FARBEN[aktuell()["name"]]
        bahn = QColor(farbe("primaer") if an else f["schalter_aus"])
        if not self.isEnabled():
            bahn.setAlphaF(0.45)
        p.setPen(Qt.NoPen); p.setBrush(bahn); p.drawRoundedRect(r, 15, 15)
        p.setBrush(QColor("#FFFFFF")); p.drawEllipse(QRectF(r.x() + (26 if an else 4), r.y() + 4, 22, 22))
        if self.hasFocus():
            p.setPen(QColor(farbe("primaer"))); p.setBrush(Qt.NoBrush); p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), 15.5, 15.5)
        p.end()

    def zeigen(self, an: bool) -> None:
        """Stand anzeigen, ohne dass es als Umschalten gilt."""
        if self.isChecked() != an:
            self.blockSignals(True); self.setChecked(an); self.blockSignals(False); self.update()


def text(t: str, art: str = "zeile", umbruch: bool = True) -> QLabel:
    """Beschriftung: art = zeile | klein | gross | titel. Immer reiner Text (Namen kommen auch aus der Modellliste)."""
    lab = QLabel(t); lab.setObjectName(f"e_{art}"); lab.setTextFormat(Qt.PlainText); lab.setWordWrap(umbruch)
    lab.setSizePolicy(QSizePolicy.Preferred if not umbruch else QSizePolicy.Expanding, QSizePolicy.Preferred)
    return lab


def knopf(t: str, bei_klick=None, haupt: bool = False, rot: bool = False) -> QPushButton:
    b = QPushButton(t); b.setObjectName("e_knopf"); b.setCursor(Qt.PointingHandCursor)
    b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    if haupt:
        primaer(b)
    if rot:
        ton(b, "rot")
    if bei_klick:
        b.clicked.connect(lambda _=False: bei_klick())
    return b


def zustand(lab: QLabel, t: str, farbton: str) -> None:
    """Zustand rechts in einer Zeile: „✓ verbunden“ (gruen) · „angehalten“ (leise) · „nicht erreichbar“ (rot)."""
    lab.setText(t); lab.setProperty("fett", farbton in ("gruen", "rot")); ton(lab, farbton)


class Zeile(QFrame):
    """Eine Zeile einer Karte; `linie` = Trennlinie oben (die erste Zeile unter einer Überschrift hat keine)."""

    def __init__(self, titel: str = "", klein: str | None = None, *rechts, linie: bool = True, art: str = "zeile"):
        super().__init__()
        self.setObjectName("e_reihe"); self.setProperty("linie", linie)
        h = QHBoxLayout(self); h.setContentsMargins(0, 12, 0, 12); h.setSpacing(14)
        links = QWidget(); self.links = QVBoxLayout(links); self.links.setContentsMargins(0, 0, 0, 0); self.links.setSpacing(3)
        self.titel = text(titel, art) if titel else None
        self.klein = text(klein, "klein") if klein is not None else None
        for w in (self.titel, self.klein):
            if w is not None:
                self.links.addWidget(w)
        h.addWidget(links, 1, Qt.AlignVCenter)
        for w in rechts:
            h.addWidget(w, 0, Qt.AlignVCenter)
        self.setMinimumHeight(56)


class Karte(QFrame):
    def __init__(self, titel: str = "", klein: str = ""):
        super().__init__()
        self.setObjectName("e_karte")
        self.lay = QVBoxLayout(self); self.lay.setContentsMargins(20, 18, 20, 18); self.lay.setSpacing(0)
        self.titel = text(titel, "titel") if titel else None
        for w in (self.titel, text(klein, "klein") if klein else None):
            if w is not None:
                self.lay.addWidget(w); self.lay.addSpacing(5)
        self._zeilen = 0

    def zeile(self, titel: str = "", klein: str | None = None, *rechts, art: str = "zeile") -> Zeile:
        return self.dazu(Zeile(titel, klein, *rechts, linie=self._zeilen > 0, art=art))

    def dazu(self, w: QWidget) -> QWidget:
        self._zeilen += 1
        self.lay.addWidget(w)
        return w


class Reiter(QWidget):
    """Reiterleiste mit Seiten; es ist immer nur die offene Seite da — die Höhe richtet sich nach ihr."""
    currentChanged = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("seite")
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        self._leiste = QHBoxLayout(); self._leiste.setSpacing(6); self._leiste.setContentsMargins(0, 0, 0, 0); self._leiste.addStretch()
        v.addLayout(self._leiste)
        linie = QFrame(); linie.setObjectName("trenner"); linie.setFixedHeight(1); v.addWidget(linie); v.addSpacing(22)
        self._v = v; self._knoepfe: list[QPushButton] = []; self._seiten: list[QWidget] = []; self._i = -1
        self._gruppe = QButtonGroup(self); self._gruppe.setExclusive(True)

    def addTab(self, w: QWidget, name: str) -> int:
        i = len(self._seiten)
        b = QPushButton(name); b.setObjectName("e_reiter"); b.setCheckable(True); b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _=False: self.setCurrentIndex(i))
        # gewählt ist der Name fett — dafür von Anfang an Platz lassen, sonst wird er abgeschnitten und die Leiste springt
        fett = QFont(b.font()); fett.setPixelSize(16); fett.setBold(True)
        b.setMinimumWidth(QFontMetrics(fett).horizontalAdvance(name) + 36)
        self._gruppe.addButton(b); self._leiste.insertWidget(i, b); self._knoepfe.append(b)
        self._v.addWidget(w); self._seiten.append(w); w.hide()
        if i == 0:
            self.setCurrentIndex(0)
        return i

    def setCurrentIndex(self, i: int) -> None:
        if i == self._i or not 0 <= i < len(self._seiten):
            return
        self._i = i
        for k, w in enumerate(self._seiten):
            w.setVisible(k == i)
        self._knoepfe[i].setChecked(True)
        self.currentChanged.emit(i)

    def currentIndex(self) -> int:
        return self._i

    def count(self) -> int:
        return len(self._seiten)

    def widget(self, i: int) -> QWidget:
        return self._seiten[i]

    def tabText(self, i: int) -> str:
        return self._knoepfe[i].text()


class Dialog(QDialog):
    """Kleines Fenster in den Farben der App: Überschrift, Inhalt, unten „Abbrechen“ und der Knopf, der es tut."""

    def __init__(self, eltern, titel: str, knopf_text: str):
        super().__init__(eltern)
        self.setObjectName("e_dialog"); self.setWindowTitle(titel); self.setModal(True); self.setMinimumWidth(460)
        v = QVBoxLayout(self); v.setContentsMargins(22, 22, 22, 22); v.setSpacing(8)
        v.addWidget(text(titel, "gross"))
        self.inhalt = QVBoxLayout(); self.inhalt.setSpacing(4); v.addLayout(self.inhalt)
        unten = QHBoxLayout(); unten.setSpacing(10); unten.setContentsMargins(0, 12, 0, 0); unten.addStretch()
        self.nein = knopf("Abbrechen", self.reject); self.ja = knopf(knopf_text, self.bestaetigen, haupt=True)
        self.nein.setAutoDefault(False)
        unten.addWidget(self.nein); unten.addWidget(self.ja); v.addLayout(unten)

    def bestaetigen(self) -> None:
        self.accept()


def frage(eltern, titel: str, satz: str, knopf_text: str) -> bool:
    d = Dialog(eltern, titel, knopf_text)
    d.inhalt.addWidget(text(satz))
    return d.exec() == QDialog.Accepted


def feld(platzhalter: str = "", geheim: bool = False) -> QLineEdit:
    f = QLineEdit(); f.setObjectName("e_feld"); f.setPlaceholderText(platzhalter)
    if geheim:
        f.setEchoMode(QLineEdit.Password)
    return f
