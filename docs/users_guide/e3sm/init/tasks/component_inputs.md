(e3sm-init-component-inputs-tasks)=

# Component Input Tasks

The `e3sm/init` `component_inputs` tasks stage the files an E3SM run needs
from a unified mesh: the base mesh with maps to the meshes culled from it,
SCRIP descriptions of those culled meshes, the MPAS-Ocean or Omega and the
MPAS-Seaice initial conditions, the MPAS-Ocean mesh, and graph partitions for
MPAS-Ocean and MPAS-Seaice.

```{warning}
The staged tree is a **subset** of what E3SM needs for a new mesh.  It does
not include diagnostic mapping files or region masks, E3SM-to-CMIP maps,
iceberg or ice-shelf melt climatologies, sea-surface salinity restoring,
tidal mixing, or velocity-reconstruction coefficients.  The remaining steps
in adding a mesh to E3SM are outside the scope of Polaris.  Do not upload the
tree to the inputdata server or try to add a new mesh to E3SM yourself.
Contact an expert on the E3SM team, such as Jon Wolfe, instead.  The same
warning is staged as a `README` alongside the files.
```

## Tasks

Five tasks per unified mesh, which share most of their steps: one for the
sea-ice products, plus two per ocean model, one for its ocean products and one
for its ocean and sea-ice products together:

- `e3sm/init/<mesh>/component_inputs/tasks/seaice`
- `e3sm/init/<mesh>/component_inputs/tasks/<model>/ocean`
- `e3sm/init/<mesh>/component_inputs/tasks/<model>/all`

where `<model>` is `mpas-ocean` or `omega`.  For example, for `u-oi30-lr10`:

- `e3sm/init/u-oi30-lr10/component_inputs/tasks/mpas-ocean/all`

The supported unified mesh names are those listed in
{ref}`users-mesh-unified-base-mesh`.

Each task includes every step it depends on, from the base mesh onward, so
there is no need to set up any other task first.  The `ocean` and `all` tasks
include the realistic-global initial condition and dynamic adjustment,
because the ocean initial condition is the restart from the final adjustment
stage, not the interpolated initial state.  The adjustment is a multi-hour
model run on the finer meshes, run by the task's ocean model.  Either point
`--ocean_path` at an existing build of that model (`-p` does not apply, since
the `e3sm/init` component has no model of its own):

```bash
polaris setup -t e3sm/init/u-oi240-lr240/component_inputs/tasks/mpas-ocean/all \
    --ocean_path <path to MPAS-Ocean build> -w <work dir>
```

or give `--ocean_model` and Polaris builds the model from its submodule:

```bash
polaris setup -t e3sm/init/u-oi240-lr240/component_inputs/tasks/omega/all \
    --ocean_model omega -w <work dir>
```

Setup stops if the task's model is not the one the ocean component is set up
with, for example if `tasks/omega/all` is set up with
`--ocean_model mpas-ocean`.

Both models' tasks can be set up in one work directory, one setup per model.
The steps that do not depend on the model, from the mesh through the
interpolated hydrography, the sea-ice products and the staged base mesh, run
once and are shared.  Give each setup its own suite name, so the second setup
does not replace the first setup's pickle, job script, logs and provenance, as
described in {ref}`ocean-realistic-global-model-directories`.

The `seaice` task does **not** include the ocean steps.  Every sea-ice product
is built from the culled mesh alone, so if you only need the sea-ice files,
use that task rather than `all`.

One more task, `e3sm/init/component_inputs/snow_capping_runoff_map`, is not
tied to a Polaris mesh.  It builds the snow-capping runoff map for a mesh
that is already in an inputdata directory (see
{ref}`e3sm-init-component-inputs-snow-capping-runoff-map`).

## Mesh short names

Each mesh needs an E3SM short name, which identifies a released mesh rather
than saying how the mesh was built.  The unified mesh team assigns a unique
two-digit ID when a mesh reaches E3SM's master branch and the inputdata
server:

| Polaris mesh name | E3SM short name |
|---|---|
| `u-oi30-lr10` | `u02-oi30-lr10` |
| `u-oi240-lr240` | `u03-oi240-lr240` |
| `u-oi6to18-lr12p5` | `u04-oi6to18-lr12p5` |
| `u-oi6to18-lr25` | `u05-oi6to18-lr25` |
| `u-oi-so12to30-lr10` | `uXX-oi-so12to30-lr10` |

