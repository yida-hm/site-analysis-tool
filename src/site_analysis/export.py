"""Export a Diagram as SVG (named layers, for Illustrator), PDF (exact Frame size) and PNG (300 dpi).

PDF printing uses headless Microsoft Edge, which ships with Windows and renders HK Grotesk Pro from
the installed fonts. Each print gets its own throwaway Edge profile, so it never waits on an Edge window the
architect has open.
"""
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pymupdf

EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
PNG_DPI = 300
PRINT_TIMEOUT_S = 180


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
    m = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm"', svg)
    return float(m.group(1)), float(m.group(2))


def _complete(pdf):
    try:
        with open(pdf, "rb") as f:
            f.seek(max(0, pdf.stat().st_size - 2048))
            return b"%%EOF" in f.read()
    except OSError:
        return False


def print_pdf(html_path, pdf_path, timeout=PRINT_TIMEOUT_S):
    """Print an HTML file to PDF with headless Edge. Done when the PDF is complete, even if Edge lingers."""
    pdf_path = Path(pdf_path)
    pdf_path.unlink(missing_ok=True)
    profile = tempfile.mkdtemp(prefix="site-analysis-edge-")
    proc = subprocess.Popen([find_edge(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                             "--no-first-run", "--disable-extensions", f"--user-data-dir={profile}",
                             f"--print-to-pdf={pdf_path}", Path(html_path).as_uri()],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if proc.poll() is not None or (pdf_path.exists() and _complete(pdf_path)):
                break
            time.sleep(0.3)
    finally:
        if proc.poll() is None:
            time.sleep(0.5)
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)
    if not (pdf_path.exists() and _complete(pdf_path)):
        raise ExportProblem("Edge didn't finish printing the PDF. Try again; the SVG was saved.")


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
        print_pdf(html_path, pdf_path)
    finally:
        html_path.unlink(missing_ok=True)

    with pymupdf.open(pdf_path) as doc:
        if doc.page_count != 1:
            raise ExportProblem(f"Expected one page, Edge printed {doc.page_count}.")
        doc[0].get_pixmap(dpi=PNG_DPI).save(png_path)
    return {"svg": svg_path, "pdf": pdf_path, "png": png_path}
