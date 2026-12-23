# CFSR Ocean Initial Conditions and Standalone Mesh Patching

Creation date: 2026/12/17

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

## Summary

Polaris initializes realistic global ocean simulations from the World Ocean
Atlas 2023 (WOA23) monthly climatology
([woa23_start_month.md](woa23_start_month.md)), then runs a multi-stage dynamic
adjustment before staging files for E3SM
([e3sm_init_component_inputs.md](e3sm_init_component_inputs.md),
[e3sm_init_component_inputs_omega.md](e3sm_init_component_inputs_omega.md)).
Forecast, hindcast, and seasonal-to-decadal E3SM experiments instead need ocean
initial conditions from a specific historical or operational synoptic state:
the day-1 00Z Climate Forecast System Reanalysis (CFSR) and Climate Forecast
System Version 2 (CFSv2) ocean analyses.

Two workflows are needed:

1. **Direct E3SM initial-condition workflow.** Build an MPAS-Ocean or Omega
   initial condition from CFSR for any supported spherical or unified mesh,
   skip dynamic spinup so the synoptic state is preserved, and terminate
   directly at staged E3SM `inputdata` files.
2. **Offline initial-condition patching.** Remap any CFSR `(year, month)` cycle
   onto an already-created MPAS-Ocean or Omega initial condition or restart,
   writing a new versioned file without regenerating the mesh or overwriting
   the input.

This design stages and validates CFSR/CFSv2 GRIB2 files into the Polaris input
database during `polaris setup`, supports both MPAS-Ocean and Omega across
combined E3SM initial conditions and split Polaris files, applies CFSR sea
surface height (SSH) by default while keeping SSH optional, and exposes offline
patching as both a Polaris task and a command-line utility backed by one
library module.

Success means any supported mesh can generate ready-to-use E3SM initial
conditions directly from CFSR without dynamic spinup, and any existing
MPAS-Ocean or Omega state can be patched offline to a new CFSR cycle without
regenerating its mesh or overwriting the input. Columns must close
geometrically and thermodynamically for both models whether CFSR SSH is applied
or omitted.

## Requirements

### Requirement: Any CFSR or CFSv2 year-month cycle can be built as a reusable hydrography product

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Build an extrapolated global ocean temperature and salinity product, with
sea surface height included by default as a configurable option, from any day-1
00Z CFSR or CFSv2 year and month from January 1979 onward.

Download and validate required CFSR source files during task setup so compute
jobs require no outbound network access.

Each product records the year and month it represents.

Build products on demand by default. Optional caching never reuses one cycle's
product for another.

### Requirement: CFSR mesh initialization terminates directly at E3SM initial conditions without dynamic spinup

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Build fresh MPAS-Ocean or Omega initial conditions from either WOA23 or CFSR on
any supported spherical or unified mesh, applying CFSR sea surface height by
default when CFSR is selected while allowing quiescent zero-SSH initialization
as an option.

When initialized from CFSR, skip dynamic adjustment and package the initialized
state directly into staged E3SM initial-condition files for MPAS-Ocean or
Omega.

### Requirement: Existing MPAS-Ocean and Omega initial conditions can be patched to any CFSR cycle without regenerating the mesh

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Remap temperature, salinity, and optional sea surface height from any CFSR year
and month onto an existing MPAS-Ocean or Omega initial condition or restart,
reusing the mesh and bathymetry already in the input files.

Offline patching runs either as a Polaris task (staging source data during
setup) or from the command line. It optionally zeros velocity fields and
removes restart-only state for fresh-start hybrid runs.

### Requirement: Initialized and patched states preserve model-consistent SSH, vertical coordinates, and tracer thermodynamics

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Offline patching uses CFSR SSH by default and also supports preserved, zero,
and steric SSH modes. Steric SSH supports both the TEOS-10 and JMD95 equations
of state.

MPAS-Ocean states carry potential temperature, practical salinity, and z-star
layer thicknesses closing to seafloor depth plus target SSH.

Omega states carry conservative temperature, absolute salinity, and
pseudo-thicknesses proportional to the reference profile whose geometric
thicknesses close to seafloor depth plus target SSH.

### Requirement: Patching creates a new versioned initial condition and never overwrites its input

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Offline patching writes a new versioned file stamped with the CFSR cycle and
creation date. It fails rather than overwriting any input file, or any existing
output file unless replacement is requested.

## Algorithm Design

### Algorithm Design: Any CFSR or CFSv2 year-month cycle can be built as a reusable hydrography product

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

For a requested `(year, month)` with `year >= 1979` and `1 <= month <= 12`, the
source cycle is day 1 at `00Z`:

- Through March 2011 (`(year, month) <= (2011, 3)`): CFSR 6-hourly ocean
  analysis `ocnh01.gdas.<YYYYMM>0100.grb2` from NCEI.