These are registered in each mesh's config file, so the five unified meshes
set up without any extra configuration.

`u-oi-so12to30-lr10` is not headed for E3SM and so has no assigned ID.  Its
`uXX` placeholder is not a valid ID, which marks anything staged under it as a
test product.

A mesh with no registered short name fails at setup with a message naming the
option to set.  There is no default and no autodetection: only a person can
decide that a mesh has earned a short name.

## Staged layout

With `<short>` the mesh short name (e.g. `u04-oi6to18-lr12p5`), `<id>` its
leading ID (`u04`), `<grid>` E3SM's name for its ocean and sea-ice grid, the
short name without its land part (`u04-oi6to18`), `<date>` the mesh's creation
date and `<ocean_date>` the ocean model's, the tree under
`<model>/assemble/<target>/assembled_files/` (or `assemble/seaice/` for the
sea-ice task) is:

| Product | Staged path |
|---|---|
| base mesh + maps | `inputdata/share/meshes/mpas/unified/<id>/<short>.base.<date>.nc` |
| SCRIP, per region | `inputdata/share/meshes/mpas/unified/<id>/<short>.<region>.scrip.<date>.nc` |
| ocean SCRIP, again | `inputdata/ocn/<model_dir>/<grid>/<short>.scrip.<date>.nc` |
| no-cavities SCRIP, again | `inputdata/ocn/<model_dir>/<grid>/<short>.no_cavities.scrip.<date>.nc` |
| ocean mesh (MPAS-Ocean) | `inputdata/share/meshes/mpas/unified/<id>/<short>.ocean.<date>.nc` |
| land mesh | `inputdata/share/meshes/mpas/unified/<id>/<short>.land.<date>.nc` |
| MPAS-Ocean IC | `inputdata/ocn/mpas-o/<grid>/mpaso.<grid>.<ocean_date>.nc` |
| Omega IC | `inputdata/ocn/omega/<grid>/omega.<grid>.<ocean_date>.nc` |
| ocean graph | `inputdata/ocn/mpas-o/<grid>/partitions/mpas-o.graph.info.<date>` |
| ocean partitions | `inputdata/ocn/mpas-o/<grid>/partitions/mpas-o.graph.info.<date>.part.<n>` |
| MOC masks | `inputdata/ocn/mpas-o/<grid>/<short>.mocBasinsAndTransects<features_date>.<date>.nc` |
| sea-ice IC | `inputdata/ice/mpas-seaice/<grid>/mpassi.<grid>.<date>.nc` |
| sea-ice partitions | `inputdata/ice/mpas-seaice/<grid>/partitions/mpas-seaice.graph.info.<date>.part.<n>` |

These are the directories and names E3SM reads the files from.  `<model_dir>`
is `mpas-o` or `omega`, and the ocean graph, partitions and MOC masks are
staged for MPAS-Ocean only.

The three SCRIP regions are `ocean`, `ocean_no_cavities` and `land`, matching
the meshes the cull step produces.

Every product but the ocean initial condition carries the mesh's
`creation_date`.  Each model's initial condition carries its own
`ocean_creation_date`, so a second model's inputs can be added to a mesh
later without renaming files that are already staged.  Both are filled in at
setup, with the date an earlier setup of the work directory recorded or else
that day's (see {ref}`e3sm-init-component-inputs-config`).

The assembly step deletes `assembled_files/` and rebuilds it every time it
runs, so the tree only holds the files from the latest assembly.  Without the
delete, files from a changed creation date would remain in the tree alongside
the new ones.

The base mesh is filed under `share/meshes/mpas/unified/` rather than Compass'
`share/meshes/mpas/ocean/`, because for a unified mesh it belongs to the
ocean, sea-ice, land and river components equally. The culled ocean and land
meshes sit beside it for the same reason: each describes a domain of the
unified mesh rather than a file one component reads at run time, and E3SM does
not look for a mesh under `ocn/mpas-o/`. The ocean mesh carries the vertical
coordinate as well, which is what makes it an ocean mesh rather than a
horizontal one.

