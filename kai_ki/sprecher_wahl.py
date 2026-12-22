"""Sprechen mit EINER festen Stimme (Männerstimme, Qwen3-TTS) — für das Vorlesen von Antworten (Chat der App, Heimnetz, KI-Chat in KAI)
und für die Erklärvideos. Was ein Auftrag aus KAI an Sprecher/Stimme/Stimmprobe mitschickt, wird nicht benutzt und im Protokoll vermerkt.

Ab 0.1.50 (Seite Einstellungen → Modell) hat jeder Zweck sein eigenes Modell: „Stimme zum Vorlesen“ und „Stimme für Erklärvideos“
(`modelle.gewaehlt`). Alle bilden denselben Referenzsatz der Männerstimme nach — möglichst gleicher Klang. Ein anderes Modell gilt ab dem
nächsten Satz; das alte wird beendet, sobald es nichts mehr spricht.

Geladen wird ohne eigene Einstellung (bis 0.1.49: „Stimme geladen halten“):
- **Vorlesen an** (KAI → „Antworten vorlesen“ oder Heimnetz → „Antworten vorlesen“) und mindestens 24 GB Arbeitsspeicher: die
  Vorlesestimme wird beim Start im Hintergrund geladen, einmal stumm aufgewärmt und bleibt — Vorlesen kommt sofort.
- Unter 24 GB: geladen wird beim ersten Vorlesen, 15 Minuten nach dem letzten Satz ist der Speicher wieder frei.
- **Erklärvideos** laden ihr Modell immer bei Bedarf (dort wartet nur das Werkzeug), danach ebenso nach 15 Minuten frei — auf einem Mac
  mit höchstens 16 GB nach 5 Minuten, wenn ein anderes Modell vorliest (die Sätze eines Films kommen dicht hintereinander).

Es gibt EIN Exemplar für die ganze App (app.py `sprecher_holen`); alle Wege laufen über die Sperre des jeweiligen Sprechers
(QwenSprecher.lock) — je Modell nacheinander. `sprechen(…, messung={})` schreibt `laden_s` (gewartet aufs Laden) für die Aktivität."""
import threading
import time

from . import katalog, modelle
from .einstellungen import verbindungen
from .umgebung import SprecherFehler

FEST = {"sprecher": "qwen3", "eingebaut": "maennlich"}
STIMME_NAME = "Männerstimme · Qwen3-TTS"
FREIGABE_S = 15 * 60                     # so lange nach dem letzten Satz bleibt ein nicht gehaltenes Modell im Arbeitsspeicher
FREIGABE_KLEIN_S = 5 * 60                # Mac mit höchstens 16 GB, ein anderes Modell liest vor: Modell der Erklärvideos früher frei
HALTEN_AB_GB = 24                        # ab so viel Arbeitsspeicher bleibt die Vorlesestimme geladen
ZWECKE = ("vorlesen", "vertonen")
AUS_TEXT_KAI = "Die Stimme ist auf dem KI-Gerät ausgeschaltet."
KAI_AUFGABEN = ("lesen", "chat", "hoeren", "vorlesen", "vertonen")


def zweck_von(wert) -> str:
    """Zweck eines Sprechauftrags: 'vorlesen' (Antwort vorlesen) oder 'vertonen' (Hörprobe, Erklärvideos) — fehlt er, 'vertonen'."""
    return wert if wert in ZWECKE else "vertonen"


def kai_aufgaben(cfg: dict) -> dict:
    """Die Schalter unter Einstellungen → KAI → „Dieser Mac macht für KAI“ (gemerkt in `kai_aufgaben`, Vorgabe alle an). Bis 0.1.36 gab
    es EINEN Schalter „Vorlesen / Vertonen“ (`sprechen`): dessen Stand gilt für beide, bis einer der beiden einmal umgelegt ist."""
    a = cfg.get("kai_aufgaben") if isinstance(cfg.get("kai_aufgaben"), dict) else {}
    alt = a.get("sprechen", True) is not False
    return {k: (a.get(k, alt if k in ("vorlesen", "vertonen") else True) is not False) for k in KAI_AUFGABEN}


