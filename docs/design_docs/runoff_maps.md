# Runoff Maps for Unified Meshes

Creation date: 2026/11/30

Contributors:

- Xylar Asay-Davis
- Claude

## Summary

Polaris will build the maps that carry river and ice runoff from E3SM's
runoff model to the ocean. Today these maps are made outside Polaris with
Fortran tools: a nearest-neighbour map, then smoothing within a fixed
radius. Each unified mesh so far (u01, u04 and u05) uses one map, smoothed
within 50 km, for both liquid and solid runoff.

That map concentrates Antarctic ice runoff far too much. These meshes have
no ice-shelf cavities, so their ocean ends at the ice-shelf front. On u01, a
narrow embayment in the front of the Ross Ice Shelf has 1,470 km² of ocean
and receives the capped snow of about 620,000 km² of ice sheet. In the
v4arc ne256 run it received about 60 m/yr of ice runoff. The ocean melts
that ice, frazil forms, and sea ice builds to as much as 100 m thick.
MPAS-Seaice crashed there, with ice moving at 10 to 18 m/s
([E3SM-Project/E3SM#9214](https://github.com/E3SM-Project/E3SM/issues/9214)).
That is several times the upper bound of about 3 m/s that Andrew Roberts
suggests for sea-ice CFL estimates; GPS and buoy arrays have recorded
drift of about 2 m/s. Across Antarctica, the thickest sea ice in the run
sits at hot spots of the same kind.

The new maps spread runoff through the ocean only as far as needed to keep
its concentration under a limit, and they treat solid and liquid runoff
separately. The step is written in Python and runs in the
[component-inputs workflow](e3sm_init_component_inputs.md).

Success means conservative maps for u01, u04 and u05 whose concentration
stays under the configured limits everywhere, with a diagnostic that shows
it. A coupled run with these maps should not build tens of meters of sea
ice at runoff hot spots, and its sea ice should stay under about 3 m/s
there.

## Background

**Concentration factor.** Suppose runoff is produced at a uniform rate over
the land. An ocean cell's concentration factor is its runoff flux density
divided by that rate. Equivalently, it is the land area that drains into
the cell per unit of the cell's own area.

**How runoff reaches the ocean on u01.**

1. ELM caps snow at 1 m water equivalent. Snowfall beyond the cap becomes
   ice runoff.
2. MOSART treats every Antarctic cell as its own outlet, so Antarctic ice
   runoff is not routed.
3. The coupler maps runoff to the nearest ocean cell, then smooths it with
   a Gaussian (standard deviation 100 km) cut off at 50 km.
4. The ocean adds ice runoff as surface freshwater and takes its latent
   heat of melting from the ocean. MPAS-Ocean and Omega do the same.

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

\* An estimate: the current field re-spread within 250 km of straight-line
distance, with a 1,250 km e-folding scale, as E3SM v3's maps did poleward
of 58°.

## Open Questions

1. What concentration limits suit liquid and solid runoff? A lower limit
   removes hot spots but moves river plumes away from river mouths. With an
   observed reference runoff (question 3), the limits could instead be in
   physical units: a maximum latent cooling (W/m²) for solid runoff, and a
   maximum freshwater flux for liquid runoff. In the v4arc run, ice runoff
   cooled the Ross embayment by 630 W/m² on average, and nine of the ten
   strongest hot spots of latent cooling were Antarctic.
2. Should solid runoff follow an iceberg-melt climatology instead of the
   coast? E3SM v3 used the Merino et al. (2016) climatology with data
   icebergs. Polaris has no such climatology for unified meshes yet.
3. What reference runoff sets each source's footprint: a uniform rate, an
   observed climatology such as the 0.25° JRA55-do runoff that G cases use,
   or a climatology from a previous run? The maps stay linear either way.
4. Should the step also map JRA55-do runoff for G cases? u01 has a JRA025
   map built the same way as its runoff-model map.
5. How do these maps interact with
   [E3SM-Project/E3SM#8841](https://github.com/E3SM-Project/E3SM/pull/8841),
   which turns capped snow into liquid runoff inside a latitude band?
6. How should liquid runoff enter the ocean column? Spreading it downward
   also keeps river mouths from stratifying too strongly. In E3SM,
   MPAS-Ocean spreads river runoff with a 10 m e-folding depth, while Omega
   puts it all in the top layer
   ([E3SM-Project/Omega#732](https://github.com/E3SM-Project/Omega/issues/732)).
   On unified meshes, rivers could later enter the ocean as fluxes across
   coastal edges, with no spreading of liquid runoff at all. The liquid map
   is an intermediate step toward that.

## Requirements

### Requirement: Runoff is conserved.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

All runoff that leaves the runoff model arrives in the ocean, measured with
the cell areas the coupler uses.

### Requirement: Runoff stays in the ocean it can reach.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Runoff only reaches ocean cells connected through the ocean to where it
first enters. It never crosses land.

### Requirement: Runoff concentration is bounded.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

For a reference runoff field, no ocean cell has a concentration factor
above a configurable limit. Runoff from a small catchment stays near where
it enters the ocean.

### Requirement: Solid and liquid runoff are distributed separately.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Solid and liquid runoff each have their own limit and distribution.

### Requirement: Polaris builds the maps for each unified mesh.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Polaris builds the maps from the mesh and runoff-model inputs, so a new
mesh gets its maps from the same workflow as its other component inputs.

### Requirement: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Each map comes with a diagnostic showing where runoff is concentrated and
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

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

1. **Catchment.** Apply the entry step to the reference runoff. Each entry
   cell $e$ receives a catchment $C_e$, in units of land area.
2. **Footprint.** Grow the set of ocean cells closest to $e$ by ocean
   distance until its area reaches $C_e / c_{max}$. Never stop before a
   minimum radius $r_{min}$. Weight cells in the footprint by a Gaussian in
   ocean distance, with a width tied to the footprint's radius.
3. **Excess.** Footprints of neighbouring entry cells can overlap, and
   their sum can exceed $c_{max}$. Move the excess in each over-limit cell
   to its neighbours, in proportion to their area, until no cell is over
   the limit.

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

### Algorithm Design: Solid and liquid runoff are distributed separately.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The step writes two maps, one for each of the coupler's runoff map
settings: `ROF2OCN_LIQ_RMAPNAME` and `ROF2OCN_ICE_RMAPNAME`. Each has its own
$c_{max}$ and $r_{min}$. Liquid runoff keeps a high limit and a small
radius, so river plumes stay near their mouths. Solid runoff gets a low
limit. Poleward of a configurable latitude, solid runoff may instead follow
an iceberg-melt climatology within its footprint (open question 2).

> **Rationale.** The liquid limit guards against stratification. At a real
> river mouth, runoff mixes through the column. Concentrated runoff that
> enters near the surface can stratify the column more than is realistic
> and shut off vertical mixing. The added volume matters little: carrying
> away 1,500 m/yr at the Amazon mouth on u01 takes an outflow of about
> 1 cm/s.
>
> [E3SM-Project/E3SM#8841](https://github.com/E3SM-Project/E3SM/pull/8841)
> turns capped snow into liquid runoff inside a latitude band and cools the
> snowpack instead of the ocean. That removes the latent cooling at hot
> spots but not the freshwater concentration. Capped snow would then travel
> through the liquid map, so the liquid limit may need to depend on latitude
> as well (open question 5).

### Algorithm Design: Polaris builds the maps for each unified mesh.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The inputs are:

- the culled ocean mesh: cell centers, areas, `cellsOnCell` and `dcEdge`;
- the runoff grid and its land mask: the MOSART parameter file, or a SCRIP
  file of the culled land mesh;
- the reference runoff.

The output is a mapping file in the layout CIME already reads (`S`, `row`,
`col`, `area_a`, `area_b`, `frac_a`, `frac_b` and the grid coordinates), so
E3SM needs no changes.

### Algorithm Design: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

Applying each map to the reference runoff gives the concentration factor in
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

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The footprint search reuses the Dijkstra distances. The excess pass is a
sequence of sparse redistribution matrices, multiplied into the map.

### Implementation: Solid and liquid runoff are distributed separately.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A `[runoff_maps]` config section holds the options for each kind of runoff:

```cfg
[runoff_maps]
liquid_max_concentration = ...
liquid_min_radius_km = ...
solid_max_concentration = ...
solid_min_radius_km = ...
solid_climatology_latitude = ...
reference_runoff = uniform
```

### Implementation: Polaris builds the maps for each unified mesh.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A `runoff_maps` step goes in `polaris/tasks/e3sm/init/component_inputs/`.
It belongs to the `mapping_and_masks` task that the component-inputs design
reserves for mapping products. It needs no MPI.

### Implementation: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The step writes `runoff_concentration_liquid.nc` and
`runoff_concentration_solid.nc` on the ocean mesh, logs the largest values
and plots them with `mosaic`.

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

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

- A unit test checks that a one-cell catchment stays in its entry cell and
  that a large one stays under the limit.
- On u01, the maximum concentration factor stays under the limit, against
  881 in the Ross inlet and 1,016 at the worst hot spot today.

### Testing and Validation: Solid and liquid runoff are distributed separately.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

A unit test checks that different limits give different footprints for the
same source.

### Testing and Validation: Polaris builds the maps for each unified mesh.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The step runs for u01, u04 and u05. The E3SM team then runs a coupled case
with the new maps, ideally from a restart before sea ice piled up in the
Ross inlet, and checks sea-ice thickness and speed at the old hot spots.

The case's sea-ice dynamics time step should keep ice at 3 m/s within the
shortest sea-ice edge. On u01 that edge is 1.42 km, so the step can be at
most about 470 s. Two dynamics subcycles of a 600 s sea-ice step (300 s)
meet this; one subcycle (600 s) does not.

### Testing and Validation: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The diagnostic, applied to today's u01 map, reproduces the factors in the
Background table.