Each unified mesh gets its own subdirectory of `share/meshes/mpas/unified/`,
named for its ID (`u04`).  One mesh puts six files there (a base mesh, three
SCRIP descriptions and two culled meshes), and the subdirectory keeps them
together so that one mesh's files can be found, copied or removed as a group.
The short name is still in every filename, so a file copied out of the tree
still says which mesh it belongs to.

The two ocean SCRIP files are staged twice: in the shared mesh directory under
their full region names, and beside the ocean products, since developers look
for them in both places.  Everything in the ocean model's directory belongs to
the ocean, so the `ocean` in the region name is dropped there, giving
`<short>.scrip.<date>.nc` and `<short>.no_cavities.scrip.<date>.nc`.  Both
copies are links to the same file.  The land SCRIP file is not staged there.

No sea-ice mesh is staged.  It is the culled ocean mesh under another name, so
it would be a second copy of `<short>.ocean.<date>.nc`, and MPAS-Seaice reads
its mesh from the initial condition anyway.  The step that builds it is still
needed, because the partition steps read its output.

No mesh is staged for `ocean_no_cavities`.  It is used to build mapping files,
and on meshes culled with the `calving_front` convention, which all current
unified meshes use, it is identical to the ocean mesh.  Its SCRIP description
is still staged.

### Base-to-culled index maps

The staged base mesh carries nine integer fields alongside the mesh itself:

`mapBaseTo{Ocean,OceanNoCavities,Land}{Cell,Edge,Vertex}`

Each is dimensioned by the **base** mesh and gives the one-based index of
that element on the named culled mesh, or zero if the element is not on it.
The one-based convention matches `cellsOnCell` and the other MPAS index
fields, and differs from the zero-based `mapCulledToBase*` the cull step
writes, so each field's `long_name` records which convention it follows.

These exist because the MOAB coupler maps to and from the base mesh.

### MOC masks

The MOC basin masks and their southern-boundary transects are a run-time input
to MPAS-Ocean, not an analysis product. E3SM points two streams at this one
file, `regionalMasksInput` and `transectMasksInput`, and two analysis members
that are on by default read them: `mocStreamfunction`, which E3SM enables per
mesh and has enabled for every mesh since `EC30to60E2r2`, and
`meridionalHeatTransport`, which is enabled for every mesh.

If the file is missing, neither member stops the run. `nRegions` and
`nRegionGroups` fall back to 1, the MOC member logs that its region group was
not found, and the run writes output computed for a meaningless region.
Because nothing in a run reports the problem, this file is staged with the
files a run needs rather than with the analysis products.

Its name carries two dates because they change independently:

- `<features_date>` is the version of the `geometric_features` aggregation the
  basins come from, upstream data shared by every mesh. It rides with the
  product name, as in the files already on the inputdata server
  (`oRRS18to6v3_mocBasinsAndTransects20210623.nc`).
- `<date>` is the creation date of this mesh's file, in the trailing field
  where every other staged file carries it.

For example, `u02-oi30-lr10.mocBasinsAndTransects20210623.20261109.nc` uses
the `20210623` basins and was created on 9 November 2026.

Both are also written into the file as the `mask_features_date`,
`mask_features_source` and `creation_date` global attributes, so the
provenance survives a copy or a rename.

Only the `MOC Basins` group is built here.  The other mask groups are for
MPAS-Analysis and post-processing, and these tasks do not produce them yet.

(e3sm-init-component-inputs-copying)=

## Copying into inputdata

The assembly step builds the tree but never writes outside its own work
directory. Copying into a shared inputdata directory is a decision a person
makes, so the step symlinks a script in for you to run by hand from
`component_inputs/<model>/assemble/<target>` (or `component_inputs/assemble/seaice`):

```
./sync_to_inputdata.sh --dry-run /lcrc/group/e3sm/data/inputdata
./sync_to_inputdata.sh /lcrc/group/e3sm/data/inputdata
```

The first lists what would be copied without copying anything.

The destination must already exist, so that a typo stops the copy instead of
creating a second tree beside the real one.

The script runs `rsync --ignore-existing --recursive --copy-links`, so the
staged symlinks are copied as real files and anything already at the
destination is left alone.  This means a staged file whose contents changed
but whose name did not will not be updated.  Delete it from the destination
first if you want it replaced.