- From April 2011 onward (`(year, month) >= (2011, 4)`): CFSv2 operational
  CDAS analysis `cdas1.t00z.ocngrbh01.grib2` (first-hour `00-01` UTC average of
  the `00Z` cycle) from NCEI, falling back to the `cdas1.t00z.ocngrbh01.grib2`
  member of the daily NCAR GDEX tar archive `cdas1.<YYYYMM>01.ocngrbh.tar`.

During `polaris setup`, the source GRIB2 file is resolved into the shared
Polaris input database under a cycle-unique filename
(`ocnh01.gdas.<YYYYMM>0100.grb2` or `cdas1.t00z.ocngrbh01.<YYYYMM>01.grib2`)
and validated before symlinking into the step work directory:

- The file begins with `GRIB` and ends with `7777`.
- Subsurface records match the requested `YYYYMM01` `00Z` cycle (and `0-1` hour
  `avg` step for CFSv2).
- Potential temperature (`avg_pt`) and practical salinity (`s`) have identical
  `depthBelowSea` level sets with at least two levels.

CFSR ocean GRIB2 files supply 40 `depthBelowSea` levels on a $0.5^\circ$
cell-centered grid ($360 \times 720$, latitudes $89.75^\circ$ down to
$-89.75^\circ$, longitudes $0.25^\circ$ to $359.75^\circ$). Preprocessing sorts
latitude ascending ($-89.75^\circ$ to $89.75^\circ$), rolls longitude to
$[-179.75^\circ, 179.75^\circ]$ to align with `e3sm/init` topography grids,
converts `avg_pt` from K to $^\circ$C and `s` from $\text{kg kg}^{-1}$ to PSU,
and converts $(T_{\text{pot}}, S_{\text{prac}})$ at each depth level to
canonical TEOS-10 conservative temperature and absolute salinity via
`gsw.SA_from_SP` and `gsw.CT_from_pt`. When SSH extraction is enabled (the
default), positive-up surface `sshg` (converted to m) is read from the matching
surface record; when disabled, only subsurface temperature and salinity are
read.

The $0.5^\circ$ ocean mask and seafloor elevation are formed by $2 \times 2$
area-weighted coarsening of the cached $0.25^\circ$ `e3sm/init` combined
topography. Three-dimensional tracers undergo the same two-stage
double-precision extrapolation used for WOA23 — horizontal Gaussian smoothing
and downward vertical fill inside the 3D ocean mask, followed by unmasked
horizontal and vertical fill into land and grounded ice — while optional 2D
`ssh` undergoes horizontal extrapolation across land. Outputs are cast to
single precision on write.

> **Rationale:** Staging and validating GRIB2 files during `polaris setup`
> keeps all network traffic on the login node, and coarsening the cached
> $0.25^\circ$ topography avoids adding a separate $0.5^\circ$ topography cache
> entry. Sorting cell-centered latitudes ascending without pole padding avoids
> `mbtempest` corner failures near $\pm 90^\circ$, and `float32` output matches
> packed GRIB2 precision while halving product size
> ([woa23_start_month.md](woa23_start_month.md)).

### Algorithm Design: CFSR mesh initialization terminates directly at E3SM initial conditions without dynamic spinup

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Fresh mesh initialization from CFSR shares the mesh, topography, remapping, and
resting vertical-coordinate pipeline of [global_ocean_init.md](global_ocean_init.md)
and [pstar_init.md](pstar_init.md), then writes E3SM component inputs directly
without running `dynamic_adjustment`:

1. Build bilinear remapping weights from the $0.5^\circ$ CFSR grid to the
   culled MPAS ocean mesh and remap conservative temperature, absolute
   salinity, and (when enabled, the default) extrapolated `ssh` to cell
   centers.
2. Run the coupled `pstar_init` fixed-point iteration and bathymetry-hole
   capping at resting `ssh = 0` (`SurfacePressure = 0`), extrapolating tracers
   flat below the deepest CFSR level ($\approx 4478\text{ m}$). This defines
   resting geometric thicknesses, `BottomGeomDepth`, and `RefPseudoThickness`.
