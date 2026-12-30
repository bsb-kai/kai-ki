"""Oberfläche der App „KAI KI“: koppeln, Modell wählen, Stand und erledigte Aufträge sehen. Läuft weiter im Hintergrund
(Symbol oben in der Menüleiste), solange die App offen ist."""
import os
import sys
import threading
import time

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QPixmap, QPainter, QColor
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QScrollArea, QStackedWidget, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget)

from . import __version__, ausgabe
from .arbeiter import Arbeiter
from .fern import Fern, dateigrenze_anheben
from .aussehen import MODI, anwenden as aussehen_anwenden, symbol, ton
from .aktivitaet import Protokoll
from .aktivitaetfenster import AktivitaetFenster
from .chatfenster import ChatFenster
from .trainingfenster import TrainingFenster
from .einstellungen import MODELLE, ORDNER, bezeichnung, laden, speichern, startmodell_festlegen, verbindungen
from .engine import PID_CHAT, PORT_CHAT, Engine, parallel_plaetze, ram_gb
from .kai import Kai, KaiFehler, adresse_ordnen
from . import autostart, karten, katalog, modelle, netzwache, rechner
from .heimnetz import HeimnetzDienst
from .heimnetzfenster import HeimnetzSeite
from .kaiseite import AUFGABEN, AllgemeinSeite, KaiSeite
from .lader import ABGEBROCHEN, Lader
from .modellseite import ModellSeite
from .sicherung import Sicherung
from .sicherungseite import SicherungSeite
from .sprecher_wahl import SprecherWahl, kai_aufgaben
from .wechsel import Wechsel

STATUS_TEXT = {"aus": "angehalten", "ruht": "alle Aufgaben aus — nimmt keine Aufträge an", "startet": "Modell wird gestartet …", "laedt": "KI-Modell wird geladen …",
               "bereit": "bereit – wartet auf Aufträge",
               "arbeitet": "liest gerade eine Seite …", "spricht": "spricht gerade einen Text …", "chattet": "beantwortet eine Frage aus dem KI-Chat …", "hoert": "erkennt gesprochene Sprache …", "getrennt": "KAI nicht erreichbar", "fehler": "Fehler"}
STATUS_FARBE = {"ruht": "#8a8f8c", "bereit": "#2e7d5b", "arbeitet": "#1f6e9c", "spricht": "#1f6e9c", "chattet": "#1f6e9c", "hoert": "#1f6e9c", "startet": "#b07a17", "laedt": "#b07a17", "getrennt": "#b3412f", "fehler": "#b3412f", "aus": "#8a8f8c"}


class Bote(QObject):
    """Nachrichten aus dem Arbeits-Thread in die Oberfläche (Qt verlangt das über Signale)."""
    meldung = Signal(str)
    erledigt = Signal(dict)
    status = Signal(str, str)        # Verbindung („Test“/„Produktion“), Status
    begonnen = Signal(dict)          # Auftrag hat begonnen (Aktivität)
    umgestellt = Signal(str, str, str)   # neues KI-Modell, voriges, Fehler (leer = arbeitet; „neu“ = Dienst neu starten)
    fern_beenden = Signal()          # 0.1.52: KAI hat Neustart/Aktualisieren verlangt, das Hilfsskript wartet schon
    aufgaben_soll = Signal(dict)     # 0.1.53: Schalter aus KAI
    fertig = Signal(object)          # Ergebnis aus im_hintergrund → in der Oberfläche ausführen
    liste_neu = Signal()             # Modellliste aus dem Netz hat Neues


def punkt(farbe: str) -> QIcon:
    pm = QPixmap(32, 32); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setBrush(QColor(farbe)); p.setPen(Qt.NoPen); p.drawEllipse(6, 6, 20, 20); p.end()
    return QIcon(pm)


MODUS_SYMBOL = {"hell": "sonne", "system": "system", "dunkel": "mond"}
MODUS_NAME = {"hell": "Hell", "system": "Wie macOS", "dunkel": "Dunkel"}


