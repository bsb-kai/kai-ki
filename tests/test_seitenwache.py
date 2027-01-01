"""Zeitgrenze je einzelner Seite (0.1.55): eine hängende Seite hält weder den Stapel noch die App auf, ein langer Stapel wird nie abgebrochen.
Das Rechenprogramm ist hier ein kleiner echter HTTP-Dienst, der mitten in der Antwort stehen bleibt — wie am 01.01.2027."""
import base64
import io
import json
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from kai_ki import arbeiter, engine, seitenwache
from test_pruefung import KaiAttrappe


class Dienst(ThreadingHTTPServer):
    """Ohne Abfrage des Rechnernamens: HTTPServer fragt beim Start socket.getfqdn() — auf den Prüf-Macs dauert das bis zu 35 s und zählte als
    Laufzeit der Seite (Bau 01.01.2027). Die App selbst benutzt HTTPServer nicht."""
    daemon_threads = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


puf = io.BytesIO(); Image.new("RGB", (60, 80), "white").save(puf, "PNG")
SEITE = {"data": base64.b64encode(puf.getvalue()).decode(), "mime": "image/png"}


class Kai(KaiAttrappe):
    def __init__(self):
        super().__init__(); self.zustaende = []

    def hallo(self, modell, zustand=None, *a, **k):
        self.zustaende.append(zustand)


