"""Karte „Version“ unter Einstellungen → Allgemein (0.1.48, Peter 19.12.): „Nach neuer Version suchen“ — nur auf Knopfdruck ins Netz,
gefunden → laden, prüfen (Prüfsumme), alte App in den Papierkorb, neue an dieselbe Stelle, neu starten (aktualisieren.py).
Gleicher Ablauf wie in Protokoll KI 0.1.8."""
from __future__ import annotations

import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from . import __version__, autostart


class VersionGruppe(QGroupBox):
    _stand = Signal(str, str)                 # (Zustand, Text) aus dem Faden

    def __init__(self, eltern=None):
        super().__init__("Version", eltern)
        v = QVBoxLayout(self)
        z = QHBoxLayout(); z.addWidget(QLabel(f"Diese Fassung: <b>{__version__}</b>"))
        self.knopf = QPushButton("Nach neuer Version suchen"); self.knopf.clicked.connect(self.suchen); z.addWidget(self.knopf)
        z.addStretch(); v.addLayout(z)
        self.text = QLabel("Die App geht dafür kurz ins Netz (GitHub). Eine neue Fassung wird geprüft (Prüfsumme), die alte App kommt in den "
                           "Papierkorb, die neue an dieselbe Stelle, dann startet sie neu.")
        self.text.setWordWrap(True); v.addWidget(self.text)
        self._info = None
        self._stand.connect(self._zeigen)

    def suchen(self):
        from . import aktualisieren as akt
        self.knopf.setEnabled(False); self.text.setText("Suche nach einer neuen Fassung …")

        def los():
            try:
                info = akt.neueste()
            except Exception as ex:  # noqa: BLE001
                self._stand.emit("fehler", f"Suche ging nicht: {ex}"); return
            if not akt.neuer(info["version"]):
                self._stand.emit("aktuell", f"Diese Fassung ist aktuell ({info['version'] or '–'})."); return
            self._info = info
            self._stand.emit("da", info["version"])
        threading.Thread(target=los, daemon=True).start()

    def _zeigen(self, stand: str, text: str):
        if stand == "da":
            self.knopf.setEnabled(True)
            if QMessageBox.question(self, "Neue Version", f"KAI KI {text} ist da.\n\nJetzt aktualisieren? Die App startet danach neu — "
                                    "ein gerade laufender Auftrag aus KAI wird abgebrochen und danach neu abgeholt.") == QMessageBox.Yes:
                self.einspielen()
            else:
                self.text.setText(f"{text} ist da — „Nach neuer Version suchen“ erneut drücken, um zu aktualisieren.")
            return
        if stand == "fortschritt":
            self.text.setText(text); return
        if stand == "fertig":
            self.text.setText("Fertig — die App startet neu …")
            QApplication.instance().quit(); return
        if stand == "hand":
            self.knopf.setEnabled(True); self.text.setText(text)
            QMessageBox.information(self, "Neue Version", text); return
        self.knopf.setEnabled(True); self.text.setText(text)

    def einspielen(self):
        import subprocess
        from . import aktualisieren as akt
        info = self._info
        self.knopf.setEnabled(False)

        def los():
            try:
                neu = akt.laden(info, lambda pz: self._stand.emit("fortschritt", f"Lade {info['version']} … {pz} %"))
            except Exception as ex:  # noqa: BLE001
                self._stand.emit("fehler", f"Laden ging nicht: {ex}"); return
            try:
                ziel = akt.ersetzen(neu, autostart.app_pfad())
            except Exception as ex:  # noqa: BLE001
                subprocess.run(["open", "-R", str(neu)], check=False)
                self._stand.emit("hand", f"{ex}\n\nDie neue App ist im Finder markiert."); return
            akt.neu_starten(ziel)
            self._stand.emit("fertig", "")
        threading.Thread(target=los, daemon=True).start()