class Hauptbereich(QWidget):
    """Seitenleiste links (wie die Claude-App, Peter 2026-12-02) und rechts die Seiten: oben Chat · Aktivität · Training ·
    Aufräumen, darunter die Gespräche, ganz unten „Einstellungen“ (0.1.27, Klick-Dummy). Hat die Reiter-Schnittstelle von
    QTabWidget (addTab, count, tabText, setCurrentIndex, currentIndex) — Seiten zählen in der Reihenfolge des Anlegens."""
    modus_gewaehlt = Signal(str)

    def __init__(self, version: str):
        super().__init__()
        self.setObjectName("inhalt")
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.leiste = QWidget(); self.leiste.setObjectName("seitenleiste"); self.leiste.setFixedWidth(214)
        self.leiste.setAttribute(Qt.WA_StyledBackground, True)
        lv = QVBoxLayout(self.leiste); lv.setContentsMargins(8, 18, 8, 10); lv.setSpacing(6)
        kopf = QHBoxLayout(); kopf.setSpacing(6)
        marke = QLabel(ausgabe.NAME); marke.setObjectName("marke")
        if ausgabe.PARTNER:     # 0.1.49: oben klar „Partner“, damit niemand die beiden Apps verwechselt
            marke.setProperty("partner", True)
        stand = QLabel(version); stand.setObjectName("marke_klein")
        kopf.addSpacing(12); kopf.addWidget(marke); kopf.addWidget(stand, 0, Qt.AlignBottom); kopf.addStretch()
        lv.addLayout(kopf); lv.addSpacing(12)
        self.nav = self._navliste(); lv.addWidget(self.nav)
        # darunter: Gespräche des Chats (zusatz()), sonst freier Raum
        self.mitte = QVBoxLayout(); self.mitte.setContentsMargins(0, 10, 0, 0); lv.addLayout(self.mitte, 1)
        trenner = QFrame(); trenner.setObjectName("trenner"); trenner.setFixedHeight(1); lv.addWidget(trenner)
        # Stand der KI (Punkt + kurzer Text)
        st = QHBoxLayout(); st.setSpacing(6)
        self.punkt = QLabel("●"); self.punkt.setObjectName("statuspunkt")
        self.stand = QLabel(""); self.stand.setWordWrap(True); ton(self.stand, "leise")
        st.addSpacing(12); st.addWidget(self.punkt, 0, Qt.AlignTop); st.addWidget(self.stand, 1)
        lv.addLayout(st)
        # Hell · wie macOS · Dunkel (wie der Umschalter in KAI)
        self.modusleiste = QWidget(); self.modusleiste.setObjectName("modusleiste"); self.modusleiste.setAttribute(Qt.WA_StyledBackground, True)
        ml = QHBoxLayout(self.modusleiste); ml.setContentsMargins(3, 3, 3, 3); ml.setSpacing(2)
        self.modus_knoepfe = {}
        for m in MODI:
            b = QToolButton(); b.setProperty("modus", m); b.setToolTip(MODUS_NAME[m]); b.setFixedSize(32, 24); b.setCursor(Qt.PointingHandCursor)
            b.setIconSize(QSize(16, 16)); b.clicked.connect(lambda _=False, m=m: self.modus_gewaehlt.emit(m))
            ml.addWidget(b); self.modus_knoepfe[m] = b
        zeile = QHBoxLayout(); zeile.addSpacing(8); zeile.addWidget(self.modusleiste); zeile.addStretch()
        lv.addLayout(zeile)
        # ganz unten: Einstellungen (wie in der Claude-App)
        self.nav_unten = self._navliste(); lv.addWidget(self.nav_unten)
        self.stapel = QStackedWidget()
        lay.addWidget(self.leiste); lay.addWidget(self.stapel, 1)
        self._seiten: list[tuple] = []          # je Seite (Liste, Zeile, Symbol)
        self._modus = "system"
        self.nav.currentRowChanged.connect(lambda r: self._gewaehlt(self.nav, r))
        self.nav_unten.currentRowChanged.connect(lambda r: self._gewaehlt(self.nav_unten, r))
        # Die Höhe der Seitenlisten hängt am Stylesheet (Innenabstand der Einträge) — neu rechnen, sobald es greift bzw. wechselt
        for n in (self.nav, self.nav_unten):
            n.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.StyleChange, QEvent.Polish, QEvent.FontChange, QEvent.Show) and obj in (self.nav, self.nav_unten) \
                and not getattr(self, "_hoehe_geplant", False):
            self._hoehe_geplant = True
            QTimer.singleShot(0, lambda: (setattr(self, "_hoehe_geplant", False), self.nav_hoehe()))
        return False

    def _navliste(self) -> QListWidget:
        n = QListWidget(); n.setObjectName("nav"); n.setIconSize(QSize(18, 18)); n.setFocusPolicy(Qt.NoFocus)
        n.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff); n.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return n

    def _gewaehlt(self, liste: QListWidget, zeile: int) -> None:
        if zeile < 0:
            return
        andere = self.nav_unten if liste is self.nav else self.nav
        andere.blockSignals(True); andere.setCurrentRow(-1); andere.clearSelection(); andere.blockSignals(False)
        i = next((i for i, (l, z, _s) in enumerate(self._seiten) if l is liste and z == zeile), -1)
        if i >= 0:
            self.stapel.setCurrentIndex(i)
        self.symbole_auffrischen()

    def addTab(self, w: QWidget, name: str, sym: str = "geraet", unten: bool = False) -> int:
        liste = self.nav_unten if unten else self.nav
        liste.addItem(QListWidgetItem(name)); self._seiten.append((liste, liste.count() - 1, sym)); self.stapel.addWidget(w)
        if len(self._seiten) == 1:
            liste.setCurrentRow(0)
        self.symbole_auffrischen(); self.nav_hoehe()
        return len(self._seiten) - 1

    def nav_hoehe(self) -> None:
        """Seiten-Listen so hoch wie ihre Einträge — der Rest der Leiste gehört den Gesprächen. Gemessen wird JEDE Zeile mit dem
        gerade gültigen Stylesheet (0.1.34: vorher wurde vor dem Stylesheet gerechnet — die Liste war zu niedrig, sie rollte und
        „Chat“ war oben abgeschnitten); danach wieder ganz nach oben."""
        for n in (self.nav, self.nav_unten):
            n.ensurePolished()
            n.doItemsLayout()
            hoehe = sum(max(n.sizeHintForRow(i), n.visualItemRect(n.item(i)).height(), 30) for i in range(n.count()))
            n.setFixedHeight(hoehe + 2 * n.frameWidth() + 4 * n.count() if n.count() else 0)
            n.scrollToTop()

    def zusatz(self, w: QWidget) -> None:
        """Ein Bereich unter den Seiten (die Gesprächsliste des Chats)."""
        self.mitte.addWidget(w, 1)

    def count(self) -> int:
        return len(self._seiten)

    def tabText(self, i: int) -> str:
        liste, zeile, _s = self._seiten[i]
        return liste.item(zeile).text()

    def setCurrentIndex(self, i: int) -> None:
        liste, zeile, _s = self._seiten[i]
        liste.setCurrentRow(zeile)
        self._gewaehlt(liste, zeile)

    def currentIndex(self) -> int:
        return self.stapel.currentIndex()

    def symbole_auffrischen(self, modus: str | None = None) -> None:
        """Symbole in den Farben des aktuellen Modus (nach jedem Umschalten neu)."""
        if modus:
            self._modus = modus
        aktuell = self.stapel.currentIndex() if hasattr(self, "stapel") else -1
        for i, (liste, zeile, sym) in enumerate(self._seiten):
            liste.item(zeile).setIcon(symbol(sym, "text" if i == aktuell else "leise"))
        for m, b in self.modus_knoepfe.items():
            an = m == self._modus
            b.setIcon(symbol(MODUS_SYMBOL[m], "text" if an else "leise", 16)); b.setProperty("an", an)
            b.style().unpolish(b); b.style().polish(b)

    def stand_setzen(self, text: str, farbe: str) -> None:
        self.punkt.setStyleSheet(f"color:{farbe}"); self.stand.setText(text)