class Modell:
    """Nachgebautes llama-server: je Anfrage ein Verhalten aus `plan` (Standard „gut“)."""
    def __init__(self):
        self.plan, self.anfragen, self.server = [], 0, None

    def an(self):
        ich = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"                                # wie llama-server: jedes Stück einzeln (chunked)

            def log_message(self, *a): pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                ich.anfragen += 1; self.close_connection = True
                was = ich.plan.pop(0) if ich.plan else "gut"
                self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
                roh = lambda d: (self.wfile.write(b"%x\r\n%s\r\n" % (len(d), d)), self.wfile.flush())  # noqa: E731
                stueck = lambda t: roh(f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n".encode())  # noqa: E731
                try:
                    stueck("{")
                    if was == "steht":
                        ich.tot.wait(20); return
                    if was == "endlos":
                        while not ich.tot.is_set():
                            stueck(" "); time.sleep(0.02)
                        return
                    if was == "langsam":
                        for _ in range(10):
                            stueck(" "); time.sleep(0.05)
                    stueck('"ok": 1}'); roh(b"data: [DONE]\n\n"); self.wfile.write(b"0\r\n\r\n")
                except OSError:
                    pass
        self.tot = threading.Event()
        self.server = Dienst(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.server.server_port

    def aus(self):
        if self.server:
            self.tot.set(); self.server.shutdown(); self.server.server_close(); self.server = None


class Eng(engine.Engine):
    def __init__(self, modell):
        super().__init__("qwen35-9b", melden=lambda *_: None, plaetze=2)
        self.m, self.starts, self.start_fehler = modell, 0, 0
        self.port = modell.an()

    def stoppen(self):
        self.m.aus()

    def starten(self, warten_s=0, fortschritt=None, versuche=1):
        self.starts += 1
        if self.start_fehler:
            self.start_fehler -= 1
            raise engine.EngineFehler("startet nicht")
        self.port = self.m.an()


@pytest.fixture
def auf(monkeypatch):
    monkeypatch.setattr(seitenwache, "STILLSTAND_S", 1.5); monkeypatch.setattr(seitenwache, "SEITE_S", 4); monkeypatch.setattr(seitenwache, "NACHLAUF_S", 1)   # Luft für langsame Prüf-Macs
    m = Modell(); eng, kai, texte = Eng(m), Kai(), []
    a = arbeiter.Arbeiter(kai, eng, melden=texte.append, sprecher=object(), hoerer=object())
    a.NEUER_VERSUCH_S = 0.05
    yield a, eng, kai, m, texte
    a.halt.set(); m.aus()


def auftrag(i, **k):
    return {"id": i, "art": "lesen", "seiten": [SEITE], "aufgabe": "lies", **k}


def test_modell_steht_seite_geht_zurueck_modell_startet_neu_naechste_seite_wird_gelesen(auf):
    a, eng, kai, m, _ = auf
    m.plan = ["steht"]
    t0 = time.time(); a.bearbeiten(auftrag(1)); assert time.time() - t0 < 15
    e = kai.ergebnisse[0]
    assert "kein Fortschritt" in e["fehler"] and "text" not in e
    assert e["haenger"] == {"art": "stillstand", "schritt": "modell", "sekunden": e["haenger"]["sekunden"], "neustart": True}
    assert eng.starts == 1 and kai.zustaende == ["laedt", "bereit"] and not eng._wechselt
    bis = time.time() + 5
    while eng._nutzer and time.time() < bis:                            # die hängende Anfrage endet mit dem alten Rechenprogramm
        time.sleep(0.02)
    assert eng._nutzer == 0
    a.bearbeiten(auftrag(2))
    assert json.loads(kai.ergebnisse[1]["text"]) == {"ok": 1} and len(kai.ergebnisse) == 2


def test_modell_schreibt_endlos_wird_beendet_ohne_neustart(auf):
    a, eng, kai, m, _ = auf
    m.plan = ["endlos"]
    a.bearbeiten(auftrag(1))
    assert kai.ergebnisse[0]["haenger"]["art"] == "zu_lang" and kai.ergebnisse[0]["haenger"]["neustart"] is False and eng.starts == 0
    a.bearbeiten(auftrag(2)); assert "text" in kai.ergebnisse[1]


def test_zehn_lieferscheine_am_stueck_dauern_laenger_als_die_grenze_und_gehen_alle_durch(auf):
    a, eng, kai, m, _ = auf
    m.plan = ["langsam"] * 10
    t0 = time.time()
    for i in range(10):
        a.bearbeiten(auftrag(i))
    assert time.time() - t0 > seitenwache.SEITE_S                   # der Stapel als Ganzes liegt weit über der Grenze einer Seite
    assert len(kai.ergebnisse) == 10 and all("text" in e for e in kai.ergebnisse) and eng.starts == 0


def test_haengende_seite_im_stapel_kostet_nur_sich_selbst(auf):
    a, eng, kai, m, _ = auf
    m.plan = ["gut"] * 4 + ["steht"] + ["gut"] * 5
    for i in range(10):
        a.bearbeiten(auftrag(i))
    assert [e["id"] for e in kai.ergebnisse if "haenger" in e and e["haenger"]] == [4] and sum("text" in e for e in kai.ergebnisse) == 9


def test_texterkennung_haengt_kein_neustart_des_modells(auf, monkeypatch):
    a, eng, kai, m, _ = auf
    los = threading.Event(); monkeypatch.setattr(arbeiter, "texterkennung", lambda png: los.wait(20) and "x")
    a.bearbeiten(auftrag(1, ocr=True))
    assert kai.ergebnisse[0]["haenger"]["schritt"] == "text" and "Texterkennung" in kai.ergebnisse[0]["fehler"] and eng.starts == 0
    los.set(); time.sleep(0.2)
    assert m.anfragen == 0 and len(kai.ergebnisse) == 1                 # der aufgegebene Faden rechnet nicht mehr weiter


def test_warten_auf_das_modell_zaehlt_nicht(auf):
    a, eng, kai, m, _ = auf
    eng._wechselt = True                                                # ein anderes Modell wird gerade geladen

    def frei():
        time.sleep(4.5)
        with eng._nutzung:
            eng._wechselt = False; eng._nutzung.notify_all()
    threading.Thread(target=frei).start()
    a.bearbeiten(auftrag(1))
    assert "text" in kai.ergebnisse[0]


def test_neustart_misslingt_dann_wird_nichts_abgeholt_bis_es_klappt(auf):
    a, eng, kai, m, _ = auf
    m.plan = ["steht"]; eng.start_fehler = 3; geholt = []
    a.bearbeiten(auftrag(1)); assert a.modell_steht.is_set() and kai.zustaende[-1] == "fehler"

    def holen(**k):
        geholt.append((eng.starts, k["arten"]))
        a.halt.set()
    kai.auftrag = holen; kai.adresse, kai.token = "http://127.0.0.1:1", "t"
    eng.starten_echt, eng.plaetze = eng.starten, 1
    erster = [True]

    def starten(**k):                                                   # der erste Start gehört zu run() selbst
        if erster[0]:
            erster[0] = False; return
        eng.starten_echt(**k)
    eng.starten = starten
    a.run()
    assert geholt and geholt[0][0] == 4 and not a.modell_steht.is_set() and "bereit" in kai.zustaende


def test_gewoehnliche_fehler_bleiben_wie_bisher(auf):
    a, eng, kai, *_ = auf
    a.bearbeiten({"id": 1, "seiten": [], "aufgabe": "lies"})
    assert kai.ergebnisse[0]["fehler"] == "Auftrag ohne Seite" and "haenger" not in kai.ergebnisse[0]


def test_grenzen_liegen_unter_der_freigabe_in_kai():
    assert 120 <= seitenwache.__dict__["STILLSTAND_S"] < seitenwache.SEITE_S <= 16 * 60
