"""Herkunft und Prüfsummen (0.1.40, Peter 2026-12-09: „Qwen 4 testen, aber nur aus sicheren Quellen“). Modelldateien sind nicht
signiert — sicher heißt hier: feste Quelle (Hugging-Face-Ablage + Revision = Commit) und je Datei die SHA-256 aus der Hugging-Face-API
(`/api/models/<ablage>?blobs=true` → siblings[].lfs.sha256), fest in der App. Die App lädt genau diese Revision selbst
(`/resolve/<revision>/<datei>`), prüft beim Laden und vor jedem Start (Zwischenspeicher nach Größe + Änderungszeit, damit nicht jedes
Mal 30 GB gelesen werden) und startet ein Modell mit abweichender Datei NICHT. Ebenso das Rechenprogramm (llama.cpp, feste Ausgabe mit
SHA-256 aus der GitHub-API, assets[].digest, selbst nachgerechnet) und die Gewichte von Stimme und Mikrofon (mlx-community).

Ab 0.1.50 stehen Quellen und Prüfsummen in modelle.json (katalog.py)."""
import hashlib
import json
import threading
import time
from pathlib import Path

from . import ausgabe, einstellungen, katalog

# ---------- feste Quellen (Ablage, Revision, je Datei SHA-256 und Bytes) ----------
# Aus modelle.json (katalog.py: eingebaut bzw. zuletzt geholt, streng geprüft). QUELLEN: Antwortmodelle je Kennung, Modelldatei(en)
# zuerst, Bildteil (mmproj-…) zuletzt. SPRACH_QUELLEN: Stimme und Mikrofon je Ablage — geprüft werden die Gewichte (LFS-Dateien);
# kleine Text-Dateien (config.json …) enthalten keinen ausführbaren Inhalt.
QUELLEN = katalog.QUELLEN
SPRACH_QUELLEN = katalog.SPRACH_QUELLEN

# ---------- vorgemerkt: Qwen4 35B-A3B als MLX-Fassung (Peter 2026-12-09, Vergleich mit llama.cpp) ----------
# NOCH NICHT in der Modellliste: die Fassung wurde mit dem unveröffentlichten Zweig von mlx-lm (PR 2141, offen) erzeugt; mlx-vlm 0.8.4
# kennt qwen4_moe, ob es diese Ablage lädt, ist auf einem Mac zu prüfen. Werte hier, damit ein späterer MLX-Weg dieselbe Prüfung hat.
# „git:…“ = Git-Blob-SHA-1 kleiner Textdateien (kein LFS), sonst SHA-256.
MLX_VORGEMERKT = {"mlx-community/Qwen4-35B-A3B-4bit": {"revision": "8f55c0174eea7d6ee46ccaefdc1b59b219800209", "dateien": {
    "chat_template.jinja": ("git:b197b4ac286fe3d94b5958305738eb4467f7fd0c", 11897),
    "config.json": ("git:5db7f48126571555a513fc3a2b60a577ca0d0027", 4765),
    "generation_config.json": ("git:8fd7f7dbbded6006f8dd45e83fca0bafe48f4a04", 201),
    "merges.txt": ("git:082fa0b34cdf962184f3a67d538477c5dc2ee7d8", 3600846),
    "model-00001-of-00007.safetensors": ("5e92b2bce2d6d16b1109e88368a5a9719742e28a30ff00ebe3d8fa8715ffaa46", 4840536296),
    "model-00002-of-00007.safetensors": ("6394247eb54b945dd0d29cd29fc77a26573575d419c73c8b8075d63b89e89cbd", 5040107375),
    "model-00003-of-00007.safetensors": ("677267e5808516df50aacf7ea9b388156901aac6b70c77a781708c6fe4c421bd", 5309039490),
    "model-00004-of-00007.safetensors": ("cab1e494c925968c31be7502034576f4046c26e71fc23ee6f59a40063317c229", 5269865294),
    "model-00005-of-00007.safetensors": ("cce33105d02b5ce64e8d4d45ddda0e90c760be25c1c683255510d903691ba8c2", 5266925558),
    "model-00006-of-00007.safetensors": ("27fecdee1a97dc43e943c2541e0989b3e23c1c977df691f3a7332986e0ce62bc", 5360164735),
    "model-00007-of-00007.safetensors": ("dc74cdf43a2e5f072801154001fe05b290117a73d8d6def012bfe8b3ade488a3", 1068319037),
    "model.safetensors.index.json": ("git:2ce82d6978e082662316ee581408b9d5ef6b5077", 251324),
    "preprocessor_config.json": ("git:dd2ec73d9ed74b0d90b5db1a4bb0114e8a3ce600", 348),
    "tokenizer.json": ("acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e", 13305274),
    "tokenizer_config.json": ("git:3d4cff7c4b6ccdd4b1eecebdd23568b6508997ca", 8645),
    "video_preprocessor_config.json": ("git:3fa9225863807683f66050c9e1a39406bc524837", 343),
    "vocab.json": ("git:c36b3f76fb349636411f482a284d25df1bf7fdd1", 6970804),
}}}

