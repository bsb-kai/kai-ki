"""Einstellungen → KAI und → Allgemein (0.1.50, Wort für Wort nach dem Klick-Dummy). KAI: womit dieser Mac verbunden ist und was er
für KAI macht. Allgemein: „Beim Anmelden starten“ und die Version. Jede Änderung gilt sofort."""
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from . import ausgabe, autostart, karten
from .aussehen import ton
from .einstellungen import bezeichnung
from .versionfenster import VersionKarte

# Aufgaben für KAI: Schlüssel = Auftragsart bzw. (beim Sprechen) Zweck in KAI
AUFGABEN = (("lesen", "Belege und Dokumente lesen", "Lieferscheine, Rechnungen und andere Unterlagen"),
            ("chat", "KI-Chat beantworten", "Fragen und angehängte Dokumente"),
            ("hoeren", "Mikrofon", "macht aus Sprache Text"),
            ("vorlesen", "Antworten vorlesen", "liest Antworten laut vor"),
            ("vertonen", "Erklärvideos vertonen", "spricht den Text der Filme"))
KOPPELN = "Weitere Verbindung koppeln" if ausgabe.PARTNER else "Weiteres KAI koppeln"
VERBINDUNG = {"startet": ("startet …", "leise"), "getrennt": ("nicht erreichbar", "rot"), "fehler": ("Fehler", "rot"),
              "angehalten": ("angehalten", "leise")}


