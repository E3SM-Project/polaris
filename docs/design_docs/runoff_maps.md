# Snow-Capping Runoff Maps for Unified Meshes

Creation date: 2026/11/30

Contributors:

- Xylar Asay-Davis
- Claude

## Summary

Polaris will build the map that carries snow-capping runoff from E3SM's
runoff model to the ocean. This is the ice runoff that ELM makes from
snowfall beyond its snow cap. Today runoff maps are made outside Polaris
with Fortran tools: a nearest-neighbour map, then smoothing within a fixed
radius. Each unified mesh so far (u01, u04 and u05) uses one map, smoothed
within 50 km, for both liquid and solid runoff.

That map concentrates ice runoff far too much, above all in Antarctica.
These meshes have no ice-shelf cavities, so their ocean ends at the
ice-shelf front. On u01, a narrow embayment in the front of the Ross Ice
Shelf has 1,470 km² of ocean and receives the capped snow of about
620,000 km² of ice sheet. In the v4arc ne256 run it received about 60 m/yr
of ice runoff. The ocean melts that ice, frazil forms, and sea ice builds
to as much as 100 m thick.
MPAS-Seaice crashed there, with ice moving at 10 to 18 m/s
([E3SM-Project/E3SM#9214](https://github.com/E3SM-Project/E3SM/issues/9214)).
That is several times the upper bound of about 3 m/s that Andrew Roberts
suggests for sea-ice CFL estimates; GPS and buoy arrays have recorded
drift of about 2 m/s. Across Antarctica, the thickest sea ice in the run
sits at hot spots of the same kind. The Northern Hemisphere has weaker
ones: Sermilik Fjord in East Greenland received about 30 m/yr of ice
runoff and built sea ice 22 m thick, and the hemisphere's thickest ice,
39 m, is in Southeast Alaska next to an ice-runoff hot spot.

The new map spreads snow-capping runoff through the ocean only as far as
needed to keep its concentration under a limit. The step is written in
Python and runs in the
[component-inputs workflow](e3sm_init_component_inputs.md).

River runoff keeps its current map. Nothing in the coupled runs so far
calls for limiting its horizontal concentration. How it enters the ocean
column is an Omega question
([E3SM-Project/Omega#732](https://github.com/E3SM-Project/Omega/issues/732)).
[E3SM-Project/E3SM#8841](https://github.com/E3SM-Project/E3SM/pull/8841)
fits this split: inside an equatorial band, it turns capped snow into
surface runoff, which MOSART routes with the rivers.

Success means a conservative snow-capping map for each of u01, u04 and u05
whose concentration stays under the configured limit everywhere, with a
diagnostic that shows it. A coupled run with these maps should not build
tens of meters of sea ice at runoff hot spots, and its sea ice should stay
under about 3 m/s there. Where data icebergs replace ice runoff, the map
should have no effect.

## Background

**Concentration factor.** Suppose runoff is produced at a uniform rate over
the land. An ocean cell's concentration factor is its runoff flux density
divided by that rate. Equivalently, it is the land area that drains into
the cell per unit of the cell's own area.

**How runoff reaches the ocean on u01.**

1. ELM caps snow at 1 m water equivalent. Snowfall beyond the cap becomes
   ice runoff.
2. MOSART sends ice runoff straight to the outlet of its basin. Every
   Antarctic cell is its own outlet, so Antarctic ice runoff is not
   routed. Greenland drains to about 4,300 outlets, with catchments of up
   to 211,000 km².
3. The coupler maps runoff to the nearest ocean cell, then smooths it with
   a Gaussian (standard deviation 100 km) cut off at 50 km.
4. The ocean adds ice runoff as surface freshwater and takes its latent
   heat of melting from the ocean. MPAS-Ocean and Omega do the same.

**Data icebergs.** With data icebergs on (`MPASO_ICEBERG`), the sea-ice
model adds iceberg melt from a climatology, and Antarctic ice runoff is
removed. In B cases, MPAS-Ocean zeroes ice runoff in ocean cells south of
57°S and can scale iceberg melt by the total it removed. In G cases, DROF
zeroes it in runoff cells south of 60°S. Unified meshes have no iceberg
climatology yet, so their runs take Antarctic ice runoff at the coast.

Under nearest-neighbour mapping, an ocean cell collects the runoff of all
land closer to it than to any other ocean cell. An embayment reaching back
into an ice-shelf front is the nearest ocean for a wide wedge of the
interior. Measured on u01, where "Ross inlet" is the embayment above:

| location | concentration factor | with 250 km spreading* |
| --- | --- | --- |
| Ross inlet, mean of 45 cells | 419 | 11 |
| Ross inlet, maximum | 881 | 11 |
| 69.9°S, 39.1°E (worst in Antarctica) | 1,016 | 17 |
| McMurdo Sound | 825 | 30 |
| 81.0°N, 22.3°W (worst in Greenland) | 153 | |

\* An estimate: the current field re-spread within 250 km of straight-line
distance, with a 1,250 km e-folding scale, as E3SM v3's maps did poleward
of 58°.

## Open Questions

1. Until unified meshes have data icebergs, should Antarctic runoff follow
   an iceberg-melt climatology within its footprint? E3SM v3 used the
   Merino et al. (2016) climatology with data icebergs. Polaris has no such
   climatology for unified meshes yet.
2. Should the step also map JRA55-do ice runoff for G cases? u01 has a
   JRA025 map built the same way as its runoff-model map.

## Requirements

### Requirement: Runoff is conserved.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

All snow-capping runoff that leaves the runoff model arrives in the
ocean, measured with the cell areas the coupler uses.

### Requirement: Runoff stays in the ocean it can reach.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Runoff only reaches ocean cells connected through the ocean to where it
first enters. It never crosses land.

### Requirement: Runoff concentration is bounded.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

For a reference runoff field, no ocean cell receives snow-capping runoff
at a concentration factor above a configurable limit.
Runoff from a small catchment stays near where it enters the ocean.

### Requirement: The map has no effect where data icebergs replace ice runoff.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

With data icebergs on, the ocean still removes all Antarctic ice runoff,
and the map moves no other ice runoff into the region where it is
removed.

### Requirement: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Polaris builds the snow-capping map from the mesh and runoff-model inputs,
so a new mesh gets it from the same workflow as its other component
inputs.

### Requirement: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The map comes with a diagnostic showing where runoff is concentrated and
how close the map comes to its limit.

## Algorithm Design

### Algorithm Design: Runoff is conserved.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A map is a sparse matrix $S$, with $S_{ba}$ taking flux density in runoff
cell $a$ to ocean cell $b$. Each runoff cell's spreading weights $w_{ba}$
sum to one, and

$$
S_{ba} = w_{ba} \frac{A_a}{A_b},
$$

where $A_a$ and $A_b$ are spherical cell areas. Then
$\sum_b S_{ba} A_b = A_a$ for every runoff cell, so the map conserves.

> **Rationale.** Areas come from the meshes on the sphere. Maps built with
> projected areas cannot conserve alongside maps built with spherical
> ones
> ([MALI-Dev/E3SM#204](https://github.com/MALI-Dev/E3SM/issues/204)).

### Algorithm Design: Runoff stays in the ocean it can reach.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

1. **Entry cell.** Each runoff cell enters the ocean at its nearest coastal
   ocean cell, by great-circle distance.
2. **Ocean distance.** Distances from the entry cell are shortest paths
   through ocean cell centers, with `dcEdge` as the length of each step.
   Spreading uses only these distances.

> **Rationale.** Ocean distance makes runoff spread along the coast and
> leave an inlet through its mouth. Straight-line distance can reach ocean
> on the far side of a peninsula or ice tongue, delivering runoff to a
> neighbouring basin.

### Algorithm Design: Runoff concentration is bounded.

Date last modified: 2026/12/07

Contributors: Xylar Asay-Davis, Claude

1. **Catchment.** Apply the entry step to a uniform reference runoff.
   Each entry cell $e$ receives a catchment $C_e$, in units of land area.
2. **Footprint.** Grow the set of ocean cells closest to $e$ by ocean
   distance until its area reaches $C_e / c_{max}$. Never stop before a
   minimum radius $r_{min}$. Weight cells in the footprint by a Gaussian in
   ocean distance, with a width tied to the footprint's radius.
3. **Excess.** Footprints of neighbouring entry cells can overlap, and
   their sum can exceed $c_{max}$. Move the excess in each over-limit cell
   to its neighbours, in proportion to their area, until no cell is over
   the limit.
4. **Climatology.** Antarctic runoff may instead follow an iceberg-melt
   climatology within its footprint (open question 1).

The weights depend only on the reference runoff, so the final map is still
linear in the runoff the model produces.

> **Rationale.** E3SM v3 spread ice runoff within a fixed 250 km poleward
> of 58°. That would bring the Ross inlet's concentration factor from 419 to
> about 11. A fixed radius still gives a one-cell catchment the same
> footprint as a 620,000 km² one, so it over-spreads small catchments or
> under-spreads large ones. A footprint sized by the catchment avoids both.
> With $c_{max} = 20$, the Ross inlet's catchment needs about 31,000 km² of
> ocean: a half-disc of about 140 km radius on a straight coast. A 100 km²
> catchment needs no spreading at all.
>
> In the v4arc run, the Ross inlet received 60 m/yr at a factor of 419,
> so Antarctic snow-capping runoff averages about 0.14 m/yr. A factor of
> 20 then means about 3 m/yr, or about 30 W/m² of latent cooling. That is
> well under the 136 to 354 W/m² at the Northern Hemisphere hot spots that
> built thick sea ice, and within the range of E3SM v3's maps (11 to 30).
>
> A uniform reference needs no data. It over-spreads catchments that reach
> into a dry interior and under-spreads wet coastal ones. If that matters,
> an observed climatology such as the 0.25° JRA55-do runoff that G cases
> use can replace it, and the map stays linear either way.

### Algorithm Design: The map has no effect where data icebergs replace ice runoff.

Date last modified: 2026/12/07

Contributors: Xylar Asay-Davis, Claude

Each footprint stays on the same side of 57°S as its entry cell, and the
excess pass never moves runoff across 57°S. South of 57°S, MPAS-Ocean
removes ice runoff when data icebergs are on.

> **Rationale.** Antarctic runoff enters the ocean south of 57°S and stays
> there, so the ocean removes all of it, and conservation keeps the
> removed total unchanged. The Antarctic Peninsula reaches about 63°S,
> some 670 km south of 57°S, well beyond the footprints that the limit
> calls for. E3SM has no data icebergs in the Northern Hemisphere, so runs
> with Antarctic data icebergs still need the map there.

### Algorithm Design: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The inputs are:

- the culled ocean mesh: cell centers, areas, `cellsOnCell` and `dcEdge`;
- the runoff grid and its land mask: the MOSART parameter file, or a SCRIP
  file of the culled land mesh;
- the reference runoff.

The output is a mapping file in the layout CIME already reads (`S`, `row`,
`col`, `area_a`, `area_b`, `frac_a`, `frac_b` and the grid coordinates), so
E3SM needs no changes. It replaces the map named by
`ROF2OCN_ICE_RMAPNAME`.

### Algorithm Design: Concentration is reported.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Applying the map to the reference runoff gives the concentration factor in
every ocean cell. The step writes it, along with the conservation error and
a table of the largest hot spots, and plots it.

## Implementation

### Implementation: Runoff is conserved.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Weights are assembled as `scipy.sparse` matrices and normalized per runoff
cell before scaling by areas.

### Implementation: Runoff stays in the ocean it can reach.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

- Entry cells come from a `scipy.spatial.cKDTree` of coastal ocean cells in
  Cartesian coordinates. Andrew Nolan's ESMF-based nearest-neighbour script
  ([E3SM-Project/E3SM-init#3](https://github.com/E3SM-Project/E3SM-init/pull/3))
  does the same step and may be ported instead.
- Ocean distances come from `scipy.sparse.csgraph.dijkstra` on the ocean
  cell graph, with a distance limit, run from each entry cell.

### Implementation: Runoff concentration is bounded.

Date last modified: 2026/12/07

Contributors: Xylar Asay-Davis, Claude

The footprint search reuses the Dijkstra distances. The excess pass is a
sequence of sparse redistribution matrices, multiplied into the map.

A `[snow_capping_runoff_map]` config section holds the options:

```cfg
[snow_capping_runoff_map]
max_concentration = 20.
min_radius_km = ...
iceberg_removal_latitude = -57.
reference_runoff = uniform
```

### Implementation: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A `snow_capping_runoff_map` step goes in
`polaris/tasks/e3sm/init/component_inputs/`. It belongs to the
`mapping_and_masks` task that the component-inputs design reserves for
mapping products. It needs no MPI.

### Implementation: Concentration is reported.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The step writes `snow_capping_runoff_concentration.nc` on the ocean mesh,
logs the largest values and plots them with `mosaic`.

## Testing

### Testing and Validation: Runoff is conserved.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A unit test on a small synthetic mesh checks conservation to round-off.
Each built map is checked the same way.

### Testing and Validation: Runoff stays in the ocean it can reach.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A unit test with two ocean basins separated by a thin land barrier checks
that no weight crosses the barrier.

### Testing and Validation: Runoff concentration is bounded.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

- A unit test checks that a one-cell catchment stays in its entry cell and
  that a large one stays under the limit.
- On u01, the maximum concentration factor stays under the limit, against
  881 in the Ross inlet, 1,016 at the worst hot spot in Antarctica and 153
  in Greenland today.

### Testing and Validation: The map has no effect where data icebergs replace ice runoff.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

On u01, no footprint crosses 57°S, and every runoff cell south of 60°S
enters the ocean south of 57°S.

### Testing and Validation: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The step runs for u01, u04 and u05. The E3SM team then runs a coupled case
with the new maps, ideally from a restart before sea ice piled up in the
Ross inlet, and checks sea-ice thickness and speed at the old hot spots,
including Sermilik Fjord and Southeast Alaska.

The case's sea-ice dynamics time step should keep ice at 3 m/s within the
shortest sea-ice edge. On u01 that edge is 1.42 km, so the step can be at
most about 470 s. Two dynamics subcycles of a 600 s sea-ice step (300 s)
meet this; one subcycle (600 s) does not.

### Testing and Validation: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The diagnostic, applied to today's u01 map, reproduces the factors in the
Background table.
