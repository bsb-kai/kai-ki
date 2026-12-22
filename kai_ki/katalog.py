"""Modellliste (0.1.50): welche Modelle es gibt, woher sie kommen und womit sie geprüft werden — EINE Datei `modelle.json`.

- **Eingebaut:** die Datei liegt im Paket (kai_ki/modelle.json; aus der Quelle gestartet: eine Ebene höher). Mit ihr läuft die App
  auch ganz ohne Netz.
- **Aus dem Netz:** dieselbe Datei im öffentlichen Repository (`ADRESSE`). Die App holt sie im Hintergrund, prüft sie streng und merkt
  sich die letzte gute Fassung (`modelle-liste.json` im Ordner der App). So kommen neue Modelle ohne neue App in die Liste.

Streng geprüft heißt: nur Ablagen bei Hugging Face (Feld „quelle“ = `<Organisation>/<Name>`, keine Adresse), feste Revision, je Datei
SHA-256 und Bytes, nur Gewichtsdateien (GGUF bzw. safetensors/npz), Pfade bleiben im Ordner, Startschalter nur aus `SCHALTER`.
Ein ungültiger Eintrag fällt weg, die übrigen gelten. Was die App schon kennt, behält seine Quelle für immer: eine neue Fassung eines
Modells bekommt eine neue Kennung — sonst gälte ein geladenes Modell plötzlich als „nicht auf dem Mac“.

Neues Modell eintragen: Werte NICHT abschreiben, sondern von der Hugging-Face-API abrufen (`/api/models/<quelle>?blobs=true`:
Revision = `sha`, je Datei `lfs.sha256` + `size`) — bei Antwortmodellen Bildteil (mmproj) und ALLE Teile (-00001-of-0000n …);
`stand` hochsetzen."""
import json
import re
import sys
import threading
from pathlib import Path

ADRESSE = "https://raw.githubusercontent.com/bsb-kai/kai-ki/main/modelle.json"
FASSUNG = 1
MAX_BYTES = 512 * 1024
MAX_MODELLE = 100
SPRACHE = ("vorlesen", "vertonen")
AUFGABEN = ("ki", *SPRACHE, "mikrofon", "stimmentwurf")     # stimmentwurf: Hilfsmodell, erzeugt einmal die Männerstimme (nie angezeigt)
# Startschalter für llama-server, die ein Eintrag setzen darf → erlaubte Werte (None = Schalter ohne Wert)
SCHALTER = {"--reasoning": ("on", "off", "auto"), "--flash-attn": ("on", "off", "auto"), "--jinja": None}

_KENNUNG = re.compile(r"[a-z0-9][a-z0-9-]{1,39}")
_QUELLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
_TEIL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,150}")
_STAND = re.compile(r"20\d\d-[01]\d-[0-3]\d")

# Gefüllt von `anwenden` — andere Module halten diese Wörterbücher fest, deshalb werden sie nur IN PLACE geändert
MODELLE: dict = {}              # Antwortmodelle: Kennung → {name, text, hf, groesse, gb, bytes, ram, args, denken_aus, llama_min, angeboten}
QUELLEN: dict = {}              # Antwortmodelle: Kennung → {repo, revision, dateien: {datei: (sha256, bytes)}, bild_alt}
SPRACH: dict = {}               # Stimme/Mikrofon: Kennung → {name, texte: {aufgabe: text}, repo, gb, ram, angeboten}
SPRACH_QUELLEN: dict = {}       # Ablage → {revision, dateien}
_eintraege: dict = {}           # Kennung → geprüfter Eintrag (Rohform)
_sperre = threading.RLock()


class ListenFehler(Exception):
    """Die Liste (oder ein Eintrag) entspricht nicht den Regeln."""


def _text(e: dict, feld: str, laenge: int) -> str:
    t = e.get(feld)
    if not isinstance(t, str) or not 1 <= len(t.strip()) <= laenge or any(ord(c) < 32 or c in "<>" for c in t):
        raise ListenFehler(f"{feld} fehlt oder ist kein kurzer Text")
    return t.strip()


