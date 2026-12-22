"""Modellliste (0.1.50, modelle.json): streng geprüft, zuletzt gute Fassung gemerkt, eingebaute als Rückfall, ohne Netz benutzbar."""
import copy
import json

import pytest

from kai_ki import einstellungen, katalog, pruefung

ROH = json.loads(katalog.eingebaute_datei().read_text("utf-8"))


@pytest.fixture(autouse=True)
def zurueck():
    stand = {k: dict(v) for k, v in katalog._eintraege.items()}
    yield
    katalog.anwenden(stand)


def neu(**mehr) -> dict:
    e = copy.deepcopy(next(m for m in ROH["modelle"] if m["id"] == "qwen35-9b"))
    e.update(id="neu-9b", name="Neu 9B", quelle="ggml-org/Neu-9B-GGUF", revision="a" * 40)
    e.update(mehr)
    return {k: v for k, v in e.items() if v is not None}


def liste(*mehr, stand="2099-01-01") -> dict:
    return {"fassung": 1, "stand": stand, "modelle": [*copy.deepcopy(ROH["modelle"]), *mehr]}


def test_eingebaute_liste_gilt_ganz():
    r = katalog.eingebaut()
    assert not r["ausgelassen"] and len(r["modelle"]) == len(ROH["modelle"]) == 15
    assert [e["name"] for e in r["modelle"]][:3] == ["Qwen3.5 35B", "Qwen3.5 9B", "Qwen3.5 27B"]          # Reihenfolge wie in der Vorlage
    assert einstellungen.MODELLE is katalog.MODELLE and pruefung.QUELLEN is katalog.QUELLEN
    assert "unsloth" in katalog.QUELLEN["qwen35-9b"]["repo"] and katalog.MODELLE["qwen35-9b"]["args"] == ["--reasoning", "off"]


@pytest.mark.parametrize("aenderung", [
    {"quelle": "https://boese.beispiel/x"}, {"quelle": "../x/y"}, {"quelle": "a/../b"}, {"quelle": "nur-ein-teil"}, {"quelle": "a/b/c"}, {"quelle": None},
    {"revision": "main"}, {"revision": None}, {"id": "Groß Buchstabe"}, {"id": "kai-eigen"}, {"id": None}, {"name": None}, {"name": "<b>x</b>"},
    {"schalter": ["--model-url", "http://x"]}, {"schalter": ["--reasoning", "sofort"]}, {"schalter": ["--reasoning"]}, {"schalter": ["--host", "0.0.0.0"]},
    {"schalter": "--reasoning off"}, {"aufgaben": {"tanzen": "x"}}, {"aufgaben": {}}, {"aufgaben": {"ki": "x", "mikrofon": "y"}}, {"aufgaben": None},
    {"gb": 1.0}, {"gb": None}, {"gb": True}, {"speicher_gb": "viel"}, {"llama_min": "neueste"}, {"denken_aus": "ja"}, {"dateien": []}, {"dateien": None}])
def test_ungueltiger_eintrag_faellt_weg_der_rest_gilt(aenderung):
    r = katalog.liste_pruefen(liste(neu(**aenderung)))
    assert len(r["ausgelassen"]) == 1 and len(r["modelle"]) == 15, aenderung


@pytest.mark.parametrize("datei", [
    {"datei": "../../x.gguf"}, {"datei": "/etc/x.gguf"}, {"datei": "a/b/c.gguf"}, {"datei": "x.sh"}, {"datei": "x.gguf.sh"}, {"datei": "..gguf"}, {"datei": 5},
    {"datei": "a\\b.gguf"}, {"datei": ".x.gguf"}, {"sha256": "kurz"}, {"sha256": None}, {"bytes": -1}, {"bytes": "5"}, {"bytes": True}])
def test_ungueltige_datei_faellt_weg(datei):
    e = neu(); e["dateien"][0].update(datei)
    assert len(katalog.liste_pruefen(liste(e))["ausgelassen"]) == 1, datei


@pytest.mark.parametrize("roh", [b"", b"kein json", b"[]", b"{}", {"fassung": 2, "stand": "2099-01-01", "modelle": ROH["modelle"]},
                                 {"fassung": 1, "modelle": ROH["modelle"]}, {"fassung": 1, "stand": "2099-01-01", "modelle": []},
                                 b"[" * 100_000, b" " * (katalog.MAX_BYTES + 1)])