def vorlesen_an(cfg: dict) -> bool:
    """Liest dieser Mac überhaupt Antworten vor? Für KAI (mit mindestens einer Verbindung) oder im eingeschalteten Heimnetz."""
    h = cfg.get("heimnetz") if isinstance(cfg.get("heimnetz"), dict) else {}
    return (bool(verbindungen(cfg)) and kai_aufgaben(cfg)["vorlesen"]) or (bool(h.get("an")) and h.get("vorlesen", True) is not False)


def halten(cfg: dict, ram_gb: int | None) -> bool:
    """Vorlesestimme geladen halten: Vorlesen ist an UND der Mac hat genug Arbeitsspeicher."""
    return vorlesen_an(cfg) and (ram_gb or 0) >= HALTEN_AB_GB


def abweichung(modell=None, eingebaut=None, stimme: dict | None = None) -> str:
    """Was ein Sprechauftrag aus KAI anders vorgibt als die feste Stimme — Text fürs Protokoll, leer = nichts."""
    teile = []
    if modell and modell != FEST["sprecher"]:
        teile.append(f"Sprecher „{modell}“")
    if eingebaut and eingebaut != FEST["eingebaut"]:
        teile.append(f"Stimme „{eingebaut}“")
    if stimme and stimme.get("data"):
        teile.append("Stimmprobe")
    if not teile:
        return ""
    return " und ".join(teile) + f" aus dem Auftrag nicht benutzt — es spricht immer die feste Stimme ({STIMME_NAME})."


def _referenz_da() -> bool:
    """Ist die Männerstimme schon einmal erzeugt (Referenzsatz auf dem Mac)? Dann braucht es das Hilfsmodell nicht mehr."""
    from .sprecher_qwen import referenz_da
    return referenz_da(FEST["eingebaut"])


def fehlt(cfg: dict, zweck: str = "vertonen") -> list[str]:
    """Was zu diesem Zweck noch NICHT auf dem Mac liegt (geladen wird nur unter Einstellungen → Modell)."""
    ids = [modelle.sprech_modell(cfg, zweck)] + ([] if _referenz_da() else [modelle.ENTWURF])
    return [i for i in ids if not modelle.auf_dem_mac(i)]


def fehlt_text(cfg: dict, zweck: str) -> str:
    return f"{modelle.name(modelle.sprech_modell(cfg, zweck))} liegt nicht auf diesem Mac — in KAI KI unter Einstellungen → Modell laden."


