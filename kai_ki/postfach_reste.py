"""„Aufräumen“ ist ab 0.1.48 entfernt (Peter 19.12.: das macht jetzt Protokoll KI beim Chef; KAI KI ist die Firmen-App). Beim Start
wird ALLES davon vom Mac entfernt (Peter: „das sollte doch weg“): die Zugangsdaten der Postfächer im Schlüsselbund und der ganze Ordner
„aufraeumen“ (Kontenliste, Protokolle früherer Läufe). Ist ein Schlüsselbund-Eintrag nicht löschbar, bleibt der Ordner für den nächsten
Start stehen (sonst wüsste man nicht mehr, welche Einträge noch zu löschen sind)."""
import json
import shutil
from pathlib import Path

from . import einstellungen, schluesselbund


def entfernen(ordner: Path | None = None, sb=None) -> int:
    """→ Zahl der entfernten Postfach-Konten."""
    ordner = Path(ordner or einstellungen.ORDNER / "aufraeumen")
    if not ordner.exists():
        return 0
    try:
        konten = json.loads((ordner / "postfach" / "konten.json").read_text("utf-8"))
    except (OSError, ValueError):
        konten = []
    konten = [k for k in konten if isinstance(k, dict) and k.get("id")] if isinstance(konten, list) else []
    sb = sb or schluesselbund.standard()
    ok = True
    for k in konten:
        for art in ("passwort", "refresh"):
            try:
                sb.loeschen(schluesselbund.schluessel(k["id"], art))
            except Exception:  # noqa: BLE001
                ok = False
    if ok:
        shutil.rmtree(ordner, ignore_errors=True)
    return len(konten)
