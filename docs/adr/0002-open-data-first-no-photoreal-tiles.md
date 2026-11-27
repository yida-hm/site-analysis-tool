# Open data first, MasterMap imported, no photorealistic 3D tiles

Context comes from open data: OpenStreetMap, NaPTAN, LiDAR, OS Terrain 50 and ERA5. OS MasterMap is imported from the file HM already buys for each project rather than downloaded by the tool. Aerial imagery comes from a licensed imagery service, credited on the Diagram, never from screenshots.

We rejected Google's photorealistic 3D tiles, even though they look impressive. They are photographic rather than diagrammatic, so they can't be held to the House Style's white-model look. Their terms also restrict how derived images can be used.

We don't download MasterMap ourselves because HM already holds a per-project licence through its purchase. A second route would mean a second licence.

## Consequences

- In much of Scotland, where LiDAR coverage is patchy and OpenStreetMap rarely records building heights, many heights will be Estimated. They have to be flagged and overridable.
- Without a MasterMap file, Site-scale plans fall back to OpenStreetMap linework, which is less precise.
