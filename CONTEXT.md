# Site Analysis

An in-house Holmes Miller tool that produces site analysis diagrams and animations for RIBA Stages 0–2 (Strategic Definition, Preparation & Briefing, Concept Design). Every output must be both technically accurate and visually good. HM staff run the tool. The diagrams appear in client-facing design reports.

## Language

### Qualities

**Technical**:
The factual accuracy of an output. Everything it shows comes from real, citable data about the site.
_Avoid_: Engineering, data-driven

**Aesthetic**:
The visual quality of the output itself: composition, line weight, colour, typography. It is a standard every output must meet. It is not something the tool analyses about the site.
_Avoid_: Townscape analysis, character appraisal (those describe the site, not the output)

**Illustrative**:
Shows real data graphically without simulating physics. Example: wind arrows weighted by how often the wind comes from each direction at the nearest weather station.
_Avoid_: Simulated, modelled, CFD

**Estimated**:
A value the tool inferred rather than measured, such as a building height taken from a default for its building type. It is flagged in the preview, can be overridden, and is noted in the Source Line.
_Avoid_: Assumed, approximate, guessed

### Records

**Appraisal**:
The saved, reopenable record for one Site. It holds the boundary, the Study Area, imported Surveys, Annotations, a dated snapshot of the data, and the Diagrams. It lives in the project's folder.
_Avoid_: Project (that means the HM job), analysis, session, file

**Survey**:
A consultant's drawing imported into an Appraisal, such as a topographic, tree or utility survey. Its layers are mapped to Themes.
_Avoid_: Underlay, xref, CAD import

**Model**:
A 3D model imported into an Appraisal from SketchUp or Revit (through an export such as COLLADA, KMZ or IFC). It is either a Proposal or Context.
_Avoid_: Mesh, 3D file, SketchUp (that is the program, not the thing imported)

**Proposal**:
A Model of what HM proposes to build. Diagrams draw it white, held by a heavy outline, and it casts shadows.
_Avoid_: Scheme, design, new build (all fine in conversation; in the tool the word is Proposal)

**Context Model**:
A Model of what already stands around the Site. It replaces the OpenStreetMap buildings it covers.
_Avoid_: Existing model, base model

### Place

**Site**:
The land under study, defined by a red-line boundary that is either drawn or imported.
_Avoid_: Plot, parcel, red line (the red line is the Site's boundary, not the Site)

**Study Area**:
The adjustable zone around the Site that Diagrams draw their context from.
_Avoid_: Context area, buffer, catchment

**Jurisdiction**:
Scotland or England. It decides which data sources and which planning regime apply to a Site.
_Avoid_: Region, country, nation

**Catchment**:
The area a service, such as a school, draws its users from. A client or authority supplies it as data.
_Avoid_: Walking distance, isochrone

**Isochrone**:
The area reachable from the Site within a given number of minutes along the real path network, on foot or by bike. It is never a circle.
_Avoid_: Walking radius, walking distance circle, catchment

### Synthesis

**Constraint**:
A condition that limits where or how the Site can be developed, such as a flood zone, a root protection area or a utility offset.
_Avoid_: Restriction, limitation, issue

**Opportunity**:
A condition the design can exploit, such as a southern aspect or a link into the path network. It is always an Annotation, because it is judgement.
_Avoid_: Potential, benefit, strength

**Constraints & Opportunities Plan**:
The Diagram that sums up the analysis by combining Constraint Themes with Opportunity Annotations.
_Avoid_: C&O, SWOT, summary plan

### Outputs

**Theme**:
One topic of site information, such as prevailing wind, public transport or topography.
_Avoid_: Layer, topic, category

**View**:
How a Diagram is projected: 2D plan, 3D axonometric or 3D perspective.
_Avoid_: Camera, projection

**Diagram**:
One or more Themes, drawn in a View, in the House Style, as a still graphic.
_Avoid_: Map, drawing, plot, image

**Animation**:
A Diagram that unfolds over time, such as shadows moving through a day or Themes building up in sequence.
_Avoid_: Video, movie, flythrough (a flythrough is one kind of Animation)

**Frame**:
A fixed-size slot that a Diagram is exported to fit exactly. The slots are Full (299 × 186mm), Half (198 × 185mm), Half-short (198 × 143mm) and Single (97 × 83mm) on the A3 report grid, plus 16:9 for presentations and Animations.
_Avoid_: Viewport, artboard, panel

**Source Line**:
The credit printed on every Diagram, listing each data source it uses and the date that data was retrieved.
_Avoid_: Copyright notice, attribution, footer

**House Style**:
The single, centrally defined Holmes Miller graphic standard (palette, line weights, typography, symbols) that every Diagram follows.
_Avoid_: Template, theme (Theme means a topic)

**Building Outlines**:
An Appraisal-wide choice of how buildings are edged in every Diagram: Fine (the House Style) or Bold (as the Charleston report).
_Avoid_: Line style, pen weight

**Annotation**:
A mark an architect adds to a Diagram, such as a desire line, a key view or a note. It records judgement, not data.
_Avoid_: Markup, overlay, redline

**Desire Line**:
An Annotation showing the route people naturally want to take to or across the Site.
_Avoid_: Pedestrian route (that means the existing path network, which is data)
