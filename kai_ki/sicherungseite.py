"""Einstellungen → Sicherung (0.1.53, nach dem abgestimmten Bild vom 30.12.2026): die App holt nachts die fertige Datensicherung auf diesen Mac.
An/aus, Aufbewahren und „Jetzt sichern“ gehen auch in KAI (Administration → KI → Geräte); Ordner und Kennwort nur hier."""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QButtonGroup, QComboBox, QFileDialog, QListWidget, QRadioButton, QVBoxLayout, QWidget

from . import ausgabe, karten
from .aussehen import ton
from .einstellungen import bezeichnung
from .sicherung import TAGE, SicherungFehler

WO = "Administration → KI → Geräte"


def gb(n) -> str:
    return "–" if n is None else (f"{n / 1e9:.1f} GB" if n < 1e10 else f"{n / 1e9:.0f} GB").replace(".", ",")


def wann(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return "–"
    return ("Heute" if d.date() == datetime.now().date() else d.strftime("%d.%m.%Y")) + d.strftime(", %H:%M Uhr")


class KennwortDialog(karten.Dialog):
    def __init__(self, eltern, setzen):
        super().__init__(eltern, "Kennwort für die Sicherung", "Kennwort festlegen")
        self.setzen = setzen
        self.k1, self.k2 = karten.feld("mindestens 12 Zeichen", geheim=True), karten.feld("", geheim=True)
        for t, f in (("Kennwort", self.k1), ("Kennwort wiederholen", self.k2)):
            lab = karten.text(t); lab.setBuddy(f); f.setAccessibleName(t); self.inhalt.addWidget(lab); self.inhalt.addWidget(f); self.inhalt.addSpacing(6)
        self.inhalt.addWidget(karten.text("Schreib das Kennwort auf und bewahre es getrennt von diesem Mac auf. Ohne das Kennwort kann niemand "
                                          "die Sicherung öffnen, auch wir nicht."))
        self.fehler = karten.text("", "klein"); ton(self.fehler, "rot"); self.fehler.hide(); self.inhalt.addWidget(self.fehler)

    def bestaetigen(self) -> None:
        grund = "Die beiden Kennwörter sind nicht gleich." if self.k1.text() != self.k2.text() else None
        if not grund:
            try:
                self.setzen(self.k1.text())
            except SicherungFehler as e:
                grund = str(e)
        if grund:
            self.fehler.setText(grund); self.fehler.show(); return
        self.accept()


class HolenDialog(karten.Dialog):
    """Einen gesicherten Tag wählen und als Ordner ablegen."""

    def __init__(self, eltern, tage):
        super().__init__(eltern, "Sicherung zurückholen", "Ordner wählen …")
        self.tage = tage; self.liste = QListWidget(); self.liste.setMinimumHeight(220)
        for system, tag in tage:
            self.liste.addItem(f"{datetime.fromisoformat(tag).strftime('%d.%m.%Y')}  ·  {system}")
        self.liste.setCurrentRow(0); self.inhalt.addWidget(self.liste)

    def wahl(self):
        i = self.liste.currentRow(); return self.tage[i] if 0 <= i < len(self.tage) else None


class SicherungSeite(QWidget):
    def __init__(self, dienst, im_hintergrund):
        """dienst = sicherung.Sicherung; im_hintergrund(tun, danach) führt Langes außerhalb der Oberfläche aus: danach(ergebnis, fehlersatz)."""
        super().__init__()
        self.d, self.im_hintergrund, self.frage = dienst, im_hintergrund, karten.frage
        self.lay = QVBoxLayout(self); self.lay.setContentsMargins(0, 0, 0, 0); self.lay.setSpacing(18)
        self.karten = QWidget(); kl = QVBoxLayout(self.karten); kl.setContentsMargins(0, 0, 0, 0); kl.setSpacing(18); self.lay.addWidget(self.karten)
        self._bau, self.je = None, {}

        k = karten.Karte("Gesichert wird alles"); self.lay.addWidget(k)
        k.zeile("Jede Nacht", "Datenbank, Dokumente, Programm und Einrichtung des Servers" if ausgabe.PARTNER else
                "Datenbank, Dokumente, Messwerte, Betriebsseite, Programm und Einrichtung des Servers")
        if not ausgabe.PARTNER:
            k.zeile("In der Nacht auf Sonntag", "zusätzlich das neue GPS-Archiv mit allen Fahrten")

        k = karten.Karte("Ablage auf diesem Mac"); self.lay.addWidget(k)
        self.ordner_knopf = karten.knopf("Ändern", self.ordner_waehlen); self.ordner = k.zeile("Ordner", "", self.ordner_knopf).klein
        self.platz = k.zeile("Speicherplatz", "").klein

        k = karten.Karte("Schutz"); self.lay.addWidget(k)
        self.ohne, self.mit = QRadioButton("Ohne Kennwort"), QRadioButton("Mit Kennwort"); self._g = QButtonGroup(self)
        for r, klein in ((self.ohne, "Der Mac steht in einem verschlossenen Raum und nur Administratoren kommen daran."),
                         (self.mit, "Die Sicherung ist verschlüsselt. Du gibst das Kennwort nur einmal ein, danach merkt es sich dieser Mac.")):
            r.setObjectName("e_radio"); self._g.addButton(r)
            z = QWidget(); v = QVBoxLayout(z); v.setContentsMargins(0, 8, 0, 8); v.setSpacing(3); v.addWidget(r)
            t = karten.text(klein, "klein"); t.setContentsMargins(30, 0, 0, 0); v.addWidget(t); k.dazu(z)
        self.ohne.clicked.connect(self.ohne_kennwort); self.mit.clicked.connect(self.mit_kennwort)
        self.kennwort = k.zeile("Kennwort", "", karten.knopf("Kennwort ändern", self.kennwort_dialog))

        k = karten.Karte("Im Notfall"); self.lay.addWidget(k)
        self.holen_knopf = karten.knopf("Stand wählen", self.holen)
        self.holen_text = k.zeile("Sicherung zurückholen", "Legt einen gewählten Tag als Ordner ab. Am laufenden System ändert sich nichts.", self.holen_knopf).klein
        self.fehler = karten.text("", "klein"); ton(self.fehler, "rot"); self.fehler.hide(); self.lay.addWidget(self.fehler)
        self.lay.addStretch()
        self._uhr = QTimer(self); self._uhr.timeout.connect(self.zeichnen); self._uhr.start(2000)
        self.zeichnen()

    # ---------- je Verbindung eine Karte ----------
    def _bauen(self, adressen: list[str]) -> None:
        lay = self.karten.layout(); self.je = {}
        while lay.count():
            w = lay.takeAt(0).widget(); w.hide(); w.setParent(None); w.deleteLater()
        if not adressen:
            k = karten.Karte("Tägliche Sicherung"); k.zeile("Noch nicht verbunden", "Verbinde diesen Mac zuerst unter „KAI“."); lay.addWidget(k)
        for a in adressen:
            k = karten.Karte("Tägliche Sicherung" if len(adressen) == 1 else f"Tägliche Sicherung · {bezeichnung(a)}"); lay.addWidget(k)
            an = karten.Schalter("Jede Nacht sichern"); an.toggled.connect(lambda x, u=a: self.d.schalten(u, an=x))
            z1 = k.zeile("Jede Nacht sichern", "", an)
            st = karten.text("", umbruch=False); jetzt = karten.knopf("Jetzt sichern", lambda u=a: self.d.schalten(u, jetzt=True))
            z2 = k.zeile("Letzte Sicherung", "", st, jetzt)
            tage = QComboBox(); tage.addItems([f"{t} Tage" for t in TAGE]); tage.setMinimumWidth(130)
            tage.activated.connect(lambda i, u=a: self.d.schalten(u, tage=TAGE[i]))
            z3 = k.zeile("Aufbewahren", "Ältere Sicherungen löscht die App von selbst. Die neueste bleibt immer.", tage)
            self.je[a] = {"an": an, "satz": z1.klein, "stand": st, "jetzt": jetzt, "letzte": z2.klein, "tage": tage, "zeilen": (z2, z3)}

    def zeichnen(self) -> None:
        adressen = list(self.d.staende)
        if adressen != self._bau:
            self._bau = adressen; self._bauen(adressen)
        frei = belegt = None
        for a, w in self.je.items():
            s = self.d.staende.get(a, {}); soll, m = s.get("soll") or {}, s.get("stand") or {}
            lauf = (self.d.e.get("laeufe") or {}).get(a, {})
            erlaubt, an, laeuft = bool(soll.get("erlaubt")), bool(soll.get("an")), m.get("phase") == "laeuft"
            w["an"].zeigen(an); w["an"].setEnabled(erlaubt)
            w["satz"].setText("Wartet auf KAI …" if not soll else f"Bitte in KAI einschalten: {WO}. Das darf nur ein Administrator." if not erlaubt else
                              soll["fehler"] if an and soll.get("fehler") else "Die App holt den neuen Stand, sobald der Server ihn bereitgelegt hat (gegen 05:00 Uhr)." if an else "Ausgeschaltet.")
            for z in w["zeilen"]:
                z.setVisible(erlaubt)
            if laeuft:
                karten.zustand(w["stand"], f"läuft · {m.get('prozent') or 0} %", "gruen")
            elif lauf.get("fehler"):
                karten.zustand(w["stand"], "ging nicht", "rot")
            else:
                karten.zustand(w["stand"], *(("✓ in Ordnung", "gruen") if lauf.get("ok") else ("noch keine", "leise")))
            letzte = f"{wann(lauf['ok'])} · {gb(lauf.get('bytes'))} · geprüft" if lauf.get("ok") else "Es gibt noch keine Sicherung."
            w["letzte"].setText(letzte + (f"\nZuletzt: {lauf['fehler']}" if lauf.get("fehler") else ""))
            w["jetzt"].setEnabled(an and not laeuft and not soll.get("fehler"))
            if not w["tage"].view().isVisible() and soll.get("tage") in TAGE:
                w["tage"].setCurrentIndex(TAGE.index(soll["tage"]))
            frei = m.get("frei", frei)
            if m.get("belegt") is not None:
                belegt = (belegt or 0) + m["belegt"]
        self.ordner.setText(self.d.e["ordner"])
        self.platz.setText(f"{gb(frei)} frei, die Sicherungen belegen {gb(belegt or 0)}." if frei is not None else "Steht nach der ersten Sicherung hier.")
        k = bool(self.d.e.get("kennwort")); (self.mit if k else self.ohne).setChecked(True); self.kennwort.setVisible(k)
        am = self.d.e.get("kennwort_am"); self.kennwort.klein.setText(f"festgelegt am {datetime.fromisoformat(am).strftime('%d.%m.%Y')}" if am else "festgelegt")

    # ---------- Ordner, Kennwort, Zurückholen ----------
    def _fehler(self, t: str) -> None:
        self.fehler.setText(t); self.fehler.setVisible(bool(t))

    def _tun(self, tun) -> None:
        try:
            tun(); self._fehler("")
        except SicherungFehler as e:
            self._fehler(str(e))
        self.zeichnen()

    def ordner_waehlen(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Ordner für die Sicherung", str(Path(self.d.e["ordner"]).parent))
        if p:
            self._tun(lambda: self.d.ordner_setzen(p))

    def kennwort_dialog(self) -> None:
        KennwortDialog(self, self.d.kennwort_setzen).exec(); self.zeichnen()

    def mit_kennwort(self) -> None:
        if not self.d.e.get("kennwort"):
            self.kennwort_dialog()

    def ohne_kennwort(self) -> None:
        if self.d.e.get("kennwort") and self.frage(self, "Ohne Kennwort weitersichern?", "Neue Sicherungen liegen dann offen im Ordner. Die bisherigen bleiben "
                                                   "verschlüsselt und brauchen weiter das Kennwort.", "Ohne Kennwort"):
            self._tun(self.d.ohne_kennwort)
        self.zeichnen()

    def holen(self) -> None:
        def zeigen(tage, fehler):
            if fehler or not tage:
                self._fehler(fehler or "Es gibt noch keine Sicherung."); return
            d = HolenDialog(self, tage)
            if not d.exec() or not d.wahl():
                return
            ziel = QFileDialog.getExistingDirectory(self, "Wohin soll die Sicherung?", str(Path.home()))
            if not ziel:
                return
            system, tag = d.wahl(); self.holen_knopf.setEnabled(False); self.holen_text.setText("Wird abgelegt …")

            def fertig(pfad, f):
                self.holen_knopf.setEnabled(True); self.holen_text.setText(f"Abgelegt: {pfad}" if pfad else "Legt einen gewählten Tag als Ordner ab. Am laufenden System ändert sich nichts.")
                self._fehler(f or "")
            self.im_hintergrund(lambda: self.d.zurueckholen(system, tag, Path(ziel)), fertig)
        self.im_hintergrund(self.d.tage, zeigen)
