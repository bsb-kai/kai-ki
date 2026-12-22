"""Zwei Ausgaben aus EINER Codebasis (0.1.49): „KAI KI“ (Firmen-App) und „KAI KI Partner“ laufen auf demselben Mac gleichzeitig —
getrennte Ordner, Kennungen, LaunchAgents und Anschlüsse; gemeinsam nur die Modelle (nie zwei Kopien, Laden unter der Sperrdatei).

Die Ausgabe steht beim Import fest (ausgabe.py) — deshalb laufen die Prüfungen je Ausgabe in einem eigenen Python-Prozess."""
import json
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parents[1]
GEBAUT = bool(getattr(sys, "frozen", False))      # Bau-Prüfung `<App> --tests`


def umgebung(tmp_path: Path, ausgabe: str | None, **extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("KAI_KI_")}
    env.update(HOME=str(tmp_path / "heim"), KAI_KI_OHNE_LISTE="1", PYTHONPATH=str(WURZEL), QT_QPA_PLATFORM="offscreen")
    if ausgabe or GEBAUT:                          # in der gebauten App liegt ausgabe.txt bei — ohne Angabe ist hier die Firmen-App gemeint
        env["KAI_KI_AUSGABE"] = ausgabe or "bsb"
    if GEBAUT:
        env["KAI_KI_BAUPRUEFUNG"] = "1"            # `-c …` an die App selbst (baupruefung.code_ausfuehren)
    env.update({k: str(v) for k, v in extra.items()})
    return env


def lauf(tmp_path: Path, ausgabe: str | None, code: str, **extra) -> dict:
    """Code in einem eigenen Prozess der Ausgabe ausführen; er gibt am Ende EINE JSON-Zeile aus."""
    r = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=umgebung(tmp_path, ausgabe, **extra), capture_output=True,
                       text=True, timeout=120, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


STAND = """
    import json
    from kai_ki import ausgabe, autostart, einstellungen, engine, heimnetz, hoerer, sprecher_qwen, sprecher_wahl
    print(json.dumps({
        "key": ausgabe.KEY, "name": ausgabe.NAME, "kennung": ausgabe.KENNUNG,
        "ordner": str(einstellungen.ORDNER), "gemeinsam": str(einstellungen.GEMEINSAM),
        "modelle": str(engine.MODELL_ORDNER), "programm": str(engine.PROGRAMM),
        "hf_hoerer": str(hoerer.HF), "hf_stimme": str(sprecher_qwen.HF),
        "umgebung_hoerer": str(hoerer.UMGEBUNG), "verbindungen": str(einstellungen.ORDNER / "verbindungen"),
        "pid": str(engine.PID_DATEI), "pid_chat": str(engine.PID_CHAT),
        "ports": [engine.PORT, engine.PORT_CHAT, engine.PORT_LADEN, heimnetz.VORGABE["port"]],
        "plist": str(autostart.plist_pfad()), "app": str(autostart.STANDARD_APP),
        "eigen": "kai-eigen" in einstellungen.MODELLE, "training": ausgabe.TRAINING,
        "plaetze_64": engine.parallel_plaetze(64), "plaetze_16": engine.parallel_plaetze(16),
        "vorlesen": sprecher_wahl.kai_aufgaben({})["vorlesen"], "vertonen": sprecher_wahl.kai_aufgaben({})["vertonen"],
        "heim_vorlesen": heimnetz.VORGABE["vorlesen"],
    }))
"""


@pytest.fixture
def beide(tmp_path):
    return lauf(tmp_path, None, STAND), lauf(tmp_path, "partner", STAND)


def test_vorgabe_ist_die_firmen_app_unveraendert(tmp_path, beide):
    bsb, _ = beide
    support = tmp_path / "heim" / "Library" / "Application Support"
    assert bsb["key"] == "bsb" and bsb["name"] == "KAI KI" and bsb["kennung"] == "de.bsb.kai-ki"
    assert bsb["ordner"] == bsb["gemeinsam"] == str(support / "KAI-KI")                      # nichts zieht um
    assert bsb["modelle"] == str(support / "KAI-KI" / "modelle") and bsb["programm"] == str(support / "KAI-KI" / "llama")
    assert bsb["ports"] == [18737, 18738, 18739, 8080]
    assert bsb["plist"].endswith("LaunchAgents/de.bsb.kai-ki.plist") and bsb["app"] == "/Applications/KAI KI.app"
    assert bsb["eigen"] and bsb["training"] and bsb["plaetze_64"] == 4 and bsb["vorlesen"] and bsb["heim_vorlesen"]


