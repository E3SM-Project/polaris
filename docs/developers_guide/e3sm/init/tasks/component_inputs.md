(dev-e3sm-init-component-inputs)=

# component_inputs

The `polaris.tasks.e3sm.init.component_inputs` package stages the input files
an E3SM run needs from one unified mesh.  See
{ref}`e3sm-init-component-inputs-tasks` for what it produces and how to run it.

## Import direction

This package lives in `e3sm/init` and imports from `polaris.tasks.ocean`,
while `polaris.tasks.ocean.realistic_global` imports from
`polaris.tasks.e3sm.init.topo.cull`.  That is acyclic only in one direction,
and it works because `polaris.tasks` fully imports
`polaris.tasks.e3sm.init` before any `add_*_tasks` function runs.

**Nothing under `polaris.tasks.ocean` may import this package.**  Reversing
the direction is the kind of change a well-meaning refactor makes, and it
fails as an import error that is hard to place.

## Steps

`get_component_inputs_steps(mesh_name, target, model)` follows the same
pattern as `get_cull_topo_steps` and `get_realistic_dynamic_adjustment_steps`:
every step comes from `Component.get_or_create_shared_step`, so the tasks that
share most of these steps get the same instances.  `target_products()` in
`assemble.py` says which products each target stages for each ocean model.

It builds **only what `target` needs**.  Asking for `seaice` does not create
the dynamic-adjustment steps at all, so a sea-ice task never waits for a model
run whose output it does not use.  Each task includes all the upstream steps
it needs, from the base mesh onward, so it can be set up on its own.

| Step | Reads | Writes |
|---|---|---|
| `BaseMeshStep` | `base_mesh.nc`, the three `*_map_culled_to_base.nc` | `base_mesh_with_maps.nc` |
| `ScripStep` | the cull step's three SCRIP files | `<region>.scrip.nc` |
| `OceanMeshStep` | MPAS-Ocean's initial state's `mesh.nc` and `init.nc` | `ocean_mesh.nc` |
| `OceanInitialConditionStep` | MPAS-Ocean's final adjustment stage's restart, once that stage's check has passed | `ocean_initial_condition.nc` |
| `OmegaInitialConditionStep` | Omega's initial state's `mesh.nc` and `vert_coord.nc`, its final adjustment stage's restart, once that stage's check has passed, and `remap_shortwave_extinction`'s `shortwave_extinction_coeffs.nc` | `ocean_initial_condition.nc` |
| `OceanGraphPartitionStep` | `culled_ocean_graph.info` | `mpas-o.graph.info.part.*` |
| `MocMasksStep` | `culled_ocean_mesh.nc` | `<mesh>_mocBasinsAndTransects<features_date>.nc` |
| `SeaiceMeshStep` | `culled_ocean_mesh.nc` | `seaice_mesh.nc`, read by the partition steps rather than staged |
| `SeaiceInitialConditionStep` | `culled_ocean_mesh.nc` | `seaice_initial_condition.nc` |
| `SeaicePartitionMapStep` | `seaice_mesh.nc`, QU60km climatology | the QU60km-to-mesh mapping file |
| `SeaiceGraphPartitionStep` | `seaice_mesh.nc`, QU60km climatology and ice-present mask, the mapping file | `mpas-seaice.graph.info.part.*` |
| `ComponentInputsAssembleStep` | the above, plus the cull step's `culled_land_mesh.nc` | `assembled_files/` |

The sea-ice partitioning is two steps rather than one because building the
remapping weights is an MPI job sized for the mapping tool, while using them
is serial.  `SeaicePartitionMapStep` descends from
{py:class}`polaris.remap.MappingFileStep`; `SeaiceGraphPartitionStep` depends
on it and reads the weights off its remapper, since the mapping file's path is
not known until it has run.  This is the same division `realistic_global` uses
between `Woa23MapStep` and `RemapWoa23Step`.

Work directories are `e3sm/init/<mesh>/component_inputs/<step_name>` for the
steps whose outputs do not depend on the ocean model, and
`e3sm/init/<mesh>/component_inputs/<model>/<step_name>` for those that do: the
ocean initial condition, the MPAS-Ocean mesh and the ocean targets' assembly
steps.  The model's steps read their own copy of `component_inputs.cfg` in
that directory, as the realistic-global model-dependent steps do (see
{ref}`dev-ocean-realistic-global-model-directories`).  The ocean graph
partitions and MOC masks are MPAS-Ocean products but depend only on the
culled mesh, so they keep one directory.

The tasks are at `e3sm/init/<mesh>/component_inputs/tasks/seaice` and
`e3sm/init/<mesh>/component_inputs/tasks/<model>/{ocean,all}`.  An ocean
model's tasks are built for that model, so its task directories never hold
the other model's step links or logs.  Putting the tasks under `tasks/` keeps
a task subdirectory from colliding with a step subdirectory, which is a real
risk when the tasks share most of their steps.

`ComponentInputsTask.configure()` fills in the creation dates.  The mesh's
date is recorded in the model-neutral `component_inputs.cfg`, which every
setup writes, and copied into the model's, so a second model's setup stamps
the shared products with the date already used for them.  Each model's
`ocean_creation_date` is its own.

The land mesh has no step of its own.  Unlike the SCRIP files it carries no
mesh name to restamp, and unlike the ocean mesh it needs no vertical
coordinate, so there is nothing to compute between the cull step and the
staged tree; `ComponentInputsAssembleStep` declares it directly.

## What is not recomputed

The cull step already writes the SCRIP descriptions, the ocean graph and the
culled-to-base index maps, and the initial-state step already writes every
vertical-coordinate field.  Several steps that were computations in Compass
are therefore staging or inversion here:

