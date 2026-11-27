"""Diagram builders. Each takes an Appraisal and a Frame and returns a Diagram (SVG plus metadata)."""
from . import figure_ground, location

BUILDERS = {
    "location": location.build,
    "figure-ground": figure_ground.build,
}
