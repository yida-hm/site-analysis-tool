# Local web app with a Python engine, not a Revit add-in

The tool runs as a local web app. A browser interface handles drawing or importing the Site, choosing Themes, previewing 2D and 3D Diagrams, and adding Annotations. Behind it, a Python engine fetches and processes data and exports SVG, PDF, PNG and MP4.

A Revit add-in was the obvious alternative, because HML Tools is a pyRevit extension and architects already work in Revit. We rejected it because Revit has no base maps, its graphics are hard to hold to the House Style, and its animation is weak. We also rejected a Python + Blender pipeline: Blender would be a new install, renders slowly, and offers no live preview.

## Consequences

- 3D Diagrams render in the browser (WebGL). The white-model look (soft shadows, ambient occlusion, outlines) has to be achieved there, not in Enscape or Blender.
- An HML Tools button can launch the app later, but the app does not live inside Revit.
- Any machine that runs it needs Python.
