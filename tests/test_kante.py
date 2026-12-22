"""Bildkante je Leseauftrag (0.1.50): KAI darf `kante` verlangen (1000 bis 2600), ohne Angabe 1400 wie bisher; das Bild muss samt Aufgabe,
Texterkennung und Antwort in den Kontext einer Frage passen — sonst wird es kleiner gerechnet und im Verlauf vermerkt."""
import base64
import io

import pytest
from PIL import Image

from kai_ki import arbeiter, engine, seite
from test_pruefung import EngineAttrappe, KaiAttrappe


@pytest.mark.parametrize("wert,kante", [(None, 1400), ("2000", 1400), (True, 1400), (float("nan"), 1400), (float("inf"), 1400), ([], 1400),
                                        (200, 1000), (-1, 1000), (1000, 1000), (2200, 2200), (2000.7, 2000), (2600, 2600), (99999, 2600)])
def test_kante_begrenzt(wert, kante):
    assert seite.kante_aus(wert) == kante


def test_passt_in_den_kontext():
    a4 = (1838, 2600)
    k = engine.KONTEXT_JE_PLATZ
    assert seite.kante_passend(2600, a4, "x" * 3000, 3000, k) == 2600                      # A4 mit üblicher Aufgabe: volle Schärfe
    eng = seite.kante_passend(2600, (2600, 2600), "x" * 12000, 3000, k)
    assert 1000 <= eng < 2600
    b = h = eng
    assert seite.bild_tokens(b, h) + 12000 / 3 + 3000 + 200 <= k                          # so passt es wirklich
    assert seite.kante_passend(2600, a4, "x" * 90000, 3000, k) == seite.KANTE_MIN          # nie unter der kleinsten Kante


def bild(b, h) -> str:
    puf = io.BytesIO(); Image.new("RGB", (b, h), "white").save(puf, "PNG")
    return base64.b64encode(puf.getvalue()).decode()


def test_auftrag_mit_und_ohne_kante(monkeypatch):
    eng, kai, gesehen, texte = EngineAttrappe("qwen35-9b"), KaiAttrappe(), [], []
    monkeypatch.setattr(eng, "fragen", lambda png, *a, **k: gesehen.append(Image.open(io.BytesIO(png)).size) or ("{}", 1, 1), raising=False)
    a = arbeiter.Arbeiter(kai, eng, melden=texte.append, sprecher=object(), hoerer=object())
    auftrag = {"id": 1, "seiten": [{"data": bild(2480, 3508), "mime": "image/png"}], "aufgabe": "lies"}
    a.bearbeiten(auftrag); a.bearbeiten({**auftrag, "kante": 2200}); a.bearbeiten({**auftrag, "kante": 5})
    assert [max(m) for m in gesehen] == [1400, 2200, 1000] and all("text" in e for e in kai.ergebnisse) and not texte
    a.bearbeiten({**auftrag, "seiten": [{"data": bild(3000, 3000), "mime": "image/png"}], "aufgabe": "x" * 12000, "kante": 2600})
    assert 1000 <= max(gesehen[-1]) < 2600 and "passt es nicht in den Kontext" in texte[-1]


def test_pdf_wird_in_der_verlangten_kante_gerechnet():
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument.new(); pdf.new_page(595, 842); puf = io.BytesIO(); pdf.save(puf)
    d = base64.b64encode(puf.getvalue()).decode()
    for k in (1400, 2600):
        assert abs(max(seite.png_masse(seite.zu_png(d, "application/pdf", k))) - k) <= 1
