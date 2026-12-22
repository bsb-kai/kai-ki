"""Symbol der App beim Bau zeichnen (0.1.49): je Ausgabe eigene Farbe, die Partner-Ausgabe zusätzlich mit dem Band „PARTNER“ — damit
im Dock, im Finder und unter „Programme“ niemand die beiden Apps verwechselt. PyInstaller macht aus dem PNG das .icns (Pillow).

Aufruf: python bau/symbol.py <bsb|partner> <ziel.png>"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kai_ki.ausgabe import AUSGABEN  # noqa: E402

GROESSE = 1024


def schrift(px: int):
    try:
        return ImageFont.load_default(size=px)        # Pillow ≥ 10.1 bringt eine skalierbare Schrift mit
    except TypeError:
        return ImageFont.load_default()


def zeichnen(key: str) -> Image.Image:
    a = AUSGABEN[key]
    bild = Image.new("RGBA", (GROESSE, GROESSE), (0, 0, 0, 0))
    d = ImageDraw.Draw(bild)
    rand = 100                                      # macOS-Symbole haben Luft um die Fläche
    d.rounded_rectangle((rand, rand, GROESSE - rand, GROESSE - rand), radius=185, fill=a["farbe"])
    mitte = GROESSE // 2
    d.text((mitte, mitte - (60 if a["partner"] else 0)), "KAI", font=schrift(300), fill="white", anchor="mm")
    if a["partner"]:
        d.rounded_rectangle((rand + 90, 640, GROESSE - rand - 90, 770), radius=40, fill="white")
        d.text((mitte, 705), "PARTNER", font=schrift(96), fill=a["farbe"], anchor="mm")
    return bild


if __name__ == "__main__":
    key, ziel = sys.argv[1], Path(sys.argv[2])
    zeichnen(key).save(ziel)
    print(f"Symbol {key} → {ziel}")