# ---------- Rechenprogramm llama.cpp (fest, geprüft) ----------
# b13104 (2026-12-09) enthält qwen4_moe (PR 33626, gemergt 2026-12-03). SHA-256 = GitHub assets[].digest, selbst nachgerechnet.
LLAMA = {"tag": "b13104",
         "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13104/llama-b13104-bin-macos-arm64.tar.gz",
         "sha256": "559333ba5472d4fad64994eb354db987545db9347bb1cf30948b400c6effd009", "bytes": 17257257}


class PruefFehler(Exception):
    """Datei fehlt oder ihre Prüfsumme weicht ab — das Modell wird nicht gestartet."""


def llama_nummer(tag: str | None) -> int:
    """„b13104“ → 13104 (unbekannt/leer → 0, also immer „älter“)."""
    t = (tag or "").strip().lower()
    return int(t[1:]) if t.startswith("b") and t[1:].isdigit() else 0


def url(key: str, datei: str) -> str:
    q = QUELLEN[key]
    return f"https://huggingface.co/{q['repo']}/resolve/{q['revision']}/{datei}"


def flach_name(key: str, datei: str) -> str:
    """Ablage im Modell-Ordner wie llama.cpp sie früher (flach) anlegte: „unsloth_Qwen3.5-9B-GGUF_Qwen3.5-9B-Q4_K_M.gguf“ — geteilte
    Dateien behalten ihr „-0000i-of-0000n.gguf“, damit llama.cpp die übrigen Teile neben dem ersten findet."""
    return QUELLEN[key]["repo"].replace("/", "_") + "_" + datei


def ist_bildteil(datei: str) -> bool:
    return "mmproj" in Path(datei).name.lower()


def finden(key: str, datei: str, ordner: Path) -> Path | None:
    """Wo liegt diese Datei des Modells im Modell-Ordner? Flach (`flach_name`, auch von älteren llama.cpp) oder in der
    Hugging-Face-Ablage („models--org--name/snapshots/<rev>/<datei>“, neuere llama.cpp). Halbe Downloads zählen nicht."""
    f = ordner / flach_name(key, datei)
    if f.is_file():
        return f
    hub = ordner / ("models--" + QUELLEN[key]["repo"].replace("/", "--")) / "snapshots"
    if hub.is_dir():
        for snap in sorted(hub.iterdir(), key=lambda p: p.name != QUELLEN[key]["revision"]):   # die feste Revision zuerst
            p = snap / datei
            if p.is_file():
                return p
    return None



def dateien(key: str, ordner: Path) -> dict:
    """Die Dateien, die für dieses Modell gelten → {datei: (sha256, bytes)}. Der Bildteil darf eine hinterlegte Alternative sein
    („bild_alt“, gleiche Ablage + Revision, eigene Prüfsumme): ältere App-Fassungen ließen llama.cpp laden, das je nach Version
    mmproj-BF16 statt mmproj-F16 holte (Mac mini 10.12.2026: Qwen3.5 27B Q8 lag vollständig da, galt aber als „nicht geladen“).
    Liegt der hinterlegte Bildteil nicht in voller Größe da, eine Alternative aber schon, gilt die Alternative."""
    q = QUELLEN[key]
    raus = dict(q["dateien"])
    for datei, (sha, groesse) in q["dateien"].items():
        if not ist_bildteil(datei) or _da(key, datei, groesse, ordner):
            continue
        for alt, (asha, agroesse) in (q.get("bild_alt") or {}).items():
            if _da(key, alt, agroesse, ordner):
                raus = {(alt if d == datei else d): ((asha, agroesse) if d == datei else w) for d, w in raus.items()}
                break
    return raus