def seite(titel: str, untertitel: str, inhalt: QWidget, rollen: bool = True, breite: int = 880, titel_name: str = "seitentitel") -> QWidget:
    """Eine Seite rechts: Titel, Untertitel, Inhalt — mittig mit Höchstbreite (wie die Claude-App), auf Wunsch scrollbar."""
    innen = QWidget(); innen.setObjectName("seite")
    v = QVBoxLayout(innen); v.setContentsMargins(30, 24, 30, 24); v.setSpacing(2)
    if titel:
        t = QLabel(titel); t.setObjectName(titel_name); v.addWidget(t)
    if untertitel:
        u = QLabel(untertitel); u.setObjectName("untertitel"); u.setWordWrap(True); v.addWidget(u)
    if titel or untertitel:
        v.addSpacing(8)
    v.addWidget(inhalt, 1)
    innen.setMaximumWidth(breite)
    rahmen = QWidget(); rahmen.setObjectName("seite")
    h = QHBoxLayout(rahmen); h.setContentsMargins(0, 0, 0, 0); h.addStretch(1); h.addWidget(innen, 100); h.addStretch(1)
    if not rollen:
        return rahmen
    r = QScrollArea(); r.setWidget(rahmen); r.setWidgetResizable(True); r.setFrameShape(QFrame.NoFrame)
    r.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)          # kleines Fenster: die Seite scrollt statt zu stauchen
    return r


LISTE_ALLE_S = 3600                  # Modellliste beim Öffnen von „Modell“ höchstens einmal je Stunde holen