def test_partner_getrennte_ordner_kennung_ports(tmp_path, beide):
    bsb, p = beide
    support = tmp_path / "heim" / "Library" / "Application Support"
    assert p["key"] == "partner" and p["name"] == "KAI KI Partner" and p["kennung"] == "de.bsb.kai-ki-partner"
    assert p["ordner"] == str(support / "KAI KI Partner") != bsb["ordner"]
    # alles, was Daten der Partner trägt, liegt im eigenen Ordner — nie in dem der Firmen-App
    for k in ("verbindungen", "pid", "pid_chat", "umgebung_hoerer"):
        assert p[k].startswith(p["ordner"]) and not p[k].startswith(bsb["ordner"] + "/"), k
    assert p["plist"].endswith("LaunchAgents/de.bsb.kai-ki-partner.plist") and p["plist"] != bsb["plist"]
    assert p["app"] == "/Applications/KAI KI Partner.app"
    assert not set(p["ports"]) & set(bsb["ports"])                                          # kein Anschluss doppelt
    assert len(set(p["ports"])) == 4


def test_partner_modelle_gemeinsam(beide):
    bsb, p = beide
    assert p["gemeinsam"] == bsb["ordner"]                       # findet, was die Firmen-App schon geladen hat
    assert p["modelle"] == bsb["modelle"] and p["programm"] == bsb["programm"]
    assert p["hf_hoerer"] == bsb["hf_hoerer"] and p["hf_stimme"] == bsb["hf_stimme"]


def test_partner_vorgaben_wie_die_firmen_app(beide):
    """0.1.50: gleiche Vorgaben — einziger Unterschied ist das Training (und das daraus entstandene eigene Modell)."""
    bsb, p = beide
    assert not p["eigen"] and not p["training"]
    for k in ("plaetze_64", "plaetze_16", "vorlesen", "vertonen", "heim_vorlesen"):
        assert p[k] == bsb[k], k


@pytest.mark.skipif(GEBAUT, reason="braucht die Quelle; der Bau prüft die fertige App mit --ausgabe")
def test_ausgabe_aus_der_datei_im_buendel(tmp_path):
    """Der Bau legt ausgabe.txt neben das Modul — ohne Umgebungsvariable gilt sie."""
    kopie = tmp_path / "quelle"
    shutil.copytree(WURZEL / "kai_ki", kopie / "kai_ki", ignore=shutil.ignore_patterns("__pycache__", "ausgabe.txt"))
    (kopie / "kai_ki" / "ausgabe.txt").write_text("partner\n", "utf-8")
    code = "import json; from kai_ki import ausgabe; print(json.dumps({'key': ausgabe.KEY}))"
    r = subprocess.run([sys.executable, "-c", code], env={**umgebung(tmp_path, None), "PYTHONPATH": str(kopie)}, capture_output=True, cwd=str(tmp_path),
                       text=True, timeout=60)
    assert json.loads(r.stdout)["key"] == "partner", r.stderr
    (kopie / "kai_ki" / "ausgabe.txt").write_text("unsinn", "utf-8")              # Unbekanntes → Firmen-App
    r = subprocess.run([sys.executable, "-c", code], env={**umgebung(tmp_path, None), "PYTHONPATH": str(kopie)}, capture_output=True, cwd=str(tmp_path),
                       text=True, timeout=60)
    assert json.loads(r.stdout)["key"] == "bsb"


def test_gleichzeitiger_start_ohne_portkonflikt(tmp_path):
    """Beide Ausgaben belegen GLEICHZEITIG alle ihre Anschlüsse (llama-server KAI/Chat/Laden, Heimnetz) — keiner ist doppelt."""
    code = textwrap.dedent("""
        import socket, sys, time
        from kai_ki import engine, heimnetz
        socks = []
        for port in (engine.PORT, engine.PORT_CHAT, engine.PORT_LADEN, heimnetz.VORGABE["port"]):
            s = socket.socket(); s.bind(("127.0.0.1", port)); s.listen(1); socks.append(s)
        print("belegt", flush=True)
        sys.stdin.readline()
    """)
    frei = []
    for port in (18737, 18738, 18739, 8080, 18747, 18748, 18749, 8081):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port)); frei.append(port)
        except OSError:
            pass
        finally:
            s.close()
    if len(frei) < 8:
        pytest.skip("ein Anschluss ist auf diesem Rechner schon belegt")
    procs = [subprocess.Popen([sys.executable, "-c", code], env=umgebung(tmp_path, a), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) for a in (None, "partner")]
    try:
        for p in procs:
            assert p.stdout.readline().strip() == "belegt", p.stderr.read()
        assert all(p.poll() is None for p in procs)
    finally:
        for p in procs:
            p.stdin.write("\n"); p.stdin.flush(); p.wait(timeout=20)
    assert [p.returncode for p in procs] == [0, 0]