def _da(key: str, datei: str, groesse: int, ordner: Path) -> bool:
    p = finden(key, datei, ordner)
    try:
        return p is not None and p.stat().st_size == groesse
    except OSError:
        return False

# ---------- Prüfen mit Zwischenspeicher ----------
_sperre = threading.Lock()


def _merkdatei() -> Path:
    return einstellungen.ORDNER / "pruefsummen.json"


def _json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _merk_lesen() -> dict:
    """Eigene Prüfsummen; die Partner-Ausgabe liest zusätzlich (nur lesend) die der Firmen-App — gleiche Datei mit gleicher Größe und
    Änderungszeit ist dort schon geprüft, sie muss nicht noch einmal 20 GB lesen (0.1.49). Eigene Einträge gehen vor."""
    eigen = _json(_merkdatei())
    if not ausgabe.PARTNER:
        return eigen
    return {**_json(einstellungen.GEMEINSAM / "pruefsummen.json"), **eigen}


def merken(pfad: Path, sha: str) -> None:
    """Prüfsumme einer Datei festhalten (Schlüssel: echter Pfad; gilt, solange Größe und Änderungszeit gleich bleiben)."""
    echt = Path(pfad).resolve()
    st = echt.stat()
    with _sperre:
        d = _json(_merkdatei())
        d[str(echt)] = {"groesse": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha}
        try:
            einstellungen.ORDNER.mkdir(parents=True, exist_ok=True)
            tmp = _merkdatei().with_suffix(".tmp"); tmp.write_text(json.dumps(d, indent=1), "utf-8"); tmp.replace(_merkdatei())
        except OSError:
            pass


def sha256(pfad: Path, fortschritt=lambda gelesen: None, halt: threading.Event | None = None) -> str:
    """SHA-256 einer Datei — aus dem Zwischenspeicher, wenn Größe + Änderungszeit gleich sind, sonst lesen (und merken)."""
    echt = Path(pfad).resolve()
    st = echt.stat()
    alt = _merk_lesen().get(str(echt))
    if alt and alt.get("groesse") == st.st_size and alt.get("mtime_ns") == st.st_mtime_ns and alt.get("sha256"):
        return alt["sha256"]
    h, n, letzt = hashlib.sha256(), 0, 0.0
    with open(echt, "rb") as f:
        while True:
            if halt is not None and halt.is_set():
                raise PruefFehler("abgebrochen")
            b = f.read(8 << 20)
            if not b:
                break
            h.update(b); n += len(b)
            if time.time() - letzt > 1:
                letzt = time.time(); fortschritt(n)
    wert = h.hexdigest()
    merken(echt, wert)
    return wert


def datei_pruefen(pfad: Path, soll_sha: str, soll_bytes: int, anzeige: str, fortschritt=lambda gelesen: None) -> None:
    """Größe (schnell) und SHA-256 einer Datei gegen die hinterlegten Werte — sonst PruefFehler mit klarer Meldung."""
    try:
        groesse = Path(pfad).stat().st_size
    except OSError:
        raise PruefFehler(f"{anzeige} fehlt") from None
    if groesse != soll_bytes:
        raise PruefFehler(f"{anzeige}: Größe {groesse:,} statt {soll_bytes:,} Bytes — Prüfsumme stimmt nicht".replace(",", "."))
    ist = sha256(pfad, fortschritt)
    if ist != soll_sha:
        raise PruefFehler(f"{anzeige}: Prüfsumme stimmt nicht (SHA-256 {ist[:12]}… statt {soll_sha[:12]}…)")


def vollstaendig(key: str, ordner: Path) -> bool:
    """Liegen alle hinterlegten Dateien des Modells in voller Größe da? (schnell, ohne Prüfsumme)"""
    for datei, (_sha, groesse) in dateien(key, ordner).items():
        p = finden(key, datei, ordner)
        try:
            if p is None or p.stat().st_size != groesse:
                return False
        except OSError:
            return False
    return True