3. Build the model-specific initial state:
   - When `ssh_mode = zero`, keep resting `ssh = 0`, `layerThickness = restingThickness`
     for MPAS-Ocean, and `PseudoThickness = RefPseudoThickness` for Omega.
   - When `ssh_mode = cfsr` (the default for CFSR), subtract the area-weighted
     wet-cell mean from remapped `ssh` and stretch each column from its resting
     thickness to `bottomDepth + ssh` using the model-specific column closure
     in the [SSH and vertical-coordinate design](#algorithm-design-initialized-and-patched-states-preserve-model-consistent-ssh-vertical-coordinates-and-tracer-thermodynamics),
     re-interpolating remapped tracers to the stretched layer midpoints.
4. Package the unadjusted initial state directly into E3SM's staged
   `assembled_files/inputdata/` tree:
   - **MPAS-Ocean**: merge `initial_state`'s `mesh.nc` and `init.nc`, add
     `refLayerThickness` and `zMid`, strip run-configuration attributes, and
     stage `mpaso.<grid>.<ocean_date>.nc` alongside the culled mesh, SCRIP
     files, graph partitions, and MOC basin masks.
   - **Omega**: merge `initial_state`'s `mesh.nc`, `vert_coord.nc`, and startup
     state (`NormalVelocity`, `PseudoThickness`, `SurfacePressure`,
     `Temperature`, `Salinity`) with remapped `ExtinctionCoeffRedCell` and
     `ExtinctionCoeffBlueCell`, and stage `omega.<grid>.<ocean_date>.nc`
     alongside the shared mesh and SCRIP products.

> **Rationale:** CFSR represents a specific synoptic date rather than a smooth
> climatology. Skipping `dynamic_adjustment` preserves observed fronts, eddies,
> thermocline structure, and SSH for forecast/hindcast initialization, and
> avoids building or running an ocean model executable solely to stage E3SM
> input files.

### Algorithm Design: Existing MPAS-Ocean and Omega initial conditions can be patched to any CFSR cycle without regenerating the mesh

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Offline patching operates directly on an existing model dataset without running
mesh generation, culling, or `ncremap`:

1. Read horizontal cell coordinates (`lonCell`, `latCell`, `areaCell`),
   bathymetry, active-level indices (`minLevelCell`, `maxLevelCell`), and
   vertical coordinate fields from either a single combined E3SM initial
   condition or split Polaris mesh, vertical-coordinate, and state files.
2. On each CFSR `depthBelowSea` slab, fill land NaNs with nearest-neighbor
   ocean values (`scipy.ndimage.distance_transform_edt`), append a cyclic
   longitude column so cells near the $0^\circ / 360^\circ$ seam interpolate
   smoothly, and evaluate bilinearly at target cell centers
   (`RegularGridInterpolator`).
3. Determine target layer midpoints from the chosen SSH mode (defaulting to
   `cfsr`, next section), linearly interpolate each wet column in physical
   depth, hold the shallowest and deepest valid source values constant outside
   the CFSR depth span, and enforce `[temp_min, temp_max]` and
   `[salt_min, salt_max]` bounds by raising an error or clipping when
   requested.
4. When velocity zeroing is enabled, set all velocity fields present in the
   target dataset to zero (`normalVelocity` and auxiliary MPAS-Ocean velocity
   tendencies/transports; `NormalVelocity` and any auxiliary Omega velocity
   fields).
5. When hybrid fresh-start cleanup is enabled, zero velocities, drop
   restart-only history/accumulator and pre-adjustment diagnostic fields, and
   set the initialization clock (`xtime` and `simulationStartTime` for
   MPAS-Ocean; drop restart `time` coordinate and `SimulationTime` attribute
   for Omega).

### Algorithm Design: Initialized and patched states preserve model-consistent SSH, vertical coordinates, and tracer thermodynamics

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Let $D > 0$ denote wet-cell seafloor depth (`bottomDepth` / `BottomGeomDepth`)
and $A_i$ denote `areaCell` on open-ocean wet cells $\mathcal{W}$. Four target
SSH modes $\eta^{\text{new}}$ are supported (with `cfsr` as the default for
both CFSR initialization and offline patching, and `zero` also available during
fresh initialization):

- **`cfsr` (default)**: horizontally interpolate source surface `sshg` to cell
  centers and subtract the area-weighted mean
  $\overline{\eta} = (\sum_{i \in \mathcal{W}} A_i \eta_i) / (\sum_{i \in \mathcal{W}} A_i)$.
- **`zero`**: set $\eta^{\text{new}} = 0$ on $\mathcal{W}$.
- **`preserve`** (offline patching): keep the input state's wet-cell
  $\eta^{\text{old}}$.
- **`steric`** (offline patching): horizontally and vertically interpolate both
  the CFSR source and a reference NetCDF T/S profile or climatology onto
  resting layer midpoints, integrate specific-volume anomalies over resting
  layer pressure increments $\Delta p_k$,
  $$\eta_i = \frac{1}{g} \sum_{k=k_{\min,i}}^{k_{\max,i}} \left(\alpha(S_{i,k}, T_{i,k}, p_k) - \alpha(S^{\text{ref}}_{i,k}, T^{\text{ref}}_{i,k}, p_k)\right) \Delta p_{i,k}\,,$$
  and subtract the area-weighted mean over $\mathcal{W}$. Two equations of
  state are supported:
  - **TEOS-10** (`teos-10`): converts both source and reference
    $(T_{\text{pot}}, S_{\text{prac}})$ (or in-situ $T$ when declared by
    metadata) to $(\Theta, S_A)$ via `gsw` and evaluates
    $\alpha = \text{gsw.specvol}(S_A, \Theta, p)$ with hydrostatic reference
    pressure $p_k = \rho_0 g z^{\text{rest}}_k$.
  - **JMD95** (`jm`): evaluates
    $\alpha = 1 / \rho_{\text{JMD95}}(S_{\text{prac}}, T_{\text{pot}}, p_{\text{JM}}(z^{\text{rest}}_k))$
    directly from the Jackett and McDougall (1995) polynomial in NumPy using
    MPAS-Ocean's reference pressure polynomial.

When `ssh_mode` is `zero`, `preserve`, or `steric`, surface `sshg` is not read
or required from the CFSR source file.

Ice-shelf cavities (`landIceFloatingMask`, `landIceDraft`, `landIcePressure`)
are rejected by default; when `cavity_mode = preserve` is requested on an
audited static-draft MPAS-Ocean file with `zero` or `cfsr` SSH, cavity and
ice-front columns are excluded from $\mathcal{W}$ and keep their input `ssh`
and `layerThickness`.

Column geometry and tracers are updated per model:

- **MPAS-Ocean**: uniform z-star stretching sets
  $h_k^{\text{new}} = h_k^{\text{rest}} (D + \eta^{\text{new}}) / D$, updates
  `ssh`, `layerThickness`, and `zMid`, interpolates source tracers to physical
  depths $-z_{\text{Mid}}$ (converting from canonical TEOS-10 back to
  $(T_{\text{pot}}, S_{\text{prac}})$ in `realistic_global/init`, or using
  CFSR $(T_{\text{pot}}, S_{\text{prac}})$ directly in offline patching), and
  writes `temperature`, `salinity`, and `temperatureSurfaceValue` (when
  present).
- **Omega**: `BottomGeomDepth` ($D$), `RefPseudoThickness`
  ($\tilde{h}_k^{\text{ref}}$), and open-ocean `SurfacePressure` ($p_s$) are
  held fixed. In `preserve` mode, $\eta^{\text{old}}$ is first diagnosed from
  the input `PseudoThickness`, `Temperature`, `Salinity`, and `SurfacePressure`
  via $p_k^{\text{old}}$ and
  $\eta^{\text{old}} = -D + \sum_k \rho_0 \alpha_k^{\text{old}} \tilde{h}_k^{\text{old}}$.
  For target $\eta^{\text{new}}$, each wet column solves for a scalar
  stretching factor $\gamma > 0$ with
  $\tilde{h}_k^{\text{new}} = \gamma \, \tilde{h}_k^{\text{ref}}$ by
  fixed-point iteration:
  $$\gamma^{(m+1)} = \gamma^{(m)} \frac{D + \eta^{\text{new}}}{\sum_{k=k_{\min}}^{k_{\max}} \rho_0 \, \alpha(S_{A,k}^{(m)}, \Theta_k^{(m)}, p_k^{(m)}) \, \gamma^{(m)} \tilde{h}_k^{\text{ref}}}\,.$$
  At iterate $m$, gauge midpoint pressure $p_k^{(m)}$ follows directly from
  $p_s$ and $\gamma^{(m)} \tilde{h}_k^{\text{ref}}$, geometric midpoints
  $z_k^{(m)}$ are summed upward from $-D$, source tracers are interpolated to
  $-z_k^{(m)}$ (and converted to $(\Theta_k^{(m)}, S_{A,k}^{(m)})$ at
  $p_k^{(m)}$ when starting from potential temperature and practical salinity),
  and $\alpha_k^{(m)}$ is evaluated with `gsw.specvol` (or linear EOS if
  configured). Iteration stops when
  $\max_{\mathcal{W}} |\sum_k \rho_0 \alpha_k^{(m)} \tilde{h}_k^{(m)} - (D + \eta^{\text{new}})| < 10^{-10}\text{ m}$.

> **Rationale:** Supporting both TEOS-10 and JMD95 allows steric SSH patching
> on both modern TEOS-10 initial conditions and JMD95 MPAS-Ocean restarts. For
> Omega, keeping $\tilde{h}_k^{\text{new}} = \gamma \, \tilde{h}_k^{\text{ref}}$
> satisfies Omega's p-star target-thickness distribution
> (`VertCoordMovementWeights = 1`) while closing the geometric column to
> $D + \eta^{\text{new}}$, avoiding a vertical ALE adjustment on step 1 and
> leaving `RefPseudoThickness` (and `vert_coord.nc` in split Polaris layouts)
> untouched.

### Algorithm Design: Patching creates a new versioned initial condition and never overwrites its input

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Every offline patch writes to a distinct path derived from the input stem, the
CFSR cycle `cfsr<YYYYMM>`, and a `YYYYMMDD` creation stamp:

- E3SM-named files (`<model>.<grid>.<old_date>.nc`):
  `<model>.<grid>.cfsr<YYYYMM>.<creation_date>.nc`.
- General NetCDF files (`<stem>.nc`):
  `<stem>.cfsr<YYYYMM>.<creation_date>.nc`.

Before opening datasets for writing, resolved canonical paths (`realpath`) of
all input files are compared against the resolved output path; any match raises
an error. An existing file at the output path also raises an error unless
replacement is requested. Outputs are written to a temporary `.nc.part` sibling
and moved into place with `os.replace`, carrying SHA-256 and cycle provenance
attributes.

## Implementation

### Implementation: Any CFSR or CFSv2 year-month cycle can be built as a reusable hydrography product

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Add GRIB2 dependencies in `deploy/pixi.toml.j2`, `pyproject.toml`, and
`CONDA_NAMES` in `tests/test_dependency_pins.py`:

- `cfgrib`
- `eccodes` (`python-eccodes` and `eccodes` in `deploy/pixi.toml.j2`)

`deploy.py` and `deploy/cli_spec.json` are `mache` contract files and are not
modified.

Create `polaris/ocean/cfsr/` with shared cycle, download, and source utilities:

- `cycle.py`: `get_cfsr_year_month(config)`, `format_cfsr_cycle(year, month)`
  (`YYYYMM`), URL/filename builders for CFSR and CFSv2 (NCEI and GDEX tar
  extraction), `validate_cfsr_grib()`, `resolve_cfsr_file()`,
  `stage_cfsr_input_at_setup()`, and `cleanup_staged_cfsr_input()`.
- `source.py`: `open_cfsr_dataset()`, `read_cfsr_ts()`, and `read_cfsr_ssh()`.

**Setup-time download flow:** Standard `Step._process_input` fetches a single
flat URL without archive fallback, `.tar` member streaming, or GRIB2
validation. Both `PrepareStep` (in `hydrography/cfsr`) and `CfsrPatchStep` (in
`cfsr_patch`) therefore call `stage_cfsr_input_at_setup(step)` inside
`process_inputs_and_outputs()`, which Polaris runs during `polaris setup` on
the login node:

1. If `[cfsr] cfsr_file` sets an explicit local path, register it as an input
   symlink and skip downloading.
2. Otherwise resolve the target directory from `[cfsr] download_dir` if set, or
   `step.work_dir` by default (never writing into `[paths] database_root`), and
   compute the cycle-unique `<canonical_grib_name>`.
3. If that file already exists and passes `validate_cfsr_grib()`, reuse it.
4. If it is missing and `[download] download` is `True`, download from NCEI
   (falling back to streaming `cdas1.t00z.ocngrbh01.grib2` out of the GDEX
   daily `.tar` archive when `archive` is `auto` or `gdex`), validate with
   `validate_cfsr_grib()`, atomically move into the target directory, and let
   `super().process_inputs_and_outputs()` symlink `cfsr_source.grib2` into the
   step's work directory. When `[cfsr] keep_source_file = False`, `run()`
   removes any staged source file inside `step.work_dir` after writing output.
5. If it is missing and `[download] download` is `False`, fail during
   `polaris setup` with the expected local path.

Extract the generic lat-lon extrapolation kernels from
`polaris/tasks/ocean/realistic_global/hydrography/woa23/extrapolate.py` into
`polaris/tasks/ocean/realistic_global/hydrography/extrapolate.py` so `woa23`
and `cfsr` share one implementation.

Add `polaris/tasks/ocean/realistic_global/hydrography/cfsr/` mirroring `woa23`:

```cfg
[cfsr]
year = 2000
month = 1
archive = auto
cfsr_file =
download_dir =
keep_source_file = True
include_ssh = True
extrap_threshold = 0.01
```

- `PrepareStep`: reads `cfsr_source.grib2` staged at setup, converts to
  canonical TEOS-10 `ct_an` and `sa_an` (plus surface `ssh` when
  `include_ssh = True`) on the sorted $0.5^\circ$ grid, records `year`,
  `month`, `cfsr_cycle`, and `has_ssh` global attributes, and writes
  single-precision `cfsr_combined_<yyyymm>.nc`.
- `ExtrapolateStep`: coarsens the cached $0.25^\circ$ `combine_topo` product to
  $0.5^\circ$, extrapolates `ct_an` and `sa_an` (and `ssh` horizontally when
  present) in double precision, casts to `float32`, and writes
  `cfsr_0.5_<yyyymm>_extrap.nc`.
- `CfsrVizStep`: optional diagnostic maps and sections (`run_by_default=False`).
- `Cfsr` task (`ocean/spherical/realistic_global/hydrography/cfsr`) and
  `get_cfsr_steps(component, include_viz=False)`. Both product steps keep
  `default_cached = False` so arbitrary cycles run on demand, while declaring
  `<yyyymm>` output filenames in `setup()` so `--cached` works for any cycle
  added to `polaris/ocean/cached_files.json`.

### Implementation: CFSR mesh initialization terminates directly at E3SM initial conditions without dynamic spinup

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

In `polaris/tasks/ocean/realistic_global/init/`:

- Add `hydrography = woa23` (`woa23` or `cfsr`) and `cfsr_ssh_mode = cfsr`
  (`cfsr` or `zero`) under `[realistic_global_init]` in `init.cfg` (also
  including `cfsr.cfg` when `hydrography = cfsr`).
- Add `CfsrMapStep` (subclassing `LatLonMapStep` with
  `source_mesh_name='cfsr_0.5deg'` and `source_target` resolved in `setup()`
  from `extrapolate_step.output_filename`) and `RemapCfsrStep` writing
  `cfsr_on_mesh.nc` (`ct_an`, `sa_an`, and `ssh` when `cfsr_ssh_mode = cfsr`).
- Update `RealisticPStarInitStep` to accept a generic `remap_hydrography_step`
  and `remapped_filename` (`'woa23_on_mesh.nc'` or `'cfsr_on_mesh.nc'`).
- Update `InitialStateStep` so that when `hydrography = cfsr` and
  `cfsr_ssh_mode = cfsr`, it reads remapped `ssh` and tracer profiles from
  `cfsr_on_mesh.nc`, removes the area-weighted wet-cell SSH mean, and stretches
  the converged resting columns (`update_mpas_ssh_and_tracers` or
  `update_omega_ssh_and_tracers`) before writing `init.nc`.
- Update `get_realistic_init_steps(..., hydrography='woa23')` and
  `RealisticGlobalInit.configure()` to swap between the WOA23 and CFSR upstream
  steps while keeping all `e3sm/init` cull steps and `mpas-ocean/` and `omega/`
  model subdirectories shared.

In `polaris/tasks/e3sm/init/component_inputs/`:

- Add `hydrography = woa23` (`woa23` or `cfsr`, plus `[cfsr]` options) to
  `component_inputs.cfg`.
- Extend `OceanInitialConditionStep` and `OmegaInitialConditionStep` so
  `forward_step` and `check_step` are optional:
  - When `forward_step` is given (`hydrography = woa23`), keep the existing
    behavior of staging the final `dynamic_adjustment` restart.
  - When `forward_step` is `None` (`hydrography = cfsr`), read directly from
    `initial_state` (`mesh.nc` + `init.nc` for MPAS-Ocean, adding
    `refLayerThickness` and `zMid`; `mesh.nc` + `vert_coord.nc` + `init.nc`'s
    `STATE_VARS` + `remap_shortwave_extinction` for Omega).
- Update `_add_ocean_steps()` in `polaris/tasks/e3sm/init/component_inputs/steps.py`
  (and task `configure()` when `hydrography = cfsr` is set in user config) to
  pull in `get_realistic_init_steps(..., hydrography='cfsr')` instead of
  `get_realistic_dynamic_adjustment_steps(...)`, terminating directly at
  `assembled_files/inputdata/` without creating or running any model forward
  steps.
- Allow `component_inputs` tasks (or a CFSR component-inputs task family) to
  run on any mesh in `get_base_mesh_step_names() + UNIFIED_MESH_NAMES` once
  `[component_inputs] mesh_short_name` (or `[unified_mesh] e3sm_short_name`) is
  configured.

### Implementation: Existing MPAS-Ocean and Omega initial conditions can be patched to any CFSR cycle without regenerating the mesh

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Implement offline patching in `polaris/ocean/cfsr/`:

- `interp.py`: `_horizontal_interpolate_levels()` and
  `_vertical_interpolate_and_extrapolate()` vectorized/chunked over cells,
  plus `_apply_bounds()`.
- `patch.py`: `patch_initial_condition(...)`, auto-detecting target model
  (`mpas-ocean` from `lonCell`/`layerThickness` or `omega` from
  `LonCell`/`PseudoThickness`, or explicit `model` argument) and handling both
  single-file E3SM inputs and split Polaris `state` + `horiz_mesh` (+
  `vert_coord` for Omega) inputs.
- Velocity zeroing and hybrid cleanup helpers in `patch.py` support both
  `mpas-ocean` (clearing velocity fields and restart-only history/derived
  fields while updating `xtime` and `simulationStartTime`) and `omega`
  (zeroing `NormalVelocity` and auxiliary velocities, dropping restart `time` /
  `SimulationTime`, and retaining only startup `State`, `Base`, mesh,
  vertical-coordinate, and shortwave-extinction fields).

Expose two thin front ends over `patch_initial_condition()`:

1. **CLI utility**: `utils/ocean/patch_cfsr_ic.py` with `--input`, `--output`,
   `--horiz-mesh`, `--vert-coord`, `--year`, `--month`, `--cfsr-file`,
   `--download-dir` (defaulting to a temporary directory cleaned up after
   patching, or `.` with `--download-only`), `--download-only` (for staging on
   a login node before an offline job), `--ssh-mode` (default `cfsr`),
   `--eos-type`, `--steric-reference-file`, `--zero-velocities`,
   `--prepare-hybrid-ic`, `--ic-date`, `--cavity-mode`, and `--clip`.
2. **Polaris task**: `polaris/tasks/ocean/realistic_global/cfsr_patch/`
   registered as `ocean/spherical/realistic_global/cfsr_patch`, containing a
   single `CfsrPatchStep` driven by `[cfsr]` and `[cfsr_patch]` options
   (`input_file`, `horiz_mesh_file`, `vert_coord_file`, `output_file`, `model`,
   `ssh_mode = cfsr`, `eos_type`, `steric_reference_file`, `zero_velocities`,
   `prepare_hybrid_ic`, `ic_date`, `cavity_mode`, `clip`). `CfsrPatchStep`
   stages the CFSR GRIB2 file during `polaris setup` via
   `stage_cfsr_input_at_setup()` and patches the file offline in `run()`.

### Implementation: Initialized and patched states preserve model-consistent SSH, vertical coordinates, and tracer thermodynamics

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Implement SSH and vertical-coordinate updates in `polaris/ocean/cfsr/ssh.py`:

- `compute_cfsr_ssh()` and `remove_ssh_mean()` compute area-weighted zero-mean
  open-ocean SSH on `nCells`.
- `compute_steric_ssh()` reads 1D or 3D NetCDF reference files and dispatches on
  `eos_type` (`'teos-10'` via `gsw` or `'jm'` via `jmd_density()`).
- `update_mpas_ssh_and_tracers()` applies z-star stretching to
  `restingThickness`, updates `ssh`, `layerThickness`, `zMid`, `temperature`,
  `salinity`, and `temperatureSurfaceValue`, and enforces cavity-preservation
  checks when `cavity_mode='preserve'`.
- `update_omega_ssh_and_tracers()` maps native Omega variables via
  `Ocean.map_from_native_model_vars` (or `mpaso_to_omega.yaml` in standalone
  CLI calls), runs the fixed-point $\gamma$ solver using
  `pressure_from_pseudothickness`, `geom_height_from_pseudo_height`,
  `convert_tracer_pair(..., target='teos-10')`, and `compute_specvol`, writes
  updated `PseudoThickness`, `Temperature`, `Salinity` (and `SshCell`/`Density`
  if present in the input), and maps back to native Omega names. In split Omega
  mode, `mesh.nc` and `vert_coord.nc` are read-only inputs and are not
  rewritten.

### Implementation: Patching creates a new versioned initial condition and never overwrites its input

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

`resolve_versioned_output_path()` in `polaris/ocean/cfsr/patch.py`:

- Builds `<grid_or_stem>.cfsr<YYYYMM>.<creation_date>.nc` when no explicit
  filename is supplied (using `polaris.e3sm.init.inputdata.set_creation_date`
  in `CfsrPatchTask` so re-running setup keeps the recorded creation date).
- Rejects any output path whose `os.path.realpath` equals any input file's
  `realpath`.
- Raises `FileExistsError` when the target path already exists unless
  `overwrite=True` (`--overwrite` on the CLI).
- Writes via a temporary sibling file and `os.replace` so failed runs leave no
  partial NetCDF output.

## Testing

### Testing and Validation: Any CFSR or CFSv2 year-month cycle can be built as a reusable hydrography product

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Unit tests under `tests/ocean/realistic_global/hydrography/cfsr/` (setting
caller-chosen `year` and `month` values per `tests/AGENTS.md`) verify:

- Cycle validation rejects `year < 1979` and `month` outside `1..12`.
- URL and database-filename routing selects CFSR (`ocnh01.gdas.<YYYYMM>0100.grb2`)
  through `2011-03` and cycle-unique CFSv2
  (`cdas1.t00z.ocngrbh01.<YYYYMM>01.grib2` with GDEX tar fallback) from
  `2011-04`.
- `stage_cfsr_input_at_setup()` stages and validates GRIB2 files directly into
  `step.work_dir` (or `[cfsr] download_dir` when set, leaving
  `[paths] database_root` untouched) during `setup`, reuses valid local files
  without network calls, fails at setup when `download = False` and the file is
  absent, and honors `[cfsr] keep_source_file` via
  `cleanup_staged_cfsr_input()`.
- GRIB validation rejects HTML/truncated payloads, wrong dates, non-`00Z`
  cycles, non-`0-1` hour averages for CFSv2, and mismatched `avg_pt`/`s` levels.
- `PrepareStep` and `ExtrapolateStep` wire `<yyyymm>` into output filenames,
  include `ssh` by default and omit it cleanly when `include_ssh = False`,
  coarsen $0.25^\circ$ topography to $0.5^\circ$, cast outputs to `float32`,
  record `year` and `month` attributes, and fail at setup if `--cached` is
  requested for an uncached cycle.

Integration test on Perlmutter runs `ocean/spherical/realistic_global/hydrography/cfsr`
for one CFSR cycle (e.g. `2000-01`) and one CFSv2 cycle (e.g. `2026-08`),
verifying setup-time download, CF compliance, and `viz` plots.

### Testing and Validation: CFSR mesh initialization terminates directly at E3SM initial conditions without dynamic spinup

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Unit tests verify that:

- Setting `hydrography = cfsr` in `realistic_global/init` wires `CfsrMapStep`
  and `RemapCfsrStep` into `RealisticPStarInitStep` and applies CFSR SSH
  stretching in `InitialStateStep` unless `cfsr_ssh_mode = zero` is chosen.
- Setting `hydrography = cfsr` in `component_inputs` builds zero
  `dynamic_adjustment` forward or check steps, stages `mpaso.<grid>.<date>.nc`
  and `omega.<grid>.<date>.nc` directly from `initial_state` (plus shortwave
  extinction for Omega), and produces self-contained E3SM initial conditions
  without requiring a built ocean model executable.

Integration tests on `u-oi240-lr240` (and `icos240km` with `mesh_short_name`
set) run the CFSR `component_inputs` workflow for both `mpas-ocean` and `omega`,
confirming staged E3SM trees and clean short startup runs from the staged
files.

### Testing and Validation: Existing MPAS-Ocean and Omega initial conditions can be patched to any CFSR cycle without regenerating the mesh

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Unit tests construct small synthetic MPAS-Ocean and Omega initial conditions
(both single-file E3SM layouts and split Polaris `mesh.nc` + `vert_coord.nc` +
`init.nc` layouts) and synthetic CFSR sources, verifying:

- Horizontal seam wrapping across $0^\circ / 360^\circ$, coastal NaN filling,
  and deep constant extrapolation.
- Bounds checking failure and `--clip` clamping.
- Velocity zeroing and hybrid restart cleanup for both MPAS-Ocean and Omega.
- Identical results whether invoked through `CfsrPatchStep` (with setup-time
  staging and offline `run()`) or the CLI entry point.

### Testing and Validation: Initialized and patched states preserve model-consistent SSH, vertical coordinates, and tracer thermodynamics

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Unit tests verify all four SSH modes (`cfsr`, `zero`, `preserve`, `steric`) for
both MPAS-Ocean and Omega:

- Area-weighted open-ocean SSH mean equals zero to floating-point round-off in
  `cfsr` and `steric` modes, and T/S-only sources succeed when `ssh_mode` is
  `zero`, `preserve`, or `steric`.
- Steric SSH agrees with analytical/benchmark density anomalies for both
  `teos-10` (`gsw`) and `jm` (`jmd_density()`), and gives zero SSH when source
  and reference T/S match.
- MPAS-Ocean `layerThickness` sums to `bottomDepth + ssh` on all wet cells, and
  `cavity_mode='preserve'` leaves ice-shelf columns unchanged.
- Omega `PseudoThickness` equals $\gamma \, \text{RefPseudoThickness}$ on wet
  layers, `RefPseudoThickness` is unchanged, tracers are converted to
  $(\Theta, S_A)$, and $\sum_k \rho_0 \alpha_k \tilde{h}_k$ equals
  `BottomGeomDepth` $+ \eta^{\text{new}}$ to within $10^{-10}\text{ m}$.

Integration tests patch existing `qu240km` / `e3sm-qu240` MPAS-Ocean and Omega
initial conditions to `2026-08` and run short forward steps in each model.

### Testing and Validation: Patching creates a new versioned initial condition and never overwrites its input

Date last modified: 2026/12/18

Contributors:

- Luke Van Roekel
- Gemini 4 Carbon

Unit tests verify that:

- Default output naming produces `<stem>.cfsr<YYYYMM>.<YYYYMMDD>.nc` (and
  `<model>.<grid>.cfsr<YYYYMM>.<YYYYMMDD>.nc` for E3SM files).
- Passing an output path equal (including via symlink) to any input file raises
  `ValueError` before opening the input for write.
- Existing output files raise `FileExistsError` unless `overwrite=True`, and
  the input file's checksum is unchanged after patching.
