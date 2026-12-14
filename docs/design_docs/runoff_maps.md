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

The new map spreads snow-capping runoff through the ocean over at least a
fixed distance, and farther only as needed to keep its concentration
under a limit. It follows MOSART's
routing when the mesh's MOSART parameter file is given. The step is
written in Python and runs as a task of the
[component-inputs workflow](e3sm_init_component_inputs.md).

River runoff keeps its current map. Nothing in the coupled runs so far
calls for limiting its horizontal concentration. How it enters the ocean
column is an Omega question
([E3SM-Project/Omega#732](https://github.com/E3SM-Project/Omega/issues/732)).
[E3SM-Project/E3SM#8841](https://github.com/E3SM-Project/E3SM/pull/8841)
fits this split: inside an equatorial band, it turns capped snow into
surface runoff, which MOSART routes with the rivers. G cases map JRA55-do
ice runoff to unified meshes the same way and will likely need new maps
too, but not in this work.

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
An iceberg-melt climatology is out of scope here; it would come with
prognostic ice-shelf cavities, which Omega does not support yet.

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

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

Polaris builds the snow-capping map for an existing unified mesh from its
files in an inputdata directory, including a machine's local one, so a
mesh need not be public yet. The map needs no input from ELM.

Polaris can later build the map in the same workflow as the mesh and its
other component inputs, with no change to how the map is made.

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

Date last modified: 2026/12/07

Contributors: Xylar Asay-Davis, Claude

1. **Entry cell.** Each runoff cell enters the ocean at its nearest coastal
   ocean cell, by great-circle distance.
2. **Ocean distance.** Distances from the entry cell are shortest paths
   through ocean cell centers, with `dcEdge` as the length of each step.
   Spreading moves runoff only along this graph.

> **Rationale.** Ocean distance makes runoff spread along the coast and
> leave an inlet through its mouth. Straight-line distance can reach ocean
> on the far side of a peninsula or ice tongue, delivering runoff to a
> neighbouring basin.

### Algorithm Design: Runoff concentration is bounded.

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

1. **Catchment.** The reference runoff is a uniform rate over glaciated
   land, routed to outlets as MOSART routes ice runoff. Given the mesh's
   MOSART parameter file, each land cell drains along MOSART's `dnID` to
   its basin's outlet. Without it, each land cell south of 60°S is its own
   outlet, as in MOSART, and elsewhere each cell drains down the land
   mesh's surface elevation, with pits filled, to a coastal outlet. The
   entry step then gives each entry cell $e$ a catchment $C_e$: the
   glaciated land area whose outlets enter at $e$.
2. **Fill.** Each ocean cell $b$ can hold catchment up to
   $c_{max} A_b$. All entry cells with a glaciated catchment grow at once
   through the ocean: a single search visits each source's cells in order
   of ocean distance from its entry cell, nearest first across all
   sources. Within a minimum radius $r_{min}$ of its entry cell, a source
   claims $C_e A_b / A_e^{min}$ of each cell, where $A_e^{min}$ is the
   ocean area within $r_{min}$, or the cell's remaining capacity if that is
   less. Beyond $r_{min}$, it claims as much of each cell's remaining
   capacity as it still needs. A source stops once its whole catchment is
   placed. The cells a source claims are its footprint.
3. **Smoothing.** The fill leaves concentration at the limit up to an
   abrupt edge. The map may then take $k$ explicit diffusion steps on the
   ocean graph,
   $$
   A_i c_i' = A_i c_i + \sum_j w_{ij} (c_j - c_i), \qquad
   w_{ij} = w_{ji} = \beta \frac{\min(A_i, A_j)}{n_{max}},
   $$
   where $c$ is the concentration factor, $n_{max}$ is the most edges any
   cell has and $\beta \le 1$. The steps act only on edges within the
   footprints, widened by $k$ cells. By default $k = 0$, and the map is
   the fill alone.

The weights depend only on the reference runoff, so the final map is still
linear in the runoff the model produces.

> **Rationale.** E3SM v3 spread ice runoff within a fixed 250 km poleward
> of 58°. That would bring the Ross inlet's concentration factor from 419 to
> about 11. A fixed radius still gives a one-cell catchment the same
> footprint as a 620,000 km² one, so it over-spreads small catchments or
> under-spreads large ones. A footprint sized by the catchment avoids both.
> With $c_{max} = 20$, the Ross inlet's catchment needs about 31,000 km²
> of ocean. A 100 km² catchment needs none, so it gets only its minimum
> footprint.
>
> The fill spreads each catchment only as far as the limit requires, and
> no cell can go over it, so it needs no iteration. Footprint size matters
> beyond the limit: every land cell's column of the map holds its entry
> cell's whole footprint, so large footprints make a large map. Gaussian
> footprints sized one source at a time failed on u01. Antarctica's entry
> cells form a nearly continuous line along the coast, so each Gaussian
> overlapped its neighbours along the coast as much as it spread offshore,
> and enlarging them lowered the coastal concentration only as the square
> root of their area. After 20 rounds of resizing, $\sigma$ reached
> 986 km, the maximum factor was still 21 and the map had 8.0e9 entries,
> against 6.8e7 in today's. At the limit, Antarctica's runoff needs about
> 700,000 km² of ocean, a band about 40 km wide along its coast.
>
> Each smoothing step conserves runoff exactly, because the exchange terms
> cancel in pairs. Since $\sum_j w_{ij} \le A_i$, each new value is a
> weighted average of a cell's old value and its neighbours', so no cell
> rises above $c_{max}$. Weights scaled by cell area smooth the same
> number of cells per step at any resolution. Restricting the steps to the
> footprints keeps runoff that enters away from glaciated coasts in its
> entry cell, so those columns of the map keep a single entry.
>
> Smoothing is off by default because the fill alone passed a coupled test
> (see Testing), and smoothing is costly. On u01, 4 steps nearly double
> the map, from 9.8e7 to 1.8e8 entries. They lower v4arc's highest
> capped-snow rate from 31 to 22 m/yr and barely change the wet-glacier
> hot spots.
>
> Antarctic surface mass balance is about 2,100 Gt/yr over about 14
> million km², or 0.15 m/yr of water. Nearly all of it leaves ELM as
> capped snow. A factor of 20 then means about 3 m/yr, or about 30 W/m² of
> latent cooling. That is
> well under the 136 to 354 W/m² at the Northern Hemisphere hot spots that
> built thick sea ice, and within the range of E3SM v3's maps (11 to 30).
>
> A uniform reference needs no data beyond a glacier fraction, which
> Polaris remaps from the raw dataset that ELM's surface data also comes
> from. It over-spreads catchments that reach into a dry interior and
> under-spreads wet coastal ones. Restricting it to glaciated land matters:
> uniform over all land would give the coastal cells nearest to continental
> interiors, such as Siberia's, catchments of millions of km² for runoff
> that is nearly zero, and their footprints would fill the limit and push
> nearby sources to over-spread. JRA55-do's solid runoff is no substitute:
> it places calving where glaciers reach the sea, not across the land that
> drains to each entry cell in E3SM.
>
> The minimum footprint covers the wet coastal glaciers that a uniform
> reference under-spreads. On u01, v4arc's capped snow, unrouted, through a
> fill without one reached 126 m/yr in Patagonia and 60 m/yr in Alaska and
> British Columbia. Through today's map, which spreads every source within
> 50 km, MOSART's routing gives 23 and 13 m/yr there. A snowfall dataset
> as the reference would not fix this. JRA55-do's smoothed terrain gives
> Patagonia's glaciers about 0.1 m/yr of snow, against 2.6 m/yr in v4arc,
> and a dataset with sharper terrain still need not match E3SM's snowfall.
> With $r_{min} = 50$ km, a source that the limit does not spread goes
> about as far as today's map takes it.
>
> The reference has to be routed the way MOSART routes it. On u01, an
> unrouted reference left each of Greenland's outlets in one ocean cell,
> and MOSART's routing then put a factor of 3,886 at Jakobshavn, against
> 133 on today's map. Routing down the surface elevation Polaris remaps
> to the mesh is no substitute: it sends only 19% of Greenland's glaciated
> area to the same entry cell as MOSART does, and with MOSART's routing its
> map reaches a factor of 1,749 in Greenland. MOSART's parameter file is
> made after the mesh and outside Polaris, so for now a new mesh's inputs
> take three steps: Polaris, then the MOSART file, then this map.
>
> That should be temporary. u01's MOSART file matches the output of
> HexWatershed's MOSART converter, which takes `dnID` from HexWatershed's
> flow directions alone: the mesh's elevation, with HydroRIVERS lines
> burned in and depressions filled. Only channel width and depth use
> runoff data, and the map needs neither. `hexwatershed` and `pyflowline`
> are on conda-forge, and Polaris's `river_simplify` is already a port from
> the same tools. Polaris could compute the routing itself, for this map
> and for MOSART's parameter file alike, making the workflow one step.
> That work is outside this design.

### Algorithm Design: The map has no effect where data icebergs replace ice runoff.

Date last modified: 2026/12/07

Contributors: Xylar Asay-Davis, Claude

The ocean graph that the fill and smoothing use has no edges across
57°S, so runoff stays on the same side of 57°S as its entry cell. South of
57°S, MPAS-Ocean removes ice runoff when data icebergs are on.

> **Rationale.** Antarctic runoff enters the ocean south of 57°S and stays
> there, so the ocean removes all of it, and conservation keeps the
> removed total unchanged. The Antarctic Peninsula reaches about 63°S,
> some 670 km south of 57°S, well beyond the footprints that the limit
> calls for. E3SM has no data icebergs in the Northern Hemisphere, so runs
> with Antarctic data icebergs still need the map there.

### Algorithm Design: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

The inputs are:

- the culled ocean mesh: cell centers, areas, `cellsOnCell` and `dcEdge`;
- the runoff grid: the SCRIP file of the culled land mesh, which is the
  runoff grid on unified meshes;
- the mesh's MOSART parameter file, for its `dnID`, until Polaris
  computes the same routing itself;
- the glacier fraction on the land mesh, remapped conservatively from
  `mksrf_glacier_3x3min_simyr2000.c120926.nc`, the 3-arcminute dataset
  that ELM's `PCT_GLACIER` comes from.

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

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

- With a MOSART parameter file, the step matches MOSART's cells to land
  cells by their centers with a `cKDTree`, and fails if any match is not
  exact, then follows `dnID` from each cell to its outlet.
- Without one, routing uses a priority-flood search from the coastal land
  cells, which fills pits and gives each cell the neighbour it drains to
  in one pass. Surface elevation comes from the topography that Polaris
  remaps to the base mesh, so only a task that builds the mesh can link
  it. The inputdata task always links a MOSART file.
- Entry cells come from a `scipy.spatial.cKDTree` of coastal ocean cells in
  Cartesian coordinates. Andrew Nolan's ESMF-based nearest-neighbour script
  ([E3SM-Project/E3SM-init#3](https://github.com/E3SM-Project/E3SM-init/pull/3))
  does the same step and may be ported instead.
- Ocean distances come from one multi-source Dijkstra search with a
  single heap, which runs the fill as it goes. A source leaves the search
  once its catchment is placed, so no sources-by-cells array is formed.

### Implementation: Runoff concentration is bounded.

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

The fill gives a sparse matrix from entry cells to ocean cells, and the
entry step one from land cells to entry cells. The smoothing steps are a
sparse ocean-to-ocean matrix $D$, and the map is $D^k$ times the fill
times the entry matrix. Before the fill, a search bounded at $r_{min}$
from each glaciated entry cell gives $A_e^{min}$. The step logs the
map's number of entries and the final maximum.

A `[snow_capping_runoff_map]` config section holds the options:

```cfg
[snow_capping_runoff_map]
max_concentration = 20.
min_footprint_radius_km = 50.
smoothing_steps = 0
iceberg_removal_latitude = -57.
unrouted_latitude = -60.
mosart_parameter_file =
```

### Implementation: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

A `snow_capping_runoff_map` step goes in
`polaris/tasks/e3sm/init/component_inputs/`. It reads its mesh inputs under
fixed local names: the culled ocean mesh, the SCRIP file of the culled land
mesh and the MOSART parameter file. The task that adds the step links
them; the step does not know where they come from. It needs no MPI and no
ocean model.

For now, one task, `e3sm/init/component_inputs/snow_capping_runoff_map`,
links them from an existing mesh in an inputdata directory. A user config
file names the mesh in `[snow_capping_runoff_map]`:

```cfg
[snow_capping_runoff_map]
# the mesh's E3SM short name and the creation date of its staged files
mesh_short_name = u04-oi6to18-lr12p5
mesh_creation_date = 20261020
# defaults to the machine's local inputdata, [inputdata] base_path
inputdata_dir =
# default to the staged culled meshes under share/meshes/mpas/unified/
ocean_mesh_file =
land_scrip_file =
mosart_parameter_file = rof/mosart/MOSART_u04-oi6to18-lr12p5.nc
```

Relative paths are under `inputdata_dir`. An explicit path covers files
staged elsewhere, such as u01's ocean mesh, which is staged only in its
MPAS-Ocean initial condition. The task stages the map under `cpl/cpl6/`
in the inputdata layout, stamped with its own creation date.

Once Polaris computes the routing, a task for each unified mesh can link
the same inputs from the steps that build the mesh, and stage the map
with its other component inputs.

> **Rationale.** The map cannot join the existing component-inputs tasks.
> They build the mesh, and a released mesh cannot be rebuilt bit for bit,
> so a map made in a fresh work directory would not match it. The MOSART
> parameter file is also made outside Polaris, after the mesh's other
> inputs. Fixed local names keep the step independent of where its inputs
> come from, so moving into the end-to-end workflow changes only the
> task. The machine's local inputdata holds meshes before they are public.

The raw glacier dataset is read from the same inputdata directory, under
`lnd/clm2/rawdata/`, where ELM's surface-data tools find it. On a Voronoi
land mesh, the nearest cell center to a point is the cell that holds it, so
the step remaps glacier fraction by adding each 3-arcminute cell's
glaciated area to the land cell nearest its center, found with a
`cKDTree`. With source cells of about 5 km and land cells of 6 km or more,
that is close enough to conservative for a reference, and it needs no
remapping tool.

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

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

- A unit test checks that a small catchment spreads over its minimum
  footprint and no farther, that a large one stays under the limit, that neighbouring large
  catchments together stay under it, and that smoothing keeps it.
- On u01, built from u01's MOSART parameter file, the maximum
  concentration factor stays under the limit, against 881 in the Ross
  inlet, 1,016 at the worst hot spot in Antarctica and 153 in Greenland
  today. The step's run time and the map's number of entries are
  reported. With $k = 0$, u01's map has 9.8e7 entries, against 6.8e7 in
  today's.

### Testing and Validation: The map has no effect where data icebergs replace ice runoff.

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

On u01, no footprint crosses 57°S, and every runoff cell south of 60°S
enters the ocean south of 57°S.

### Testing and Validation: Polaris builds the map for each unified mesh.

Date last modified: 2026/12/14

Contributors: Xylar Asay-Davis, Claude

The step runs for u01, u04 and u05.

A coupled u01 case tests the map with the fill alone ($k = 0$). It is
v4arc's ne256 case on Perlmutter GPUs, started from 0001-01-01 so the map
acts from austral summer onward. With today's map, this case aborted
on 0001-05-22, with sea ice moving at about 9 m/s at the Ross Ice Shelf
front. With the new map, it reached 0001-06-01 with no sea-ice CFL errors
([run page](https://e3sm.atlassian.net/wiki/spaces/CM/pages/6975586306/20261208.v4arc.ne256_u01.WCYCLXX1850.pm-gpu.snowcap_k0)).
At the two Ross-front sites where the original run aborted, sea ice stayed
under 1.5 m thick, against up to 41 m in the original run by late May.
Daily-mean ice speeds stayed under 2.7 m/s everywhere south of 60°S. The
case is not reproducible run to run, so the missing crash alone is weak
evidence; the difference in thickness is not.

Still to check: sea-ice thickness and speed at the Northern Hemisphere hot
spots, Sermilik Fjord and Southeast Alaska, and a run past the original's
second abort on 0001-06-04.

The case's sea-ice dynamics time step should keep ice at 3 m/s within the
shortest sea-ice edge. On u01 that edge is 1.42 km, so the step can be at
most about 470 s. Two dynamics subcycles of a 600 s sea-ice step (300 s)
meet this; one subcycle (600 s) does not. The coupled test above used one
subcycle and still had no CFL errors.

### Testing and Validation: Concentration is reported.

Date last modified: 2026/11/30

Contributors: Xylar Asay-Davis, Claude

The diagnostic, applied to today's u01 map, reproduces the factors in the
Background table.
