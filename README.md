# Site Analysis Tool

A Holmes Miller in-house tool that makes site analysis Diagrams for RIBA Stages 0–2. Every Diagram has to be technically accurate and look good enough to present. It runs as a small web app on your own machine.

- What the words mean: [CONTEXT.md](CONTEXT.md)
- Decisions and why we made them: [docs/adr](docs/adr)
- House Style v1: the colours, line weights and type every Diagram uses are in [src/site_analysis/style.py](src/site_analysis/style.py)

## Set up (once)

You need Python 3.12 and Microsoft Edge. Edge prints the PDFs and comes with Windows. HK Grotesk Pro must be installed, as it is on HM machines.

Get the code from GitHub, then work in that folder:

```powershell
git clone https://github.com/yida-hm/site-analysis-tool.git
cd site-analysis-tool
```

The Python environment lives outside OneDrive, so OneDrive doesn't try to sync thousands of library files.

```powershell
py -3.12 -m venv "$env:USERPROFILE\.venvs\site-analysis-tool"
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m pip install -e ".[dev,ifc]"
```

The `ifc` part installs ifcopenshell (about 50 MB), needed only to import Revit models as IFC.

## Run

```powershell
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m site_analysis
```

Your browser opens at http://127.0.0.1:8765.

The **Light / Dark / Auto** switch at the top of the panel sets the interface colours in that browser. Auto follows the computer's own setting. In Dark, the base map is turned round to light streets on dark. Diagrams aren't affected: they always preview and export on white paper.

Then work through the steps in the panel:

1. **Appraisal:** create a new one in the project folder, or open an existing one.
2. **Site:** draw the red line on the map, or import it as DXF (in British National Grid), KML or GeoJSON.
3. **Study Area:** set how far around the Site the analysis reaches.
4. **Context:** fetch OpenStreetMap data and NaPTAN stops. They're kept as dated snapshots inside the Appraisal.
5. **Data:** optional imports (wind, ground levels, Surveys and MasterMap, 3D models, historic maps), and building heights to check.
6. **Annotations:** draw Zones (Constraint or Opportunity), Arrows, Desire Lines, Key Views, Labels and Markers.
7. **Diagrams:** pick a Diagram and its options, preview, then export at any Frame. Each export writes an SVG, a PDF and a PNG to the Appraisal's `exports` folder. **Building outlines** switches every Diagram in the Appraisal between Fine (the House Style) and Bold (as the Charleston report: white buildings with black edges in 3D, and a heavy outline round the Site's buildings and any Proposal).
8. **Animations:** make a video. It's saved in `exports` too.

## Sign-in, and using it from other machines

With no accounts, the tool answers only to the PC it runs on. To let other people use it, add an account for each of them on that PC. You'll be asked for the password twice, and nothing shows as you type:

```powershell
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m site_analysis add-user jo.bloggs
```

- Once any account exists, everyone signs in, on that PC too.
- `users` lists the accounts and `remove-user jo.bloggs` removes one. `add-user` with an existing name sets a new password.
- Accounts are kept in `%USERPROFILE%\.site-analysis\users.json`, with the passwords stored only as hashes.
- You stay signed in for 7 days, until you sign out, or until the tool restarts.
- Five wrong passwords for one name lock that name for 15 minutes.

To open the tool to the office network, start it with `--host 0.0.0.0`. It refuses to start this way while there are no accounts.

```powershell
& "$env:USERPROFILE\.venvs\site-analysis-tool\Scripts\python.exe" -m site_analysis --host 0.0.0.0
```

Others then open `http://<PC name>:8765`, and the tool prints that address when it starts. The first time, Windows asks whether to let Python through the firewall, and that may need IT. The connection is plain http, so passwords cross the network unencrypted. Use it this way only inside HM's network. To reach it from outside, use an https tunnel or Codespaces.

Everyone signed in shares the one open Appraisal: if one person opens another, it changes for everyone. Files are still saved on the PC running the tool. To get them on your own machine, use **Download** next to the exports count in the Diagrams step, or the links that appear after an export.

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
| Topography | Hillshade, contours, the Site's highest and lowest levels and its fall | Ground levels |
| 3D massing | The site model: ground (optionally exaggerated) cut square, every building at its height | Ground levels, building heights |
| 3D perspective | The same model in perspective from any of eight directions | as above |
| Exploded axonometric | Ground, landscape and water, movement and buildings drawn apart, tied by the red line | as above |
| Constraints | Constraint Zones, Survey utilities and tree root areas, and ground steeper than 1 in 12 | Annotations, Surveys, ground levels |
| Constraints & Opportunities | The synthesis plan: Annotations, the sun path and the prevailing wind, within three Themes | Annotations, NOAA, wind |
| Surveys | Imported Survey drawings, each CAD layer shown as its Theme | Surveys |
| Historic mapping | An old OS map under the Site | A map image you hold, or NLS tiles (licence needed) |
| 4-up | Access, Topography, Environmental and Solar on the site model, four Single Frames across the grid | all of the above |

