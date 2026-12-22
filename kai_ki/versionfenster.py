"""Einstellungen → Allgemein → Karte „Version“ (0.1.48, Peter 19.12.): „Nach neuer Version suchen“ — nur auf Knopfdruck ins Netz, gefunden →
laden, prüfen (Prüfsumme), alte App in den Papierkorb, neue an dieselbe Stelle, neu starten (aktualisieren.py)."""
from __future__ import annotations

import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication

from . import __version__, ausgabe, autostart, karten


class VersionKarte(karten.Karte):
    _stand = Signal(str, str)                 # (Zustand, Text) aus dem Faden

    def __init__(self):
        super().__init__()
        self.frage = karten.frage             # in Prüfungen ersetzbar
        self.knopf = karten.knopf("Nach neuer Version suchen", self.suchen)
        self.text = self.zeile(f"Version {__version__}", "Neue Versionen holst du mit einem Klick.", self.knopf).klein
        self._info = None
        self._stand.connect(self._zeigen)

    def suchen(self):
        from . import aktualisieren as akt
        self.knopf.setEnabled(False); self.text.setText("Suche nach einer neuen Version …")

        def los():
            try:
                info = akt.neueste()
            except Exception as ex:  # noqa: BLE001
                self._stand.emit("fehler", f"Suche ging nicht: {ex}"); return
            if not akt.neuer(info["version"]):
                self._stand.emit("aktuell", "Du hast die neueste Version."); return
            self._info = info
            self._stand.emit("da", info["version"])
        threading.Thread(target=los, daemon=True).start()

    def _zeigen(self, stand: str, text: str):
        if stand == "da":
            self.knopf.setEnabled(True)
            if self.frage(self, "Neue Version", f"{ausgabe.NAME} {text} ist da. Die App startet danach neu; ein gerade laufender Auftrag aus KAI "
                          "wird abgebrochen und neu abgeholt.", "Aktualisieren"):
                self.einspielen()
            else:
                self.text.setText(f"Version {text} ist da.")
            return
        if stand == "fortschritt":
            self.text.setText(text); return
        if stand == "fertig":
            self.text.setText("Fertig. Die App startet neu …")
            QApplication.instance().quit(); return
        self.knopf.setEnabled(True); self.text.setText(text)

    def einspielen(self):
        import subprocess
        from . import aktualisieren as akt
        info = self._info
        self.knopf.setEnabled(False)

        def los():
            try:
                neu = akt.laden(info, lambda pz: self._stand.emit("fortschritt", f"Version {info['version']} wird geladen, {pz} %"))
            except Exception as ex:  # noqa: BLE001
                self._stand.emit("fehler", f"Laden ging nicht: {ex}"); return
            try:
                ziel = akt.ersetzen(neu, autostart.app_pfad())
            except Exception as ex:  # noqa: BLE001
                subprocess.run(["open", "-R", str(neu)], check=False)
                self._stand.emit("hand", f"{ex} Die neue App ist im Finder markiert."); return
            akt.neu_starten(ziel)
            self._stand.emit("fertig", "")
        threading.Thread(target=los, daemon=True).start()