def test_unbrauchbare_liste_aendert_nichts(tmp_path, roh):
    vorher = dict(katalog._eintraege)
    with pytest.raises(katalog.ListenFehler):
        katalog.uebernehmen(roh, tmp_path)
    assert not katalog.auffrischen(tmp_path, lambda: roh) and katalog._eintraege == vorher and not list(tmp_path.iterdir())


def test_neues_modell_kommt_dazu_und_bleibt_ohne_netz(tmp_path):
    e = neu(dateien=[{"datei": "teil/neu.gguf", "sha256": "b" * 64, "bytes": 6_600_000_000}], bildteil_auch=None)
    assert katalog.auffrischen(tmp_path, lambda: json.dumps(liste(e)).encode())
    assert katalog.MODELLE["neu-9b"]["name"] == "Neu 9B" and katalog.QUELLEN["neu-9b"]["dateien"] == {"teil/neu.gguf": ("b" * 64, 6_600_000_000)}
    assert "kai-eigen" in katalog.MODELLE or einstellungen.ausgabe.PARTNER                    # eigenes Modell bleibt
    assert not katalog.auffrischen(tmp_path, lambda: json.dumps(liste(e)).encode())            # noch einmal dasselbe: nichts Neues

    def ohne_netz():
        raise OSError("kein Netz")
    katalog.anwenden({}); assert "neu-9b" not in katalog.MODELLE
    katalog.starten(tmp_path)                                                                  # nächster Start, ohne Netz
    assert "neu-9b" in katalog.MODELLE and not katalog.auffrischen(tmp_path, ohne_netz) and "neu-9b" in katalog.MODELLE


def test_bekannte_quelle_bleibt_und_weggefallenes_wird_nicht_angeboten(tmp_path):
    """Sonst gälte ein geladenes Modell plötzlich als „nicht auf dem Mac“ (und lüde 20 GB neu)."""
    d = liste(); q = next(m for m in d["modelle"] if m["id"] == "qwen35-9b")
    alt = dict(katalog.QUELLEN["qwen35-9b"])
    q["revision"] = "c" * 40; q["name"] = "Umbenannt"
    d["modelle"] = [m for m in d["modelle"] if m["id"] != "qwen25vl-3b"]
    assert katalog.uebernehmen(d, tmp_path)
    assert katalog.QUELLEN["qwen35-9b"] == alt and katalog.MODELLE["qwen35-9b"]["name"] == "Qwen3.5 9B"
    assert katalog.MODELLE["qwen25vl-3b"]["angeboten"] is False and katalog.MODELLE["qwen35-9b"]["angeboten"] is True
    katalog.starten(tmp_path); assert katalog.MODELLE["qwen25vl-3b"]["angeboten"] is False


def test_gleiche_ablage_mit_anderem_inhalt_stoert_nicht(tmp_path):
    """Eine neue Kennung darf die Dateien bzw. Prüfsummen eines bekannten Modells nicht überschreiben."""
    s = copy.deepcopy(next(m for m in ROH["modelle"] if m["id"] == "qwen-klon")); s["id"] = "stimme-neu"; s["dateien"][0]["sha256"] = "d" * 64
    k = neu(quelle="unsloth/Qwen3.5-9B-GGUF"); k["dateien"][0]["sha256"] = "d" * 64
    alt = copy.deepcopy(dict(katalog.SPRACH_QUELLEN))
    katalog.uebernehmen(liste(s, k), tmp_path)
    assert "stimme-neu" not in katalog.SPRACH and "neu-9b" not in katalog.MODELLE and katalog.SPRACH_QUELLEN == alt


def test_aeltere_liste_gilt_nicht(tmp_path):
    assert not katalog.uebernehmen(liste(neu(), stand="2020-01-01"), tmp_path) and "neu-9b" not in katalog.MODELLE
    (tmp_path / "modelle-liste.json").write_text("{kaputt")
    katalog.starten(tmp_path); assert "qwen35-9b" in katalog.MODELLE                             # beschädigte Ablage: eingebaute Liste


def test_holen_nur_vom_eigenen_ort(monkeypatch):
    import requests
    gesehen = {}

    class Antwort:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_content(self, n): yield b"x" * (katalog.MAX_BYTES + 1)
    monkeypatch.setattr(requests, "get", lambda url, **k: gesehen.update(url=url, **k) or Antwort())
    with pytest.raises(katalog.ListenFehler, match="zu groß"):
        katalog.holen()
    assert gesehen["url"].startswith("https://raw.githubusercontent.com/") and gesehen["allow_redirects"] is False and gesehen["timeout"]
    Antwort.status_code = 302
    with pytest.raises(katalog.ListenFehler, match="302"):
        katalog.holen()