**Animations** (MP4, 1920 × 1080): the shadows of a day, an orbit of the massing model, and the Themes arriving on the plan in turn.

Ground levels are fetched with the context from open Terrain Tiles (approximate, about ±5 m). For real levels, import a LiDAR or OS Terrain 50 grid (.asc, British National Grid) in the Data step.

Building heights come from OpenStreetMap where it has them; the rest are Estimated by building type, flagged in the preview and the Source Line. Click a building on the map (Data step, Building heights) to set its real height.

Wind data is imported in the Data step: a Met Office MIDAS Open hourly weather observation file (free CEDA account, Open Government Licence), or any CSV with direction and speed columns.

The SVG's top-level groups (Base_map, Site, Labels, Key, Scale_bar and so on) open as named layers in Illustrator.

## Surveys and MasterMap

Import Topographic, Tree and Utility Surveys as DXF, or DWG if the free ODA File Converter is installed. OS MasterMap comes in as GML, DXF or DWG; its buildings replace OpenStreetMap's wherever it covers.

A drawing in British National Grid is placed as it is. A drawing on a local grid, or in millimetres, is placed with two points: click two corners on the drawing, then the same two places on the map. The scale snaps to true (1, or 1:1000 for millimetres).

Each CAD layer is shown as a Theme, as base drawing, or hidden. The tool suggests a Theme from the layer's name, and remembers your choices for each surveyor. A Topographic Survey's spot levels replace the ground levels inside the Site.

## 3D models (SketchUp, Revit)

SketchUp and Revit files can't be read directly, so a model comes in as one of the files they export:

| From | Export | Placed |
|---|---|---|
| SketchUp | File › Export › 3D Model › Google Earth (.kmz), when the model has its location set | by itself |
| SketchUp | File › Export › 3D Model › COLLADA (.dae) | with two points |
| Revit | File › Export › IFC, with shared coordinates on the OS grid | by itself |
| Either | 3DS, OBJ or STL | with two points |

A model on its own origin is placed like a Survey: click two corners on its plan, then the same two places on the map. Millimetre models snap to 1:1000. The model's z = 0 stands on the ground at its middle (an IFC with a map conversion keeps its heights above Ordnance Datum).

Import a model as:
- **Proposal:** drawn white and held by a heavy outline in the 3D Views, white on the plans, and casting shadows in every sun and shadow Diagram.
- **Context:** drawn like the other buildings, replacing the OpenStreetMap buildings that stand where its own buildings (over 2 m tall) stand.

The tool merges a model's triangles into clean faces, so only its real edges are drawn, and outlines each separate piece. Faces under 0.5 m high (paving, grass) are drawn as ground. Hide people, trees and furniture before exporting: they're drawn as they are. Models up to 400,000 triangles are accepted.

## Historic maps

Import a historic map you hold (from a reseller, for example) as an image with its world file (.jgw, .pgw or .tfw), in British National Grid: pick both files together.

The National Library of Scotland's georeferenced OS maps can be fetched as tiles too, but only once HM holds an NLS licence for commercial use (about £200 a year for light use; maps@nls.uk). Tick the box in the Data step when it does. The setting is kept in `%USERPROFILE%\.site-analysis\settings.json`.

## An Appraisal on disk

```
<project folder>/<Appraisal>/
  appraisal.json                Site (British National Grid), Study Area, Jurisdiction, snapshot index
  snapshots/study-<date>.json   OpenStreetMap data exactly as fetched
  snapshots/location-<date>.json
  snapshots/movement-<date>.json   streets, paths and bus, rail and cycle routes
  snapshots/naptan-<date>.csv      NaPTAN stops around the Site
  snapshots/terrain-<date>.npz     ground levels (fetched or imported)
  surveys/<id>.geojson          each Survey placed in British National Grid, with its original file
  exports/                      SVG, PDF and PNG for each Diagram, MP4 for each Animation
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

Context data is © OpenStreetMap contributors, under the Open Database Licence. Stops are from NaPTAN (Department for Transport, Open Government Licence). Ground levels without an import come from Terrain Tiles on AWS Open Data (EU-DEM, SRTM, Environment Agency LiDAR). Every Diagram credits its data in its Source Line.
