"""Bau-Prüfung (0.1.50): `<App> --tests [pytest-Angaben]` lässt die mitgelieferten Tests in der GEBAUTEN App laufen — nur so fällt auf,
wenn im Paket ein Modul oder eine Datei fehlt. Danach wird jedes eigene Modul einmal geladen. Der Bau legt dafür `tests/` und pytest bei."""
import importlib
import os
import sys
from pathlib import Path


def wurzel() -> Path:
    return Path(getattr(sys, "_MEIPASS", None) or Path(__file__).parents[1])


def module() -> list[str]:
    """Alle eigenen Module — die Liste schreibt der Bau (kai_ki/module.txt); aus der Quelle: die Dateien selbst."""
    liste = wurzel() / "kai_ki" / "module.txt"
    if liste.is_file():
        return liste.read_text("utf-8").split()
    return sorted(p.stem for p in Path(__file__).parent.glob("*.py") if p.stem != "__init__")


def tests(angaben: list[str]) -> int:
    import pytest
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["KAI_KI_FENSTER"] = "1"
    os.environ["KAI_KI_BAUPRUEFUNG"] = "1"
    for m in module():
        importlib.import_module(f"kai_ki.{m}")
    from . import katalog
    print(f"Bau-Prüfung: {len(module())} Module geladen, {len(katalog.eingebaut()['modelle'])} Modelle in modelle.json", flush=True)
    ordner = wurzel() / "tests"
    ziele = [str(ordner / a) if a.endswith(".py") else a for a in angaben]
    if not any(a.endswith(".py") for a in angaben):
        ziele.append(str(ordner))
    return int(pytest.main(["-q", "-p", "no:cacheprovider", "--rootdir", str(wurzel()), *ziele]))


def code_ausfuehren(argv: list[str]) -> bool:
    """Tests starten eigene Prozesse mit `sys.executable -c "…"` — in der gebauten App ist das die App selbst. Nur während `--tests`."""
    if not (os.environ.get("KAI_KI_BAUPRUEFUNG") and getattr(sys, "frozen", False) and len(argv) > 2 and argv[1] == "-c"):
        return False
    sys.argv = ["-c", *argv[3:]]
    exec(compile(argv[2], "<pruefung>", "exec"), {"__name__": "__main__"})  # noqa: S102 — nur Bau-Prüfung
    return True
