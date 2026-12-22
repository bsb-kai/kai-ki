"""Einstellungen → Modell (0.1.50, Wort für Wort nach dem Klick-Dummy): je Aufgabe eine Karte mit ihren Modellen. Genau eines trägt
„✓ wird benutzt“; andere lassen sich nehmen oder laden, unbenutzte entfernen. Ablauf und Stand: wechsel.py, Liste: modelle.py."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QProgressBar, QVBoxLayout, QWidget

from . import ausgabe, karten, katalog, modelle
from .aussehen import ton

OBEN = ("So tauschst du ein Modell:", " auf „Nehmen“ drücken. Liegt es noch nicht auf dem Mac, auf „Laden“. Danach wird es von selbst benutzt.")
UNTEN = "Neue Modelle erscheinen hier in der Liste." + (
    " Gelöscht wird nur in KAI KI, weil beide Apps dieselben Dateien benutzen." if ausgabe.PARTNER else "")
AUF_DEM_MAC = "auf dem Mac" + (", gemeinsam mit KAI KI" if ausgabe.PARTNER else "")
UMSCHALTEN = ("Umschalten erlauben", "KAI darf beim Systemcheck kurz ein anderes Modell testen. Danach arbeitet wieder das gewählte.")


class ModellSeite(QWidget):
    def __init__(self, wechsel, lader, ram: int | None, umschalten_an, umschalten_setzen):
        super().__init__()
        self.wechsel, self.lader, self.ram, self.umschalten_an = wechsel, lader, ram, umschalten_an
        self.frage = karten.frage                             # in Prüfungen ersetzbar
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(18)
        self.oben = karten.text(""); self.oben.setTextFormat(Qt.RichText); self.oben.setText(f"<b>{OBEN[0]}</b>{OBEN[1]}")
        lay.addWidget(self.oben)
        self.karte: dict[str, karten.Karte] = {}
        self.schalter = karten.Schalter(UMSCHALTEN[0]); self.schalter.setChecked(umschalten_an()); self.schalter.toggled.connect(umschalten_setzen)
        for rolle, name, wofuer in modelle.ROLLEN:
            k = karten.Karte(name, wofuer); self.karte[rolle] = k
            liste = QWidget(); QVBoxLayout(liste).setContentsMargins(0, 0, 0, 0); liste.layout().setSpacing(0)
            k.liste = liste; k.lay.addWidget(liste)
            if rolle == "ki":
                k.dazu(karten.Zeile(UMSCHALTEN[0], UMSCHALTEN[1], self.schalter, art="fett"))
            lay.addWidget(k)
        self.unten = karten.text(UNTEN); ton(self.unten, "leise"); lay.addWidget(self.unten); lay.addStretch()
        self.zeilen: dict[tuple[str, str], dict] = {}         # (Rolle, Modell) → {zeile, zustand, knoepfe: {Text: Knopf}, balken}
        self._bau = None
        wechsel.geaendert.connect(self.zeichnen); lader.geaendert.connect(self.zeichnen)
        self.zeichnen()

    def _stand(self) -> list:
        """Was zu zeigen ist: je Rolle die Zeilen mit Zustand — ändert sich nur der Prozentwert, bleiben die Knöpfe stehen (ein Klick auf
        „Abbrechen“ ginge sonst verloren, wenn die Zeile gerade neu gebaut wird)."""
        gebraucht = self.wechsel.in_gebrauch(); raus = []
        for rolle, _n, _w in modelle.ROLLEN:
            an, neu = self.wechsel.arbeitet(rolle), self.wechsel.laedt(rolle)
            fehler = self.wechsel.fehler.get(rolle)
            zeilen = []
            for e in modelle.zur_auswahl(rolle, self.ram, an):
                da = modelle.auf_dem_mac(e["id"])
                z = "benutzt" if e["id"] == an else "laedt" if e["id"] == neu else "da" if da else "fehlt"
                weg = z == "da" and not ausgabe.PARTNER and not e["eigen"] and e["id"] not in gebraucht
                zeilen.append((e["id"], e["name"], e["text"], e["gb"], z, weg, e["nehmbar"], fehler[1] if fehler and fehler[0] == e["id"] else ""))
            raus.append((rolle, modelle.name(an) if an else "", tuple(zeilen)))
        return raus

    def zeichnen(self) -> None:
        self.schalter.zeigen(self.umschalten_an())
        stand = self._stand()
        if stand != self._bau:
            self._bau = stand; self.zeilen = {}
            for rolle, an_name, zeilen in stand:
                self._karte_bauen(rolle, an_name, zeilen)
        for (rolle, mid), z in self.zeilen.items():
            if z["balken"] is not None:
                p = int((self.lader.stand.get(mid) or {}).get("prozent") or 0)
                z["balken"].setValue(p); z["zeile"].klein.setText(z["kopf"] + f"wird geladen, {p} %")
                z["zeile"].setToolTip(str((self.lader.stand.get(mid) or {}).get("text") or ""))

    def _karte_bauen(self, rolle: str, an_name: str, zeilen) -> None:
        lay = self.karte[rolle].liste.layout()
        while lay.count():
            w = lay.takeAt(0).widget(); w.hide(); w.setParent(None); w.deleteLater()
        for i, (mid, name, text, gb, z, weg, nehmbar, fehler) in enumerate(zeilen):
            kopf = f"{text} · " + (f"{katalog.gb_text(gb)} GB · " if gb else "")
            klein = kopf + {"laedt": "wird geladen, 0 %", "fehlt": "noch nicht auf dem Mac"}.get(z, AUF_DEM_MAC)
            rechts, knoepfe, stand = [], {}, None
            if z == "benutzt":
                stand = karten.text("", umbruch=False); karten.zustand(stand, "✓ wird benutzt", "gruen"); rechts.append(stand)
            elif z == "laedt":
                knoepfe["Abbrechen"] = karten.knopf("Abbrechen", lambda r=rolle: self.wechsel.abbrechen(r))
            else:
                if weg:
                    knoepfe["Entfernen"] = karten.knopf("Entfernen", lambda m=mid, n=name, g=gb: self.entfernen(m, n, g), rot=True)
                if nehmbar:
                    t = "Nehmen" if z == "da" else "Laden"
                    knoepfe[t] = karten.knopf(t, lambda r=rolle, m=mid: self.wechsel.nehmen(r, m), haupt=t == "Laden")
            for t, b in knoepfe.items():
                b.setAccessibleName(f"{name}: {t}"); rechts.append(b)
            zeile = karten.Zeile(name, klein, *rechts, linie=i > 0, art="fett")
            balken = None
            if z == "laedt":
                balken = QProgressBar(); balken.setObjectName("e_balken"); balken.setTextVisible(False); balken.setRange(0, 100); balken.setFixedHeight(12)
                zeile.links.addSpacing(9); zeile.links.addWidget(balken); zeile.links.addSpacing(9)
                if an_name:
                    zeile.links.addWidget(karten.text(f"Bis es fertig ist, arbeitet {an_name} weiter.", "klein"))
            if fehler:
                f = karten.text(fehler, "klein"); ton(f, "rot"); zeile.links.addWidget(f)
            lay.addWidget(zeile)
            self.zeilen[(rolle, mid)] = {"zeile": zeile, "zustand": stand, "knoepfe": knoepfe, "balken": balken, "kopf": kopf}

    def entfernen(self, mid: str, name: str, gb: float) -> None:
        if not self.frage(self, "Modell entfernen?", f"{name} gibt {katalog.gb_text(gb)} GB frei. Du kannst es später wieder laden.", "Entfernen"):
            return
        if mid not in self.wechsel.in_gebrauch():             # inzwischen doch gewählt → bleibt
            try:
                modelle.entfernen(mid)
            except Exception as e:  # noqa: BLE001
                for r, _n, _w in modelle.ROLLEN:
                    if any(x["id"] == mid for x in modelle.eintraege(r)):
                        self.wechsel.fehler[r] = (mid, f"Entfernen ging nicht: {e}")
        self.zeichnen()
