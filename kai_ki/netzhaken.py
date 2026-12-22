"""Netz-Haken (0.1.46, Peter 2026-12-14: „die App soll nachweislich nur mit KAI sprechen“): schreibt jede ausgehende TCP-Verbindung
der App und ihrer Python-Hilfsprozesse (Stimme, Mikrofon, Laden, Training) in ein gemeinsames Protokoll — Ziel, Port, Zeit, welcher
Teil, erlaubt ja/nein. Er verhindert und verzögert NIE eine Verbindung: jeder Fehler im Haken wird still geschluckt, gezählt wird nur
im Arbeitsspeicher, geschrieben wird in einem eigenen Faden.

Der Haken steht als Quelltext in `QUELLE`, weil er in den Hilfsprozessen (eigene Python-Umgebungen, kennen `kai_ki` nicht) als
`sitecustomize.py` über PYTHONPATH geladen wird — dieselbe Datei für App und Hilfsprozesse (netzwache.einrichten legt sie ab).

Was protokolliert wird: TCP-Verbindungen (socket.connect / connect_ex — darüber laufen requests, urllib3, huggingface_hub, imaplib,
ssl, asyncio). NICHT: 127.0.0.1/::1 (Verkehr zum eigenen llama-server), UDP, eingehende Verbindungen (Heimnetz), und Programme, die
kein Python sind (llama-server, uv) — die sieht der Haken nicht.

Einstufung beim Protokollieren:
- erlaubt „KAI“: Ziel ist eine gekoppelte KAI-Adresse (Datei `kai-adressen.json`, schreibt die App bei jeder Kopplung),
- erlaubt „lokales Netz“: private Adresse (192.168.x, 10.x, 172.16–31.x, fe80:: …),
- erlaubt „<Vorgang>“: während eines ausdrücklichen Vorgangs (Laden unter „Modelle“, Training, Aufräumen mit Postfach) —
  in der App je Faden (`freigabe()`), in Hilfsprozessen über die Umgebungsvariable KAI_KI_FREIGABE,
- sonst: unerwartet."""
import sys
import types