- `BaseMeshStep` **inverts** the existing forward maps rather than
  recomputing them.  They came from a nearest-element query far more expensive
  than a scatter, and inverting is what guarantees the two directions agree.
- `ScripStep` only restamps `mesh_name`, using `ncatted` rather than an
  xarray round-trip.  These are `NETCDF3_64BIT_DATA` files the cull step
  already found prohibitively slow to write directly.
- `OceanMeshStep` selects rather than computes; only `zMid` and
  `refLayerThickness` are built here.

## What comes from the framework

The graph partitioning, the general inputdata paths and the mechanics of
building the staged tree are in `polaris.e3sm.init`, so other workflows that
stage files for E3SM can use them (see {ref}`dev-e3sm-init-framework`).  Both
partition steps descend from `GraphPartitionStep` and read their options from
`[component_inputs]`; `ComponentInputsAssembleStep` descends from
`AssembleStep` and supplies its own README.  What stays here is particular to
unified meshes: their short names, the shared mesh directory, the SCRIP and
culled-mesh regions, and which products each target stages.

## Leaf modules

`names.py`, `maps.py` and `models.py` open no file and construct no step, so
the naming rules, the index inversion and the model gate are all unit testable
without a work directory.

- `names.py` — the staged paths that follow from a unified mesh's short name,
  and `ocean_grid_name`, which gives E3SM's name for the ocean and sea-ice
  grid that the framework's paths take.
- `maps.py` — `map_base_to_culled` and `base_to_culled_maps`.  Both check that
  every forward-map value is a valid base index and that no base index appears
  twice; a violation means a stale file from a different mesh, which would
  otherwise scatter into a plausible-looking wrong answer.
- `models.py` — the check, made by each ocean task's `configure()`, that the
  ocean component is set up for the task's model.  The staged files always
  match the model the dynamic adjustment ran, and a mismatch stops setup
  rather than staging one model's output under the other's name.  Sea ice
  needs no check: which task is set up decides whether sea-ice files are
  staged.

## The MOC masks borrow behavior without borrowing a component

`MocMasksStep` builds the one mask file MPAS-Ocean reads at run time.  The
masks themselves come from the mesh component's
{py:class}`polaris.tasks.mesh.spherical.feature_masks.compute.ComputeFeatureMasksStep`,
and the two MOC-specific pieces — the `mocBasinsAndTransects` filename and the
southern-boundary transects appended to the masks — come from
{py:mod}`polaris.tasks.mesh.spherical.feature_masks.moc`, which the ocean
feature-mask step uses as well.

Subclassing the *ocean* feature-mask step would have been the obvious route
and does not work.  That class inherits `OceanIOStep` to translate to and from
Omega's variable names, and `OceanIOStep.process_inputs_and_outputs` reads
`[ocean] model`.  A step owned by `e3sm/init` has no `[ocean]` section — every
config belongs to exactly one component — so setup fails with
`NoSectionError`.  Overriding the two I/O hooks is not enough either, since
`[ocean] model` is read in four places along that inheritance path.

So the MOC-specific pieces live in a module that does not depend on the ocean
model, where any component can call them.  This step and the ocean one then
share them without `e3sm/init` depending on the ocean component.

## Sea-ice does not touch the ocean

Compass copied `fCell`, `fEdge` and `fVertex` out of an ocean restart and
partitioned that restart's mesh.  Both are removed here: the Coriolis fields
are computed from latitude with `add_spherical_coriolis`, and the partitioning
reads `SeaiceMeshStep`'s output.

`add_spherical_coriolis` is called directly rather than through
`add_coriolis_to_dataset`.  The latter reads `[coriolis] type`, a config
section that has nothing to do with sea ice, and its default of `zero` would
give the wrong Coriolis fields without any error.

## Staging happens only in the assembly step

Product steps write only their own outputs; `ComponentInputsAssembleStep`
declares those outputs as inputs and materializes the tree.  Compass scatters
`symlink()` calls through the product steps, which is what makes its
`assembled_files` tree hard to reason about.

Graph partitions are the exception to declaring outputs: which core counts
exist follows from a cell count that is not known until the graph file has
been written, so they cannot be named at setup.  The assembly step lists what
the partition step produced and raises if it produced nothing.

## The snow-capping runoff map

The map is built in three modules, split the same way as the rest of the
package:

- `snow_capping_runoff.py` — the algorithm.  Like the leaf modules, it takes
  and returns arrays and datasets and opens no file, so it is unit tested on
  small synthetic meshes.  All areas are in steradians and all distances in
  radians, on the unit sphere.
- `snow_capping_runoff_map.py` — `SnowCappingRunoffMapStep`, which reads the
  files, calls the algorithm and writes the map and its diagnostics.
- `snow_capping_runoff_task.py` — `SnowCappingRunoffMapTask` and its assembly
  step.

The step reads its inputs under fixed local names, such as
`culled_ocean_mesh.nc` and `mosart_parameters.nc`, and does not know where
they come from.  By default, `setup()` links them from the inputdata
directory that `inputdata_inputs()` resolves from
`[snow_capping_runoff_map]`.  A task that builds a mesh can instead pass
`mesh_inputs`, the work-directory paths of its own steps' outputs, so moving
the map into the end-to-end mesh workflow changes only the task.

The reference runoff is routed along MOSART's `dnID` whenever
`mosart_parameters.nc` is present.  Without it, the step routes by
priority-flood over the surface elevation of the base mesh, which needs the
inputs in `ROUTING_FILENAMES`.  Only a task that builds the mesh has those,
so the inputdata task always links a MOSART file.

The map is written as NETCDF4 and converted with `ncks -6`, since the runoff
maps E3SM reads are 64-bit offset files and xarray writes those far more
slowly.  The assembly step descends from `AssembleStep`, so the map is
staged and copied into inputdata the same way as the other component
inputs.
