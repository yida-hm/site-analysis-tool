"""Export a Diagram as SVG (named layers, for Illustrator), PDF (exact Frame size) and PNG (300 dpi).

PDF printing uses headless Microsoft Edge, which ships with Windows and renders HK Grotesk Pro from
the installed fonts.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pymupdf

EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
PNG_DPI = 300


class ExportProblem(RuntimeError):
    pass


def find_edge():
    for p in EDGE_CANDIDATES:
        if os.path.exists(p):
            return p
    found = shutil.which("msedge")
    if found:
        return found
    raise ExportProblem("Microsoft Edge wasn't found, so PDFs can't be printed. SVG export still works.")


def frame_size(svg):
    import re
    m = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm"', svg)
    return float(m.group(1)), float(m.group(2))


def export(diagram, folder, stem):
    folder = Path(folder).resolve()  # Edge is given a file:// URI, which must be absolute
    folder.mkdir(parents=True, exist_ok=True)
    svg_path = folder / f"{stem}.svg"
    pdf_path = folder / f"{stem}.pdf"
    png_path = folder / f"{stem}.png"
    svg_path.write_text(diagram.svg, encoding="utf-8")

    w, h = frame_size(diagram.svg)
    html_path = folder / f".{stem}.print.html"
    html_path.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        f"@page{{size:{w}mm {h}mm;margin:0}}html,body{{margin:0;padding:0}}svg{{display:block}}"
        f"</style></head><body>{diagram.svg}</body></html>", encoding="utf-8")
    try:
        subprocess.run([find_edge(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={pdf_path}", html_path.as_uri()],
                       check=True, capture_output=True, timeout=180)
    finally:
        html_path.unlink(missing_ok=True)

    with pymupdf.open(pdf_path) as doc:
        if doc.page_count != 1:
            raise ExportProblem(f"Expected one page, Edge printed {doc.page_count}.")
        doc[0].get_pixmap(dpi=PNG_DPI).save(png_path)
    return {"svg": svg_path, "pdf": pdf_path, "png": png_path}
