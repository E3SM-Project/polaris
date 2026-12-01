# Unified Mesh: Repairing Short Ocean and Sea-Ice Edges After JIGSAW

date: 2026/11/30

Contributors:

- Xylar Asay-Davis
- Claude

## Summary

Two lengths set the forward-run time steps on a unified mesh: the shortest
edge between two ocean cells (`dcEdge`) for the ocean, and the shortest cell
side in the sea-ice domain (`dvEdge`) for sea ice on its B-grid. The
`topo/cull` step guards both against floors relative to the finest ocean
background ([dcEdge noise design](unified_mesh_dc_edge_noise.md)). About a
quarter of `u-oi30-lr10` base meshes fail the `dcEdge` floor, and which
ones depends only on the mesh JIGSAW happens to produce on a given machine
and thread count
([#918](https://github.com/E3SM-Project/polaris/issues/918)). The `dvEdge`
floor, 0.35, passes, but only because it sits below the 0.37 to 0.48 that
JIGSAW leaves.

This design adds a check and a local repair to the unified base-mesh step,
right after JIGSAW. Short ocean edges are collapsed, and the triangles
around short sea-ice cell sides are re-optimized with a cost that sees
them. Every node away from a repair is pinned, so JIGSAW re-optimizes only
the few cells around each one. A mesh that still fails a floor stops the
workflow with an error that locates the defect.

Success means every unified base mesh passes the cull's floors on every
machine, without lowering the `dcEdge` floor, removing the river
constraints or changing JIGSAW. The `dvEdge` floor rises from 0.35 to 0.45,
and the shortest sea-ice cell side from about 0.40 to 0.50. A mesh that
needs no repair is unchanged.

## Diagnosis

Short `dcEdge` sit in small compressed patches, usually two adjacent
pentagons. In the worst mesh screened, the patch is 2,066 km from the
nearest river constraint, and every edge at both endpoints of the short
edge is 0.64 to 0.85 of h. Short `dvEdge` come from two triangles whose
opposite angles add up to nearly 180 degrees, which puts their
circumcenters, the ends of the cell side, close together. Almost all of
them touch a pentagon or heptagon.

> **Rationale.** JIGSAW's optimizer activates a node only when it moved
> recently or an adjacent triangle scores at or below `optm_qlim` on its
> cost function. Every triangle around the failing `dcEdge` scores 0.938 or
> more against a `qlim` of 0.9375 on the default, shape-only `area-len`
> cost, so the patch is never activated. The optimizer's edge collapse
> ("zip") does compare edge length with h, but it only visits triangles
> with a recently moved node, so it never sees the patch either. The two
> triangles around a short `dvEdge` also score above `qlim` on `area-len`,
> which does not penalize the large angle pair.
>
> River constraints make short `dcEdge` more common without being near
> them. With constraints, about 6 of 26 `u-oi30-lr10` meshes fail the
> floor; without, none of 15. A mesh without constraints also has about a
> quarter fewer pentagons and heptagons in the ocean. Removing the
> constraints is a separate question about what they buy the river model.

## Requirements

### Requirement: Every unified base mesh meets the ocean and sea-ice floors

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The shortest edge between two ocean cells of a unified base mesh shall be
at least the cull's `dcEdge` floor, 0.70 of the finest ocean background
resolution. The shortest cell side in the sea-ice domain shall be at least
the cull's `dvEdge` floor, 0.45 of the side of a regular hexagon at the
finest ocean background. Both shall hold on every supported machine and
thread count, without lowering the `dcEdge` floor.

### Requirement: A mesh that cannot meet a floor fails at the base-mesh stage

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

If the base-mesh step cannot bring the shortest ocean edge or sea-ice cell
side up to its floor, it shall stop with an error naming the length, its
location and the floor. It shall not try a different mesh in its place.

### Requirement: Repairs are local

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Cells away from a repaired defect shall be unchanged, and so shall the
mesh's alignment with the river network. A mesh with no edge below either
repair threshold shall be identical to the mesh the workflow produced
before this design.

### Requirement: The cost is small

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A repair shall cost much less than generating the mesh again.

## Algorithm Design

### Algorithm Design: Every unified base mesh meets the ocean and sea-ice floors

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The check runs on JIGSAW's triangulation. Its edges are the MPAS `dcEdge`,
and the arcs between the spherical circumcenters of each edge's two
triangles are the MPAS `dvEdge`. An ocean node is in the sizing field's
`effective_ocean_mask` or a neighbor of a node that is. An ocean edge has
both nodes in the ocean. A sea-ice edge has at least one, as a coastline
cell side does. The `dcEdge` ratio is the edge length over the
finest `ocean_background_cell_width` at the midpoints of ocean edges. The
`dvEdge` ratio is the cell side over the side of a regular hexagon,
`background / sqrt(3)`, at the finest background of sea-ice edges. These
are the quantities the cull checks.

Each round repairs `dcEdge`, then `dvEdge`:

1. Collapse ocean edges with a `dcEdge` ratio below 0.75 to their
   midpoints, shortest first. Skip an edge that touches the one-ring of an
   earlier collapse in the same round, or whose collapse would not leave a
   valid triangulation. Leave free the nodes within 3 rings of a collapse.
   Run JIGSAW's optimizer with the original settings.
2. Leave free the nodes within 2 rings of the four nodes around each
   sea-ice edge with a `dvEdge` ratio below 0.50. Run JIGSAW's optimizer
   with the `skew-cos` cost and a `qlim` of 0.97.

Both passes pin every other node and every node on a river constraint, and
run JIGSAW with mesh generation off (`MESH_ITER=0`) from the current mesh.
Rounds repeat until no edge is below either threshold, or for at most 3
rounds.

> **Rationale.** The cull decides which cells are ocean from the
> topography remapped to the mesh, and keeps some coastline cells whose
> centers the sizing field puts on land. On all five unified meshes, those
> cells were neighbors of a sizing-field ocean node and no farther, and
> one of them had a sea-ice cell side of 0.437 that the sizing-field mask
> alone missed (Testing).
>
> The collapse is the zip JIGSAW would have done had it
> visited the patch. The resulting triangles are badly shaped, so JIGSAW
> activates them and its optimizer, flips, zips and splits finish the job.
> `skew-cos` penalizes the large angle pair behind a short cell side, and a
> `qlim` of 0.97 activates the triangles the original optimization left
> alone. Used on the whole mesh, that setting shortens `dcEdge` enough to
> fail the floor in 2 of 10 meshes; confined to small patches, it does not
> (Testing). Each threshold sits above its floor so that the cull's check
> keeps a margin. JIGSAW pins any node whose `IDtag` is negative in an
> initial mesh, and pins both nodes of every constraint edge.

### Algorithm Design: A mesh that cannot meet a floor fails at the base-mesh stage

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

After the last round, the step raises an error if the shortest ocean
`dcEdge` is below 0.70 or the shortest sea-ice `dvEdge` below 0.45. An edge
between a floor and its repair threshold is logged and accepted.

### Algorithm Design: Repairs are local

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Only the free nodes can move. A collapse never moves a node on a river
constraint: if one end of the edge is on a constraint, the edge collapses
onto that node, and an edge with both ends on constraints is not
collapsed. When no edge is below either threshold, JIGSAW is not run again
and the mesh file is left as it was.

### Algorithm Design: River constraints stay clear of the effective ocean

Date last modified: 2026/12/01

Contributors: Xylar Asay-Davis, Claude

Before JIGSAW runs, the base-mesh step drops every river constraint edge
with a node in the sizing field's effective ocean or within
`base_mesh_clip_distance_km` of it.

> **Rationale.** The river clip measures that distance from the fine-scale
> coastline, but the effective ocean can reach farther inland. With
> `drainage_area_multiplier = 10` on `u-oi6to18-lr12p5`, a river came within
> about 12 km of such ocean in Mauritania, and the repair could not move its
> pinned nodes past a `dvEdge` ratio of 0.400. Dropping these edges removes
> 0.4% of that mesh's constraints. The river clip cannot use the effective
> ocean, because the sizing field is built from the clipped rivers.

### Algorithm Design: Non-Delaunay river constraints are flipped

Date last modified: 2026/12/01

Contributors: Xylar Asay-Davis, Claude

Each round first finds river constraint edges that are not Delaunay: the
node opposite the edge in one triangle is inside the other triangle's
circumcircle. Each is flipped to the other diagonal of its two triangles,
which is not a constraint, unless the two triangles do not form a convex
quadrilateral or touch another flip. The mesh is then re-optimized around
each flip with the same free rings as a `dvEdge` repair. The step fails if
any remain after the last round.

> **Rationale.** JIGSAW cannot flip a constraint edge or move its nodes.
> Across a non-Delaunay edge the two circumcenters are on the wrong sides
> of each other, so the MPAS cells on either side fold, and the MPAS mesh
> converter writes a cell that neighbors itself. With
> `drainage_area_multiplier = 10` on `u-oi6to18-lr12p5`, one such edge, on
> a river in Somalia, failed the base mesh's polygon check. A flip gives up
> river alignment along one edge.

### Algorithm Design: The cost is small

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Each optimize-only pass reads and writes the whole mesh but moves only the
free nodes. On `u-oi30-lr10` (1.9 million nodes, 16 threads) a pass takes
about 18 s, and on `u-oi6to18-lr25` (4.5 million nodes) about 40 s, against
about 250 s and 500 s to generate those meshes.

## Implementation

### Implementation: Every unified base mesh meets the ocean and sea-ice floors

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

- A new module, `polaris/mesh/spherical/unified/edge_repair.py`, holds the
  measurement, the collapse, the pinning and the repair loop.
- `QuasiUniformSphericalMeshStep.run()` gains a `postprocess_jigsaw_mesh()`
  hook between JIGSAW and the MPAS conversion, a no-op by default.
  `UnifiedBaseMeshStep` overrides it to run the repair, passing the step's
  JIGSAW options so every pass uses the original run's geometry, sizing
  field and thread count.
- A new `[unified_base_mesh]` section in `unified_mesh.cfg` holds the two
  floors, `min_dc_edge_abs_ratio` (0.70) and `min_dv_edge_abs_ratio`
  (0.45); the repair thresholds, `dc_edge_repair_ratio` (0.75) and
  `dv_edge_repair_ratio` (0.50); the rings, `dc_edge_repair_rings` (3) and
  `dv_edge_repair_rings` (2); the `dvEdge` optimizer settings,
  `dv_edge_repair_optm_cost` (`skew-cos`) and `dv_edge_repair_optm_qlim`
  (0.97); `edge_repair_max_rounds` (3); and `edge_repair_ocean_rings`
  (1), the rings of nodes beyond the sizing field's ocean that count as
  ocean.
- `[cull_mesh]` `min_dv_edge_abs_ratio` rises from 0.35 to 0.45. Both
  floors must match the cull's options of the same names.

### Implementation: A mesh that cannot meet a floor fails at the base-mesh stage

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The step logs the shortest ocean `dcEdge` and sea-ice `dvEdge` before and
after each round. The error gives each failing length, its ratio, latitude
and longitude.

### Implementation: Repairs are local

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Each pass writes its initial mesh, JIGSAW config, log and output beside the
original mesh, as `mesh_repair_<round>_<dc|dv>_init.nc`,
`opts_repair_<round>_<dc|dv>.jig` and `mesh_repair_<round>_<dc|dv>.nc`.
The unrepaired mesh is kept as `mesh_unrepaired.nc`, and the repaired mesh
takes the original mesh's name, so the MPAS conversion is unchanged.

### Implementation: The cost is small

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The step logs each pass's JIGSAW wall time.

## Testing

### Testing and Validation: Every unified base mesh meets the ocean and sea-ice floors

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Unit tests build a small JIGSAW mesh, plant a short edge or a short cell
side, and check that the repair lifts it above the floor. Another checks
the measured `dvEdge` against SciPy's spherical Voronoi diagram, and
another that every unified mesh's floors match the cull's. Integration
validation rebuilds the unified meshes on several machines and checks that
the cull's guards pass.

A screen on existing JIGSAW meshes from Chrysalis repaired `dcEdge` with
the settings above:

| meshes | edges collapsed per mesh | shortest `dcEdge` ratio, before | after | rounds |
| --- | --- | --- | --- | --- |
| 4 failing or near-miss `u-oi30-lr10` | 1 to 8 | 0.586 to 0.709 | 0.750 to 0.779 | 1 |
| 10 `u-oi30-lr10`, threshold 0.80 | 23 to 41 | 0.643 to 0.784 | 0.800 to 0.801 | 1 to 2 |

And `dvEdge`, on one `u-oi30-lr10` and one `u-oi6to18-lr25` mesh:

| optimizer | threshold | shortest `dvEdge` ratio after | sides left below threshold | rounds |
| --- | --- | --- | --- | --- |
| `area-len`, `qlim` 0.9375 (control) | 0.50 | 0.413, 0.407 | 57, 76 | 3 |
| `area-len`, `qlim` 0.99 | 0.50 | 0.500, 0.466 | 0, 2 | 3 |
| `skew-cos`, `qlim` 0.97 | 0.50 | 0.500, 0.500 | 0, 0 | 1 |
| `skew-cos`, `qlim` 0.97 | 0.55 | 0.519, 0.533 | 10, 3 | 3 |
| `skew-cos`, `qlim` 0.97 | 0.60 | 0.520, 0.538 | 68, 85 | 3 |

The meshes started at 0.400 and 0.414. Asking for more than 0.50 stalls at
0.52 to 0.54, which is why the threshold is 0.50 and the floor 0.45.

On Perlmutter, the cull of `u-oi6to18-lr25` failed the `dvEdge` floor at
0.437 when only nodes in the sizing field's mask counted as ocean. On all
five unified meshes, every cell the cull kept was in that mask or next to
a node in it, and every edge the cull checked had a node within one ring
of it. Hence `edge_repair_ocean_rings` is 1.

### Testing and Validation: A mesh that cannot meet a floor fails at the base-mesh stage

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Unit tests set the repair rounds to zero and check that a planted short
edge, or a planted short cell side, raises an error naming its floor.

### Testing and Validation: Repairs are local

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Unit tests check that a collapse leaves a closed triangulation with one
node and two triangles fewer, that only nodes within the ring limit and off
the constraints are left free, and that nodes far from a planted defect do
not move. A mesh with no short edge is checked to be left byte-for-byte as
JIGSAW wrote it. In the screen, no pinned node moved by as much as a meter.
The `dcEdge` repair left `dvEdge` unchanged. The `dvEdge` repair at a
threshold of 0.50 left the shortest `dcEdge` of the `u-oi6to18-lr25` mesh
at 0.752. At higher thresholds, with patches of tens of thousands of nodes,
it put up to 11 ocean edges below 0.75, which the next round's `dcEdge`
pass repairs.

### Testing and Validation: The cost is small

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The screen timings are under Algorithm Design. The step's log records each
pass's wall time.

## Decisions

- **Lower the `dcEdge` floor.** Rejected. Edges this short force a lower CFL
  number in unified-mesh testing.
- **Rebuild with an independent draw until the floors pass.** Rotating the
  sizing field and constraints by whole grid cells before JIGSAW, and
  rotating the mesh back, gives independent meshes. Rejected as the fix: it
  costs a full mesh generation per try, about 1.3 times on average and 3 to
  4 times when unlucky. The failure rate also grows with the number of
  ocean edges at the finest resolution, so it scales badly to larger
  meshes. It is also not kept as a fallback (requirement on failure).
- **A random seed in JIGSAW.** Only a cleaner way to get a new draw, so
  rejected with the previous item.
- **JIGSAW settings on the whole mesh.** A higher `optm_qlim`, with or
  without the `skew-cos` cost, lengthens the shortest `dvEdge` but shortens
  `dcEdge`: at 0.97 and 0.99, 2 of 3 and 3 of 3 meshes fail the `dcEdge`
  floor, and `skew-cos` with 0.97 fails 2 of 10. More optimizer iterations
  do nothing, since it converges by iteration 8. The `dvEdge` repair uses
  the same settings, but only on small patches.
- **jigsaw-python's `jitter()`.** It deletes nodes in triangles with large
  valence defects and re-meshes the whole sphere from the rest. Rejected:
  it targets valence rather than length, and each pass is a full mesh
  generation.
- **Activate nodes by edge length inside JIGSAW.** This is the fix at the
  source for `dcEdge`. It needs a JIGSAW change and release, and is not
  pursued while whether to keep the river constraints, which cause most of
  these defects, is open.
- **A higher `dvEdge` floor.** Rejected for now: the repair reaches 0.50 in
  one round, but stalls at 0.52 to 0.54 when asked for more, which leaves
  no margin for a floor of 0.50.
- **Remove or thin the river constraints.** This would also remove most
  `dcEdge` failures. Whether the constraints are worth their cost to mesh
  quality is a separate question about the river model.
- **Cache vetted meshes for downstream testing.** This would keep testing
  off mesh generation entirely. Deferred until the unified base-mesh
  workflow settles.