The script then sets directories to `2775` and files to `664` (user and group
read and write, world read, and setgid directories, as elsewhere in
inputdata), but only on the paths this tree adds.  The destination is shared
and often very large, so changing permissions on all of it would touch files
that belong to other meshes and other people.

## Graph partitions

The partition steps build a list of likely core counts from the mesh's cell
count and two config options, and run `gpmetis` once for each count (once per
region for sea ice, below).  The largest partition asked for is
`ncells / min_cells_per_core`.

`gpmetis` fails above roughly 750,000 parts, so a mesh with more than about
1.5 million ocean cells needs `min_cells_per_core` raised above the default
of 2. Only the two `u-oi6to18` meshes are currently that large, and their
configs set `min_cells_per_core = 6`, following what Compass does for
`rrs6to18`. A new mesh above that size needs the same treatment.

The calls are independent, so both partition steps run up to
`partition_cpus_per_task` of them at once on one node, the largest first.
Each call is a serial process, so the steps run best with a whole compute node
to themselves.  Lower `partition_cpus_per_task` if a node runs out of memory:
the largest partitions of a 4-million-cell mesh need about 2 GB each.  The
output of `gpmetis` goes to `gpmetis.log` in the step's work directory, and the
step's own log gets one line per partition.

`gpmetis` must be the 64-bit build, which the Polaris load script provides
from Spack. The 32-bit build in the pixi environment fails on the largest
meshes, and the step's error names it when that is the cause.

The sea-ice partitions give every core a piece of the ice-covered region and
a piece of the rest of the mesh, as MPAS-Tools' `create_seaice_partitions`
does. `prepare_seaice_partitions` decides which region each cell is in, and
the step then builds each region's graph from `cellsOnCell`. It does not call
`create_seaice_partitions`, which culls a copy of the mesh for each region and
took over two hours doing so on the finest mesh.

Both partition steps resume. A rerun rebuilds only the partitions that are
missing or unfinished, so a job that runs out of walltime costs the partitions
it was in the middle of, not the ones it had already written. Each partition
is written under another name and renamed once complete, so a kill cannot
leave a truncated file under a partition's own name. A file also counts as
finished only when it has one line per cell, which catches any truncated
partition an earlier run left.  Checking takes about a minute even for several
hundred files on the finest mesh.

## Ice-shelf cavities

Not supported.  These tasks are for meshes culled with the `calving_front`
Antarctic boundary convention, which have no cavities, and the staged files
carry no land-ice fields.  MPAS-Ocean does not require them: the `landIce*`
variables are gated on `landIcePressurePKG`, which is inactive when
`config_land_ice_flux_mode` is `off`.

We plan to add support for ice-shelf cavities soon.

## Omega

The Omega tasks run Omega's own dynamic adjustment, from the same
interpolated hydrography as MPAS-Ocean's, and stage one initial condition
holding what Omega reads at startup in E3SM: the horizontal mesh and vertical
coordinate from Omega's `initial_state` step, the state (`NormalVelocity`,
`PseudoThickness`, `SurfacePressure`, `Temperature` and `Salinity`) from the
restart of the final adjustment stage, and the shortwave extinction
coefficients (`ExtinctionCoeffRedCell` and `ExtinctionCoeffBlueCell`) from
the realistic-global `remap_shortwave_extinction` step.

Omega partitions its mesh at run time and does not yet read region masks, so
no graph partitions or MOC masks are staged for it.  The culled ocean mesh in
the shared mesh directory is made from MPAS-Ocean's initial state, so only
the MPAS-Ocean tasks stage it.

(e3sm-init-component-inputs-snow-capping-runoff-map)=

## Snow-capping runoff map

The `e3sm/init/component_inputs/snow_capping_runoff_map` task builds the map
E3SM names in `ROF2OCN_ICE_RMAPNAME`, which carries snow-capping (ice) runoff
from the land and river grid to the ocean.  River runoff keeps its own map.

The existing maps put each outlet's ice runoff into the few ocean cells
nearest it, where it can build sea ice tens of meters thick.  This map
spreads it only as far as it must go to keep the runoff in each ocean cell
under a limit:

1. The glacier fraction of each land cell comes from the 3-arcminute dataset
   that ELM's `PCT_GLACIER` is made from.  Each glaciated land cell is a
   reference runoff, uniform per unit of glaciated area.
