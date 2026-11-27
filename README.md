# Site Analysis Tool

A Holmes Miller in-house tool that makes site analysis Diagrams for RIBA Stages 0–2. Every Diagram has to be technically accurate and look good enough to present. It runs as a small web app on your own machine.

- What the words mean: [CONTEXT.md](CONTEXT.md)
- What v1 includes, and the build order: [docs/v1-scope.md](docs/v1-scope.md)
- Decisions and why we made them: [docs/adr](docs/adr)
- House Style v1 (signed off): [docs/house-style/house-style-draft-02.pdf](docs/house-style/house-style-draft-02.pdf)

## Set up (once)

You need Python 3.12 and Microsoft Edge. Edge prints the PDFs and comes with Windows. HK Grotesk Pro must be installed, as it is on HM machines.

The Python environment lives outside OneDrive, so OneDrive doesn't try to sync thousands of library files.

```powershell
py -3.12 -m venv "$env:USERPROFILE\.venvs\site-analysis-tool"
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m pip install -e ".[dev]"
```

## Run

```powershell
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m site_analysis
```

Your browser opens at http://127.0.0.1:8765. Then work through the steps in the panel:

1. **Appraisal:** create a new one in the project folder, or open an existing one.
2. **Site:** draw the red line on the map, or import it as DXF (in British National Grid), KML or GeoJSON.
3. **Study Area:** set how far around the Site the analysis reaches.
4. **Context:** fetch OpenStreetMap data. It's kept as a dated snapshot inside the Appraisal.
5. **Diagrams:** preview, then export Location or Figure-ground at any Frame. Each export writes an SVG, a PDF and a PNG to the Appraisal's `exports` folder.

The SVG's top-level groups (Base_map, Site, Labels, Key, Scale_bar and so on) open as named layers in Illustrator.

## An Appraisal on disk

```
<project folder>/<Appraisal>/
  appraisal.json                Site (British National Grid), Study Area, Jurisdiction, snapshot index
  snapshots/study-<date>.json   OpenStreetMap data exactly as fetched
  snapshots/location-<date>.json
  exports/                      SVG, PDF and PNG for each exported Diagram
```

## Accuracy

- All geometry is held in British National Grid.
- GPS and OpenStreetMap coordinates are converted with Ordnance Survey's OSTN15 grid. PROJ downloads it on first use.
- If the grid can't be loaded, the tool falls back to a Helmert transform (accurate to about ±5m) and says so on the Diagram's Source Line.
- Scale bars are true to their printed length, and the tests check this.
- Map up is grid north.

## Tests

```powershell
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m pytest
```

Tests marked `network` need internet. Tests marked `slow` print PDFs with Edge.

## Data credits

Context data is © OpenStreetMap contributors, under the Open Database Licence. Every Diagram credits it in its Source Line.
