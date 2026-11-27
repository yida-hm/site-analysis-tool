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
4. **Context:** fetch OpenStreetMap data and NaPTAN stops. They're kept as dated snapshots inside the Appraisal.
5. **Data:** optional imports (wind), and building heights to check.
6. **Diagrams:** pick a Diagram and its options, preview, then export at any Frame. Each export writes an SVG, a PDF and a PNG to the Appraisal's `exports` folder.

## Diagrams

| Diagram | Shows | Data |
|---|---|---|
| Location | The Site in its town, at 1:25 000 or 1:50 000 | OpenStreetMap |
| Figure-ground | Every building in Ink | OpenStreetMap |
| Isochrones | 5, 10 and 20 minute walks on the real network | OpenStreetMap |
| Public transport | Bus routes, stops (with the routes that call there), stations, 5 and 10 minute walks | NaPTAN, OpenStreetMap |
| Footpath network | Footpaths, cycle paths, the National Cycle Network and core paths | OpenStreetMap |
| Sun and shadow | Shadows at a date and time, with the sun's direction | NOAA solar algorithm, building heights |
| Sun and shadow: standard frames | 21 March, June and December at 09:00, 12:00 and 15:00 on one sheet | as above |
| Sun hours | Hours of direct sun across the Site and 120 m round it, with the BRE 2-hour line | as above |
| Prevailing wind | Arrows weighted by frequency, the annual rose and the four seasons | Imported wind data |

Building heights come from OpenStreetMap where it has them; the rest are Estimated by building type, flagged in the preview and the Source Line. Click a building on the map (Data step, Building heights) to set its real height.

Wind data is imported in the Data step: a Met Office MIDAS Open hourly weather observation file (free CEDA account, Open Government Licence), or any CSV with direction and speed columns.

The SVG's top-level groups (Base_map, Site, Labels, Key, Scale_bar and so on) open as named layers in Illustrator.

## An Appraisal on disk

```
<project folder>/<Appraisal>/
  appraisal.json                Site (British National Grid), Study Area, Jurisdiction, snapshot index
  snapshots/study-<date>.json   OpenStreetMap data exactly as fetched
  snapshots/location-<date>.json
  snapshots/movement-<date>.json   streets, paths and bus, rail and cycle routes
  snapshots/naptan-<date>.csv      NaPTAN stops around the Site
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

Context data is © OpenStreetMap contributors, under the Open Database Licence. Stops are from NaPTAN (Department for Transport, Open Government Licence). Every Diagram credits its data in its Source Line.
