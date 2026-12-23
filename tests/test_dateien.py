"""Zwischendateien schließen (Mac mini 23.12.2026: nach gut hundert Sätzen „Too many open files“)."""
import os
from pathlib import Path

import pytest

from kai_ki import umgebung


def test_neue_datei_laesst_nichts_offen(tmp_path):
    vorher = len(os.listdir("/dev/fd"))
    for _ in range(300):
        d = umgebung.neue_datei(suffix=".wav", dir=tmp_path)
        assert d.exists() and d.suffix == ".wav"
        d.unlink()
    assert len(os.listdir("/dev/fd")) <= vorher + 1


def test_mkstemp_nur_an_einer_stelle():
    quelle = Path(umgebung.__file__).parent
    if not (quelle / "umgebung.py").exists():
        pytest.skip("gebaute App: kein Quelltext dabei")
    assert [p.name for p in sorted(quelle.glob("*.py")) if "tempfile.mkstemp(" in p.read_text(encoding="utf-8")] == ["umgebung.py"]