def _datei(d, endungen: tuple) -> tuple[str, str, int]:
    if not isinstance(d, dict):
        raise ListenFehler("Datei ist kein Eintrag")
    name, sha, groesse = d.get("datei"), d.get("sha256"), d.get("bytes")
    teile = name.split("/") if isinstance(name, str) else []
    if not 1 <= len(teile) <= 2 or not all(_TEIL.fullmatch(t) and ".." not in t for t in teile) or not name.endswith(endungen):
        raise ListenFehler(f"Dateiname nicht erlaubt: {name!r}")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ListenFehler(f"{name}: SHA-256 fehlt")
    if isinstance(groesse, bool) or not isinstance(groesse, int) or not 0 < groesse < 500_000_000_000:
        raise ListenFehler(f"{name}: Größe fehlt")
    return name, sha, groesse


def _dateien(liste, endungen: tuple, leer_erlaubt: bool = False) -> dict:
    if liste is None and leer_erlaubt:
        return {}
    if not isinstance(liste, list) or not 1 <= len(liste) <= 40:
        raise ListenFehler("Dateien fehlen")
    raus = {}
    for d in liste:
        name, sha, groesse = _datei(d, endungen)
        if name in raus:
            raise ListenFehler(f"{name} doppelt")
        raus[name] = (sha, groesse)
    return raus


def _schalter(liste) -> list:
    if liste is None:
        return []
    if not isinstance(liste, list) or not all(isinstance(x, str) for x in liste):
        raise ListenFehler("Schalter sind keine Liste von Texten")
    raus, i = [], 0
    while i < len(liste):
        s = liste[i]
        if s not in SCHALTER:
            raise ListenFehler(f"Startschalter nicht erlaubt: {s!r}")
        werte = SCHALTER[s]; raus.append(s); i += 1
        if werte is not None:
            if i >= len(liste) or liste[i] not in werte:
                raise ListenFehler(f"Startschalter {s}: Wert nicht erlaubt")
            raus.append(liste[i]); i += 1
    return raus