def bestaetigt(key: str, ordner: Path) -> bool:
    """Liegt das Modell vollständig da UND ist jede Datei schon einmal mit passender SHA-256 bestätigt (Zwischenspeicher, gleiche Größe
    und Änderungszeit)? Liest keine Datei — für das Lebenszeichen an KAI (`modelle`), alle 30 s."""
    if key not in QUELLEN:
        return False
    merk = _merk_lesen()
    for datei, (sha, groesse) in dateien(key, ordner).items():
        p = finden(key, datei, ordner)
        if p is None:
            return False
        try:
            echt = p.resolve(); st = echt.stat()
        except OSError:
            return False
        m = merk.get(str(echt)) or {}
        if st.st_size != groesse or m.get("groesse") != st.st_size or m.get("mtime_ns") != st.st_mtime_ns or m.get("sha256") != sha:
            return False
    return True


def modell_pruefen(key: str, ordner: Path, fortschritt=lambda text, prozent: None) -> dict[str, Path]:
    """Alle Dateien eines Antwort-Modells prüfen → {datei: Pfad}. Fehlt eine oder weicht ihre Prüfsumme ab: PruefFehler."""
    gilt = dateien(key, ordner)
    gesamt = sum(b for _s, b in gilt.values()) or 1
    fertig, raus = 0, {}
    for datei, (sha, groesse) in gilt.items():
        p = finden(key, datei, ordner)
        if p is None:
            raise PruefFehler(f"{datei} fehlt — unter Einstellungen → Modell laden")
        datei_pruefen(p, sha, groesse, datei,
                      lambda n, f=fertig: fortschritt(f"Prüfe Modelldateien (SHA-256) … {min(99, int((f + n) * 100 / gesamt))} %", None))
        fertig += groesse
        raus[datei] = p
    return raus


# ---------- Stimme/Mikrofon im Hugging-Face-Zwischenspeicher ----------

def hub_snapshot(hf_home: Path, repo: str) -> Path | None:
    """Ordner des geladenen Stands (refs/main → snapshots/<commit>) im Zwischenspeicher `hf_home/hub`."""
    d = Path(hf_home) / "hub" / ("models--" + repo.replace("/", "--"))
    try:
        rev = (d / "refs" / "main").read_text().strip()
    except OSError:
        return None
    s = d / "snapshots" / rev
    return s if s.is_dir() else None


def hub_vollstaendig(hf_home: Path, repo: str) -> bool:
    """Liegen alle hinterlegten Gewichte in voller Größe im Zwischenspeicher? (schnell, ohne Prüfsumme) Ein abgebrochener Download
    zählt nicht — der Stand (refs/main) wird erst am Ende geschrieben."""
    q, snap = SPRACH_QUELLEN.get(repo), hub_snapshot(hf_home, repo)
    if not q or snap is None:
        return False
    try:
        return all((snap / d).stat().st_size == b for d, (_s, b) in q["dateien"].items())
    except OSError:
        return False


def hub_pruefen(hf_home: Path, repo: str) -> None:
    """Gewichte eines Sprech-/Hörmodells gegen die hinterlegten SHA-256 prüfen. Kein Eintrag → nichts zu prüfen."""
    q = SPRACH_QUELLEN.get(repo)
    if not q:
        return
    snap = hub_snapshot(hf_home, repo)
    if snap is None:
        raise PruefFehler(f"{repo} ist nicht vollständig geladen")
    for datei, (sha, groesse) in q["dateien"].items():
        datei_pruefen(snap / datei, sha, groesse, f"{repo.split('/')[-1]}/{datei}")


def merk_entfernen(pfade) -> None:
    """Einträge gelöschter Dateien aus dem Zwischenspeicher nehmen."""
    with _sperre:
        d = _json(_merkdatei())
        for p in pfade:
            d.pop(str(Path(p).resolve()), None)
            d.pop(str(p), None)
        try:
            if _merkdatei().exists():
                _merkdatei().write_text(json.dumps(d, indent=1), "utf-8")
        except OSError:
            pass


