"""Modell tauschen (0.1.50): „Nehmen“ benutzt ein Modell, das auf dem Mac liegt; „Laden“ holt es im Hintergrund, prüft es und benutzt
es danach von selbst. Bis dahin arbeitet das bisherige weiter — auch wenn das Laden abgebrochen wird, scheitert oder der Platz fehlt.

Was gerade geladen wird, UM es zu benutzen, steht in den Einstellungen (`modell_wechsel` = {Rolle: Modell}): wird die App während des
Ladens beendet, macht sie beim nächsten Start dort weiter (angefangene Dateien bleiben liegen)."""
from PySide6.QtCore import QObject, Signal

from . import modelle
from .lader import ABGEBROCHEN


class Wechsel(QObject):
    geaendert = Signal()

    def __init__(self, cfg: dict, speichern, lader, benutzen, ram: int | None):
        """benutzen(rolle, mid, alt): die App stellt um (alt = bisheriges Modell); klappt es dort nicht, ruft sie `gescheitert`."""
        super().__init__()
        self.cfg, self.speichern, self.lader, self.benutzen, self.ram = cfg, speichern, lader, benutzen, ram
        self.fehler: dict[str, tuple[str, str]] = {}          # Rolle → (Modell, Satz) — bis zum nächsten Klick in dieser Karte
        lader.fertig.connect(self._geladen)

    # ---------- Stand ----------
    def _offen(self) -> dict:
        w = self.cfg.get("modell_wechsel")
        return dict(w) if isinstance(w, dict) else {}

    def _merken(self, offen: dict) -> None:
        self.cfg["modell_wechsel"] = offen; self.speichern(self.cfg)

    def laedt(self, rolle: str) -> str | None:
        """Modell, das für diese Rolle gerade geladen wird."""
        return self._offen().get(rolle)

    def arbeitet(self, rolle: str) -> str | None:
        """Modell, das in dieser Rolle wirklich arbeitet — None, solange noch keines auf dem Mac liegt."""
        m = modelle.sprech_modell(self.cfg, rolle) if rolle in ("vorlesen", "vertonen") else modelle.gewaehlt(self.cfg, rolle)
        return m if modelle.auf_dem_mac(m) else None

    def in_gebrauch(self) -> set[str]:
        return {self.arbeitet(r) for r, _n, _w in modelle.ROLLEN} | set(self._offen().values()) | modelle.benutzt(self.cfg)

    # ---------- Aktionen ----------
    def nehmen(self, rolle: str, mid: str) -> None:
        """Klick auf „Nehmen“ bzw. „Laden“."""
        self.fehler.pop(rolle, None)
        self._loslassen(rolle)
        if modelle.auf_dem_mac(mid):
            self._umstellen(rolle, mid)
        else:
            self._merken({**self._offen(), rolle: mid})
            self.lader.anstellen(mid)
        self.geaendert.emit()

    def abbrechen(self, rolle: str) -> None:
        self._loslassen(rolle); self.geaendert.emit()

    def _loslassen(self, rolle: str) -> None:
        offen = self._offen(); mid = offen.pop(rolle, None)
        if mid is None:
            return
        self._merken(offen)
        if mid not in offen.values():                         # wartet noch eine andere Karte darauf, lädt es weiter
            self.lader.abbrechen(mid)

    def _umstellen(self, rolle: str, mid: str) -> None:
        alt = modelle.gewaehlt(self.cfg, rolle)
        modelle.waehlen(self.cfg, rolle, mid); self.speichern(self.cfg)
        self.benutzen(rolle, mid, alt)

    def gescheitert(self, rolle: str, mid: str, alt: str, grund: str) -> None:
        """Das neue Modell ließ sich nicht starten: das bisherige gilt wieder, der Grund steht in der Zeile."""
        if modelle.gewaehlt(self.cfg, rolle) == mid:
            modelle.waehlen(self.cfg, rolle, alt); self.speichern(self.cfg)
        self.fehler[rolle] = (mid, grund); self.geaendert.emit()

    def _geladen(self, mid: str, fehler: str) -> None:
        offen = self._offen()
        rollen = [r for r, m in offen.items() if m == mid]
        if fehler == ABGEBROCHEN:
            # „Abbrechen“ nimmt den Wunsch vorher weg. Steht er noch da, wird die App beendet (beim nächsten Start geht es weiter) —
            # oder jemand hat gleich wieder auf „Laden“ gedrückt: dann noch einmal anstellen.
            if rollen and not self.lader.halt.is_set():
                self.lader.anstellen(mid)
            self.geaendert.emit(); return
        if rollen:
            self._merken({r: m for r, m in offen.items() if m != mid})
        for r in rollen:
            if fehler:
                self.fehler[r] = (mid, fehler)
            else:
                self._umstellen(r, mid)
        self.geaendert.emit()

    def fortsetzen(self) -> None:
        """Beim Start der App: angefangenes Laden fortsetzen; was inzwischen da ist, benutzen; Unbekanntes vergessen."""
        for rolle, mid in self._offen().items():
            e = next((x for x in modelle.eintraege(rolle) if x["id"] == mid), None) if rolle in modelle.FELD else None
            if e is None or not modelle.passt(e, self.ram):
                self._merken({r: m for r, m in self._offen().items() if r != rolle})
            elif modelle.auf_dem_mac(mid):
                self._merken({r: m for r, m in self._offen().items() if r != rolle}); self._umstellen(rolle, mid)
            else:
                self.lader.anstellen(mid)
        self.geaendert.emit()