# ---------- Sperrdatei ----------

HALTEN = """
import sys, time
from kai_ki import sperre
with sperre.laden(sys.argv[1]):
    print("hat", flush=True)
    sys.stdin.readline()
"""


def test_sperre_ueber_prozesse(tmp_path):
    from kai_ki import sperre
    ordner = tmp_path / "gemeinsam"
    p = subprocess.Popen([sys.executable, "-c", HALTEN, str(ordner)], env=umgebung(tmp_path, "partner"), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "hat"
        assert sperre.belegt(ordner)
        gewartet = []
        with pytest.raises(sperre.SperreBelegt):
            with sperre.laden(ordner, warten=lambda: gewartet.append(1), hoechstens_s=0.3, takt_s=0.05):
                pass
        assert gewartet == [1]                                    # Hinweis genau einmal
        halt = threading.Event(); halt.set()
        with pytest.raises(sperre.SperreBelegt):
            with sperre.laden(ordner, halt=halt, takt_s=0.05):
                pass
    finally:
        p.stdin.write("\n"); p.stdin.flush(); p.wait(timeout=20)
    assert not sperre.belegt(ordner)
    with sperre.laden(ordner):                                    # danach frei
        assert sperre.belegt(ordner)


def test_sperre_frei_nach_absturz(tmp_path):
    """Endet der Prozess, der lädt (auch hart), ist die Sperre frei — eine liegengebliebene Datei sperrt nichts."""
    from kai_ki import sperre
    ordner = tmp_path / "g"
    p = subprocess.Popen([sys.executable, "-c", HALTEN, str(ordner)], env=umgebung(tmp_path, None), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "hat"
    p.kill(); p.wait(timeout=20)
    assert sperre.datei(ordner).exists() and not sperre.belegt(ordner)


def test_herunterladen_wartet_und_laedt_nicht_doppelt(tmp_path, monkeypatch):
    """Lädt die andere App gerade dieselbe Datei, wartet diese — und holt danach nichts mehr, weil die Datei inzwischen da ist."""
    from kai_ki import engine, pruefung
    ordner = tmp_path / "modelle"; ordner.mkdir()
    monkeypatch.setattr(engine, "MODELL_ORDNER", ordner)
    monkeypatch.setitem(pruefung.QUELLEN, "test-modell", {"repo": "x/y", "revision": "0" * 40, "dateien": {"a.gguf": ("s", 5)}})
    monkeypatch.setitem(engine.MODELLE, "test-modell", {"name": "Test", "hf": "x/y"})
    monkeypatch.setattr(pruefung, "dateien", lambda key, o: {"a.gguf": ("s", 5)})
    monkeypatch.setattr(pruefung, "finden", lambda key, d, o: (o / "a.gguf") if (o / "a.gguf").exists() else None)
    geladen = []
    monkeypatch.setattr(engine, "datei_laden", lambda *a, **k: geladen.append(a))
    monkeypatch.setattr(engine, "geladen_merken", lambda *a, **k: None)
    p = subprocess.Popen([sys.executable, "-c", HALTEN, str(ordner)], env=umgebung(tmp_path, None), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    meldungen = []
    try:
        assert p.stdout.readline().strip() == "hat"
        t = threading.Thread(target=engine.herunterladen, args=("test-modell",), kwargs={"melden": meldungen.append})
        t.start(); time.sleep(1.5)
        assert t.is_alive() and any("andere KAI-KI-App" in m for m in meldungen)        # wartet
        (ordner / "a.gguf").write_bytes(b"12345")                                         # die andere App ist fertig
    finally:
        p.stdin.write("\n"); p.stdin.flush(); p.wait(timeout=20)
    t.join(timeout=20)
    assert not t.is_alive() and geladen == []                                             # keine zweite Kopie


# ---------- Update: jede Ausgabe holt nur ihre Datei ----------

RELEASE = {"tag_name": "v0.1.49", "assets": [
    {"name": "KAI-KI-Partner-macOS-0.1.49.dmg", "browser_download_url": "pd", "size": 1},
    {"name": "KAI-KI-Partner-macOS-0.1.49.partner-zip", "browser_download_url": "pz", "size": 2, "digest": "sha256:" + "b" * 64},
    {"name": "KAI-KI-macOS-0.1.49.dmg", "browser_download_url": "bd", "size": 3},
    {"name": "KAI-KI-macOS-0.1.49.zip", "browser_download_url": "bz", "size": 4, "digest": "sha256:" + "a" * 64},
]}
UPDATE = """
import json, sys
from kai_ki import aktualisieren
print(json.dumps(aktualisieren.neueste(lambda url: sys.argv[1].encode())))
"""


def test_update_holt_nur_die_eigene_datei(tmp_path):
    for a, url in ((None, "bz"), ("partner", "pz")):
        r = subprocess.run([sys.executable, "-c", UPDATE, json.dumps(RELEASE)], env=umgebung(tmp_path, a), capture_output=True, text=True,
                           timeout=60)
        assert json.loads(r.stdout)["zip_url"] == url, r.stderr
    # Firmen-App bis 0.1.48 nahm die ERSTE Datei mit „.zip“ — auch wenn die Partner-Dateien vorne stehen, ist das ihre eigene
    alt = next(x for x in RELEASE["assets"] if x["name"].endswith(".zip"))
    assert alt["browser_download_url"] == "bz"


def test_update_pruefung_ohne_partner_datei(tmp_path):
    """Erste Partner-Fassung: im bisher neuesten Release fehlt ihre Datei — die Bau-Prüfung meldet trotzdem „ok“ (GitHub erreichbar)."""
    nur_bsb = {"tag_name": "v0.1.48", "assets": [x for x in RELEASE["assets"] if x["name"].startswith("KAI-KI-macOS-")]}
    code = "import sys\nfrom kai_ki import aktualisieren\nprint(aktualisieren.bau_pruefen(lambda url: sys.argv[1].encode()))"
    r = subprocess.run([sys.executable, "-c", code, json.dumps(nur_bsb)], env=umgebung(tmp_path, "partner"), capture_output=True, text=True,
                       timeout=60)
    assert r.stdout.startswith("Update-Prüfung: ok"), r.stderr
    r = subprocess.run([sys.executable, "-c", code, json.dumps(nur_bsb)], env=umgebung(tmp_path, None), capture_output=True, text=True,
                       timeout=60)
    assert r.stdout.strip() == "Update-Prüfung: ok 0.1.48"


# ---------- Partner entfernt keine gemeinsamen Dateien, nutzt die Prüfsummen der Firmen-App ----------

def test_partner_entfernt_nichts_gemeinsames(tmp_path):
    gem = tmp_path / "gem"
    (gem / "modelle").mkdir(parents=True)
    (gem / "modelle" / "unsloth_Qwen3.5-9B-GGUF_Qwen3.5-9B-Q4_K_M.gguf").write_bytes(b"x")
    code = """
        import json
        from kai_ki import engine, modelle
        fehler = []
        for mid in ("llm:qwen35-9b", "whisper", "qwen-klon"):
            try:
                modelle.entfernen(mid)
            except engine.EngineFehler as e:
                fehler.append(str(e))
        print(json.dumps({"fehler": fehler}))
    """
    r = lauf(tmp_path, "partner", code, KAI_KI_GEMEINSAM=gem)
    assert len(r["fehler"]) == 3 and all("gemeinsam" in f for f in r["fehler"])
    assert (gem / "modelle" / "unsloth_Qwen3.5-9B-GGUF_Qwen3.5-9B-Q4_K_M.gguf").exists()


def test_partner_liest_pruefsummen_der_firmen_app(tmp_path):
    """Schon geprüfte Datei (gleiche Größe/Änderungszeit) wird von der Partner-Ausgabe nicht noch einmal gelesen; geschrieben wird
    nur in die eigene Datei."""
    gem = tmp_path / "gem"; gem.mkdir()
    f = gem / "m.gguf"; f.write_bytes(b"abc")
    st = f.stat()
    (gem / "pruefsummen.json").write_text(json.dumps({str(f.resolve()): {"groesse": st.st_size, "mtime_ns": st.st_mtime_ns,
                                                                           "sha256": "vonfirma"}}), "utf-8")
    code = f"""
        import json
        from pathlib import Path
        from kai_ki import pruefung, einstellungen
        print(json.dumps({{"sha": pruefung.sha256(Path({str(f)!r})), "eigen": (einstellungen.ORDNER / "pruefsummen.json").exists()}}))
    """
    r = lauf(tmp_path, "partner", code, KAI_KI_GEMEINSAM=gem)
    assert r == {"sha": "vonfirma", "eigen": False}
    r = lauf(tmp_path, None, code, KAI_KI_ORDNER=tmp_path / "bsb-eigen")                # Firmen-App liest nur ihre eigene Datei
    assert r["sha"] != "vonfirma"
