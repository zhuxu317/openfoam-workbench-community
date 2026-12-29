# Geometry Studio examples

These examples are revision recipes consumed by the independent Geometry Studio adapter. They intentionally contain no OpenFOAM dictionaries and never write `constant/polyMesh`.

The current host has gmsh/OpenCASCADE through the configured `viz311` Python environment, so loading an example creates a tessellated BRep preview, STL and patch-map. The official NVIDIA usd-brep adapter is capability-detected separately. If its native `_omni_solid`/`usd_brep` modules are installed, the same session contract can use that adapter for exact BRep/USD export; otherwise the UI keeps it disabled and labels the fallback output `occ-brep+usd-mesh`.

Examples:

- `cylinder-wind-tunnel`: box minus cylinder; assign inlet/outlet/walls/cylinder faces.
- `t-junction-manifold`: three cylinders fused into a manifold with multiple inlets.
- `heat-sink-fin-block`: base and repeated fins fused into a compact heat sink.
- `backward-facing-step`: separated flow and recirculation behind a sudden expansion.
- `lid-driven-cavity`: square cavity for the canonical moving-lid benchmark.
- `flow-past-sphere`: external flow and wake around a spherical obstacle.
- `sudden-expansion-channel`: internal flow through a narrow-to-wide channel.
- `pipe-bend`: a fused 90-degree bend for secondary-flow studies.

Recommended flow: load → inspect tree/preview → assign patch names → validate → commit revision → Import to Workbench. Import is the only step that marks the existing mesh stale, and it requires explicit confirmation.
