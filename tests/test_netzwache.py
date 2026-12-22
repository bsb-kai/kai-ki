"""Verbindungen nach außen (0.1.46, Peter 2026-12-14): der Netz-Haken protokolliert jede ausgehende Verbindung und verhindert nie eine;
Einstufung erlaubt/unerwartet; Offline-Schalter für alles, was Modelle startet — außer dem ausdrücklichen Laden; Zusammenfassung fürs
Lebenszeichen an KAI. Ohne Mac prüfbar (echte Sockets nur auf 127.0.0.1 bzw. zu nicht erreichbaren Adressen)."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest

from kai_ki import einstellungen, netzhaken, netzwache


@pytest.fixture()
def ordner(tmp_path, monkeypatch):
    monkeypatch.setattr(einstellungen, "ORDNER", tmp_path)
    h = netzhaken.laden()
    h.deinstallieren()
    with h._sperre:
        h._zaehler.clear()
    h._kai.update(hosts=frozenset(), mtime=None, geprueft=0.0, fest=frozenset())
    yield tmp_path
    h.deinstallieren()
    h.konfigurieren("", "", "App", "")
    with h._sperre:
        h._zaehler.clear()


def _zeilen(p):
    return [json.loads(z) for z in p.read_text("utf-8").splitlines() if z.strip()] if p.exists() else []


# ---------- Einstufung ----------
def test_einstufung():
    h = netzhaken.laden()
    kai = frozenset({"kai.beispiel.de"})
    assert h.einstufen("kai.beispiel.de", "1.1.1.1", None, kai) == (True, "KAI", False)
    assert h.einstufen("huggingface.co", "3.163.1.1", None, kai) == (False, "", False)
    assert h.einstufen("huggingface.co", "3.163.1.1", "Laden (Modelle)", kai) == (True, "Laden (Modelle)", False)
    assert h.einstufen("192.168.1.20", "192.168.1.20", None, kai) == (True, "lokales Netz", False)
    assert h.einstufen("10.1.2.18", "10.1.2.18", None, kai)[1] == "lokales Netz"
    assert h.einstufen("fe80::1", "fe80::1%en0", None, kai)[1] == "lokales Netz"
    # Loopback (eigener llama-server) und unbestimmt werden nicht protokolliert
    assert h.einstufen("127.0.0.1", "127.0.0.1", None, kai)[2] is True
    assert h.einstufen("::1", "::1", None, kai)[2] is True
    assert h.einstufen("localhost", "", None, kai)[2] is True
    assert h.einstufen("::ffff:127.0.0.1", "::ffff:127.0.0.1", None, kai)[2] is True
    # KAI-Name zählt vor „lokales Netz“; eine öffentliche IP ohne Namen ist nicht KAI
    assert h.einstufen("1.1.1.1", "1.1.1.1", None, kai) == (False, "", False)


def test_kai_hosts_aus_verbindungen():
    v = [{"kai_url": "https://kai.beispiel.de", "token": "x"}, {"kai_url": "https://kai.beispiel.de/test", "token": "y"},
         {"kai_url": "https://Dev.Beispiel.de:8443/", "token": "z"}]
    assert netzwache.kai_hosts(v) == ["kai.beispiel.de", "dev.beispiel.de"]


# ---------- Haken: zählt, schreibt, verhindert nie ----------
def test_haken_protokolliert_und_stuft_ein(ordner):
    netzwache.kai_adressen_setzen([{"kai_url": "https://kai.beispiel.de/test", "token": "t"}])
    h = netzwache.haken()
    h.konfigurieren(str(netzwache.protokoll_datei()), str(netzwache.erlaubt_datei()), "App", "")
    h._kai["geprueft"] = 0.0
    h._namen["1.1.1.1"] = "kai.beispiel.de"
    for _ in range(3):
        h.merken(("1.1.1.1", 443), socket.AF_INET, socket.SOCK_STREAM)
    h.merken(("3.163.1.1", 443), socket.AF_INET, socket.SOCK_STREAM)
    with netzwache.freigabe("Laden (Modelle)", "Lader"):
        h.merken(("huggingface.co", 443), socket.AF_INET, socket.SOCK_STREAM)
    h.merken(("127.0.0.1", 8081), socket.AF_INET, socket.SOCK_STREAM)          # llama-server: nicht
    h.merken(("8.8.8.8", 53), socket.AF_INET, socket.SOCK_DGRAM)             # UDP: nicht
    h.merken("/tmp/sock", socket.AF_UNIX, socket.SOCK_STREAM)                # Unix-Socket: nicht
    h.schreiben()
    z = {(d["ziel"], d["port"]): d for d in _zeilen(netzwache.protokoll_datei())}
    assert set(z) == {("kai.beispiel.de", 443), ("3.163.1.1", 443), ("huggingface.co", 443)}
    assert z[("kai.beispiel.de", 443)]["anzahl"] == 3 and z[("kai.beispiel.de", 443)]["erlaubt"] and z[("kai.beispiel.de", 443)]["grund"] == "KAI"
    assert z[("kai.beispiel.de", 443)]["ip"] == "1.1.1.1" and z[("kai.beispiel.de", 443)]["teil"] == "App"
    assert z[("3.163.1.1", 443)]["erlaubt"] is False
    assert z[("huggingface.co", 443)]["erlaubt"] and z[("huggingface.co", 443)]["teil"] == "Lader"
    # Freigabe gilt nur im eigenen Faden
    with netzwache.freigabe("Laden (Modelle)"):
        t = threading.Thread(target=lambda: h.merken(("huggingface.co", 443), socket.AF_INET, socket.SOCK_STREAM)); t.start(); t.join()
    h.schreiben()
    letzte = _zeilen(netzwache.protokoll_datei())[-1]
    assert letzte["ziel"] == "huggingface.co" and letzte["erlaubt"] is False


def test_haken_verhindert_nie_eine_verbindung(ordner, monkeypatch):
    h = netzwache.haken()
    h.konfigurieren(str(netzwache.protokoll_datei()), "", "App", "")
    h.installieren()
    # Fehler im Haken selbst: Verbindung geht trotzdem
    monkeypatch.setattr(h, "einstufen", lambda *a, **k: 1 / 0)
    server = socket.socket(); server.bind(("127.0.0.1", 0)); server.listen(1)
    port = server.getsockname()[1]
    c = socket.create_connection(("127.0.0.1", port), timeout=5)
    c.close(); server.close()
    # nicht erreichbares Ziel: derselbe Fehler wie ohne Haken (nichts verschluckt, nichts verzögert)
    s = socket.socket(); s.settimeout(0.2)
    start = time.time()
    with pytest.raises(OSError):
        s.connect(("127.0.0.1", 1))
    assert time.time() - start < 2
    s.close()
    assert socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect_ex(("127.0.0.1", 1)) != 0


def test_haken_merkt_namen_aus_getaddrinfo(ordner):
    h = netzwache.haken()
    h.konfigurieren(str(netzwache.protokoll_datei()), "", "App", "")
    h.installieren()
    socket.getaddrinfo("localhost", 80)
    assert any(v == "localhost" for v in h._namen.values())


def test_rotation_und_aufraeumen(ordner, monkeypatch):
    h = netzwache.haken()
    p = netzwache.protokoll_datei(); p.parent.mkdir(parents=True)
    p.write_text("x" * (h.MAX_BYTES + 10))
    h.konfigurieren(str(p), "", "App", "")
    h.merken(("3.163.1.1", 443), socket.AF_INET, socket.SOCK_STREAM); h.schreiben()
    assert p.with_name(p.name + ".1").stat().st_size > h.MAX_BYTES and len(_zeilen(p)) == 1
    # Aufräumen: älter als 30 Tage fällt weg
    alt = time.time() - 40 * 86400
    p.with_name(p.name + ".1").write_text(json.dumps({"ziel": "alt.de", "port": 443, "zuletzt": alt, "erst": alt, "erlaubt": False}) + "\n")
    assert netzwache.aufraeumen() == 1
    assert _zeilen(p.with_name(p.name + ".1")) == [] and len(_zeilen(p)) == 1


# ---------- Hilfsprozess: sitecustomize über PYTHONPATH ----------
@pytest.mark.skipif(getattr(sys, "frozen", False), reason="braucht ein eigenes Python, nicht die gebaute App")
def test_hilfsprozess_protokolliert_ueber_sitecustomize(ordner):
    netzwache.kai_adressen_setzen([{"kai_url": "https://kai.beispiel.de", "token": "t"}])
    env = netzwache.kind_env(teil="Sprecher (Test)")
    code = ("import socket\ns=socket.socket(); s.settimeout(0.2)\n"
            "try:\n    s.connect(('192.0.2.7', 9))\nexcept OSError:\n    pass\n"
            "s=socket.socket(); s.settimeout(0.2)\n"
            "try:\n    s.connect(('100.64.0.9', 9))\nexcept OSError:\n    pass\n")
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    z = {d["ziel"]: d for d in _zeilen(netzwache.protokoll_datei())}
    assert z["100.64.0.9"]["teil"] == "Sprecher (Test)" and z["100.64.0.9"]["erlaubt"] is False
    assert z["192.0.2.7"]["grund"] == "lokales Netz"           # Dokumentationsnetz gilt in Python als privat
    # mit Freigabe (Laden): erlaubt mit Grund
    env = netzwache.kind_env(teil="Lader", freigabe="Laden (Modelle)", offline=False)
    subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    letzte = [d for d in _zeilen(netzwache.protokoll_datei()) if d["ziel"] == "100.64.0.9"][-1]
    assert letzte["erlaubt"] is True and letzte["grund"] == "Laden (Modelle)" and letzte["teil"] == "Lader"


# ---------- Offline-Schalter ----------
def test_offline_schalter(ordner, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    e = netzwache.kind_env({"PATH": "/usr/bin", "PYTHONPATH": "/x"}, teil="Hörer")
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        assert e[k] == "1"
    assert e["PYTHONPATH"].split(os.pathsep)[0] == str(netzwache.haken_ordner()) and e["PYTHONPATH"].endswith("/x")
    assert (netzwache.haken_ordner() / "sitecustomize.py").read_text("utf-8") == netzhaken.QUELLE
    assert e["KAI_KI_TEIL"] == "Hörer" and "KAI_KI_FREIGABE" not in e
    # ausdrückliches Laden: mit Netz
    e = netzwache.kind_env({**netzwache.OFFLINE, "PATH": "/usr/bin"}, teil="Lader", freigabe="Laden (Modelle)", offline=False)
    assert not any(k in e for k in netzwache.OFFLINE) and e["KAI_KI_FREIGABE"] == "Laden (Modelle)"


def test_hoerer_und_sprecher_starten_ohne_netz(ordner, monkeypatch):
    """Hörer und Sprecher geben dem Dienst immer die Offline-Schalter mit — kein Rückfall „mit Netz“ (0.1.46)."""
    from kai_ki import hoerer, sprecher_qwen
    gestartet = []

    class Proc:
        def __init__(self, befehl, **kw):
            gestartet.append(kw["env"]); self.stdout = None
        def poll(self):
            return 1

    monkeypatch.setattr(hoerer.subprocess, "Popen", Proc)
    monkeypatch.setattr(hoerer, "einrichten", lambda *a, **k: None)
    monkeypatch.setattr(hoerer, "gewichte_pruefen", lambda *a, **k: None)
    monkeypatch.setattr(hoerer, "HOERER", ordner / "hoerer"); (ordner / "hoerer").mkdir()
    monkeypatch.setattr(hoerer, "LOG", ordner / "hoerer" / "hoerer.log")
    monkeypatch.setattr(hoerer, "antwort_lesen", lambda s: {"bereit": True})
    monkeypatch.setattr(hoerer, "modell_da", lambda repo: False)
    with pytest.raises(hoerer.HoererFehler, match="Einstellungen → Modell"):
        hoerer.Hoerer().starten()
    assert gestartet == []                               # fehlt Whisper, startet nichts (und lädt nichts still)
    monkeypatch.setattr(hoerer, "modell_da", lambda repo: True)
    hoerer.Hoerer().starten()
    assert gestartet[-1]["HF_HUB_OFFLINE"] == "1" and gestartet[-1]["TRANSFORMERS_OFFLINE"] == "1" and gestartet[-1]["KAI_KI_TEIL"] == "Hörer"

    monkeypatch.setattr(sprecher_qwen.subprocess, "Popen", Proc)
    monkeypatch.setattr(sprecher_qwen, "einrichten", lambda *a, **k: None)
    monkeypatch.setattr(sprecher_qwen, "gewichte_pruefen", lambda *a, **k: None)
    monkeypatch.setattr(sprecher_qwen, "QWEN", ordner / "q"); (ordner / "q").mkdir()
    monkeypatch.setattr(sprecher_qwen, "LOG", ordner / "q" / "s.log")
    monkeypatch.setattr(sprecher_qwen, "antwort_lesen", lambda s: {"bereit": False, "fehler": "fehlt"})
    vorher = len(gestartet)
    with pytest.raises(sprecher_qwen.SprecherFehler):
        sprecher_qwen.QwenSprecher().starten()
    neu = gestartet[vorher:]
    assert len(neu) == 1 and neu[0]["HF_HUB_OFFLINE"] == "1"        # genau ein Versuch, ohne Netz


def test_laden_unter_modelle_mit_netz(ordner, monkeypatch):
    from kai_ki import modelle
    gesehen = {}

    class Proc:
        returncode = 0
        def __init__(self, befehl, env=None, **kw):
            gesehen.update(env)
        def poll(self):
            return 0
    monkeypatch.setattr(modelle.subprocess, "Popen", Proc)
    import threading as th
    modelle._snapshot(ordner / "py", ordner / "hf", "a/b", lambda *a: None, 1.0, th.Event(), ordner / "laden.log")
    assert "HF_HUB_OFFLINE" not in gesehen and gesehen["KAI_KI_FREIGABE"] == "Laden (Modelle)" and gesehen["KAI_KI_TEIL"] == "Lader"


# ---------- Zusammenfassung fürs Lebenszeichen ----------
def test_zusammenfassung(ordner):
    p = netzwache.protokoll_datei(); p.parent.mkdir(parents=True)
    jetzt = time.time()
    zeilen = [{"ziel": "kai.beispiel.de", "port": 443, "teil": "App", "erlaubt": True, "grund": "KAI", "anzahl": 10, "erst": jetzt - 100, "zuletzt": jetzt - 50},
              {"ziel": "kai.beispiel.de", "port": 443, "teil": "App", "erlaubt": True, "grund": "KAI", "anzahl": 5, "erst": jetzt - 40, "zuletzt": jetzt - 10},
              {"ziel": "huggingface.co", "port": 443, "teil": "Sprecher", "erlaubt": False, "grund": "", "anzahl": 2, "erst": jetzt - 300, "zuletzt": jetzt - 200},
              {"ziel": "alt.de", "port": 443, "teil": "App", "erlaubt": False, "grund": "", "anzahl": 1, "erst": jetzt - 9 * 86400, "zuletzt": jetzt - 8 * 86400}]
    zeilen += [{"ziel": f"z{i}.de", "port": 443, "teil": "Lader", "erlaubt": True, "grund": "Laden (Modelle)", "anzahl": 1, "erst": jetzt - i,
                "zuletzt": jetzt - i} for i in range(60)]
    p.write_text("".join(json.dumps(z) + "\n" for z in zeilen) + "kaputt\n")
    z = netzwache.zusammenfassung(jetzt=jetzt)
    assert z["unerwartet"] == 1 and z["tage"] == 7 and len(z["ziele"]) == 50 and z["gekuerzt"] is True
    assert z["ziele"][0] == {"ziel": "huggingface.co", "port": 443, "teil": "Sprecher", "anzahl": 2, "erlaubt": False, "grund": "",
                             "zuletzt": z["ziele"][0]["zuletzt"]}
    kai = next(e for e in netzwache.eintraege(jetzt=jetzt) if e["ziel"] == "kai.beispiel.de")
    assert kai["anzahl"] == 15                                         # beide Zeilen zusammengefasst
    assert all(e["ziel"] != "alt.de" for e in z["ziele"])             # älter als 7 Tage
    assert len(json.dumps(z)) < 12000


def test_zusammenfassung_leer_heisst_nur_kai(ordner):
    z = netzwache.zusammenfassung()
    assert z["unerwartet"] == 0 and z["ziele"] == []


def test_arbeiter_meldet_verbindungen_im_lebenszeichen(ordner, monkeypatch):
    from kai_ki import arbeiter
    monkeypatch.setattr(netzwache, "zusammenfassung_zwischengespeichert", lambda: {"seit": "x", "unerwartet": 0, "ziele": []})
    a = arbeiter.Arbeiter.__new__(arbeiter.Arbeiter)
    a.einstellung = lambda: {"aufgaben": {}}; a.engine = None
    assert a.zusatz()["verbindungen"]["unerwartet"] == 0
    monkeypatch.setattr(netzwache, "zusammenfassung_zwischengespeichert", lambda: None)
    assert "verbindungen" not in a.zusatz()


def test_netz_zeilen_fuer_aktivitaet():
    pytest.importorskip("PySide6")
    from kai_ki import aktivitaetfenster as af
    e = [{"ziel": "huggingface.co", "ip": "3.163.1.1", "port": 443, "teil": "Sprecher", "erlaubt": False, "grund": "", "anzahl": 1200,
          "zuletzt": time.time()},
         {"ziel": "kai.beispiel.de", "ip": "kai.beispiel.de", "port": 443, "teil": "App", "erlaubt": True, "grund": "KAI", "anzahl": 3, "zuletzt": time.time()}]
    z = af.netz_zeilen(e)
    assert z[0][1] == "huggingface.co (3.163.1.1)" and z[0][5] == "UNERWARTET" and z[0][4] == "1.200"
    assert z[1][1] == "kai.beispiel.de" and z[1][5] == "erlaubt – KAI"
    assert "1 unerwartet" in af.netz_kopf(e)
    assert "nur KAI" in af.netz_kopf(e[1:]) and "keine Verbindung" in af.netz_kopf([])


def test_kai_gilt_sofort_nach_dem_start(ordner):
    """0.1.47 (Mac mini 15.12., 05:23): die erste Verbindung zu KAI nach dem Start stand als „unerwartet“ da. Die gekoppelten
    KAI-Rechner gelten jetzt sofort — auch wenn die Datei noch fehlt bzw. ein leerer Stand zwischengespeichert war."""
    h = netzhaken.laden()
    h.konfigurieren(str(ordner / "p.jsonl"), str(ordner / "fehlt.json"), "App", "")
    assert h.einstufen("kai.beispiel.de", "1.1.1.1")[0] is False          # ohne Angabe: unbekannt
    netzwache.kai_adressen_setzen([{"kai_url": "https://kai.beispiel.de/test", "token": "x"}])
    assert h.einstufen("kai.beispiel.de", "1.1.1.1")[:2] == (True, "KAI")  # sofort, ohne 10 s Wartezeit
    h.konfigurieren(str(ordner / "p.jsonl"), str(ordner / "fehlt.json"), "App", "", kai_hosts=["kai.beispiel.de"])
    assert h.einstufen("KAI.BEISPIEL.DE", None)[:2] == (True, "KAI")
