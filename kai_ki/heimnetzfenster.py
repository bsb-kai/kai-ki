"""Einstellungen → Heimnetz (0.1.50, Wort für Wort nach dem Klick-Dummy): Adresse und Anschluss, Anmeldung mit dem EINEN Benutzer, und
was dieser Mac für das Heimnetz macht — gleiche Worte wie auf der Seite KAI. Änderungen gelten sofort.

„KI-Chat beantworten“ ist der Chat als Webseite im eigenen Netz (heimnetz.py), „Mikrofon“ schaltet HTTPS mit dem eigenen Zertifikat der
App ein (nur darüber geben Browser das Mikrofon frei; Hilfe zum Zertifikat auf der Seite /einrichten), „Antworten vorlesen“ den Knopf
unter den Antworten."""
import html

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QDialog, QLabel, QRadioButton, QVBoxLayout, QWidget

from . import heimnetz, karten
from .aussehen import ton

WARNUNG = "Ohne Kennwort kann jeder im WLAN fragen, auch Gäste und fremde Geräte."
MIKROFON = {False: "macht aus Sprache Text. Aus: Sprechen geht über die Diktiertaste des Geräts.",
            True: "macht aus Sprache Text (über HTTPS, jedes Gerät stimmt einmal zu)"}


class BenutzerDialog(karten.Dialog):
    """Name und Kennwort des einen Benutzers. Beim Ändern darf das Kennwort leer bleiben (dann bleibt das bisherige)."""

    def __init__(self, eltern, name: str = ""):
        super().__init__(eltern, "Benutzer ändern" if name else "Benutzer festlegen", "Übernehmen")
        self.setzen = lambda _n, _k: None                     # wirft HeimnetzFehler, wenn etwas nicht passt
        self.name = karten.feld(); self.name.setText(name); self.kennwort = karten.feld(geheim=True)
        self.meldung = karten.text("", "klein"); ton(self.meldung, "rot"); self.meldung.hide()
        for t, f in (("Name", self.name), ("Neues Kennwort" if name else "Kennwort", self.kennwort)):
            lab = karten.text(t); lab.setBuddy(f); self.inhalt.addWidget(lab); self.inhalt.addWidget(f)
        self.inhalt.addWidget(self.meldung)

    def bestaetigen(self) -> None:
        try:
            self.setzen(self.name.text(), self.kennwort.text())
        except heimnetz.HeimnetzFehler as e:
            self.meldung.setText(str(e)); self.meldung.show(); return
        self.accept()


ADRESSE_LAENGE = 40      # so viele Zeichen passen auch im schmalsten Fenster in eine Zeile (eine Adresse lässt sich nicht umbrechen)


def adressen_kurz(adressen: list[str]) -> list[str]:
    """Ein sehr langer Rechnername machte die Seite breiter als das Fenster. Dann steht die kurze Adresse mit Zahlen vorn, der lange
    Name dahinter mit „…“ in der Mitte (ganz im Hinweistext beim Darüberfahren)."""
    lang = [a for a in adressen if len(a) > ADRESSE_LAENGE]
    kurz = [a for a in adressen if len(a) <= ADRESSE_LAENGE]
    n = ADRESSE_LAENGE // 2 - 1
    return kurz + [a[:n] + "…" + a[-n:] for a in lang]