def eintrag_pruefen(e) -> dict:
    """Ein Eintrag der Liste → geprüfte, bereinigte Form (unbekannte Felder fallen weg); sonst ListenFehler."""
    if not isinstance(e, dict):
        raise ListenFehler("kein Eintrag")
    kennung = e.get("id")
    if not isinstance(kennung, str) or not _KENNUNG.fullmatch(kennung) or kennung == "kai-eigen":
        raise ListenFehler("Kennung fehlt oder ist nicht erlaubt")
    aufgaben = e.get("aufgaben")
    if not isinstance(aufgaben, dict) or not aufgaben or any(a not in AUFGABEN for a in aufgaben):
        raise ListenFehler("Aufgabe fehlt oder ist unbekannt")
    if len(aufgaben) > 1 and any(a not in SPRACHE for a in aufgaben):
        raise ListenFehler("diese Aufgaben passen nicht zusammen")
    ki = "ki" in aufgaben
    quelle, revision = e.get("quelle"), e.get("revision")
    if not isinstance(quelle, str) or not _QUELLE.fullmatch(quelle) or ".." in quelle:
        raise ListenFehler("Quelle muss eine Ablage bei Hugging Face sein (Organisation/Name)")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ListenFehler("feste Revision fehlt")
    endungen = (".gguf",) if ki else (".safetensors", ".npz")
    dateien = _dateien(e.get("dateien"), endungen)
    bild_alt = _dateien(e.get("bildteil_auch"), endungen, leer_erlaubt=True) if ki else {}
    if ki and not any("mmproj" not in d.lower() for d in dateien):
        raise ListenFehler("Modelldatei fehlt")
    if any("mmproj" not in d.lower() for d in bild_alt):
        raise ListenFehler("bildteil_auch darf nur Bildteile nennen")
    gb, summe = e.get("gb"), sum(b for _s, b in dateien.values()) / 1e9
    if isinstance(gb, bool) or not isinstance(gb, (int, float)) or abs(gb - summe) > max(0.15, summe * 0.05):
        raise ListenFehler("Größe passt nicht zu den Dateien")
    ram = e.get("speicher_gb")
    if ram is not None and (isinstance(ram, bool) or not isinstance(ram, int) or not 8 <= ram <= 1024):
        raise ListenFehler("Mindestspeicher ist keine sinnvolle Zahl")
    llama = e.get("llama_min")
    if llama is not None and (not isinstance(llama, str) or not re.fullmatch(r"b\d{3,6}", llama)):
        raise ListenFehler("llama_min ist keine Fassung")
    denken = e.get("denken_aus", False)
    if not isinstance(denken, bool):
        raise ListenFehler("denken_aus muss wahr oder falsch sein")
    stufe = e.get("stufe")
    if stufe is not None and (not isinstance(stufe, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,20}", stufe)):
        raise ListenFehler("Stufe ist nicht erlaubt")
    return {"id": kennung, "name": _text(e, "name", 60), "aufgaben": {a: _text(aufgaben, a, 80) for a in aufgaben}, "quelle": quelle,
            "revision": revision, "stufe": stufe, "gb": float(gb), "speicher_gb": ram, "schalter": _schalter(e.get("schalter")) if ki else [],
            "denken_aus": denken, "llama_min": llama, "dateien": dateien, "bildteil_auch": bild_alt}


def liste_pruefen(roh) -> dict:
    """Die ganze Datei (Text, Bytes oder schon gelesen) → {stand, modelle: [geprüfte Einträge], ausgelassen: [(Kennung, Grund)]}."""
    if isinstance(roh, (bytes, str)):
        if len(roh) > MAX_BYTES:
            raise ListenFehler("Liste ist zu groß")
        try:
            roh = json.loads(roh)
        except (ValueError, RecursionError) as ex:
            raise ListenFehler(f"Liste ist nicht lesbar: {ex}") from None
    if not isinstance(roh, dict) or roh.get("fassung") != FASSUNG:
        raise ListenFehler("Fassung der Liste unbekannt")
    stand, modelle = roh.get("stand"), roh.get("modelle")
    if not isinstance(stand, str) or not _STAND.fullmatch(stand):
        raise ListenFehler("Stand der Liste fehlt")
    if not isinstance(modelle, list) or not 1 <= len(modelle) <= MAX_MODELLE:
        raise ListenFehler("Liste ohne Modelle")
    gut, weg = {}, []
    for e in modelle:
        try:
            g = eintrag_pruefen(e)
            if g["id"] in gut:
                raise ListenFehler("Kennung doppelt")
            gut[g["id"]] = g
        except ListenFehler as ex:
            weg.append((str(e.get("id"))[:40] if isinstance(e, dict) else "?", str(ex)))
    if not gut:
        raise ListenFehler("kein gültiges Modell in der Liste")
    return {"stand": stand, "modelle": list(gut.values()), "ausgelassen": weg}


def _herkunft(e: dict) -> tuple:
    return e["quelle"], e["revision"], tuple(sorted(e["dateien"].items()))


def _stoert(e: dict, andere) -> bool:
    """Käme dieser (neue) Eintrag einem anderen in die Quere? Dateien liegen je Ablage: dieselbe Ablage mit anderem Inhalt ginge nicht."""
    for a in andere:
        if a["id"] == e["id"] or a["quelle"] != e["quelle"]:
            continue
        if "ki" not in e["aufgaben"] or "ki" not in a["aufgaben"]:
            return True
        eigene = {**e["dateien"], **e["bildteil_auch"]}
        if any(eigene.get(d, w) != w for d, w in {**a["dateien"], **a["bildteil_auch"]}.items()):
            return True
    return False


def zusammenfuehren(bekannt: dict, neu: list) -> dict:
    """Bekannte Einträge + geprüfte Liste → {Kennung: Eintrag mit „angeboten“}. Reihenfolge wie in der neuen Liste. Weicht die Quelle
    einer bekannten Kennung ab, bleibt der bekannte Eintrag; was die Liste nicht mehr nennt, bleibt bekannt, wird aber nicht mehr
    angeboten (nur noch gezeigt, solange es auf dem Mac liegt)."""
    raus = {}
    for e in neu:
        alt = bekannt.get(e["id"])
        if alt is None and _stoert(e, [*bekannt.values(), *raus.values()]):
            continue
        nehmen = alt if alt is not None and _herkunft(alt) != _herkunft(e) else e
        raus[e["id"]] = {**nehmen, "angeboten": True}
    for k, e in bekannt.items():
        if k not in raus:
            raus[k] = {**e, "angeboten": False}
    return raus


def anwenden(eintraege: dict) -> None:
    """Einträge in die von allen Modulen benutzten Wörterbücher schreiben (in place). Eigene Modelle (Training) bleiben."""
    with _sperre:
        eigen = {k: v for k, v in MODELLE.items() if v.get("datei")}
        modelle, quellen, sprach, sprach_quellen = {}, {}, {}, {}
        for k, e in eintraege.items():
            if "ki" in e["aufgaben"]:
                modelle[k] = {"name": e["name"], "text": e["aufgaben"]["ki"], "hf": e["quelle"] + (f":{e['stufe']}" if e["stufe"] else ""),
                              "gb": e["gb"], "groesse": f"ca. {gb_text(e['gb'])} GB", "bytes": sum(b for _s, b in e["dateien"].values()),
                              "args": list(e["schalter"]), "denken_aus": e["denken_aus"], "angeboten": e["angeboten"],
                              **({"ram": e["speicher_gb"]} if e["speicher_gb"] else {}), **({"llama_min": e["llama_min"]} if e["llama_min"] else {})}
                quellen[k] = {"repo": e["quelle"], "revision": e["revision"], "dateien": dict(e["dateien"]),
                              **({"bild_alt": dict(e["bildteil_auch"])} if e["bildteil_auch"] else {})}
            else:
                sprach[k] = {"name": e["name"], "texte": dict(e["aufgaben"]), "repo": e["quelle"], "gb": e["gb"], "ram": e["speicher_gb"],
                             "angeboten": e["angeboten"]}
                sprach_quellen[e["quelle"]] = {"revision": e["revision"], "dateien": dict(e["dateien"])}
        # erst ergänzen, dann Weggefallenes entfernen: ein Faden, der gerade liest, findet jede bekannte Kennung durchgehend
        for ziel, werte in ((QUELLEN, quellen), (MODELLE, {**modelle, **eigen}), (SPRACH_QUELLEN, sprach_quellen), (SPRACH, sprach)):
            ziel.update(werte)
            for k in [k for k in ziel if k not in werte]:
                del ziel[k]
        _eintraege.clear(); _eintraege.update(eintraege)


def reihenfolge() -> list[str]:
    """Kennungen in der Reihenfolge der Liste."""
    return list(_eintraege)


def gb_text(gb: float) -> str:
    return f"{gb:.1f}".replace(".", ",")


# ---------- eingebaut · gemerkt · aus dem Netz ----------
def eingebaute_datei() -> Path:
    hier = Path(__file__)
    orte = [hier.with_name("modelle.json"), hier.parent.parent / "modelle.json"]
    if getattr(sys, "_MEIPASS", None):
        orte.insert(0, Path(sys._MEIPASS) / "kai_ki" / "modelle.json")
    for p in orte:
        if p.is_file():
            return p
    raise ListenFehler("modelle.json fehlt im Paket")


def eingebaut() -> dict:
    return liste_pruefen(eingebaute_datei().read_bytes())


def _merkdatei(ordner: Path) -> Path:
    return Path(ordner) / "modelle-liste.json"


def _roh(e: dict) -> dict:
    """Geprüften Eintrag wieder in die Form der Datei bringen (zum Merken)."""
    dl = lambda d: [{"datei": n, "sha256": s, "bytes": b} for n, (s, b) in d.items()]  # noqa: E731
    r = {k: v for k, v in e.items() if k != "angeboten" and v not in (None, [], {})}
    r["dateien"] = dl(e["dateien"])
    if e["bildteil_auch"]:
        r["bildteil_auch"] = dl(e["bildteil_auch"])
    return r


def starten(ordner: Path) -> None:
    """Beim Start der App: eingebaute Liste, darüber die gemerkte — wenn sie nicht älter ist als die eingebaute."""
    fest = eingebaut()
    alle = {e["id"]: {**e, "angeboten": True} for e in fest["modelle"]}
    try:
        d = json.loads(_merkdatei(ordner).read_text("utf-8"))
        gemerkt = liste_pruefen(d["liste"])
        frueher = liste_pruefen({**d["liste"], "modelle": d["frueher"]})["modelle"] if d.get("frueher") else []
        for e in frueher:                                  # nicht mehr angeboten, liegt vielleicht noch auf dem Mac
            alle.setdefault(e["id"], {**e, "angeboten": False})
        if gemerkt["stand"] >= fest["stand"]:
            alle = zusammenfuehren(alle, gemerkt["modelle"])
        else:                                              # die App ist neuer als die gemerkte Liste
            for e in gemerkt["modelle"]:
                alle.setdefault(e["id"], {**e, "angeboten": False})
    except (OSError, ValueError, KeyError, TypeError, ListenFehler):
        pass
    anwenden(alle)


def uebernehmen(roh, ordner: Path) -> bool:
    """Geholte Liste prüfen, anwenden und merken. → True, wenn sich etwas geändert hat; ListenFehler, wenn sie nicht gilt."""
    neu = liste_pruefen(roh)
    if neu["stand"] < eingebaut()["stand"]:
        return False
    with _sperre:
        alle = zusammenfuehren({k: {x: y for x, y in e.items() if x != "angeboten"} for k, e in _eintraege.items()}, neu["modelle"])
        anders = alle != _eintraege or list(alle) != list(_eintraege)
        if anders:
            anwenden(alle)
        try:
            datei = _merkdatei(ordner); datei.parent.mkdir(parents=True, exist_ok=True)
            tmp = datei.with_suffix(".tmp")
            tmp.write_text(json.dumps({"liste": {"fassung": FASSUNG, "stand": neu["stand"],
                                                 "modelle": [_roh(e) for e in alle.values() if e["angeboten"]]},
                                       "frueher": [_roh(e) for e in alle.values() if not e["angeboten"]]}, ensure_ascii=False, indent=1), "utf-8")
            tmp.replace(datei)
        except OSError:
            pass
    return anders


def holen() -> bytes:
    """modelle.json aus dem öffentlichen Repository (https, keine Umleitung, höchstens MAX_BYTES)."""
    import requests
    from . import netzwache
    with netzwache.freigabe("Modellliste holen", "Modellliste"):
        with requests.get(ADRESSE, headers={"User-Agent": "KAI-KI"}, timeout=(10, 20), stream=True, allow_redirects=False) as r:
            if r.status_code != 200:
                raise ListenFehler(f"Modellliste: HTTP {r.status_code}")
            daten = b""
            for b in r.iter_content(64 * 1024):
                daten += b
                if len(daten) > MAX_BYTES:
                    raise ListenFehler("Modellliste ist zu groß")
    return daten


def auffrischen(ordner: Path, holen_=None) -> bool:
    """Liste aus dem Netz holen und übernehmen — ohne Netz oder bei einer ungültigen Liste bleibt alles, wie es ist (→ False)."""
    try:
        return uebernehmen((holen_ or holen)(), ordner)
    except Exception:  # noqa: BLE001 — die Liste ist Komfort, nie ein Grund für einen Fehler
        return False
