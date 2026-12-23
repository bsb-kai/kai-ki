"""„App aus der Ferne“ (0.1.52): KAI kann die App neu starten oder aktualisieren — Administration → KI → Geräte → Gerät.

Ein eigener Faden je Verbindung fragt alle 20 s `POST /api/ki-geraet/fern`, UNABHÄNGIG vom Arbeitsablauf: am 23.12. hing die App
(„Too many open files“), meldete sich aber weiter als bereit — genau dann muss ein Neustart ankommen.

- KAI nennt nur „neustart“ oder „update“. Woher und was geladen wird, steht fest in aktualisieren.py (offizielle Veröffentlichung dieser
  Ausgabe, Prüfsumme); eine Adresse oder Datei aus KAI wird nie benutzt.
- Ausgeführt wird erst, wenn KAI „angenommen“ bestätigt hat — so läuft ein Auftrag höchstens einmal, auch nach einem Neustart.
- Gilt für beide Ausgaben; jede aktualisiert nur sich selbst. Gibt es mehrere Verbindungen, werden vorher die Aufträge ALLER fertig.
- Ältere KAI ohne diesen Weg (404): alle 10 Minuten wieder fragen, sonst nichts."""
from __future__ import annotations

import threading
import time
import uuid

from . import __version__

START = uuid.uuid4().hex                 # Kennung dieses Programmstarts: KAI erkennt daran, dass die App neu gestartet ist
TAKT_S = 20
TAKT_ALT_S = 600
WARTEN_S = 300                           # so lange darf ein laufender Auftrag noch fertig werden


class Fern:
    """`ablaeufe()` → laufende Arbeiter, `beenden()` → App beenden (aus einem Faden gerufen), `melden(text)` → Aktivität."""

    def __init__(self, ablaeufe, beenden, melden=print, akt=None, app_pfad=None, kann: bool = True, warten_s: float = WARTEN_S):
        from . import aktualisieren, autostart
        self.ablaeufe, self.beenden, self.melden = ablaeufe, beenden, melden
        self.akt, self.app_pfad = akt or aktualisieren, app_pfad or autostart.app_pfad
        self.kann, self.warten_s = kann, warten_s
        self._einer = threading.Lock()   # Test und Produktion können gleichzeitig etwas wollen — es läuft immer nur eins
        self._halt = threading.Event()

    # ---------- Nachfragen ----------
    def verbindungen_setzen(self, kais: list) -> None:
        """Neue Liste der KAI-Verbindungen (nach Koppeln/Trennen): alte Fäden enden, neue beginnen."""
        self._halt.set()
        self._halt = threading.Event()
        for k in kais:
            threading.Thread(target=self._horchen, args=(k, self._halt), name="fern", daemon=True).start()

    def stoppen(self) -> None:
        self._halt.set()

    def _senden(self, kai, **mehr) -> dict:
        return kai._post("fern", {"start": START, "version": __version__, "kann": self.kann, **mehr}, timeout=20)

    def _horchen(self, kai, halt: threading.Event) -> None:
        while not halt.is_set():
            halt.wait(self.einmal(kai))

    def einmal(self, kai) -> float:
        """Einmal nachfragen und ggf. ausführen → Sekunden bis zur nächsten Nachfrage."""
        try:
            r = self._senden(kai)
        except Exception as e:  # noqa: BLE001 — nie den Faden verlieren
            return TAKT_ALT_S if "404" in str(e) or "nicht vorhanden" in str(e) else TAKT_S
        b = r.get("fern") if isinstance(r, dict) else None
        if b and self.kann and b.get("art") in ("neustart", "update") and self._einer.acquire(blocking=False):
            try:
                self.ausfuehren(kai, b)
            except Exception as e:  # noqa: BLE001
                self.melden(f"App aus der Ferne: {e}")
            finally:
                self._einer.release()
        return TAKT_S

    # ---------- Ausführen ----------
    def ausfuehren(self, kai, b: dict) -> bool:
        nr, update = b["nr"], b["art"] == "update"

        def schritt(name: str, text: str | None = None) -> None:
            try:
                self._senden(kai, nr=nr, schritt=name, **({"text": text} if text else {}))
            except Exception:  # noqa: BLE001 — Zwischenstände sind nur Anzeige; KAI erkennt den Erfolg an der neuen Start-Kennung
                pass
        try:
            self._senden(kai, nr=nr, schritt="angenommen")
        except Exception:  # noqa: BLE001 — nicht bestätigt (verfallen, schon ausgeführt, kein Netz): nichts tun
            return False
        self.melden("KAI: " + (f"Aktualisieren auf {b.get('version') or 'die neueste Fassung'}" if update else "App neu starten"))
        app = self.app_pfad()
        ablaeufe = list(self.ablaeufe())
        try:
            if update:
                self.akt.schreibrecht_pruefen(app)               # lieber gleich scheitern, bevor Aufträge warten müssen
            for a in ablaeufe:
                a.pause.set()
            ende = time.monotonic() + self.warten_s
            while any(a.taetig for a in ablaeufe) and time.monotonic() < ende:
                time.sleep(0.2)
            schritt("abgebrochen" if any(a.taetig for a in ablaeufe) else "auftrag_fertig")
            if update:
                info = self.akt.neueste()
                if not self.akt.neuer(info["version"]):
                    raise self.akt.UpdateFehler(f"Es gibt keine neuere Fassung als {__version__}.")
                neu = self.akt.laden(info)
                schritt("geladen")
                app = self.akt.ersetzen(neu, app)
            self.akt.neu_starten(app)
        except Exception as e:  # noqa: BLE001 — KAI sagen, warum; die App arbeitet weiter
            for a in ablaeufe:
                a.pause.clear()
            schritt("fehler", str(e)[:400]); self.melden(f"App aus der Ferne ging nicht: {e}")
            return False
        schritt("neustart")
        self.beenden()
        return True


def dateigrenze_anheben(ziel: int = 8192) -> int:
    """macOS gibt Programmen aus dem Finder nur 256 offene Dateien („Too many open files“, 23.12.) → anheben. → neue Grenze (0 = ging nicht)."""
    try:
        import resource
        weich, hart = resource.getrlimit(resource.RLIMIT_NOFILE)
        neu = ziel if hart == resource.RLIM_INFINITY else min(ziel, hart)
        if weich == resource.RLIM_INFINITY or weich >= neu:
            return weich
        resource.setrlimit(resource.RLIMIT_NOFILE, (neu, hart))
        return neu
    except (ImportError, OSError, ValueError):
        return 0