class HeimnetzSeite(QWidget):
    def __init__(self, dienst: "heimnetz.HeimnetzDienst", cfg: dict, speichern, geaendert=lambda: None):
        super().__init__()
        self.dienst, self.cfg, self.cfg_speichern, self.geaendert = dienst, cfg, speichern, geaendert
        self.dialog_bauen = BenutzerDialog                    # in Prüfungen ersetzbar
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(18)

        k = karten.Karte("Erreichbar unter"); lay.addWidget(k)
        self.stand = karten.text("", umbruch=False)
        z = k.zeile(" ", " ", self.stand, art="gross")
        self.adresse, self.adresse_ip = z.titel, z.klein
        for a in (self.adresse, self.adresse_ip):
            a.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.fehler = karten.text("", "klein"); ton(self.fehler, "rot"); z.links.addWidget(self.fehler)
        self.port = karten.feld(); self.port.setFixedWidth(110); self.port.setAccessibleName("Anschluss"); self.port.setMaxLength(5)
        self.port.editingFinished.connect(self.port_gesetzt)
        k.zeile("Anschluss", "Nur ändern, wenn ein anderes Programm ihn belegt.", self.port)

        k = karten.Karte("Anmeldung"); lay.addWidget(k)
        self.anmeldung: dict[str, QRadioButton] = {}; self._gruppe = QButtonGroup(self)
        for art, name in heimnetz.ANMELDUNG_NAME.items():
            r = QRadioButton(name); r.setObjectName("e_radio"); r.setMinimumHeight(44); r.setCursor(Qt.PointingHandCursor)
            r.clicked.connect(lambda _=False, a=art: self.anmeldung_setzen(a))
            self._gruppe.addButton(r); self.anmeldung[art] = r; k.lay.addWidget(r)
        self.warnung = karten.text(WARNUNG); ton(self.warnung, "rot"); k.lay.addWidget(self.warnung)
        self.benutzer_knopf = karten.knopf("Ändern", self.benutzer_festlegen)
        self.benutzer_zeile = karten.Zeile(" ", None, self.benutzer_knopf); k.lay.addWidget(self.benutzer_zeile)
        self.benutzer_text = self.benutzer_zeile.titel; self.benutzer_text.setTextFormat(Qt.RichText)

        k = karten.Karte("Dieser Mac macht für das Heimnetz"); lay.addWidget(k)
        self.an, self.https, self.vorlesen = (karten.Schalter(n) for n in ("KI-Chat beantworten", "Mikrofon", "Antworten vorlesen"))
        k.zeile("KI-Chat beantworten", "Fragen aus dem Browser anderer Geräte im eigenen Netz", self.an)
        self.https_text = k.zeile("Mikrofon", " ", self.https).klein
        k.zeile("Antworten vorlesen", "liest Antworten laut vor", self.vorlesen)
        self.an.toggled.connect(lambda an: self.umschalten(an=an)); self.https.toggled.connect(lambda an: self.umschalten(https=an))
        self.vorlesen.toggled.connect(self.vorlesen_umschalten)

        self.antwortet: QLabel = karten.text(""); self.antwortet.setTextFormat(Qt.RichText); ton(self.antwortet, "leise"); lay.addWidget(self.antwortet)
        lay.addStretch()
        self.zeichnen()
        self.uhr = QTimer(self); self.uhr.timeout.connect(self.stand_zeigen); self.uhr.start(5000)

    @property
    def e(self) -> dict:
        return heimnetz.einstellung(self.cfg)

    def setzen(self, **werte) -> None:
        self.cfg["heimnetz"] = {**(self.cfg.get("heimnetz") or {}), **werte}
        self.cfg_speichern(self.cfg)

    # ---------- Anzeige ----------
    def zeichnen(self) -> None:
        e = self.e
        adr = self.dienst.adressen()
        voll = " oder ".join(adr)
        adr = adressen_kurz(adr)
        self.adresse.setText(adr[0] if adr else ""); self.adresse_ip.setText("oder " + " oder ".join(adr[1:])); self.adresse_ip.setVisible(len(adr) > 1)
        self.adresse.setToolTip(voll); self.adresse_ip.setToolTip(voll)
        if not self.port.hasFocus():
            self.port.setText(str(e["port"]))
        for art, r in self.anmeldung.items():
            r.setChecked(art == e["anmeldung"])
        self.warnung.setVisible(e["anmeldung"] == "ohne"); self.benutzer_zeile.setVisible(e["anmeldung"] == "benutzer")
        b = self.dienst.zugaenge.benutzer()
        self.benutzer_text.setText(f"Benutzer: <b>{html.escape(b['name'])}</b>" if b else "Noch kein Benutzer festgelegt")
        self.benutzer_knopf.setText("Ändern" if b else "Festlegen")
        self.an.zeigen(e["an"]); self.https.zeigen(e["https"]); self.vorlesen.zeigen(e["vorlesen"])
        self.https_text.setText(MIKROFON[e["https"]])
        n = self.dienst.plaetze
        self.antwortet.setText(f"Es antwortet das KI-Modell <b>{html.escape(self.dienst.quelle_text())}</b>, bis zu {n} "
                               f"{'Frage' if n == 1 else 'Fragen'} gleichzeitig.")
        self.stand_zeigen()

    def stand_zeigen(self) -> None:
        st = self.dienst.stand()
        self.fehler.setText(st["fehler"] if self.e["an"] else ""); self.fehler.setVisible(bool(self.fehler.text()))
        if not self.e["an"]:
            karten.zustand(self.stand, "ausgeschaltet", "leise")
        elif st["laeuft"]:
            karten.zustand(self.stand, "✓ läuft", "gruen")
        else:
            karten.zustand(self.stand, "läuft nicht" if st["fehler"] else "startet …", "rot" if st["fehler"] else "leise")

    # ---------- Aktionen ----------
    def umschalten(self, **werte) -> None:
        """„KI-Chat beantworten“ und „Mikrofon“ (HTTPS): Webserver passend (neu) starten bzw. anhalten."""
        self.setzen(**werte)
        if "an" in werte or self.e["an"]:
            self.dienst.anwenden()
        self.zeichnen(); self.geaendert()

    def vorlesen_umschalten(self, an: bool) -> None:
        self.setzen(vorlesen=an); self.zeichnen(); self.geaendert()

    def port_gesetzt(self) -> None:
        t = self.port.text().strip()
        if t.isdigit() and 1024 <= int(t) <= 65535 and int(t) != self.e["port"]:
            self.setzen(port=int(t))
            if self.e["an"]:
                self.dienst.anwenden()
        self.port.setText(str(self.e["port"])); self.zeichnen()

    def anmeldung_setzen(self, art: str) -> None:
        if art == self.e["anmeldung"]:
            return
        self.setzen(anmeldung=art)
        self.dienst.sitzungen.beenden_fuer(None)              # andere Anmeldeart: alle Geräte melden sich neu an
        self.zeichnen()
        if art == "benutzer" and not self.dienst.zugaenge.benutzer():
            self.benutzer_festlegen()

    def benutzer_festlegen(self) -> None:
        b = self.dienst.zugaenge.benutzer()
        d = self.dialog_bauen(self, b["name"] if b else "")
        d.setzen = self._benutzer_setzen
        if d.exec() == QDialog.Accepted:
            self.zeichnen()

    def _benutzer_setzen(self, name: str, kennwort: str) -> None:
        zid = self.dienst.zugaenge.benutzer_setzen(name, kennwort)
        if kennwort:
            self.dienst.sitzungen.beenden_fuer(zid)           # mit dem alten Kennwort angemeldete Geräte melden sich neu an