class SprecherWahl:
    """Die feste Stimme der App: `sprechen(text, sprache, …, zweck)`, `abgleichen()` nach jeder Änderung und jede Minute,
    `vorladen_im_hintergrund()` beim Start, `stoppen()` beim Beenden. Je benutztem Modell ein QwenSprecher."""

    def __init__(self, cfg: dict, hoerer_holen=None, ram_gb: int | None = None, uhr=time.monotonic, melden=lambda t: None):
        self.cfg = cfg
        self.hoerer_holen = hoerer_holen
        self.ram = ram_gb
        self.uhr = uhr                           # in Prüfungen ersetzbar (Freigabe nach 15 Minuten)
        self.melden = melden                     # Meldung an die Aktivität (Laden, Freigabe, Fehler)
        self._sprecher: dict = {}                # Modell-ID → QwenSprecher
        self._sperre = threading.RLock()         # schützt die folgenden Stände
        self._vorlade_sperre = threading.Lock()  # Vorladen nacheinander
        self._aktiv: dict[str, int] = {}         # wie viele gerade sprechen (oder warten), je Modell
        self._laedt: set[str] = set()
        self._zuletzt: dict[str, float] = {}     # letzter Satz je Modell
        self._fehler, self._fehler_um = "", float("-inf")

    # ---------- Wer spricht ----------
    def modell_id(self, zweck: str) -> str:
        return modelle.sprech_modell(self.cfg, zweck)

    def sprecher(self, mid: str):
        with self._sperre:
            if mid not in self._sprecher:
                self._sprecher[mid] = self._bauen(katalog.SPRACH[mid]["repo"], katalog.SPRACH[mid]["name"])
            return self._sprecher[mid]

    def _bauen(self, repo: str, name: str):
        from .sprecher_qwen import QwenSprecher
        return QwenSprecher(self.hoerer_holen, modell=repo, name=name)

    @property
    def halten(self) -> bool:
        return halten(self.cfg, self.ram)

    def bereit(self) -> bool:
        """Ist die Stimme zum Vorlesen geladen?"""
        sp = self._sprecher.get(self.modell_id("vorlesen"))
        return sp is not None and sp.bereit()

    def frist_s(self, mid: str) -> int:
        klein = self.ram and self.ram <= 16 and mid != self.modell_id("vorlesen")
        return FREIGABE_KLEIN_S if klein else FREIGABE_S

    # ---------- Sprechen ----------
    def sprechen(self, text: str, sprache: str = "de", lebhaft=None, tempo=None, stimme: dict | None = None,
                 fortschritt=lambda t: None, modell=None, eingebaut=None, zweck: str = "vertonen", messung: dict | None = None) -> tuple[bytes, float]:
        """Text → WAV mit der festen Stimme und dem Modell dieses Zwecks; geladen wird bei Bedarf. lebhaft/tempo/modell/eingebaut/stimme
        (Vorgaben aus KAI) werden nicht benutzt. `messung` bekommt `laden_s`: so lange wurde gewartet, bis die Stimme bereit war."""
        zweck = zweck_von(zweck)
        hinweis = abweichung(modell, eingebaut, stimme)
        if hinweis:
            self._log(hinweis)
        if fehlt(self.cfg, zweck):
            raise SprecherFehler(fehlt_text(self.cfg, zweck))
        mid = self.modell_id(zweck); sp = self.sprecher(mid)
        with self._sperre:
            self._aktiv[mid] = self._aktiv.get(mid, 0) + 1
            neu = not sp.bereit()
            wartet = neu or mid in self._laedt         # lädt gerade (Vorladen): darauf warten zählt als Laden
            if neu:
                self._laedt.add(mid)
        try:
            if neu:
                fortschritt("Stimme wird geladen …")
            if wartet:
                beginn = time.monotonic()
                with sp.lock:                          # wartet auch auf ein laufendes Vorladen samt Aufwärmen
                    sp.starten(fortschritt)
                if messung is not None:
                    messung["laden_s"] = round(time.monotonic() - beginn, 1)
            wav = sp.sprechen(text, sprache, eingebaut=FEST["eingebaut"], fortschritt=fortschritt)
            self._fehler = ""
            return wav
        except Exception as e:
            self._fehler = str(e)
            raise
        finally:
            with self._sperre:
                self._aktiv[mid] -= 1; self._laedt.discard(mid); self._zuletzt[mid] = self.uhr()
            self.frei_geben()                          # inzwischen ein anderes Modell gewählt → das alte gleich frei

    # ---------- Laden und Freigeben ----------
    def vorladen(self, fortschritt=lambda t: None) -> bool:
        """Vorlesestimme laden, einmal erzeugen und stumm aufwärmen, damit das erste Vorlesen sofort kommt. Fehlt etwas: False."""
        with self._vorlade_sperre:                     # läuft schon eins: danach prüfen, ob das jetzt gültige Modell bereit ist
            if fehlt(self.cfg, "vorlesen"):
                return False
            mid = self.modell_id("vorlesen"); sp = self.sprecher(mid)
            if sp.bereit() and getattr(sp, "aufgewaermt", True):
                return True
            with self._sperre:
                self._laedt.add(mid)
            try:
                beginn = time.monotonic()
                with sp.lock:
                    sp.starten(fortschritt)
                    sp.eingebaute_stimme(FEST["eingebaut"], "de", fortschritt)
                    warm = getattr(sp, "aufwaermen", None)
                    warm_s = warm("de", FEST["eingebaut"], fortschritt) if warm else 0.0
                self._fehler = ""
                self.melden(f"Stimme zum Vorlesen geladen ({modelle.name(mid)}, {time.monotonic() - beginn:.0f} s, davon Aufwärmen "
                            f"{warm_s:.0f} s) — Vorlesen kommt jetzt sofort.")
                return True
            except Exception as e:  # noqa: BLE001 — steht in der Aktivität
                self._fehler, self._fehler_um = str(e), self.uhr()
                self.melden(f"Stimme ließ sich nicht laden: {e}")
                return False
            finally:
                with self._sperre:
                    self._laedt.discard(mid); self._zuletzt[mid] = self.uhr()

    def vorladen_im_hintergrund(self, fortschritt=lambda t: None) -> threading.Thread:
        t = threading.Thread(target=self.vorladen, args=(fortschritt,), name="stimme-laden", daemon=True)
        t.start()
        return t

    def abgleichen(self) -> None:
        """Nach jeder Änderung (Vorlesen umgeschaltet, anderes Modell) und jede Minute: laden, was gehalten werden soll, sonst freigeben."""
        self.frei_geben()
        # lädt gerade DIESES Modell: nichts tun. Lädt noch ein anderes (eben umgeschaltet), kommt dieses gleich danach dran.
        if self.halten and not self.bereit() and self.modell_id("vorlesen") not in self._laedt \
                and not (self._fehler and self.uhr() - self._fehler_um < 600):      # ging eben nicht: nicht jede Minute erneut
            self.vorladen_im_hintergrund()

    def frei_geben(self) -> bool:
        """Modelle beenden, die niemand mehr braucht: ein abgelöstes sofort, ein nicht gehaltenes 15 Minuten
        nach dem letzten Satz. Nie, während gesprochen oder geladen wird. → True, wenn etwas frei wurde."""
        vor, ver = self.modell_id("vorlesen"), self.modell_id("vertonen")
        frei = False
        for mid, sp in list(self._sprecher.items()):
            if not sp.bereit() or (mid == vor and self.halten):
                continue
            with self._sperre:
                if self._aktiv.get(mid) or mid in self._laedt:
                    continue
                gebraucht = mid == ver or mid == vor        # auch der Chat der App liest vor
                if gebraucht and self.uhr() - self._zuletzt.get(mid, float("-inf")) < self.frist_s(mid):
                    continue
            if self._stoppen_wenn_frei(sp):
                frei = True
                self.melden(f"Stimme ({modelle.name(mid)}) freigegeben — Arbeitsspeicher frei.")
        return frei

    @staticmethod
    def _stoppen_wenn_frei(q) -> bool:
        if not q.lock.acquire(blocking=False):                 # spricht gerade (anderer Weg) → später
            return False
        try:
            q.stoppen()
        finally:
            q.lock.release()
        return True

    def fehler(self) -> str:
        return self._fehler

    def ablauf_endet(self) -> None:
        """Ein Ablauf (KAI-Verbindung) hält an: die Stimme gehört der App, nicht dem Ablauf — sie bleibt."""

    def im_speicher(self) -> list[tuple[str, str, object]]:
        """Laufende Sprecher für die Aktivität: (Name, Rolle, Prozess)."""
        vor, ver = self.modell_id("vorlesen"), self.modell_id("vertonen")
        return [(modelle.name(mid), " / ".join(t for t, ja in (("Vorlesen", mid == vor), ("Erklärvideos", mid == ver)) if ja) or "Stimme",
                 getattr(sp, "proc", None)) for mid, sp in self._sprecher.items()]

    def stoppen(self) -> None:
        """App beenden: Sprecher beenden."""
        for q in list(self._sprecher.values()):
            q.stoppen()

    def _log(self, text: str) -> None:
        try:
            from .sprecher_qwen import LOG
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
        except OSError:
            pass


__all__ = ["SprecherWahl", "SprecherFehler", "STIMME_NAME", "FEST", "AUS_TEXT_KAI", "abweichung", "fehlt", "kai_aufgaben", "vorlesen_an",
           "halten", "KAI_AUFGABEN", "zweck_von"]
