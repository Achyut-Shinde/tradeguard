"""Unicode fonts for the PDF (names in the data are often Cyrillic; Helvetica can't draw them)."""
from pathlib import Path

from reportlab.lib.fonts import addMapping
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

CANDIDATES = [
    ("/usr/share/fonts/liberation/LiberationSans-{}.ttf", ("Regular", "Bold", "Italic", "BoldItalic")),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-{}.ttf", ("Regular", "Bold", "Italic", "BoldItalic")),
    ("/usr/share/fonts/TTF/DejaVuSans{}.ttf", ("", "-Bold", "-Oblique", "-BoldOblique")),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans{}.ttf", ("", "-Bold", "-Oblique", "-BoldOblique")),
]


def _register() -> tuple[str, str, str]:
    for pattern, styles in CANDIDATES:
        paths = [Path(pattern.format(s)) for s in styles]
        if all(p.exists() for p in paths):
            for name, path in zip(("TG", "TG-Bold", "TG-Italic", "TG-BoldItalic"), paths):
                pdfmetrics.registerFont(TTFont(name, str(path)))
            addMapping("TG", 0, 0, "TG")
            addMapping("TG", 1, 0, "TG-Bold")
            addMapping("TG", 0, 1, "TG-Italic")
            addMapping("TG", 1, 1, "TG-BoldItalic")
            return "TG", "TG-Bold", "TG-Italic"
    return "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"


REGULAR, BOLD, ITALIC = _register()