QUELLE = r'''
import atexit as _atexit
import contextlib as _contextlib
import ipaddress as _ipaddress
import json as _json
import os as _os
import socket as _socket
import threading as _threading
import time as _time

MAX_BYTES = 5 * 1024 * 1024          # dann wird die Datei zu „….1“ (eine Vorgänger-Datei, ältere fallen weg)
SCHREIB_TAKT_S = 20                  # gesammelt schreiben; ein NEUES Ziel kommt sofort (spätestens nach ~1 s)

_einst = {"protokoll": "", "erlaubt": "", "teil": "App", "freigabe": ""}
_lokal = _threading.local()
_namen = {}                          # IP → Name (aus getaddrinfo), höchstens 2.000
_zaehler = {}                        # (ziel, port, teil, erlaubt, grund) → {n, erst, zuletzt, ip}
_sperre = _threading.Lock()
_neu = _threading.Event()
_faden = None
_kai = {"hosts": frozenset(), "mtime": None, "geprueft": 0.0, "fest": frozenset()}
_orig = {}


def konfigurieren(protokoll="", erlaubt="", teil="App", freigabe="", kai_hosts=None):
    _einst.update(protokoll=protokoll or "", erlaubt=erlaubt or "", teil=teil or "App", freigabe=freigabe or "")
    # 0.1.47: die KAI-Rechner gleich beim Einrichten mitgeben — die allererste Verbindung nach dem Start stand sonst als
    # „unerwartet“ da (Mac mini 15.12., 05:23: die gekoppelte Adresse), obwohl es KAI war
    if kai_hosts is not None:
        kai_setzen(kai_hosts)


def kai_setzen(hosts):
    """Die gekoppelten KAI-Rechner im eigenen Prozess sofort gelten lassen (zusätzlich zur Datei für die Hilfsprozesse)."""
    _kai["fest"] = frozenset(str(h).lower() for h in (hosts or []) if h)


@_contextlib.contextmanager
def freigabe(grund, teil=None):
    """Ausdrücklicher Vorgang in DIESEM Faden (Laden, Training, Aufräumen): Verbindungen gelten als erlaubt, mit diesem Grund."""
    stapel = getattr(_lokal, "stapel", None)
    if stapel is None:
        stapel = _lokal.stapel = []
    stapel.append((grund, teil))
    try:
        yield
    finally:
        try:
            stapel.pop()
        except IndexError:
            pass


def _jetzt_freigabe():
    stapel = getattr(_lokal, "stapel", None)
    if stapel:
        return stapel[-1]
    return (_einst["freigabe"], None) if _einst["freigabe"] else (None, None)


def _kai_hosts():
    return _kai["fest"] | _kai_hosts_datei()


def _kai_hosts_datei():
    p = _einst["erlaubt"]
    if not p:
        return frozenset()
    jetzt = _time.time()
    # eine LEERE Liste nicht 10 s lang zwischenspeichern — sonst gilt KAI direkt nach dem Start als unbekannt
    if jetzt - _kai["geprueft"] < 10 and _kai["hosts"]:
        return _kai["hosts"]
    _kai["geprueft"] = jetzt
    try:
        m = _os.stat(p).st_mtime
    except OSError:
        _kai["hosts"] = frozenset(); _kai["mtime"] = None
        return _kai["hosts"]
    if m != _kai["mtime"]:
        try:
            with open(p, encoding="utf-8") as f:
                d = _json.load(f)
            _kai["hosts"] = frozenset(str(h).lower() for h in (d.get("hosts") or []))
        except (OSError, ValueError, AttributeError):
            _kai["hosts"] = frozenset()
        _kai["mtime"] = m
    return _kai["hosts"]


def einstufen(ziel, ip, freigabe_grund=None, kai_hosts=None):
    """→ (erlaubt, grund, auslassen). auslassen = Loopback/unbestimmt (nicht protokollieren)."""
    hosts = _kai_hosts() if kai_hosts is None else kai_hosts
    adr = None
    for kandidat in (ip, ziel):
        if not kandidat:
            continue
        try:
            adr = _ipaddress.ip_address(str(kandidat).split("%")[0])
            break
        except ValueError:
            continue
    if adr is not None:
        if getattr(adr, "ipv4_mapped", None):
            adr = adr.ipv4_mapped
        if adr.is_loopback or adr.is_unspecified:
            return (True, "", True)
    elif str(ziel).lower() in ("localhost", "localhost.localdomain"):
        return (True, "", True)
    if str(ziel).lower() in hosts:
        return (True, "KAI", False)
    if adr is not None and (adr.is_private or adr.is_link_local):
        return (True, "lokales Netz", False)
    if freigabe_grund:
        return (True, freigabe_grund, False)
    return (False, "", False)


def merken(adresse, familie=None, art=None):
    """Eine ausgehende Verbindung zählen (aus connect gerufen). Wirft nie."""
    try:
        if familie is not None and familie not in (_socket.AF_INET, getattr(_socket, "AF_INET6", -1)):
            return
        if art is not None and int(art) & 0xF != int(_socket.SOCK_STREAM):
            return
        if not isinstance(adresse, tuple) or len(adresse) < 2:
            return
        host, port = adresse[0], adresse[1]
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        host = str(host)
        name = _namen.get(host)
        ziel, ip = (name, host) if name else (host, host)
        try:
            _ipaddress.ip_address(host.split("%")[0])
        except ValueError:
            ip = ""                  # connect mit Namen (Python löst selbst auf)
        grund_frei, teil_frei = _jetzt_freigabe()
        erlaubt, grund, auslassen = einstufen(ziel, ip, grund_frei)
        if auslassen:
            return
        teil = teil_frei or getattr(_lokal, "teil", None) or _einst["teil"]
        k = (ziel.lower(), int(port), teil, bool(erlaubt), grund)
        jetzt = _time.time()
        with _sperre:
            e = _zaehler.get(k)
            if e is None:
                _zaehler[k] = {"n": 1, "erst": jetzt, "zuletzt": jetzt, "ip": ip}
                _neu.set()
            else:
                e["n"] += 1; e["zuletzt"] = jetzt
                if ip:
                    e["ip"] = ip
        _faden_starten()
    except Exception:  # noqa: BLE001 — der Haken darf nie stören
        pass


def _faden_starten():
    global _faden
    if _faden is not None or not _einst["protokoll"]:
        return
    _faden = _threading.Thread(target=_schreiber, name="netzwache", daemon=True)
    _faden.start()


def _schreiber():
    while True:
        try:
            if _neu.wait(SCHREIB_TAKT_S):
                _time.sleep(1)                 # was gleich mitkommt, in dieselbe Zeile
        except Exception:  # noqa: BLE001
            pass
        _neu.clear()
        schreiben()


def schreiben():
    """Gesammelte Zählungen anhängen (eine JSON-Zeile je Ziel/Teil). Wirft nie."""
    try:
        with _sperre:
            daten = dict(_zaehler); _zaehler.clear()
        if not daten or not _einst["protokoll"]:
            return
        pfad = _einst["protokoll"]
        zeilen = []
        for (ziel, port, teil, erlaubt, grund), e in daten.items():
            zeilen.append(_json.dumps({"erst": round(e["erst"], 1), "zuletzt": round(e["zuletzt"], 1), "ziel": ziel, "ip": e.get("ip") or "",
                                       "port": port, "teil": teil, "erlaubt": erlaubt, "grund": grund, "anzahl": e["n"],
                                       "pid": _os.getpid()}, ensure_ascii=False))
        try:
            if _os.path.getsize(pfad) > MAX_BYTES:
                _os.replace(pfad, pfad + ".1")
        except OSError:
            pass
        _os.makedirs(_os.path.dirname(pfad) or ".", exist_ok=True)
        with open(pfad, "a", encoding="utf-8") as f:
            f.write("\n".join(zeilen) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _getaddrinfo(host, *a, **k):
    r = _orig["getaddrinfo"](host, *a, **k)
    try:
        if isinstance(host, (str, bytes)):
            h = host.decode("ascii", "replace") if isinstance(host, bytes) else host
            try:
                _ipaddress.ip_address(h.split("%")[0])
            except ValueError:
                if len(_namen) > 2000:
                    _namen.clear()
                for eintrag in r:
                    ip = eintrag[4][0] if eintrag and len(eintrag) > 4 and eintrag[4] else None
                    if ip:
                        _namen[str(ip)] = h.lower()
    except Exception:  # noqa: BLE001
        pass
    return r


def _connect(self, adresse):
    try:
        merken(adresse, self.family, self.type)
    except Exception:  # noqa: BLE001
        pass
    return _orig["connect"](self, adresse)


def _connect_ex(self, adresse):
    try:
        merken(adresse, self.family, self.type)
    except Exception:  # noqa: BLE001
        pass
    return _orig["connect_ex"](self, adresse)


def installieren():
    """socket.socket.connect/connect_ex und socket.getaddrinfo umleiten (einmal je Prozess)."""
    if _orig:
        return
    try:
        _orig["connect"] = _socket.socket.connect
        _orig["connect_ex"] = _socket.socket.connect_ex
        _orig["getaddrinfo"] = _socket.getaddrinfo
        _socket.socket.connect = _connect
        _socket.socket.connect_ex = _connect_ex
        _socket.getaddrinfo = _getaddrinfo
        _atexit.register(schreiben)
    except Exception:  # noqa: BLE001
        pass


def deinstallieren():
    """Nur für Prüfungen: Originale zurück."""
    try:
        if _orig:
            _socket.socket.connect = _orig["connect"]
            _socket.socket.connect_ex = _orig["connect_ex"]
            _socket.getaddrinfo = _orig["getaddrinfo"]
            _orig.clear()
    except Exception:  # noqa: BLE001
        pass


if __name__ == "sitecustomize" and _os.environ.get("KAI_KI_NETZ_PROTOKOLL"):
    konfigurieren(_os.environ.get("KAI_KI_NETZ_PROTOKOLL"), _os.environ.get("KAI_KI_NETZ_ERLAUBT"),
                  _os.environ.get("KAI_KI_TEIL") or "Hilfsprozess", _os.environ.get("KAI_KI_FREIGABE"))
    installieren()
'''


def laden(name: str = "kai_netzhaken") -> types.ModuleType:
    """Den Haken als eigenes Modul im Prozess (einmal) — noch nicht eingeschaltet (`installieren()`)."""
    m = sys.modules.get(name)
    if m is None:
        m = types.ModuleType(name)
        m.__file__ = f"<{name}>"
        exec(compile(QUELLE, f"<{name}>", "exec"), m.__dict__)
        sys.modules[name] = m
    return m