2. The reference runoff follows MOSART's `dnID` downstream to the outlet of
   its catchment, then enters the ocean at the coastal ocean cell nearest
   that outlet.
3. Every catchment spreads evenly by area over the ocean within
   `min_footprint_radius_km` of where it enters.  A catchment too large for
   that area then fills the nearest ocean cells, by distance through the
   ocean, each up to `max_concentration` times its own area of glaciated
   land.  All catchments fill together, so neighbors share the coastal
   ocean between them.
4. No footprint crosses `iceberg_removal_latitude`, south of which
   MPAS-Ocean removes ice runoff when data icebergs are on.
5. `smoothing_steps` diffusion steps, 0 by default, soften the edges of the
   footprints.

The task needs a mesh's files in an inputdata directory and its MOSART
parameter file, which Polaris does not make, so it has no defaults for the
mesh.  Give them in a user config file, for example for
`u04-oi6to18-lr12p5`:

```cfg
[snow_capping_runoff_map]
mesh_short_name = u04-oi6to18-lr12p5
mesh_creation_date = 20261020
mosart_parameter_file = rof/mosart/MOSART_u04-oi6to18-lr12p5.nc
```

and set it up with:

```bash
polaris setup -t e3sm/init/component_inputs/snow_capping_runoff_map \
    -f u04.cfg -w <work dir>
```

The files are read from the machine's own inputdata directory unless you
set `inputdata_dir`, so a mesh can be used before it reaches the public
inputdata server.  The ocean mesh and land SCRIP file default to the staged
files under `share/meshes/mpas/unified/<id>/` for the short name and date.
A mesh whose files are staged elsewhere names them itself; u01's ocean mesh,
for example, is only staged within its MPAS-Ocean initial condition:

```cfg
[snow_capping_runoff_map]
mesh_short_name = u01-oi6to18-lr6to10
mesh_creation_date = 20260811
ocean_mesh_file = ocn/mpas-o/u01-oi6to18/mpaso.u01-oi6to18.rstFromG-chrysalis.20260825.nc
mosart_parameter_file = rof/mosart/MOSART_u01-oi6to18-lr6to10_20260925.nc
```

The `map` step writes the map, the concentration factor on the ocean mesh
in `snow_capping_runoff_concentration.nc`, and plots of it around each pole
in `concentration_south.png` and `concentration_north.png`.  The step's log
lists the 20 largest concentration factors, with the factor each cell would
have had if its catchment had not spread.  Check these before using the map.

The `assemble` step stages the map at
`inputdata/cpl/cpl6/map_<land grid>_to_<grid>_snowcap.<date>.nc`, where
`<land grid>` is the short name without its ocean part
(`u04-lr12p5`) and `<grid>` the short name without its land part
(`u04-oi6to18`).  `<date>` is `creation_date`, filled in at setup if left
blank.  It symlinks the same `sync_to_inputdata.sh` as the other tasks (see
{ref}`e3sm-init-component-inputs-copying`).

The map step runs serially but needs the memory of a compute node.  On the
finest mesh, u01, it takes about 4 minutes on a Perlmutter CPU node.

