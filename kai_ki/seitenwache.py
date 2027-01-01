"""Zeitgrenze je EINZELNER Seite beim Lesen (0.1.55, 2027-01-01). Anlass: am 01.01.2027 stand die App von 09:35 bis 10:12 an einer
Rechnungsseite still, bis sie aus der Ferne neu gestartet wurde — dieselbe Seite war danach in 20 Sekunden gelesen.

KAI schickt jede Seite als eigenen Auftrag. Die Grenze gilt deshalb immer nur für EINE Seite, nie für den ganzen Stapel: eine PDF mit
zehn Lieferscheinen darf so lange dauern, wie ihre Seiten zusammen brauchen.

Zwei Grenzen:
  · STILLSTAND_S ohne jedes Lebenszeichen (kein gelesenes, kein geschriebenes Token, Schritt nicht fertig) → Seite aufgeben; steht das
    Modell, startet die App das Rechenprogramm neu (arbeiter.py).
  · SEITE_S insgesamt, auch wenn das Modell noch schreibt (es verrennt sich) → Seite aufgeben, das Modell läuft weiter.
Beide liegen unter den 20 Minuten, nach denen KAI einen Auftrag von sich aus wieder freigibt. Wartezeit (anderes Modell wird geladen,
eine andere Frage rechnet noch) zählt nicht mit.

Gerechnet wird in einem eigenen Faden: eine hängende Texterkennung oder PDF lässt sich in Python nicht beenden, der Faden bleibt dann
ohne Wirkung zurück und der Ablauf macht mit der nächsten Seite weiter."""
import threading
import time

STILLSTAND_S = 5 * 60
SEITE_S = 15 * 60
NACHLAUF_S = 10          # so lange darf das Modell nach „aufhören“ noch brauchen, bevor es als stehengeblieben gilt
SCHRITTE = {"bild": "Seite vorbereiten", "text": "Texterkennung", "modell": "Modell rechnet", "wartet": "wartet"}


class SeiteAbgebrochen(Exception):
    """Im rechnenden Faden: die Seite ist aufgegeben, nicht weiterrechnen."""


class SeiteHaengt(Exception):
    def __init__(self, art: str, schritt: str, sekunden: float):
        self.art, self.schritt, self.sekunden = art, schritt, round(sekunden)
        # Steht das Modell selbst? Dann hilft nur ein Neustart des Rechenprogramms.
        self.modell_steht = schritt == "modell" and art == "stillstand"
        m = max(1, round(sekunden / 60))
        zeit = f"{m} Minute{'n' if m > 1 else ''}"
        was = f"{zeit} lang kein Fortschritt" if art == "stillstand" else f"nach {zeit} noch nicht fertig"
        super().__init__(f"Seite abgebrochen: {was} (Schritt: {SCHRITTE.get(schritt, schritt)}).")

    def fuer_kai(self) -> dict:
        return {"art": self.art, "schritt": self.schritt, "sekunden": self.sekunden, "neustart": self.modell_steht}


class Seitenwache:
    """`ausfuehren(f)` ruft f(wache) in einem eigenen Faden und gibt das Ergebnis zurück — oder wirft SeiteHaengt."""

    def __init__(self, stillstand_s: float | None = None, seite_s: float | None = None, nachlauf_s: float | None = None):
        self.stillstand_s = STILLSTAND_S if stillstand_s is None else stillstand_s
        self.seite_s = SEITE_S if seite_s is None else seite_s
        self.nachlauf_s = NACHLAUF_S if nachlauf_s is None else nachlauf_s
        self._sperre = threading.Lock()
        self._aus = False
        self._schritt, self._lebt, self._beginn, self._gewartet = "bild", time.monotonic(), time.monotonic(), 0.0
        self._wartet_seit: float | None = None

    def schritt(self, name: str) -> None:
        """Neuer Schritt; „wartet“ hält beide Uhren an."""
        self.lebt()
        with self._sperre:
            jetzt = time.monotonic()
            if self._wartet_seit is not None:
                self._gewartet += jetzt - self._wartet_seit
            self._wartet_seit = jetzt if name == "wartet" else None
            self._schritt, self._lebt = name, jetzt

    def lebt(self) -> None:
        """Lebenszeichen des rechnenden Fadens. Ist die Seite schon aufgegeben, endet er hier."""
        with self._sperre:
            if self._aus:
                raise SeiteAbgebrochen()
            self._lebt = time.monotonic()

    def _pruefen(self) -> SeiteHaengt | None:
        with self._sperre:
            if self._wartet_seit is not None:
                return None
            jetzt = time.monotonic()
            still, gesamt = jetzt - self._lebt, jetzt - self._beginn - self._gewartet
            if still >= self.stillstand_s:
                h = SeiteHaengt("stillstand", self._schritt, still)
            elif gesamt >= self.seite_s:
                h = SeiteHaengt("zu_lang", self._schritt, gesamt)
            else:
                return None
            self._aus = True
            return h

    def ausfuehren(self, f):
        ergebnis, fertig = {}, threading.Event()

        def rechnen():
            try:
                ergebnis["wert"] = f(self)
            except BaseException as e:  # noqa: BLE001 — geht an den Ablauf
                ergebnis["fehler"] = e
            finally:
                fertig.set()
        threading.Thread(target=rechnen, name="seite-lesen", daemon=True).start()
        takt = min(1.0, max(0.01, min(self.stillstand_s, self.seite_s) / 20))
        while not fertig.wait(takt):
            h = self._pruefen()
            if h is None:
                continue
            # Das Modell hört beim nächsten Token auf. Tut es das nicht, steht es — dann wie ein Stillstand behandeln.
            if not fertig.wait(self.nachlauf_s) and h.schritt == "modell":
                h.modell_steht = True
            elif fertig.is_set() and "wert" in ergebnis:
                break                               # im letzten Augenblick doch fertig geworden
            raise h
        if "fehler" in ergebnis:
            raise ergebnis["fehler"]
        return ergebnis["wert"]