class KaiSeite(QWidget):
    def __init__(self, verbindungen, aufgaben, aufgabe_setzen, koppeln, trennen, alles):
        """verbindungen() → [{kai_url, stand, hinweis}]; aufgaben() → {Schlüssel: an}; koppeln(adresse, code) → Fehlersatz oder leer."""
        super().__init__()
        self.verbindungen, self.aufgaben, self.koppeln_, self.trennen = verbindungen, aufgaben, koppeln, trennen
        self.frage = karten.frage                             # in Prüfungen ersetzbar
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(18)

        k = karten.Karte("Verbunden mit"); lay.addWidget(k); self.verb = k
        self.liste = QWidget(); QVBoxLayout(self.liste).setContentsMargins(0, 0, 0, 0); self.liste.layout().setSpacing(0); k.lay.addWidget(self.liste)
        self.neu_knopf = karten.knopf(KOPPELN, self.koppeln_zeigen); self.neu_zeile = karten.Zeile("", None, self.neu_knopf); k.lay.addWidget(self.neu_zeile)
        self.block = QWidget(); b = QVBoxLayout(self.block); b.setContentsMargins(0, 8, 0, 0); b.setSpacing(4)
        self.adresse, self.code = karten.feld("https://kai.beispiel.de"), karten.feld("XXXX-XXXX")
        for t, f in (("KAI-Adresse", self.adresse), ("Code", self.code)):
            lab = karten.text(t); lab.setBuddy(f); f.setAccessibleName(t); b.addWidget(lab); b.addWidget(f); b.addSpacing(6)
            f.returnPressed.connect(self.koppeln)
        b.addWidget(karten.text("Den Code zeigt KAI unter Administration → KI → Geräte → „Gerät koppeln“.", "klein"))
        self.fehler = karten.text("", "klein"); ton(self.fehler, "rot"); self.fehler.hide(); b.addWidget(self.fehler)
        self.ab_knopf, self.koppeln_knopf = karten.knopf("Abbrechen", self.koppeln_zu), karten.knopf("Koppeln", self.koppeln, haupt=True)
        h = QHBoxLayout(); h.setSpacing(10); h.setContentsMargins(0, 12, 0, 0); h.addStretch(); h.addWidget(self.ab_knopf); h.addWidget(self.koppeln_knopf)
        b.addLayout(h); self.block.hide(); k.lay.addWidget(self.block)

        k = karten.Karte("Dieser Mac macht für KAI"); lay.addWidget(k)
        self.schalter: dict[str, karten.Schalter] = {}
        for key, name, klein in AUFGABEN:
            s = karten.Schalter(name); s.toggled.connect(lambda an, x=key: aufgabe_setzen(x, an)); self.schalter[key] = s
            k.zeile(name, klein, s)
        self.alles_knopf = karten.knopf("Anhalten", alles)
        self.alles_text = k.zeile("Alles anhalten", "Angehalten nimmt der Mac keine Aufträge aus KAI an.", self.alles_knopf).titel
        lay.addStretch()
        self._bau, self.trennen_knoepfe, self._staende = None, [], []
        self.zeichnen(True)

    def zeichnen(self, laeuft: bool) -> None:
        vs = self.verbindungen()
        bau = [v["kai_url"] for v in vs]
        if bau != self._bau:                                  # nur bei anderen Verbindungen neu bauen, sonst nur den Stand auffrischen
            self._bau = bau; lay = self.liste.layout(); self.trennen_knoepfe, self._staende = [], []
            while lay.count():
                w = lay.takeAt(0).widget(); w.hide(); w.setParent(None); w.deleteLater()
            if not vs:
                lay.addWidget(karten.text("Noch nicht verbunden."))
            for i, v in enumerate(vs):
                st = karten.text("", umbruch=False)
                weg = karten.knopf("Trennen", lambda u=v["kai_url"]: self.trennen_fragen(u))
                z = karten.Zeile(bezeichnung(v["kai_url"]), None, st, weg, linie=i > 0); z.setToolTip(v["kai_url"])
                lay.addWidget(z); self.trennen_knoepfe.append(weg); self._staende.append(st)
        for v, st in zip(vs, self._staende):
            karten.zustand(st, *VERBINDUNG.get(v["stand"], ("✓ verbunden", "gruen"))); st.setToolTip(v.get("hinweis") or "")
        for key, an in self.aufgaben().items():
            self.schalter[key].zeigen(an)
        self.alles_text.setText("Alles anhalten" if laeuft or not vs else "Alles ist angehalten")
        self.alles_knopf.setText("Anhalten" if laeuft or not vs else "Wieder starten"); self.alles_knopf.setEnabled(bool(vs))

    def koppeln_zeigen(self) -> None:
        self.block.show(); self.neu_zeile.hide(); self.adresse.setFocus()

    def koppeln_zu(self) -> None:
        self.block.hide(); self.neu_zeile.show(); self.adresse.clear(); self.code.clear(); self._fehler("")

    def _fehler(self, t: str) -> None:
        self.fehler.setText(t); self.fehler.setVisible(bool(t))

    def koppeln(self) -> None:
        if not self.adresse.text().strip() or not self.code.text().strip():
            self._fehler("Bitte Adresse und Code eintragen."); return
        grund = self.koppeln_(self.adresse.text(), self.code.text())
        self._fehler(grund) if grund else self.koppeln_zu()

    def trennen_fragen(self, url: str) -> None:
        if self.frage(self, "Verbindung trennen?", f"{bezeichnung(url)} schickt diesem Mac dann keine Aufträge mehr. Zum Verbinden brauchst du "
                      "wieder einen Code.", "Trennen"):
            self.trennen(url)


class AllgemeinSeite(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(18)
        k = karten.Karte(); lay.addWidget(k)
        self.autostart = karten.Schalter("Beim Anmelden starten"); self.autostart.setChecked(autostart.ist_an())
        self.autostart_text = k.zeile("Beim Anmelden starten", "Die App startet von selbst, wenn der Mac hochfährt und sich jemand anmeldet.",
                                      self.autostart).klein
        self.autostart.toggled.connect(self.autostart_setzen)
        self.version = VersionKarte(); lay.addWidget(self.version); lay.addStretch()

    def autostart_setzen(self, an: bool) -> None:
        try:
            autostart.setzen(an)
        except OSError as e:
            self.autostart_text.setText(f"Ging nicht: {e}")
        self.autostart.zeigen(autostart.ist_an())