```cfg
# Options for the map that spreads snow-capping (ice) runoff into the ocean
[snow_capping_runoff_map]

# The E3SM short name of an existing unified mesh, such as u04-oi6to18-lr12p5,
# and the creation date of its staged files, as YYYYMMDD.  Both are required.
mesh_short_name =
mesh_creation_date =

# The inputdata directory the mesh's files are read from.  Empty means the
# machine's own, [inputdata] base_path, which can hold meshes that are not
# public yet.
inputdata_dir =

# The mesh's culled ocean mesh and the SCRIP file of its culled land mesh,
# absolute or relative to inputdata_dir.  Empty means the staged files under
# share/meshes/mpas/unified/, named for the mesh's short name and creation
# date.  Any file with the full MPAS mesh will do as the ocean mesh, such as
# an MPAS-Ocean initial condition.
ocean_mesh_file =
land_scrip_file =

# The mesh's MOSART parameter file, absolute or relative to inputdata_dir.
# Its dnID routes the reference runoff as MOSART routes ice runoff.  Required.
mosart_parameter_file =

# The raw 3-arcminute glacier dataset that ELM's PCT_GLACIER comes from,
# absolute or relative to inputdata_dir
glacier_file = lnd/clm2/rawdata/mksrf_glacier_3x3min_simyr2000.c120926.nc

# The creation date to stamp the staged map with, as YYYYMMDD.  Empty means
# the date of the first setup.
creation_date =

# The largest concentration factor any ocean cell may receive: the
# glaciated land area whose runoff enters the cell, per unit of its own area
max_concentration = 20.

# The number of diffusion steps that soften the edges of footprints.  Each
# step reaches about one more cell, at any resolution.  0, the fill alone,
# passed a coupled test, and 4 steps nearly double the size of the map.
smoothing_steps = 0

# The ocean distance (km) within which every glaciated catchment spreads
# evenly by area, however small, matching the 50 km cutoff of today's maps.
# Larger catchments go on to fill the nearest capacity beyond it.
min_footprint_radius_km = 50.

# The latitude south of which MPAS-Ocean removes ice runoff when data icebergs
# are on.  No footprint crosses it.
iceberg_removal_latitude = -57.

# The latitude south of which every land cell is its own outlet, as in MOSART,
# so the reference runoff is not routed.  Used only by Polaris's own routing,
# without a MOSART file.
unrouted_latitude = -60.


# Options for plots of the snow-capping runoff concentration factor
[snow_capping_runoff_concentration_viz]

# colormap options
colormap_name = cmo.amp

# the type of norm used in the colormap
norm_type = log

# A dictionary with keywords for the norm
norm_args = {'vmin': 0.1, 'vmax': 1000.}
```

(e3sm-init-component-inputs-config)=

## Configuration Options

These tasks create a shared config file in their work directories:

```cfg
# Options related to staging the component input files for an E3SM run
[component_inputs]

# The E3SM short name of the mesh, which identifies a released mesh rather
# than saying how it was built.  There is no default: only a person can decide
# that a mesh has earned one.  Unified meshes register
# theirs as [unified_mesh] e3sm_short_name; setting this option overrides it.
mesh_short_name =

# The creation date the mesh's staged files are stamped with, as YYYYMMDD:
# all but the ocean initial condition.  Filled in at setup if left blank,
# with the date a previous setup of the work directory recorded or else
# today's, so that re-running a step or setting the work directory up again
# does not rename files that are already staged.
creation_date =

# The creation date the ocean initial condition is stamped with, as YYYYMMDD.
# Each ocean model's initial condition has its own, filled in the same way, so
# that a second model's inputs can join a mesh's staged files later.
ocean_creation_date =

# The approximate maximum number of cells per core, which sets the smallest
# graph partition created
max_cells_per_core = 30000

# The approximate minimum number of cells per core, which sets the largest
# graph partition created
min_cells_per_core = 2

# The number of graph partitions to build at once, if a node has that many
# cores.  Each is a serial gpmetis process, and on a 4-million-cell mesh the
# largest need about 2 GB each, so lower this if a node runs out of memory.
partition_cpus_per_task = 128

# The fewest cores the graph-partition steps can run with
partition_min_cpus_per_task = 1

# Whether to write every sea-ice partition to partition_diag.nc, for plotting
# with seaice_mesh.nc
plot_seaice_partitions = False
```

The dates are filled in during setup, so they are saved in the work
directory's config files and rerunning a step keeps them.  Running `polaris
setup` again in the same work directory keeps them too.  To stamp new dates,
set them yourself in a user config file.

The model-dependent steps read a copy of this file in their model's
directory, `component_inputs/<model>/component_inputs.cfg`, and the other
steps the one in `component_inputs/`.

## Running on a login node

Run these tasks on compute nodes.  They include the steps that build and cull
the mesh and remap topography, and the `ocean` and `all` tasks also include
the ocean initial condition and the dynamic-adjustment model runs.

Of the steps that make the component inputs themselves, all but three only
reorganize files that already exist.  The three exceptions are
`seaice_partition_map`, which builds the remapping weights for the sea-ice
partitions with MPI, and the two graph-partition steps, which run many
`gpmetis` processes at once.  On a login node those are limited to its
`login_cores`, which on the finest meshes stretches them to many hours.