class Fenster(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{ausgabe.NAME} {__version__}")
        self.cfg = laden()
        # mehrere Verbindungen (Peter 2026-11-18: „Test und Produktion anbinden“) — je Verbindung ein Ablauf,
        # Modell, Sprecher und Hörer gibt es nur einmal auf dem Mac
        self.cfg["verbindungen"] = verbindungen(self.cfg)
        if modelle.uebernehmen(self.cfg):            # 0.1.50: einmal nach dem Update (Wahl je Zweck, „Stimme geladen halten“ entfällt)
            speichern(self.cfg)
        if startmodell_festlegen(self.cfg, modelle.auf_dem_mac, ram_gb()):   # 0.1.50: Partner ohne eigene Wahl → 35B-A3B, wenn es da liegt
            speichern(self.cfg)
        # 0.1.46: Verbindungen nach außen protokollieren + Offline-Schalter (vor allem anderen, was eine Verbindung aufbauen könnte)
        netzwache.einrichten(self.cfg["verbindungen"])
        self.ablaeufe: list[Arbeiter] = []
        self.stati: dict = {}
        self.engine: Engine | None = None
        self._chat_engine: Engine | None = None      # KI-Modell für Chat und Heimnetz, solange der KAI-Dienst nicht läuft
        self._start_wartet = False                   # KAI-Dienst startet von selbst, sobald das KI-Modell geladen ist
        self._umstell_sperre = threading.Lock()      # Modellwechsel nacheinander
        self.ram = ram_gb()
        self._sprecher_sperre = threading.Lock()
        self._chat_sperre = threading.RLock()        # chat_engine() wird auch aus dem Heimnetz (anderer Faden) gerufen
        self.protokoll = Protokoll()                 # Aktivität: läuft gerade + erledigt (bleibt nach Neustart)
        self.lader = Lader()                         # Laden im Hintergrund (nur über Einstellungen → Modell)
        self.mac_stand: dict = {}; self._mac_misst = False   # Zustand des Macs für die Aktivität (0.1.31)
        self.bote = Bote(self)
        self.bote.meldung.connect(self.meldung)
        self.bote.erledigt.connect(self.erledigt)
        self.bote.status.connect(self.status_setzen)
        self.bote.begonnen.connect(self.begonnen)
        self.bote.umgestellt.connect(self.ki_umgestellt)
        # App aus der Ferne (0.1.52): horcht unabhängig vom KAI-Dienst; nur die gebaute App kann sich selbst ersetzen
        self.bote.fern_beenden.connect(self.beenden)
        self.fern = Fern(lambda: self.ablaeufe, self.bote.fern_beenden.emit, self.bote.meldung.emit, kann=bool(getattr(sys, "frozen", False)))

        self.status_text = STATUS_TEXT["aus"]
        self.wechsel = Wechsel(self.cfg, speichern, self.lader, self.modell_benutzen, self.ram)
        self.lader.fertig.connect(self.geladen)
        if getattr(sys, "frozen", False):
            try:
                autostart.nachziehen()              # 0.1.38: App verschoben → Pfad im LaunchAgent berichtigen
            except OSError:
                pass

        # Seiten (0.1.27, Klick-Dummy; Aufräumen ab 0.1.48 entfernt): Chat · Aktivität · Training, ganz unten Einstellungen
        reiter = Hauptbereich(__version__); self.reiter = reiter
        self.chat = ChatFenster(self.chat_engine, self.hoerer_holen, self.sprecher_holen, self.cfg, speichern,
                                protokoll=self.protokoll)

        self.heimnetz = HeimnetzDienst(self.cfg, engine_holen=self.chat_engine, sprecher_holen=self.sprecher_holen,
                                       hoerer_holen=self.hoerer_holen, ram_gb=self.ram, protokoll=self.protokoll,
                                       melden=self.bote.meldung.emit)
        # ===== Einstellungen (0.1.50, Klick-Dummy): Allgemein · Modell · KAI · Heimnetz — jede Änderung gilt sofort =====
        self.allgemein = AllgemeinSeite()
        self.modellseite = ModellSeite(self.wechsel, self.lader, self.ram, self.umschalten_an, self.umschalten_setzen)
        self.kaiseite = KaiSeite(self.verbindungen_zustand, self.aufgaben, self.aufgabe_umschalten, self.koppeln, self.verbindung_trennen,
                                 self.alles_umschalten)
        self.heimnetzseite = HeimnetzSeite(self.heimnetz, self.cfg, speichern, geaendert=self.stimme_abgleichen)
        # Tägliche Sicherung + Schalter aus KAI (0.1.53): eigener Faden je Verbindung, unabhängig vom KAI-Dienst
        self.sicherung = Sicherung(self.cfg, speichern, aufgaben_setzen=self.bote.aufgaben_soll.emit, melden=self.bote.meldung.emit)
        self.bote.aufgaben_soll.connect(self.aufgaben_aus_kai); self.bote.fertig.connect(lambda tun: tun())
        self.sicherungseite = SicherungSeite(self.sicherung, self.im_hintergrund)
        self.einst_reiter = karten.Reiter()
        self.einst_index = {k: self.einst_reiter.addTab(w, name) for k, w, name in (
            ("allgemein", self.allgemein, "Allgemein"), ("modell", self.modellseite, "Modell"), ("kai", self.kaiseite, "KAI"),
            ("heimnetz", self.heimnetzseite, "Heimnetz"), ("sicherung", self.sicherungseite, "Sicherung"))}
        self._liste_um = 0.0
        self.bote.liste_neu.connect(self.modellseite.zeichnen)
        self.einst_reiter.currentChanged.connect(lambda i: i == self.einst_index["modell"] and self.liste_holen())

        chat_seite = reiter.addTab(seite("", "", self.chat, rollen=False, breite=900), "Chat", "chat")
        reiter.zusatz(self.chat.liste)
        self.chat.liste.oeffnen.connect(lambda _g: reiter.setCurrentIndex(chat_seite))
        self.chat.liste.neu.connect(lambda: reiter.setCurrentIndex(chat_seite))
        self.aktivitaet = AktivitaetFenster(self.protokoll, self.lader, lambda: self.status_text, mac_holen=lambda: self.mac_stand,
                                            verbindungen_holen=self.verbindungen_stand)
        self.aktivitaet_seite = reiter.addTab(seite("Aktivität", "Was die App gerade tut und was sie erledigt hat — Aufträge aus KAI, der Chat "
                                                    "auf diesem Mac und Downloads, mit Dauer und Tokens, dazu der Zustand des Macs.",
                                                    self.aktivitaet, breite=1100), "Aktivität", "aktivitaet")
        # Zustand des Macs (0.1.31): nur messen, solange „Aktivität“ offen ist — im Hintergrund, alle 5 s
        self._mac_uhr = QTimer(self); self._mac_uhr.timeout.connect(self.mac_messen); self._mac_uhr.start(5000)
        reiter.stapel.currentChanged.connect(lambda i: i == self.aktivitaet_seite and self.mac_messen())
        # „Training“ (Weg 3, Peter 2026-11-18: Training-Zip in die App, gut für Laien): einrichten, Daten aus KAI holen, trainieren
        self.training = TrainingFenster(self.cfg, self.laeuft, self.anhalten, self.modell_verwenden)
        if ausgabe.TRAINING:      # 0.1.49: in der Partner-Ausgabe kein Training (Daten der Partner nie ins Training)
            reiter.addTab(seite("Training", "Das Modell mit Beispielen aus KAI nachtrainieren — auf diesem Mac.", self.training), "Training", "training")
        # „Aufräumen“ ist ab 0.1.48 entfernt (Peter 19.12.: macht jetzt Protokoll KI beim Chef) — Reste im Schlüsselbund weg
        try:
            from . import postfach_reste
            postfach_reste.entfernen()
        except Exception:  # noqa: BLE001
            pass
        self.einstellungen_seite = seite("Einstellungen", "", self.einst_reiter, breite=900, titel_name="e_seitentitel")
        self.einstellungen_index = reiter.addTab(self.einstellungen_seite, "Einstellungen", "einstellungen", unten=True)
        reiter.modus_gewaehlt.connect(self.aussehen_setzen)
        self.setCentralWidget(reiter)
        reiter.stand_setzen(STATUS_TEXT["aus"], STATUS_FARBE["aus"])
        # Startgröße: so hoch, dass alles ohne Scrollen passt, aber nie höher als der Bildschirm
        bild = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        self.resize(1000, min(900, (bild.height() - 40) if bild else 900))
        self.setMinimumSize(760, 480)
        self.aussehen_setzen(self.cfg.get("aussehen", "system"), speichern_=False)
        try:                                       # „Wie macOS“: beim Wechsel in macOS sofort mitwechseln
            QApplication.styleHints().colorSchemeChanged.connect(lambda _s: self.cfg.get("aussehen", "system") == "system" and self.aussehen_setzen("system", speichern_=False))
        except Exception:  # noqa: BLE001
            pass

        self.tray = QSystemTrayIcon(punkt(STATUS_FARBE["aus"]), self)
        menu = QMenu(); a1 = QAction("Fenster öffnen", self); a1.triggered.connect(self.zeigen); a2 = QAction("Beenden", self); a2.triggered.connect(self.beenden)
        menu.addAction(a1); menu.addAction(a2); self.tray.setContextMenu(menu); self.tray.setToolTip(ausgabe.NAME); self.tray.show()
        self.wechsel.fortsetzen()                   # beim letzten Mal angefangenes Laden geht weiter
        if self.cfg["verbindungen"]:
            self.starten()
        self.sprecher_holen().abgleichen()          # Vorlesen an und genug Arbeitsspeicher: Stimme gleich im Hintergrund laden
        self._stimme_uhr = QTimer(self); self._stimme_uhr.timeout.connect(lambda: self.sprecher_holen().abgleichen()); self._stimme_uhr.start(60_000)
        self.fern_verbinden()
        if self.heimnetz.e["an"]:
            self.heimnetz.starten()
        self.heimnetzseite.zeichnen()
        self.liste_holen()

    def im_speicher(self) -> list[dict]:
        """Welche Modelle gerade im Arbeitsspeicher laufen (Aktivität): {name, rolle, pid}."""
        raus = []

        def dazu(name: str, rolle: str, proc) -> None:
            if proc is not None and proc.poll() is None:
                raus.append({"name": name, "rolle": rolle, "pid": proc.pid})
        if self.engine:
            dazu(self.engine.modell_name, "KAI und Chat", self.engine.proc)
        if self._chat_engine:
            dazu(self._chat_engine.modell_name, "Chat auf diesem Mac", self._chat_engine.proc)
        sp = getattr(self, "_sprecher", None)
        if sp:
            for name, rolle, proc in sp.im_speicher():
                dazu(name, rolle, proc)
        h = getattr(self, "_hoerer", None)
        if h:
            dazu("Whisper", "Hören (Mikrofon, Stimmprobe)", getattr(h, "proc", None))
        return raus

    def mac_messen(self):
        if self._mac_misst or not self.isVisible() or self.reiter.currentIndex() != self.aktivitaet_seite:
            return
        geladen = self.im_speicher(); self._mac_misst = True

        def lauf():
            try:
                self.mac_stand = {**rechner.stand([g["pid"] for g in geladen]), "geladen": geladen}
            finally:
                self._mac_misst = False
        threading.Thread(target=lauf, daemon=True).start()

    def verbindungen_stand(self) -> list[dict]:
        """Je Verbindung (Test, Produktion): läuft der Ablauf, letzter Kontakt, letzter Fehler, wartende Aufträge in KAI."""
        raus = []
        for v in self.cfg.get("verbindungen") or []:
            q = bezeichnung(v["kai_url"])
            a = next((x for x in self.ablaeufe if x.quelle == q and x.is_alive()), None)
            k = a.kai if a else None
            raus.append({"name": q, "laeuft": bool(a), "kontakt": getattr(k, "kontakt", None), "fehler": getattr(k, "fehler", None),
                         "fehler_seit": getattr(k, "fehler_seit", None), "offen": getattr(k, "offen", None)})
        return raus

    def hoerer_holen(self):
        """Mikrofon: EIN Hörer für alle Verbindungen, den Chat und das Heimnetz (sonst liefe das Modell doppelt)."""
        if not getattr(self, "_hoerer", None):
            from .hoerer import Hoerer
            self._hoerer = Hoerer(lambda: katalog.SPRACH[modelle.gewaehlt(self.cfg, "mikrofon")]["repo"])
        return self._hoerer

    def sprecher_holen(self):
        """EINE feste Stimme (Männerstimme · Qwen3-TTS) für alle Verbindungen, den Chat und das Heimnetz — ein Exemplar, threadsicher."""
        with self._sprecher_sperre:
            if not getattr(self, "_sprecher", None):
                self._sprecher = SprecherWahl(self.cfg, self.hoerer_holen, ram_gb=self.ram, melden=self.bote.meldung.emit)
            return self._sprecher

    def stimme_abgleichen(self) -> None:
        """Vorlesen umgeschaltet oder andere Stimme gewählt: laden bzw. frei geben — im Hintergrund (Beenden dauert bis zu 10 s)."""
        threading.Thread(target=self.sprecher_holen().abgleichen, name="stimme-abgleichen", daemon=True).start()

    # ---------- Einstellungen → KAI ----------
    def aufgaben(self) -> dict:
        """Die Schalter „Dieser Mac macht für KAI“ (gemerkt in `kai_aufgaben`, Vorgabe alle an)."""
        return kai_aufgaben(self.cfg)

    def umschalten_an(self) -> bool:
        """„Umschalten erlauben“ (gemerkt in `kai_modell_umschalten`, Vorgabe aus)."""
        return self.cfg.get("kai_modell_umschalten") is True

    def umschalten_setzen(self, an: bool) -> None:
        self.cfg["kai_modell_umschalten"] = bool(an); speichern(self.cfg)
        self.kai_melden()

    def kai_zusatz(self) -> dict:
        """Was jede Verbindung mit „hallo“ an KAI meldet: welche Aufgaben dieser Mac übernimmt. `sprechen` = Vorlesen oder Erklärvideos
        (für ein KAI, das die Zwecke nicht kennt), `stimme_an` = Antworten vorlesen; `modell`/`modelle` ergänzt der Ablauf."""
        a = self.aufgaben()
        return {"aufgaben": {**a, "sprechen": a["vorlesen"] or a["vertonen"]}, "stimme_an": a["vorlesen"], "umschalten": self.umschalten_an()}

    def kai_melden(self) -> None:
        """Nach dem Umschalten sofort an alle Verbindungen melden (nicht erst nach 30 s) — im Hintergrund."""
        for a in self.ablaeufe:
            threading.Thread(target=a.hallo_jetzt, name="hallo", daemon=True).start()

    def aufgabe_umschalten(self, key: str, an: bool) -> None:
        a = self.aufgaben(); a[key] = bool(an)
        a["sprechen"] = a["vorlesen"] or a["vertonen"]          # für ältere Fassungen der App, falls jemand zurückgeht
        self.cfg["kai_aufgaben"] = a; speichern(self.cfg)
        self.kai_melden()
        if key == "vorlesen":
            self.stimme_abgleichen()

    def alles_umschalten(self) -> None:
        """„Anhalten“ (Abläufe und Modell beenden, KAI erfährt es sofort) bzw. „Wieder starten“."""
        if self.laeuft() or self._start_wartet:
            self.anhalten()
        else:
            self.starten()

    # ---------- Aussehen und Sprechen ----------
    def aussehen_setzen(self, modus: str, speichern_: bool = True):
        if speichern_:
            self.cfg["aussehen"] = modus; speichern(self.cfg)
        aussehen_anwenden(QApplication.instance(), modus)
        self.reiter.symbole_auffrischen(modus); self.reiter.nav_hoehe()
        if hasattr(self.chat, "aussehen_auffrischen"):
            self.chat.aussehen_auffrischen()

    # ---------- Einstellungen → Modell ----------
    def liste_holen(self) -> None:
        """Modellliste aus dem öffentlichen Repository auffrischen (Hintergrund, höchstens einmal je Stunde; ohne Netz bleibt die alte)."""
        if os.environ.get("KAI_KI_OHNE_LISTE") or time.time() - self._liste_um < LISTE_ALLE_S:
            return
        self._liste_um = time.time()

        def los():
            if katalog.auffrischen(ORDNER):
                self.bote.liste_neu.emit()
        threading.Thread(target=los, name="modellliste", daemon=True).start()

    def ki_modell(self) -> str:
        return modelle.gewaehlt(self.cfg, "ki")[4:]

    def modell_benutzen(self, rolle: str, mid: str, alt: str) -> None:
        """Ein anderes Modell ist gewählt (wechsel.py hat es schon gespeichert) — jetzt damit arbeiten."""
        if rolle == "ki":
            self.ki_benutzen(mid[4:], alt[4:])
        elif rolle == "mikrofon":
            self.hoerer_holen().stoppen()
        else:
            self.stimme_abgleichen()

    def ki_benutzen(self, key: str, alt: str) -> None:
        """KI-Modell wechseln: laufende Aufträge rechnen mit dem bisherigen zu Ende, dann startet das neue (Engine.standard_setzen).
        Startet es nicht, arbeitet wieder das bisherige."""
        if self._start_wartet:                       # der Dienst wartete nur auf dieses Modell
            self._start_wartet = False
            QTimer.singleShot(0, self.starten); return
        eng = self.engine or self._chat_engine
        if hasattr(self, "heimnetzseite"):
            QTimer.singleShot(0, self.heimnetzseite.zeichnen)
        if eng is None:
            return

        def los():
            with self._umstell_sperre:
                if self.ki_modell() != key or eng not in (self.engine, self._chat_engine):
                    return                           # inzwischen etwas anderes gewählt oder angehalten
                if eng.bereit():
                    try:
                        eng.standard_setzen(key)
                        self.bote.umgestellt.emit(key, alt, "")
                    except Exception as e:  # noqa: BLE001
                        self.bote.umgestellt.emit(key, alt, str(e) or e.__class__.__name__)
                elif eng is self.engine:             # Dienst startet gerade (oder ist gescheitert): mit dem neuen Modell von vorn
                    self.bote.umgestellt.emit(key, alt, "neu")
                else:                                # Chat ohne Dienst, gerade nicht gestartet: das nächste Senden nimmt das neue
                    eng.modell_key = eng.standard_key = key
        threading.Thread(target=los, name="modellwechsel", daemon=True).start()

    def ki_umgestellt(self, key: str, alt: str, fehler: str) -> None:
        if fehler == "neu":
            self.anhalten(); self.starten()
        elif fehler:
            if self.engine or self._chat_engine:     # beim Beenden/Anhalten bricht der Start ab — das ist kein Fehler des Modells
                self.wechsel.gescheitert("ki", f"llm:{key}", f"llm:{alt}", f"Ließ sich nicht starten: {fehler}")
        self.kai_melden(); self.heimnetzseite.zeichnen()

    def geladen(self, mid: str, fehler: str) -> None:
        """Ein Modell ist geladen, abgebrochen oder gescheitert — benutzt wird es über wechsel.py."""
        name = modelle.name(mid)
        self.meldung(f"{name}: Laden abgebrochen" if fehler == ABGEBROCHEN else f"{name}: Laden fehlgeschlagen — {fehler}" if fehler
                     else f"{name} ist geladen und geprüft.")
        if self._start_wartet and fehler and not self.wechsel.laedt("ki"):
            self._start_wartet = False
            self.status_setzen("", "aus" if fehler == ABGEBROCHEN else "fehler")

    # ---------- KI-Modell für Chat und Heimnetz ----------
    def chat_engine(self) -> Engine:
        """Rechenprogramm für den Chat der App und das Heimnetz: das des KAI-Dienstes; läuft der nicht, ein eigenes mit demselben
        KI-Modell. Startet nicht selbst — das macht der Chat beim ersten Senden."""
        with self._chat_sperre:
            if self.engine:
                return self.engine
            if self._chat_engine is None:
                self._chat_engine = Engine(self.ki_modell(), melden=self.bote.meldung.emit, plaetze=parallel_plaetze(self.ram), port=PORT_CHAT,
                                           pid_datei=PID_CHAT)
            return self._chat_engine

    # ---------- Aktionen ----------
    def verbindungen_zustand(self) -> list[dict]:
        """Je Verbindung Adresse und Stand für Einstellungen → KAI (angehalten · startet · getrennt · fehler · sonst verbunden)."""
        raus = []
        for v in self.cfg["verbindungen"]:
            st = self.stati.get(bezeichnung(v["kai_url"]))
            raus.append({"kai_url": v["kai_url"], "stand": "angehalten" if not self.ablaeufe else st or "startet", "hinweis": STATUS_TEXT.get(st, "")})
        return raus

    def koppeln(self, adresse: str, code: str) -> str:
        """Mit einer (weiteren) KAI koppeln → Fehlersatz, leer = verbunden. Gleiche Adresse = neu gekoppelt (ersetzt)."""
        adresse, code = adresse_ordnen(adresse), code.strip().upper()
        try:
            with netzwache.freigabe("Koppeln mit KAI"):          # die neue Adresse ist erst danach als KAI eingetragen
                r = Kai(adresse).koppeln(code)
        except KaiFehler as e:
            return str(e)
        self.cfg["verbindungen"] = [v for v in self.cfg["verbindungen"] if v["kai_url"].rstrip("/") != adresse] + [{"kai_url": adresse, "token": r["token"], "name": r["name"]}]
        for k in ("kai_url", "token", "name"):     # alte Einzel-Felder nicht mehr pflegen
            self.cfg.pop(k, None)
        self._verbindungen_geaendert()
        self.starten()
        return ""

    def verbindung_trennen(self, url: str) -> None:
        self.cfg["verbindungen"] = [v for v in self.cfg["verbindungen"] if v["kai_url"] != url]
        self.cfg.pop("kai_url", None); self.cfg.pop("token", None)
        self._verbindungen_geaendert()
        if self.cfg["verbindungen"]:
            self.starten()

    def fern_verbinden(self) -> None:
        self.fern.verbindungen_setzen([Kai(v["kai_url"], v["token"]) for v in self.cfg["verbindungen"]])
        self.sicherung.verbindungen_setzen([Kai(v["kai_url"], v["token"]) for v in self.cfg["verbindungen"]])
        self.sicherungseite.zeichnen()

    def aufgaben_aus_kai(self, werte: dict) -> None:
        """In KAI geschaltet (Administration → KI → Geräte): dieselben Schalter wie „Dieser Mac macht für KAI“."""
        for key, an in werte.items():
            if key in self.aufgaben() and key != "sprechen":
                self.aufgabe_umschalten(key, bool(an))
        self.kaiseite.zeichnen(self.laeuft() or self._start_wartet)

    def im_hintergrund(self, tun, danach) -> None:
        """Langes außerhalb der Oberfläche; `danach(ergebnis, fehlersatz)` läuft wieder in ihr."""
        def lauf():
            try:
                erg, fehler = tun(), None
            except Exception as e:  # noqa: BLE001
                erg, fehler = None, str(e)[:300]
            self.bote.fertig.emit(lambda: danach(erg, fehler))
        threading.Thread(target=lauf, name="hintergrund", daemon=True).start()

    def _verbindungen_geaendert(self) -> None:
        speichern(self.cfg); netzwache.kai_adressen_setzen(self.cfg["verbindungen"]); self.fern_verbinden()
        self.anhalten(); self.training.auffrischen()
        self.chat.aussehen_auffrischen()            # Knopf „KI-Chat in KAI öffnen“ und Leertext des Chats
        self.stimme_abgleichen()

    def modell_verwenden(self, key):
        """Aus dem Reiter „Training“: angepasstes Modell (key) bzw. Grundmodell (None) benutzen und den Dienst starten."""
        mid = f"llm:{key}" if key and modelle.auf_dem_mac(f"llm:{key}") else f"llm:{modelle.VORGABE['ki']}"
        self.wechsel.nehmen("ki", mid)
        if self.cfg["verbindungen"] and not self.laeuft():
            self.starten()
        self.tray.showMessage(ausgabe.NAME, f"Modell gewählt: {modelle.name(mid)}", QSystemTrayIcon.Information, 3000)

    def laeuft(self) -> bool:
        return any(a.is_alive() for a in self.ablaeufe)

    def starten(self):
        if not self.cfg["verbindungen"]:
            return
        if self.laeuft():
            return
        key = self.ki_modell()
        mid = f"llm:{key}"
        if MODELLE.get(key, {}).get("hf") and not modelle.auf_dem_mac(mid):
            # nicht auf dem Mac: im Hintergrund laden (Einstellungen → Modell), danach startet der Dienst von selbst
            self._start_wartet = True
            if not self.wechsel.laedt("ki"):
                self.wechsel.nehmen("ki", mid)
            self.status_setzen("", "laedt")
            return
        if self._chat_engine:                        # das Modell nur einmal im Arbeitsspeicher
            self._chat_engine.stoppen(); self._chat_engine = None
        self.engine = Engine(key, melden=self.bote.meldung.emit)
        self.ablaeufe = []
        for v in self.cfg["verbindungen"]:
            q = bezeichnung(v["kai_url"])
            a = Arbeiter(Kai(v["kai_url"], v["token"]), self.engine, melden=lambda t, q=q: self.bote.meldung.emit(f"{q}: {t}"),
                         erledigt=self.bote.erledigt.emit, status=lambda st, q=q: self.bote.status.emit(q, st),
                         sprecher=self.sprecher_holen(), hoerer=self.hoerer_holen(), quelle=q, begonnen=self.bote.begonnen.emit,
                         zaehlen=self.protokoll.zaehlen, einstellung=self.kai_zusatz)
            self.ablaeufe.append(a); a.start()
        self.status_setzen("", "startet")

    def anhalten(self):
        # KAI sofort sagen, dass dieser Mac nichts mehr übernimmt (sonst erst nach 3 Minuten ohne Lebenszeichen)
        aus = {"aufgaben": {**{k: False for k, _n, _w in AUFGABEN}, "sprechen": False}, "stimme_an": self.aufgaben()["vorlesen"]}
        for a in self.ablaeufe:
            name = MODELLE.get(self.engine.modell_key, {}).get("name", "") if self.engine else ""

            def abmelden(k=a.kai, n=name):
                try:
                    k.hallo(n, "aus", zusatz=aus)
                except Exception:  # noqa: BLE001 — nur Höflichkeit; KAI merkt es spätestens am fehlenden Lebenszeichen
                    pass
            threading.Thread(target=abmelden, name="abmelden", daemon=True).start()
        for a in self.ablaeufe:
            a.stoppen()
        self.ablaeufe = []
        if self.engine:
            self.engine.stoppen(); self.engine = None
        self._start_wartet = False
        for k in list(self.protokoll.laufend):           # abgebrochene Aufträge nicht ewig als „läuft“ zeigen
            if not k.startswith("mac:"):
                self.protokoll.abgebrochen(k)
        self.stati = {}
        self.status_setzen("", "aus")

    def zeigen(self):
        self.show(); self.raise_(); self.activateWindow()

    def beenden(self):
        self.beim_beenden()
        QApplication.quit()

    def beim_beenden(self):
        """App beenden (Menü „Beenden“, Cmd+Q, Abmelden): Abläufe, Laden, Chat-Modell, Heimnetz und Stimme beenden."""
        self.fern.stoppen(); self.sicherung.stoppen(); self.anhalten(); self.lader.anhalten()
        if self._chat_engine:
            self._chat_engine.stoppen()
        self.heimnetz.stoppen()
        if getattr(self, "_sprecher", None):
            self._sprecher.stoppen()

    def closeEvent(self, ev):          # Fenster schließen = im Hintergrund weiterarbeiten
        ev.ignore(); self.hide()
        self.tray.showMessage(ausgabe.NAME, "Läuft im Hintergrund weiter (Symbol oben in der Menüleiste).", QSystemTrayIcon.Information, 3000)

    # ---------- Rückmeldungen ----------
    def meldung(self, text: str):
        if hasattr(self, "aktivitaet"):
            self.aktivitaet.meldung(text)

    def begonnen(self, e: dict):
        self.protokoll.begonnen(f"{e.get('quelle', '')}:{e.get('id')}", e.get("quelle", ""), e.get("art", "lesen"), e.get("text", ""),
                                e.get("modell"))
        self.aktivitaet.auffrischen()

    def erledigt(self, e: dict):
        """Erledigter Auftrag aus KAI → Aktivität (bleibt nach Neustart, mit Tokens hinein/heraus)."""
        self.protokoll.beendet(f"{e.get('quelle', '')}:{e.get('id')}", {**e, "von": e.get("quelle", "")})
        self.aktivitaet.auffrischen()

    def status_setzen(self, quelle: str, s: str):
        if quelle:
            self.stati[quelle] = s
        laeuft = self.laeuft()
        if not self.stati or not laeuft:
            text = STATUS_TEXT.get(s, s); farbe = STATUS_FARBE.get(s, "#b07a17")
        else:
            text = " · ".join(f"{q}: {STATUS_TEXT.get(x, x)}" for q, x in self.stati.items())
            werte = list(self.stati.values())
            farbe = next((STATUS_FARBE[x] for x in ("fehler", "getrennt") if x in werte), None) or \
                next((STATUS_FARBE.get(x, "#b07a17") for x in werte if x != "bereit"), STATUS_FARBE["bereit"])
        self.status_text = text
        self.tray.setIcon(punkt(farbe)); self.tray.setToolTip(f"{ausgabe.NAME} – {text}")
        self.reiter.stand_setzen(text, farbe)
        self.kaiseite.zeichnen(laeuft or self._start_wartet)


def main():
    from .baupruefung import code_ausfuehren
    if code_ausfuehren(sys.argv):
        return
    if "--update-pruefen" in sys.argv:             # Bau-Prüfung (Peter 19.12.): erreicht „Nach neuer Version suchen“ GitHub in der FERTIGEN App?
        from .aktualisieren import bau_pruefen
        print(bau_pruefen())
        return
    if "--tests" in sys.argv:                      # Bau-Prüfung (0.1.50): die Tests gegen die GEBAUTE App (fehlende Module, Dateien)
        from .baupruefung import tests
        sys.exit(tests(sys.argv[sys.argv.index("--tests") + 1:]))
    if "--ausgabe" in sys.argv:                    # Bau-Prüfung (0.1.49): welche Ausgabe steckt im Bündel, welche Ordner/Anschlüsse
        import json
        from . import einstellungen, engine, heimnetz
        print(json.dumps({"ausgabe": ausgabe.KEY, "name": ausgabe.NAME, "kennung": ausgabe.KENNUNG, "ordner": str(einstellungen.ORDNER),
                          "gemeinsam": str(einstellungen.GEMEINSAM), "ports": [engine.PORT, engine.PORT_CHAT, engine.PORT_LADEN,
                                                                               heimnetz.VORGABE["port"]],
                          "launchagent": autostart.KENNUNG, "training": ausgabe.TRAINING}, ensure_ascii=False))
        return
    dateigrenze_anheben()                          # 0.1.52: 256 offene Dateien (Vorgabe von macOS) sind zu wenig
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationDisplayName(ausgabe.NAME)
    f = Fenster(); f.show()
    app.aboutToQuit.connect(f.beim_beenden)    # Cmd+Q / Abmelden: Rechenprogramm, Heimnetz und Stimme mit beenden (liefen sonst weiter)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
