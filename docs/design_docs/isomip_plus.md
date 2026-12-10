# ISOMIP+ Tasks

date: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

## Summary

Polaris has had ISOMIP+ mesh and topography steps since 2023, but
nothing downstream of them. The `ocean/{planar,spherical}/isomip_plus`
tasks build a mesh, remap the input geometry and stop. An earlier draft
that added an initial condition and forcing was never finished.

MPAS-Ocean has already taken part in ISOMIP+
([Yung et al. 2026](https://doi.org/10.5194/tc-20-2053-2026)) through
Compass. Section, table and equation numbers in this design refer to
the ISOMIP+ protocol
([Asay-Davis et al. 2016](https://doi.org/10.5194/gmd-9-2471-2016)).
In Polaris, the ISOMIP+ setup is a platform for idealized
ice-shelf-cavity tests:

- the `inception`, `wetting` and `drying` tasks, which scale the Ocean1
  ice load in time to test wetting and drying;
- Ocean3 and Ocean4, with a moving grounding line, planned as E3SM runs
  in which MALI replays the prescribed geometry;
- MISOMIP1, coupling MPAS-Ocean and an active MALI in E3SM.

This work delivers the first stage:

- Ocean0, Ocean1 and Ocean2 run end to end with MPAS-Ocean, on planar
  meshes;
- the `inception`, `wetting` and `drying` tasks run with a thin film
  under grounded ice and an ice load that changes over hours, so the
  grounding line moves within a short run;
- every task uses E3SM's MPAS-Ocean physics, and Ocean0–2 also have
  variants with the COM physics of the protocol;
- [Planned Extensions](#planned-extensions) states what long runs,
  standard output, Ocean3–4 and MISOMIP1 will require.

In every task, the land-ice pressure is the weight of the ice, and the
sea-surface height adjusts to it, as it will when MALI supplies the
pressure ([D13](#decisions)). The meltwater leaves the domain through
an outflow in the restoring region rather than by evaporation, so that
the tasks match what E3SM can do ([D14](#decisions)). The tasks need
MPAS-Ocean with E3SM's new
land-ice options
([E3SM#8047](https://github.com/E3SM-Project/E3SM/pull/8047)) and a cap
on the land-ice pressure in grounded cells
([E3SM-Ocean-Discussion#119](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/119)).
Both are in FAnSSIE, the E3SM development branch for ocean–ice-sheet
coupling that Polaris has as the `e3sm_submodules/FAnSSIE` submodule.

The ocean uses MPAS-Ocean's physics as E3SM configures it for ice-shelf
cavities ([D20](#decisions)). Its equation of state is `jm`, evaluated
at each layer's actual depth through an MPAS-Ocean option that this work
adds to FAnSSIE ([D22](#decisions)). The `com` variants of Ocean0–2 keep
the COM physics, for comparison with
[Yung et al. (2026)](https://doi.org/10.5194/tc-20-2053-2026)
([D21](#decisions)).

Omega does not yet support ice-shelf cavities, so it is out of scope.

| Task        | Geometry               | Grounded cells | Steps in this work           |
|-------------|------------------------|----------------|------------------------------|
| `ocean0`    | Ocean1                 | culled         | init, SSH adj., forward, viz |
| `ocean1`    | Ocean1                 | culled         | init, SSH adj., forward, viz |
| `ocean2`    | Ocean2                 | culled         | init, SSH adj., forward, viz |
| `inception` | Ocean1 × 0, 1, 1       | thin film      | init, SSH adj., forward, viz |
| `wetting`   | Ocean1 × 1, 0.99, 0.98 | thin film      | init, SSH adj., forward, viz |
| `drying`    | Ocean1 × 1, 1.01, 1.02 | thin film      | init, SSH adj., forward, viz |

`com/ocean0`, `com/ocean1` and `com/ocean2` have the same geometry and
steps as `ocean0`–`ocean2`.

The existing `ocean3` and `ocean4` tasks, which only remap their
geometry, are removed ([D8](#decisions)). All other tasks keep the
existing shared mesh and topography steps.

The Compass `isomip_plus` test group is the reference for capability,
not for code. The new steps are built from pieces Compass did not have:

- shared mesh and topography steps ({ref}`dev-shared-steps` and the
  [shared steps design](shared_steps.md));
- conservative remapping of the input geometry;
- the SSH-adjustment framework in `polaris.ocean.ice_shelf`
  ({ref}`dev-ocean-framework-ice-shelf`);
- the staged-file conventions of `OceanIOStep` and `OceanModelStep`
  ({ref}`dev-ocean-model`);
- YAML model config ({ref}`dev-ocean-framework-config`);
- shared EOS and Coriolis config ({ref}`dev-ocean-framework-eos`).

Success means:

- Ocean0–2 and the wetting and drying tasks run end to end, on planar
  meshes;
- in a short run of the wetting and drying tasks, cells along the
  grounding line dry or wet without the model failing;
- short runs of Ocean0–2 in Compass and Polaris, with the same
  MPAS-Ocean build, are compared;
- every difference between them is attributed to a cause listed under
  [Decisions](#decisions);
- the `com` variants reproduce the tasks' COM runs from before this
  change bit for bit, and every task runs with E3SM's physics.

## Requirements

### Requirement: Ocean0, Ocean1 and Ocean2 can be run with MPAS-Ocean

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Each experiment is available on planar meshes at 4, 2 and 1 km
resolution. A task produces an initial condition, brings the ice-shelf
pressure into balance with the ocean, and runs the model.

### Requirement: The wetting and drying tasks can be run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The `inception`, `wetting` and `drying` tasks run MPAS-Ocean with an
ice load that changes in time. Within a short run, the grounding line
moves far enough that cells dry or wet.

### Requirement: Geometry follows the ISOMIP+ protocol

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

Each task uses the ISOMIP+ input geometry named in the
[Summary](#summary). Floating ice thinner than 100 m is removed
(calved) before the geometry is used.

### Requirement: Grounded cells are culled where they are never used

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

Tasks with static geometry contain only the cells that hold ocean.
Tasks with time-varying geometry keep every cell, and cells under
grounded ice hold a thin film. All tasks use wetting and drying.

### Requirement: Initial conditions and forcing follow the ISOMIP+ protocol

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

| Task                             | Initial T, S | Restoring T, S |
|----------------------------------|--------------|----------------|
| `ocean0`                         | WARM         | WARM           |
| `ocean1`                         | COLD         | WARM           |
| `ocean2`                         | WARM         | COLD           |
| `inception`, `wetting`, `drying` | WARM         | WARM           |

The ocean starts at rest. Temperature and salinity are restored within
10 km of the northern boundary, and water leaves the domain there as it
would in E3SM. The domain is an f-plane at 75°S.

### Requirement: Ice-shelf pressure is balanced before the forward run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The Ocean0–2 forward runs start from a state in which the pressure from
the ice shelf and the sea-surface height are in approximate dynamic
balance. The pressure is the weight of the ice; the sea-surface height
adjusts to it.

### Requirement: Output supports regression testing and inspection

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

The forward runs write the ocean state and the land-ice fluxes, and
both can be compared with a baseline. Plots show the initial geometry,
vertical grid, temperature and salinity, and the melt at the end of the
forward run. In the wetting and drying tasks, plots also show where
the water column is at its minimum thickness as the run proceeds.

### Requirement: Differences from Compass are documented

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

Where Polaris and Compass make different choices, this design records
the choice and its expected effect. The comparison in
[Testing](#testing) attributes each observed difference to one of them.

### Requirement: The physics is E3SM's

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

Every task uses E3SM's MPAS-Ocean physics and coefficients, overridden
only where the idealized domain or wetting and drying requires. Ocean0–2
can also be run with the COM physics of the protocol.

### Requirement: The equation of state holds under ice shelves

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

A nonlinear equation of state evaluates density at the pressure of each
layer's depth, including under the ice. MPAS-Ocean runs that don't ask
for this are unchanged.

## Algorithm Design

### Algorithm Design: Ocean0, Ocean1 and Ocean2 can be run with MPAS-Ocean

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

Each task runs the existing shared mesh and topography steps, then:

1. `init` builds the initial condition and the forcing on the task's
   cells;
2. ten SSH-adjustment iterations balance the ice-shelf pressure;
3. `forward` runs the model with melt fluxes, restoring and an outflow
   in the restoring region ([D14](#decisions));
4. `viz` plots the initial condition and the forward output.

The physics is E3SM's, or COM's in the `com` variants
([D20](#decisions), [D21](#decisions)). Both use:

- three-equation melt with a 10 m boundary layer;
- wetting and drying, with a minimum layer thickness of $5\times10^{-2}$ m
  ([D18](#decisions)) and thickness fluxes upwinded only in columns
  thinner than 5 to 10 m ([D11](#decisions));
- RK4 time stepping with $\Delta t = 6$ s per km, since MPAS-Ocean
  supports wetting and drying only with RK4;
- 36 uniform z-star levels over 720 m, at least 3 levels per column,
  with partial bottom cells at least 10 % of a layer thick.

The cavity freezing point uses the MPAS-Ocean default coefficients, as
in Compass ([D6](#decisions)).

### Algorithm Design: The wetting and drying tasks can be run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The existing `TopoScale` step produces the geometry records: the Ocean1
geometry with its pressure scaled by the factors in the
[Summary](#summary) ([D15](#decisions)). The fractions are not scaled,
so the melting area stays fixed, as in Compass.

The records are hours or days apart, so that a short run moves the
grounding line ([D17](#decisions)):

| Task                | Record spacing | Forward run | Output interval |
|---------------------|----------------|-------------|-----------------|
| `wetting`, `drying` | 6 hours        | 12 hours    | 1 hour          |
| `inception`         | 4 days         | 4 days      | 6 hours         |

In each task, the load changes at a constant rate over the forward run.
The records extend one record past the end of the run, since MPAS-Ocean
reads the next record ahead.

`init` builds the initial condition from the first record. It writes
every record, on the task's cells, as land-ice forcing: pressure,
land-ice fraction and floating fraction, each with its date
([D16](#decisions)). MPAS-Ocean interpolates these fields linearly
between records.

In the forward run, the SSH is held at zero in the restoring region
([D14](#decisions)). The water that the ice displaces as its load grows
leaves the domain there, and water flows back in as the load shrinks.
The water leaves or enters with the local temperature and salinity.

The tasks then follow the Ocean0–2 sequence: SSH adjustment, a forward
run with melt and restoring, and plots. The SSH-adjustment runs use the
first record's pressure, which is also the forcing's first record, so
the forcing needs no change after adjustment ([D13](#decisions)). The
forward run reads the land-ice forcing.

```{admonition} Rationale
The displaced water must leave the cavity through the calving front.
In the 4 km mesh, the mean flow there is about 0.45 m s⁻¹ in `wetting`
and `drying` and 0.56 m s⁻¹ in `inception`.
```

### Algorithm Design: Geometry follows the ISOMIP+ protocol

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

Calving is applied to one snapshot of the 1 km input geometry at a
time, before remapping. Where the floating fraction exceeds 0.1 and
the ice is thinner than $H_{calve} = 100$ m, the ice thickness, draft,
surface and floating fraction are set to zero and the cell becomes open
ocean.

```{admonition} Rationale
The protocol (Sect. 3.1.2) requires calving as part of setting up the
topography, and the input files are not calved. About 10 % of the
floating cells in the Ocean1 and Ocean2 input geometry are thinner than
100 m. The 0.1 floating-fraction threshold is the one Compass uses. A
function that calves one snapshot can also serve the Ocean3–4 geometry
([Planned Extensions](#planned-extensions)).
```

The calved geometry is remapped conservatively onto the shared culled
mesh by the existing steps ([D1](#decisions)). The ice-shelf pressure
is $p = \rho_i g H$ with $\rho_i = 917$ kg m⁻³. The initial SSH is the
draft of floating ice at that pressure, with
$\rho_{sw} = 1028$ kg m⁻³, limited to be no deeper than the bed
([D13](#decisions)).

Among the task's cells:

- `landIceMask` is 1 where the land-ice fraction exceeds 0.5, and the
  land-ice fractions are zero elsewhere;
- the SSH-adjustment mask, which selects the cells whose SSH change is
  logged, is 1 where the land-ice fraction exceeds 0.01;
- once partial cells have moved the bed, the SSH is raised where needed
  so the water column is at least $1.1\times10^{-2}$ m thick in
  Ocean0–2, or $5\times10^{-2}$ m per active layer in thin-film tasks
  ([D18](#decisions)).

The first three thresholds are Compass's.

### Algorithm Design: Grounded cells are culled where they are never used

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

- **Static geometry (`ocean0`–`ocean2`):** a cell is kept if its
  floating plus open-ocean fraction is at least `min_ocean_fraction`
  (0.5), the rule Compass uses to cull its mesh. Grounded cells are
  never used, so all of them are culled.
- **Scaled geometry (`inception`, `wetting`, `drying`):** every cell of
  the shared mesh is kept. Cells where the draft at the land-ice
  pressure reaches the bed are grounded. They hold a thin film of fresh
  water at its freezing point under the land-ice pressure
  ([D19](#decisions)). The film is $5\times10^{-2}$ m thick per active
  layer, the column at which MPAS-Ocean caps the land-ice pressure
  ([D18](#decisions)).

```{admonition} Rationale
MPAS-Ocean cannot activate a column during a run, so a cell that holds
ocean at any time must be active from the start. The input domain is
entirely below sea level, so keeping the grounded cells of the static
geometry would add 27–34 % more cells. For the scaled geometry, a rule
based on the draft misclassifies grounded cells, whose draft in the
input can sit up to 2.5 m above the bed, so every cell is kept.
```

### Algorithm Design: Initial conditions and forcing follow the ISOMIP+ protocol

Date last modified: 2026/12/08

Contributors: Xylar Asay-Davis, Claude

Initial and restoring profiles are linear in depth:

$$
T(z) = T_0 + (T_{bot} - T_0)\,\frac{z}{z_{b}}, \qquad
S(z) = S_0 + (S_{bot} - S_0)\,\frac{z}{z_{b}},
$$

evaluated at layer midpoints, with $z_b = -720$ m.

| Profile | $T_0$ (°C) | $T_{bot}$ (°C) | $S_0$ (PSU) | $S_{bot}$ (PSU) |
|---------|------------|----------------|-------------|-----------------|
| WARM    | −1.9       | 1.0            | 33.8        | 34.7            |
| COLD    | −1.9       | −1.9           | 33.8        | 34.55           |

These are the protocol's profiles, which the COM variants use. In the
other tasks, WARM's $T_0$ is MPAS-Ocean's open-ocean freezing point at
$S_0$, and COLD has that temperature at every depth and the salinity
that gives WARM's in-situ `jm` density at each `zMid`
([D29](#decisions)).

The restoring rate is

$$
\gamma(x) = \gamma_0 \max\left(0, \frac{x - x_{r0}}{x_{r1} - x_{r0}}\right),
$$

with $\gamma_0 = 10\ \mathrm{day}^{-1}$ (a 0.1-day timescale),
$x_{r0} = 790$ km and $x_{r1} = 800$ km, using the ISOMIP+ $x$ coordinate.

The SSH is held at zero in the restoring region, so the meltwater
leaves the domain there, with the local temperature and salinity
([D14](#decisions)). No task uses evaporation.
In the wetting and drying tasks, the water that the changing ice
load displaces leaves the same way.

The Coriolis parameter is constant, $f = -1.409\times10^{-4}$ s⁻¹.

### Algorithm Design: Ice-shelf pressure is balanced before the forward run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The existing framework algorithm is used in the mode that adjusts SSH.
Each of ten iterations runs the model for one hour with melt fluxes
off. The SSH in every cell is then replaced by its value at the end of
the run, and the layers are stretched to match. The land-ice pressure
does not change ([D13](#decisions)). Compass's `adjust_ssh` changes
the pressure instead.

### Algorithm Design: Output supports regression testing and inspection

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The Ocean0–2 forward run lasts one hour by default, as in Compass's
`performance` step. Output is written at the end of the run.

The wetting and drying forward runs write output every hour (every 6
hours in `inception`). For each output time, plots show the water-column
thickness on a log scale, with columns less than twice the thin film
marked. Time series show the area of those columns under the ice and the
mean SSH in the open ocean.

Horizontal plots use the ISOMIP+ $x$ and $y$ coordinates. Transects are
at $y = 40$ km.

### Algorithm Design: Differences from Compass are documented

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

Each entry in [Decisions](#decisions) states its expected effect on the
comparison. The comparison isolates model configuration from geometry
by running the Polaris forward step on Compass's initial condition
([Testing](#testing)).

### Algorithm Design: The physics is E3SM's

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

The E3SM column is what MPAS-Ocean gets in a coupled E3SM run on a mesh
with ice-shelf cavities. Where E3SM sets a value per mesh, it is the
value that its ice-shelf meshes use ([D23](#decisions)). $\Delta x$ is
the resolution in km.

| Setting                        | COM (`com` variants)        | E3SM                                                     |
|--------------------------------|-----------------------------|----------------------------------------------------------|
| Equation of state              | linear                      | `jm` at each layer's depth ([D22](#decisions))           |
| Pressure gradient              | `pressure_and_zmid`         | `Jacobian_from_TS`, limited to each column ([D25](#decisions)) |
| Horizontal viscosity           | del2, 6.0 m² s⁻¹            | del2, $38.5\,\Delta x$ m² s⁻¹; del4, $6.83\times10^{6}\,\Delta x^3$ m⁴ s⁻¹ |
| Horizontal tracer diffusion    | del2, 1.0 m² s⁻¹            | none                                                     |
| Vertical mixing                | constant                    | KPP                                                      |
| Background viscosity           | $10^{-3}$ m² s⁻¹            | $10^{-4}$ m² s⁻¹                                         |
| Background diffusivity         | $5\times10^{-5}$ m² s⁻¹     | 0                                                        |
| Shear mixing                   | none                        | KPP's interior scheme                                    |
| Convective mixing              | 0.1 m² s⁻¹                  | 1.0 m² s⁻¹                                               |
| Boundary-layer depth smoothing | off                         | on                                                       |
| Submesoscale eddies            | off                         | Fox-Kemper, $C_e = 0.08$ ([D24](#decisions))             |
| Kinetic energy                 | cell-based                  | blended with vertex-based values                         |
| Top drag                       | implicit, $2.5\times10^{-3}$ | implicit, $4.48\times10^{-3}$ ([D26](#decisions))        |
| Bottom drag                    | $2.5\times10^{-3}$          | $10^{-3}$                                                |
| Heat, salt transfer coeff.     | 0.0194, 0.0194/35           | $2.95\times10^{-3}$, $8.42\times10^{-5}$                 |
| Tidal velocity $u_{tidal}$     | 0.01 m s⁻¹                  | 0.05 m s⁻¹                                               |
| Frazil                         | off                         | on, including under floating ice                         |

The COM linear EOS has $\rho_{ref} = 1027.51$ kg m⁻³,
$T_{ref} = -1$ °C, $S_{ref} = 34.2$ PSU,
$\alpha = 0.03836$ kg m⁻³ °C⁻¹ and $\beta = 0.8059$ kg m⁻³ PSU⁻¹. With
E3SM's physics, frazil uses E3SM's latent heat of fusion and heat
capacity, $3.337\times10^5$ J kg⁻¹ and 3996 J kg⁻¹ °C⁻¹, and adds no
surface pressure.

These overrides stay with E3SM's physics ([D20](#decisions)):

- upwind thickness flux in columns thinner than 5 to 10 m and RK4, for
  wetting and drying ([D11](#decisions));
- the water-column limit on `Jacobian_from_TS`, for the thin film
  ([D25](#decisions));
- implicit rather than explicit top drag ([D26](#decisions));
- the land-ice pressure from the ice thickness, the thin film, the
  pressure cap and the outflow (D13, D14, D18, D19);
- GM and Redi off ([D28](#decisions)).

The cavity freezing point (D6), the land-ice draft mode and the
boundary-layer thicknesses are E3SM's already. Options for forcing that
ISOMIP+ lacks, such as wind stress and shortwave, stay at Polaris's
defaults.

### Algorithm Design: The equation of state holds under ice shelves

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

A new MPAS-Ocean option makes `jm` evaluate each layer at the pressure
of its actual depth, $-z_{mid}$, rather than at a reference pressure
computed once from `refBottomDepth` ([D22](#decisions)). The depth is
converted to pressure with `jm`'s existing formula. Density displaced
to another layer uses that layer's depth, limited to the column's
active layers. Potential density, referenced to the top layer's
reference pressure, is unchanged. The option is off by default.

In a time step, MPAS-Ocean diagnoses `zMid` before density, so the
pressure is current. Any caller that computes density before `zMid` is
updated uses its last value.

## Implementation

### Implementation: Ocean0, Ocean1 and Ocean2 can be run with MPAS-Ocean

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

The task tree for one resolution is:

```
ocean/planar/isomip_plus/2km/
├── base_mesh/                       (shared, existing)
├── topo/                            (shared, existing)
│   ├── map_base/  remap_base/  cull_mesh/  map_culled/
│   ├── remap_culled/{ocean1,ocean2}/
│   └── scale/{inception,wetting,drying}/
└── z-star/
    ├── ocean0/
    │   ├── isomip_plus.cfg
    │   ├── init/
    │   ├── ssh_adjustment/{ssh_forward,ssh_adjust}_{0..9}/
    │   ├── forward/
    │   └── viz/
    ├── ocean1/  ocean2/              (same steps as ocean0)
    ├── inception/  wetting/  drying/ (same steps as ocean0)
    └── com/
        └── ocean0/  ocean1/  ocean2/ (same steps as ocean0)
```

`add_isomip_plus_tasks()` creates planar tasks only, and the
`SphericalMesh` step is removed ([D8](#decisions)). It no longer
creates the `ocean3` and `ocean4` tasks or their `remap_culled` steps.
`TopoRemap` keeps its Ocean3 and Ocean4 input files and its handling of
time records.

`IsomipPlusTest` becomes a subclass of
`polaris.ocean.ice_shelf.IceShelfTask`. Its `thin_film` attribute is
set for the scaled tasks. It adds `init` to every task, and the
SSH-adjustment, `forward` and `viz` steps only to `ocean0`–`ocean2`.

`add_isomip_plus_tasks()` creates one shared config per task, as
`add_ice_shelf_2d_tasks()` does, from:

- the existing `isomip_plus_topo.cfg`;
- `polaris.ocean.eos` `teos10.cfg`, which MPAS-Ocean runs as `jm`;
- `polaris.ocean.ice_shelf` `ssh_adjustment.cfg` and `freeze.cfg`;
- a rewritten `isomip_plus.cfg` with the vertical grid, Coriolis,
  profiles, restoring, thresholds, SSH-adjustment time steps and
  forward options;
- in `com` variants, `com.cfg`, which sets the linear EOS.

New steps in `polaris/tasks/ocean/isomip_plus/`:

- `init.py`: `Init(OceanIOStep)`;
- `ssh_forward.py`: `SshForward`, a subclass of the framework step that
  supplies the cell count and the shared physics YAML;
- `forward.py`: `Forward(OceanModelStep)`;
- `viz.py`: `Viz(OceanIOStep)`.

Model config lives in YAML files. `physics.yaml` is shared by the
SSH-adjustment and forward runs; `SshForward` passes it to the
framework as its package YAML. In `com` variants, `com.yaml` follows
it. `forward.yaml` adds the run duration, restoring, melt, the outflow
and streams. The EOS options come from the `[ocean]` section through
`update_eos=True`, not from YAML.

`Init` writes `tidalInputMask` to `forcing.nc`, 1 in the restoring
region. `forward.yaml` turns on MPAS-Ocean's tidal forcing in its
`direct` mode with zero amplitude and reads the mask. After each RK4
step, the `direct` mode sets the layer thicknesses in masked cells to
match the tidal SSH and leaves the tracer concentrations unchanged.
It does not need wetting and drying. `forward.yaml` leaves the bulk
thickness flux and bulk tracer forcing off; the melt fluxes do not
depend on them.

Both model steps estimate their cell count from the resolution and an
ocean area of 30,000 km², the figure Compass uses.

### Implementation: The wetting and drying tasks can be run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

`[isomip_plus_scaling]` holds each task's factors and record dates.
For tasks with a `Time` dimension in their topography, `Init` writes
`land_ice_forcing.nc` with `xtime`, `landIcePressureForcing`,
`landIceFractionForcing` and `landIceFloatingFractionForcing`.

`IsomipPlusTest` adds the SSH-adjustment, `forward` and `viz` steps to
every task. In thin-film tasks, `Forward`:

- turns on `config_use_time_varying_land_ice_forcing` and links
  `land_ice_forcing.nc`;
- sets the forcing interval to the spacing of the records;
- takes its run duration and output interval from
  `[isomip_plus_forward]`, which each thin-film task's config sets as
  in the table above.

### Implementation: Geometry follows the ISOMIP+ protocol

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

A new module, `polaris/tasks/ocean/isomip_plus/topo/calving.py`,
provides a public function that calves one snapshot of the input
geometry. `TopoRemap._preprocess()` calls it on each record, with the
threshold from a new `min_ice_thickness` option in
`[isomip_plus_topo]`. The mesh cull is unaffected, because it depends
only on bedrock.

The land-ice pressure and draft helpers and the freezing-point helper
from the earlier draft move to `polaris/ocean/ice_shelf/pressure.py` and
`freeze.py`, using `get_constant()`. `freeze.cfg` holds MPAS-Ocean's
default coefficients. `ice_shelf_2d` drops its private copy of
`_compute_land_ice_pressure_from_draft()` in favor of the shared one.

### Implementation: Grounded cells are culled where they are never used

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

`Init.run()`:

1. reads the shared culled mesh and the task's remapped or scaled
   topography;
2. for static geometry, removes the cells that are less than half
   floating ice or open ocean with `mpas_tools.mesh.cull`, carrying the
   topography fields over with `cull_dataset()`;
3. writes the task's mesh, with Coriolis added by
   `add_coriolis_to_dataset()`, and its graph file;
4. computes masks, fractions, pressure and bottom depth from the first
   record.

The thin-film minimum layer thickness, which must match
`config_drying_min_cell_height` in `physics.yaml`, and the seawater
density used to compute the draft from the pressure are options in
`[isomip_plus]`.
The draft comes from a new shared helper,
`compute_land_ice_draft_from_pressure()`.

### Implementation: Initial conditions and forcing follow the ISOMIP+ protocol

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

`Init.run()` continues:

5. calls `init_vertical_coord()`, which moves the bed for partial cells
   and finds each cell's active layers, then sets the SSH from the draft
   and that bed, with $5\times10^{-2}$ m per active layer in thin-film
   tasks, the thin-film mask where the task has a thin film, and the
   layer thicknesses to match with `update_layer_thickness()`;
6. evaluates the initial profile at `zMid`, sets the freezing point in
   thin-film cells, and sets zero velocity;
7. writes `mesh.nc`, `vert_coord.nc` and `init.nc` with the
   `OceanIOStep` writers, registered with
   `add_output_files_for_ocean_model_input()`;
8. writes `forcing.nc` with the restoring values and rates and
   `tidalInputMask`.

The WARM and COLD profiles are config options in `[isomip_plus]`. Each
task selects them by name in code, not by overriding the options. `warm_top_temp = freezing` and
`cold_profile = density_matched` give D29's profiles, and `com.cfg` sets
the protocol's. Polaris ports `jm` to Python for the density match. One
freezing-point helper reads either the cavity or the open-ocean
coefficients from MPAS-Ocean's default namelist, so `freeze.cfg` no
longer copies the cavity ones.

### Implementation: Ice-shelf pressure is balanced before the forward run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The task calls `setup_ssh_adjustment_steps()` with the init step's
mesh, graph and initial condition. `[ssh_adjustment]` overrides set
`adjust_variable = ssh`, and `time_integrator = RK4` and
`rk4_dt_per_km = 6` to match the forward run. The init step writes the
SSH-adjustment mask under the name in `mask_variable`.

No task used the framework's SSH mode before. `update_layer_thickness()`,
which it calls, now accepts the vertical coordinate as
`init_vertical_coord()` writes it, with one-based level indices.

### Implementation: Output supports regression testing and inspection

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

`Forward` reads the last SSH-adjustment output as its initial condition
and links `forcing.nc` as the `forcing_data` stream. It writes:

- `output.nc`, validated on `temperature`, `salinity`,
  `layerThickness` and `normalVelocity`;
- `land_ice_fluxes.nc`, validated on the 19 variables Compass compares
  in that file;
- global statistics.

`[isomip_plus_forward]` holds `run_duration` and `rk4_dt_per_km`.
`physics.yaml` turns on wetting and drying with Compass's thin-film
settings and sets the top drag coefficient.

`Viz` plots the fields the earlier draft plotted for the initial
condition. For the forward output it adds melt rate, thermal driving,
friction velocity, and top and bottom temperature and salinity. It uses `plot_horiz_field()`
and the `mpas_tools` transect functions, with the ISOMIP+ coordinates
substituted for `xCell`, `yCell`, `xVertex` and `yVertex`. In thin-film
tasks, it adds the water-column thickness at each output time and the
time series of the area under the ice where the column is at its
minimum.

New documentation:

- a user's guide page from `docs/users_guide/ocean/tasks/template.md`;
- a developer's guide page;
- `api.md` entries for the new classes and helpers.

`fanssie_pr`, the suite for tasks that need FAnSSIE, lists
`ocean/planar/isomip_plus/4km/z-star/ocean0`, which used to cover
remapping in `framework_pr`. That entry now runs the full task, and the
4 km `inception`, `wetting` and `drying` tasks join it. No other suite
changes.

### Implementation: Differences from Compass are documented

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

No code. The comparison scripts are not committed.

### Implementation: The physics is E3SM's

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

`IsomipPlusTest` takes a `variant` argument, `None` or `'com'`, which
adds a level to the task path and a config file. The split-explicit
work adds `'split_explicit'` in the same way.
`add_isomip_plus_tasks()` adds `com` variants of `ocean0`–`ocean2`.

`physics.yaml` holds E3SM's physics, including the new `jm` option, and
`com.yaml` restores COM's. `physics.yaml` keeps the thickness flux,
upwinded in thin columns, the wetting-and-drying options and the RK4
time integrator as they are. The split-explicit work moves the time integrator to config.

The shared `ssh_forward.yaml` gains `config_time_integrator`, set from
`[ssh_adjustment]`. Until now that option only chose the time step, so
`ice_shelf_2d` adjusted SSH with MPAS-Ocean's default,
`split_explicit_ab2`. The framework default becomes `split_explicit_ab2`,
so `ice_shelf_2d` is unchanged.

`[isomip_plus]` gains:

- `physics`, `e3sm` or `com`, which decides whether the model steps add
  `com.yaml`;
- the del2 and del4 viscosities at 1 km, which `SshForward` and
  `Forward` scale with the resolution and its cube.

`com.cfg` sets `physics = com` and holds the COM linear EOS, which moves
there from `isomip_plus.cfg`.

`Init` writes the initial state with `tracer_convention='mpas-ocean'`.
The protocol's profiles are potential temperature and practical
salinity, which a TEOS-10 `eos_type` would otherwise convert.

The FAnSSIE submodule moves to the commit that merges the `jm` option.
`fanssie_pr` keeps its ISOMIP+ tasks, whose baselines change. The `com`
variants are in no suite. The user's guide gains the physics table and
the `com` variants, and the developer's guide the `variant` argument.

### Implementation: The equation of state holds under ice shelves

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

The MPAS-Ocean change is on `xylar/E3SM:ocn/jm-eos-at-actual-depth`,
which starts at FAnSSIE `23b25eb360`. A pull request merges it into
`fanssie-ocn-glc-coupling`, which adds a row to the ledger in
`FANSSIE.md`.

- A new namelist record, `eos_jm`, holds
  `config_eos_jm_pressure_from_zMid`, a logical that is false by
  default. It goes in the Registry and in E3SM's namelist definition,
  defaults and `build-namelist`.
- `ocn_equation_of_state_density` passes `zMid`, `minLevelCell` and
  `maxLevelCell` to `jm`, as it does to `wright`. With the option on,
  `jm` computes a pressure for each cell and layer from `-zMid`;
  otherwise it uses `ocnEqStatePRef` as before. OpenACC directives
  cover the new arrays.
- `ocn_diagnostic_solve` and the KPP input fields compute density after
  `zMid`. The other callers, in init mode and the Eliassen–Palm
  analysis member, are checked as part of the work.

A second branch, `xylar/E3SM:ocn/fix-submesoscale-wetting-drying`,
starts at FAnSSIE `23b25eb360` and goes to FAnSSIE through its own pull
request ([D24](#decisions)). With wetting and drying,
`ocn_MLE_add_to_transport_vel` scales the submesoscale velocity by
`1 - wettingVelocityFactor`, and `ocn_eddy_compute_mixed_layer_depth`
measures the MLD from the SSH rather than from `landIceDraftForSsh`.

## Testing

### Testing and Validation: Ocean0, Ocean1 and Ocean2 can be run with MPAS-Ocean

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Set up and run the 9 Ocean0–2 tasks (3 experiments, 3 resolutions) with
MPAS-Ocean. Record wall-clock times in the pull
request's Testing comment.

### Testing and Validation: The wetting and drying tasks can be run

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

Set up and run the 9 `inception`, `wetting` and `drying` tasks with
MPAS-Ocean from FAnSSIE. Check that:

- the first record of `land_ice_forcing.nc` matches `init.nc`;
- SSH adjustment settles;
- water columns stay near the thin film or thicker during the forward
  run (wetting and drying keeps each layer from thinning below the
  minimum, but a truncated bottom layer starts below it);
- the area of columns less than twice the thin film grows in `drying` and
  `inception` and shrinks in `wetting` over the run;
- the mean SSH in the open ocean stays within a few meters of its
  initial value.

### Testing and Validation: Geometry follows the ISOMIP+ protocol

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

Unit tests cover calving on a synthetic input grid and the pressure and
freezing-point helpers. The `viz` plots show no ice thinner than 100 m
and a calving front at $x \approx 640$ km.

### Testing and Validation: Grounded cells are culled where they are never used

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

For static geometry, recompute the keep mask from the remapped
topography and check that the init mesh contains exactly those cells.
For scaled geometry, check that all cells are kept and that
thin-film cells have $5\times10^{-2}$ m per active layer, zero salinity
and the freezing-point temperature.

### Testing and Validation: Initial conditions and forcing follow the ISOMIP+ protocol

Date last modified: 2026/12/08

Contributors: Xylar Asay-Davis, Claude

Check the bottom temperature in `init.nc` against the table in the
requirement: 1.0 °C for WARM, −1.9 °C for COLD in the COM variants
and the surface freezing point elsewhere, where COLD's `jm` density
matches WARM's at every depth. Check that the
restoring rate is zero south of 790 km and $10\ \mathrm{day}^{-1}$ at
800 km. Check that the forward output's SSH is zero where
`tidalInputMask` is 1.

### Testing and Validation: Ice-shelf pressure is balanced before the forward run

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

The maximum SSH change logged by each `ssh_adjust` step decreases over
the iterations, as it does in Compass.

### Testing and Validation: Output supports regression testing and inspection

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

Run the 4 km planar tasks twice against a baseline and confirm they
pass. Inspect the plots.

### Testing and Validation: Differences from Compass are documented

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

Compass and Polaris use the same MPAS-Ocean build, and Compass's
ISOMIP+ namelist sets the same top drag coefficient. Compass's
namelists use the land-ice options that E3SM's new ones replaced, so
the build predates the new options, and the Polaris tasks are run before
their switch to them. The comparison also predates the outflow
([D14](#decisions)); Compass uses evaporation. The comparison is
at 2 km on the planar mesh for Ocean0, Ocean1 and Ocean2. Compass's
`thin_film_Ocean0`, which uses wetting and drying, is the counterpart
of `ocean0`; its standard Ocean0–2 do not use it
([D11](#decisions)). The comparison has three stages:

1. **Model config.** Compare the generated namelists and streams. Every
   difference is either removed or listed in [Decisions](#decisions).
2. **Forward run on a common initial condition.** Run the Polaris
   model config on Compass's adjusted initial condition, forcing and
   graph partition. Output should match Compass's `performance` step
   bit for bit.
3. **Whole task.** Compare the initial conditions, SSH-adjustment
   convergence, and the melt diagnostics after one hour and after one
   month: ocean area and volume, ice-shelf area, mean melt rate, total
   melt flux, mean thermal driving and mean friction velocity.

Each difference in stage 3 is attributed to one of D1–D4, D11 or D13.

### Testing and Validation: The physics is E3SM's

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

- The `com` variants are bit for bit with the tasks' COM runs from
  before this change, on FAnSSIE `23b25eb360`.
- Every task runs with E3SM's physics at 4, 2 and 1 km. SSH adjustment
  settles in 1 km `ocean2`, and the thin film stays stable with KPP and
  del4.
- Melt, thermal driving and friction velocity after one hour and one
  month of `ocean0`–`ocean2` are compared with the `com` variants.

### Testing and Validation: The equation of state holds under ice shelves

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

- With the option off, `fanssie_pr` with MPAS-Ocean from FAnSSIE plus
  this change is bit for bit with a baseline from FAnSSIE `23b25eb360`,
  for every task whose physics this work does not change, including
  `ice_shelf_2d`.
- With the option on, in one step of 4 km `ocean0`, density in the open
  ocean is close to that of `jm` at reference pressure. Under the ice,
  the difference grows with the depth of the ice base.
- Optionally, the overflow task with sigma coordinates and a nonlinear
  equation of state, which blows up in MPAS-Ocean with `jm` at reference
  pressure, runs.
- The thin-film tasks run with the submesoscale parameterization on, and
  the MLD is positive in every column.

## Planned Extensions

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

This section is not part of this work. It records what each extension
will need, so that the steps above can serve it.

**Longer wetting and drying runs.** Variants whose records are months
or years apart, with subtler grounding-line motion, as in Compass. They
depend on split-explicit wetting and drying to be affordable.

**Melt in thin columns.** The temperature that drives melt is the
average over the top 10 m of the column, but the melt fluxes are spread
with a 10 m attenuation scale, and what is left goes into the bottom
layer. In columns thinner than 10 m, the two differ. Treating the
boundary layer as one of constant thickness for both, as Losch (2008)
does, would make them consistent. MPAS-Ocean also has no melt under
grounded ice, since its floating mask is zero there. Melt in the thin
film, treated like a subglacial hydrological system, would need a melt
that cannot cool the film below its freezing point.

**Split-explicit wetting and drying.** RK4 at 6 s per km takes 20
times as many steps as the split-explicit scheme at 120 s per km.
Carolyn Begeman's split-explicit wetting and drying is not yet in E3SM,
and it is open which of her branches is current. When it is ready, it
will be merged into FAnSSIE.

**Long runs.** Ocean0 runs for 1 year and Ocean1–2 for 20. They need:

- forward runs in segments with restarts;
- monthly-mean output.

At 2 km, 20 years is about 53 million RK4 steps at 12 s, so long runs
depend on split-explicit wetting and drying.

**Standard output.** Barotropic and overturning streamfunctions and the
MISOMIP fields on the 2 km output grid, as in Compass's
`streamfunction` and `misomip` steps.

**Ocean3–4 in E3SM.** MPAS-Ocean runs coupled in E3SM, with MALI in
data mode replaying the Ocean3 or Ocean4 geometry through the coupler.
This does not use MPAS-Ocean's standalone land-ice forcing, and needs a
separate Polaris setup that builds:

- a playback file for MALI from the 101 yearly records of the input
  geometry, calved as the protocol requires (interpolated in time, then
  calved, so the calving front moves rather than thins);
- an MPAS-Ocean initial condition that keeps every cell that holds
  ocean in any record, with a thin film where it is grounded, from the
  Ocean3 or Ocean4 geometry remapped by `TopoRemap`;
- E3SM input files on the planar ISOMIP+ mesh, with latitude and
  longitude from a map projection: initial state,
  forcing, graph partitions, and SCRIP files with and without the
  land-ice mask, as in Compass's `files_for_e3sm`.

The runs use E3SM's existing wetting and drying configuration and run
outside Polaris, like other E3SM cases. Each run is 100 years. At 2 km
with a 12 s thin-film time step, that is about 260 million steps, so
the thin-film time step decides whether these runs are affordable.

**MISOMIP1.** The same E3SM configuration with an active MALI running
MISMIP+, coupled to MPAS-Ocean.

**Other variants.** The `z-star` level of the task path leaves room for
sigma-coordinate variants, which Compass had for its thin-film tests.
Omega can be added once it supports cavities.

## Decisions

### D1: Geometry comes from conservative remapping

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

The existing Polaris steps remap the input geometry conservatively,
with destination cells expanded by a factor of 2 for smoothing, and
renormalize by the fraction of bedrock below sea level. Compass applies
a Gaussian filter weighted by ocean fraction on the input grid, then
interpolates bilinearly.

*Effect:* small differences in ice draft and bathymetry, largest at the
calving front, the grounding line and the side walls.

### D2: The meshes differ

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The Polaris planar mesh covers the domain plus an 80 km buffer and is
culled where less than `min_ocean_fraction` (0.5) of a cell lies over
input bedrock below sea level. Compass builds a periodic mesh
of $n_x \times n_y$ cells, then culls it. Cell centers do not coincide.

*Effect:* comparisons are of domain statistics and plots, not of
cell-by-cell values.

### D3: Each task culls the cells it will never use

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The shared culled mesh keeps every cell that lies at least half over
input bedrock below sea level, so one mesh and one set of mapping files
serve all tasks. For static geometry, each task's `init` step then
removes the grounded cells. Tasks with time-varying geometry keep every
cell. The earlier draft instead kept grounded cells as inactive columns
with `maxLevelCell = 0`, which suits neither static nor time-varying
geometry.

*Effect:* for Ocean0–2, the ocean cells match Compass's selection rule,
so only the geometry differences of D1 and D2 remain.

### D4: Pressure comes from ice thickness

Date last modified: 2026/12/10

Contributors: Xylar Asay-Davis, Claude

Polaris computes $p = \rho_i g H$ with $\rho_i = 917$ kg m⁻³, the
reference ice density of E3SM's shared physical constants, which differs
from the protocol's 918 kg m⁻³ by about 0.1 %. Compass computes
$p = -\rho_{sw} g z_d$ with $\rho_{sw} = 1026$ kg m⁻³, except in its
thin-film tasks. The protocol allows either.

*Effect:* about 0.1 % more pressure under floating ice in Polaris than
in Compass's initial condition. SSH adjustment does not remove it
([D13](#decisions)).

In cells that are partly grounded, the remapped weight of the grounded
ice can exceed what floats at the remapped draft. At 1 km, and at 2 km
on the spherical mesh, the excess is larger than the water column in a
few cells. Without wetting and drying, those runs produced NaN within a
few steps at any time step. Computing the pressure from the draft, as
Compass does, removed the failures, but wetting and drying handles the
excess as a thin film and keeps the pressure physical
([D11](#decisions)). Polaris does nothing to relieve the excess
([D13](#decisions)).

### D5: Forcing is written by the init step

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

The earlier draft had a separate `forcing` step. The restoring profiles
need the vertical coordinate that `init` computes, and no other step
reuses the forcing, so `init` writes it, including the time-varying
land-ice forcing.

### D6: The freezing point uses MPAS-Ocean's default coefficients

Date last modified: 2026/09/29

Contributors: Xylar Asay-Davis, Claude

The cavity freezing point uses MPAS-Ocean's default coefficients, as
Compass does, both in the model and for thin-film initial temperatures.
They differ from the COM liquidus in Table 4 of the protocol.

The shared helper selects the formulation by ocean model. Omega uses
TEOS-10 for its freezing temperature, and the helper raises an error for
Omega until it supports ice-shelf cavities.

### D7: The forward run is short

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The default Ocean0–2 forward run is one hour. The `wetting` and
`drying` runs last 12 hours and the `inception` run 4 days
([D17](#decisions)). `run_duration` can be
raised by config. Long runs and standard output are
[Planned Extensions](#planned-extensions).

### D8: Wetting and drying tasks stay; Ocean3–4 and spherical tasks are removed

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The `inception`, `wetting` and `drying` tasks and the `TopoScale` step
stay. The three tasks gain the same steps as Ocean0–2.

The `ocean3` and `ocean4` tasks and their topography steps are
removed. Ocean3–4 will be E3SM runs driven by MALI in data mode, which
need a different Polaris setup
([Planned Extensions](#planned-extensions)). A standalone MPAS-Ocean
version would use a different forcing path and would not serve as a
reference for the coupled runs. `TopoRemap` keeps its support for the
Ocean3 and Ocean4 geometry, which that setup needs to find the cells
that ever hold ocean.

The spherical tasks and their JIGSAW `SphericalMesh` are removed as
well. They repeat the planar tasks on a mesh whose lengths the polar
stereographic projection, true at 75°S, stretches by 0.8–3.2 % over
the domain (64.9–71.9°S). E3SM runs will use the planar mesh, with
latitude and longitude from a map projection
([Planned Extensions](#planned-extensions)).

### D9: Omega is not supported

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

The tasks are documented as MPAS-Ocean only and are not added to Omega
suites. Using the `OceanIOStep` writers keeps the files in the form
Omega will need once it supports cavities.

### D10: Profiles follow the protocol and Compass

Date last modified: 2026/09/28

Contributors: Xylar Asay-Davis, Claude

The earlier draft gave Ocean2, `wetting` and `drying` a COLD initial
condition, and `wetting` and `drying` COLD restoring. The protocol gives
Ocean2 a WARM initial condition. The scaled tasks use the Ocean0
profiles, as Compass's wetting and drying tests do.

### D11: All model runs use wetting and drying

Date last modified: 2026/10/19

Contributors: Xylar Asay-Davis, Claude

Wetting and drying is part of the reason for implementing ISOMIP+ in
Polaris rather than porting Compass's tasks. It lets the pressure come
from the weight of the ice even where cells are partly grounded
([D4](#decisions)), and the scaled tasks need it for their thin film.
MPAS-Ocean supports wetting and drying only with RK4, so the runs use
Compass's thin-film settings and a time step of 6 s per km. Thickness
fluxes are upwinded only where wetting and drying needs it, in columns
thinner than 5 to 10 m (`config_use_spatially_variable_upwind`), and are
centered elsewhere, as in E3SM. With upwinding everywhere, split-explicit
runs gain spurious energy under the ice shelf, and their `ocean0` melt
after a month is 40% above RK4's.

*Effect:* Polaris's `ocean0` corresponds to Compass's
`thin_film_Ocean0` rather than its `Ocean0`. Compass's standard
Ocean0–2 use split-explicit time stepping without wetting and drying,
so they differ from the Polaris tasks in their time stepping and their
thin-layer treatment.

### D12: The top drag coefficient follows COM

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

Compass turned on implicit top drag but left its coefficient at the
MPAS-Ocean default of $10^{-3}$. The Polaris tasks set it to the COM
value of $2.5\times10^{-3}$, and Compass's ISOMIP+ namelist is updated
to match.

Superseded by [D20](#decisions) and [D23](#decisions). Only the `com`
variants keep the COM top drag.

### D13: Pressure is prescribed; SSH is adjusted

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

Every task keeps the land-ice pressure from the ice thickness
([D4](#decisions)), and Polaris never changes it. The initial SSH is
the draft of floating ice at that pressure, with
$\rho_{sw} = 1028$ kg m⁻³, limited by the bed. SSH adjustment moves
SSH, not the pressure. The only change to the pressure is the cap in
grounded cells that MPAS-Ocean applies
([E3SM-Ocean-Discussion#119](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/119)).

This replaces the first version of this design, in which SSH
adjustment changed the pressure, as Compass does. `ice_shelf_2d` and
the framework default still adjust the pressure.

```{admonition} Rationale
The goal is MALI coupling, in which the ice sheet supplies the pressure
and the ocean's SSH responds. There, SSH is not known in advance and
the pressure cannot be adjusted.
```

*Effect:*

- In fully floating and open-ocean cells, the initial SSH is within
  0.5 m of the remapped draft (1.4 m in 1 km Ocean2), since the input
  geometry floats at 1028 kg m⁻³. The largest SSH change in the first
  adjustment iteration is 0.3–1.0 m, compared with 5–22 m when the
  pressure was adjusted.
- In partly grounded cells along the grounding line (57–327 per task),
  the initial SSH is deeper than the remapped draft, by up to 5–20 m
  depending on the task. Pressure adjustment used to absorb this.
- In a few cells, the pressure exceeds floatation even at the bed, by
  up to 5.2 m of ice: 9–12 cells in 1 km Ocean0 and Ocean1, 2–3 in
  1 km Ocean2, and 1 in spherical 2 and 4 km Ocean0 and Ocean1. These
  cells start at the bed with the minimum column. Without the cap,
  SSH adjustment does not settle next to them in 1 km Ocean2. On the
  planar mesh, the largest SSH change grows to 5.3 m. With the cap, it
  ends at 0.1 m.
- Compass adjusts the pressure, so the two differ in how the pressure
  and SSH are balanced, not only in the initial pressure.

### D14: Water leaves through an outflow in the restoring region

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

MPAS-Ocean's tidal forcing, in its `direct` mode with zero amplitude,
holds the SSH at zero in the restoring region. The meltwater leaves the
domain there, with the local temperature and salinity. In the
wetting and drying tasks, the water that the ice displaces leaves
there too, or flows back in. No task uses evaporation.

This replaces the first version of this design, which took Compass's
evaporation at 200 m yr⁻¹ over the restoring region. Evaporation is
one of the strategies Sect. 3.1.8 of the protocol suggests for
removing the meltwater, and the protocol accepts others.

```{admonition} Rationale
E3SM's coupler sets the evaporation flux to zero when there is no
atmosphere, so ISOMIP+ runs in E3SM cannot remove water by
evaporation. With the outflow in every task, standalone and E3SM runs
on the same inputs differ only through the coupling, and no task mixes
two ways of removing water.

The domain is closed. Without an outflow, the water that the ice
displaces in the wetting and drying tasks raises sea level
everywhere: by about 2 m per 1 % step of the Ocean1 load, and by
about 210 m for the whole load. The rise lifts the ice, which works
against the change in load. In `inception`, nearly all the ice
would float. An open ocean would carry the water away. A
time-varying tidal forcing could later replace the zero amplitude.
```

An earlier version of this design also removed the displaced water
by evaporation in the restoring region, at a constant rate over the
run. The evaporation removes salt at the surface restoring salinity
rather than the local one. At about 2,000 m per day, that made the
surface salinity unstable, and it reached 50–65 PSU in `inception`.
A constant rate also does not follow the displacement, which slows
as the ice grounds. In `inception`, the open-ocean SSH rose to about
+48 m mid-run.

*Effect:*

- The meltwater leaves at the local temperature and salinity, not the
  surface restoring values.
- The SSH in the restoring region stays at zero instead of drifting
  with the difference between melt and evaporation.
- The Compass comparison predates the outflow and does not carry over
  bit for bit.
- Every ISOMIP+ baseline changes.
- All the water that the ice displaces leaves the cavity, so the
  flow through the calving front is about three times what it
  would be in a closed basin.

### D15: The wetting and drying loads change by 1 % and then 2 %

Date last modified: 2026/11/07

Contributors: Xylar Asay-Davis, Claude

`drying` thickens the Ocean1 ice by 1 % and then 2 %, and `wetting`
thins it by the same amounts, in two 6-hour steps. The first version of
this design doubled or removed the ice, and the second used the 5 % and
10 % of Compass's thin-film runs
([MPAS-Dev/compass#896](https://github.com/MPAS-Dev/compass/pull/896)).
`inception` still grows the ice from nothing.

```{admonition} Rationale
At 5 % and 10 % in 12 hours, the load changes far faster than in
coupled runs, and the films' response is dominated by that forcing. At
1 % and 2 %, `wetting` at 4 km still wets about 15 film cells in
12 hours with RK4, and each step moves the domain-wide SSH by about 2 m.
```

### D16: The land-ice forcing has no draft

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The land-ice forcing holds the pressure and fractions, not the draft.
MPAS-Ocean's default draft mode computes the draft from the pressure
([E3SM#7301](https://github.com/E3SM-Project/E3SM/pull/7301)), so a
draft in the forcing would go unused.

### D17: Forcing records are hours or days apart

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

In `wetting` and `drying`, the records are 6 hours apart and the forward
run lasts 12 hours. `inception` grows its ice over 4 days, and its run
lasts 4 days. Compass's records were a year apart.

```{admonition} Rationale
A short run that moves the grounding line suits regression testing.
Starting with aggressive grounding-line motion shows what wetting and
drying can handle; subtler, longer variants can follow
([Planned Extensions](#planned-extensions)).
```

`inception` adds the whole Ocean1 load, about 20 times more than a
`wetting` or `drying` step, so its ramp is longer. At 4 days, the flow
through the calving front is close to that in `wetting` and `drying`.

### D18: The thin film starts at MPAS-Ocean's pressure cap

Date last modified: 2026/11/02

Contributors: Xylar Asay-Davis, Claude

The thin film is $5\times10^{-2}$ m thick per active layer, so its
thickness depends on the bed depth. The layers share it in proportion to
their resting thickness, as in the rest of the z-star column. MPAS-Ocean
caps the land-ice pressure in grounded cells at the floatation pressure
of that column
([E3SM-Ocean-Discussion#119](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/119)).
The film therefore starts in balance with the pressure the model
applies.

Compass, and the first version of this design, used a 1 mm film across
all active layers. In the 4 km `drying` task, grounded cells have 6–33
active layers, so its layers started as thin as $5\times10^{-8}$ m.

A 1 mm film per active layer was used until the land-ice pressure cap
moved from a density of 1026 to 1028 kg/m$^3$. With the higher cap,
cells near the grounding line that are partly floating no longer reach
it. They drain to layers a few centimeters thick beside columns tens of
meters deep, and the flow between them grows until the run fails, as
in the 2 km `drying` task. A 5 cm film per layer makes these cells
part of the film, so the cap holds them.

*Effect:* the film is 0.3–1.65 m thick in the 4 km `drying` task.

### D19: The thin film is fresh

Date last modified: 2026/10/07

Contributors: Xylar Asay-Davis, Claude

The thin film starts with zero salinity, at the freezing point for
that salinity and the land-ice pressure, as in MPAS-Ocean's init mode
([E3SM-Ocean-Discussion#138](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/138)).
The first version of this design used the initial profile's salinity.

### D20: E3SM's physics

Date last modified: 2026/12/08

Contributors: Xylar Asay-Davis, Claude

The tasks use MPAS-Ocean's physics and coefficients as E3SM sets them
for ice-shelf cavities, overridden only where the idealized domain or
wetting and drying requires, for the top drag ([D26](#decisions)) and
for Redi ([D28](#decisions)). The ISOMIP+ tasks rehearse coupled runs of
MPAS-Ocean and MALI in E3SM, so they exercise the physics those runs
will use. RK4 stays until split-explicit wetting and drying
is available.

Rejected: the COM physics (Table 4) in every task, as in the first
version of this design.

*Effect:* melt and circulation change in every task, and the baselines
of the ISOMIP+ tasks in `fanssie_pr` change. The protocol's profiles lie
below MPAS-Ocean's open-ocean freezing point near the surface, so the
profiles change too ([D29](#decisions)).

### D21: COM variants of Ocean0–2 only

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

`com/ocean0`–`com/ocean2` keep the COM physics of the first version of
this design: the linear EOS, `pressure_and_zmid`, del2 viscosity and
diffusion, constant mixing, the COM top drag (D12) and the tuned
transfer coefficients. Ocean0–2 are the only experiments with
published results to compare against
([Yung et al. 2026](https://doi.org/10.5194/tc-20-2053-2026)). The
thin-film tasks have no COM variants.

### D22: `jm` at each layer's actual depth

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

The tasks use the `jm` equation of state, evaluated at the pressure of
each layer's actual depth rather than its reference depth. The change
is an MPAS-Ocean option on FAnSSIE, off by default, so other runs are
unchanged.

```{admonition} Rationale
`jm` evaluates each layer at a pressure computed once from
`refBottomDepth`. With z-star, layers under the ice sit far deeper than
their reference depths, so under a deep ice base the top layers are
evaluated near surface pressure. Under floating ice, the actual depth
gives the right pressure, since the ice weighs as much as the water it
displaces.
```

Rejected:

- the linear EOS until Omega supports ice-shelf cavities, which has no
  thermobaricity or cabbeling;
- `wright`, which uses each layer's actual depth but has never worked
  correctly;
- `jm` at reference depths, as on E3SM master.

### D23: Coefficients from E3SM's ice-shelf meshes

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

Where E3SM sets a coefficient per mesh, the tasks use the value of its
meshes with ice-shelf cavities:

- 13 of E3SM's 15 such meshes, including every v2 and v3 mesh, share
  the top drag coefficient $4.48\times10^{-3}$ and the heat and salt
  transfer coefficients $2.95\times10^{-3}$ and $8.42\times10^{-5}$.
- The viscosities follow `FRISwISC01to60E3r1`, `FRISwISC02to60E3r1` and
  `FRISwISC04to60E3r1`, E3SM's cavity meshes with 1, 2 and 4 km cells.
  They scale del2 with $\Delta x$ and del4 with $\Delta x^3$, from
  38.5 m² s⁻¹ and $6.83\times10^6$ m⁴ s⁻¹ at 1 km. Those meshes are not
  well tested, so these are starting values.

Rejected:

- E3SM's generic defaults: top drag $2.5\times10^{-3}$ and transfer
  coefficients 0.011 and $3.1\times10^{-4}$. They serve meshes without
  cavities, where they have no effect.
- del4 alone, without the del2 that E3SM's cavity meshes at these
  resolutions also use.

*Effect:* for the same flow, the heat transfer velocity
$\Gamma_T u_*$ is a fifth to a third of the COM value, depending on how
much the larger tidal velocity adds to $u_*$. Melt is expected to drop
unless thermal driving or the flow grows to compensate.

### D24: The submesoscale parameterization respects wetting and drying

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

With wetting and drying, MPAS-Ocean limits the submesoscale eddy velocity
by the wetting-and-drying factor, as it limits the normal velocity,
measures the mixed layer depth from the top of the column and uses the
shallower of the two cells' mixed layer depths on edges. RK4 also keeps
the wetting-and-drying limit when it rebuilds the transport velocity for
the eddies. Runs without wetting and drying are unchanged.

```{admonition} Rationale
With E3SM's physics, the thin-film tasks failed within two time steps.
The submesoscale transport drained film layers that wetting and drying
held at their minimum thickness, and under grounded ice, the mixed layer
depth measured from the draft implied by the pressure was negative.
E3SM's MISOMIP runs will have both the parameterization and a thin film.
```

Rejected: turning the parameterization off in the ISOMIP+ tasks, which
would leave the coupled runs without a fix.

### D25: `Jacobian_from_TS` is limited to each cell's water column

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

The tasks use `Jacobian_from_TS` with a new MPAS-Ocean option on FAnSSIE,
off by default, that blends each layer's pressure gradient toward the
`pressure_and_zmid` form where the common level lies outside either
cell's water column, as where a thin film borders a deep column.

```{admonition} Rationale
Next to the thin film, the common level lies in the ice, so
`Jacobian_from_TS` extrapolates the film's fresh water to depths where its
neighbor holds salty water. In the second SSH-adjustment run at 2 km, the
flow across the grounding line reached 12 m/s, against 1 m/s with
`pressure_and_zmid` or the limit. Elsewhere the limit leaves
`Jacobian_from_TS` unchanged. In Ocean0–2 at all three resolutions and
over 30 days of `ocean0` at 4 km, the three choices give nearly the same
flow and melt. Realistic cavities keep `Jacobian_from_TS` in their
interiors, and their thin films will need the same limit.
```

Rejected:

- `pressure_and_zmid` everywhere, which behaves the same in these tasks
  but would give up `Jacobian_from_TS` in realistic cavity interiors;
- `Jacobian_from_TS` without the limit, which fails in the thin-film tasks.

### D26: Top drag is implicit

Date last modified: 2026/11/02

Contributors: Xylar Asay-Davis, Claude

The tasks apply E3SM's top drag coefficient, $4.48\times10^{-3}$,
implicitly in the vertical mixing, as the COM variants apply theirs. With
implicit top drag, MPAS-Ocean left the drag out of KPP's friction velocity
under the ice; a fix on FAnSSIE puts it back, so that KPP sees the same
forcing as with explicit drag.

```{admonition} Rationale
E3SM's explicit top drag predates MPAS-Ocean's implicit option. In the
thin film, the explicit drag is stiff where the film moves fast: a 5 cm
layer moving at 1 m/s, as at a wetting front, loses its momentum to the
drag in about 11 s, less than the 12 s time step at 2 km. Implicit drag
also stays stable if the film is made thinner again.
```

Rejected: explicit top drag, as on E3SM's meshes today.

### D27: Nearly fresh water melts by the heat balance

Date last modified: 2026/10/19

Contributors: Xylar Asay-Davis, Claude

Where MPAS-Ocean's three-equation melt parameterization limits the
interface salinity, as under a fresh film, the melt rate comes from the
heat balance rather than the salt balance. The fix is on FAnSSIE and
leaves runs where the interface salinity stays above the limit
unchanged.

```{admonition} Rationale
In fresh water, the interface salinity's root is zero, and its limit of
0.001 made the salt balance refreeze the water about 400 times faster
than the heat balance allows. In the 1 km `wetting` task, a fresh film
cell that went afloat froze away in six hours, and the task failed when
a layer's thickness went negative.
```

### D28: GM and Redi are off

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

The tasks turn off GM and Redi. For GM, this matches E3SM, which ramps
it to zero below 20 km. For Redi, it departs from E3SM's cavity meshes.

```{admonition} Rationale
On its FRIS, SOwISC12 and ECwISC30 meshes, E3SM tapers Redi by the
ratio of the cell size to the Rossby radius. The radius goes to zero in
nearly unstratified water, so Redi mixes at full strength in much of
the cavity and in the thin film, where isopycnal slopes are least
defined. That is a side effect of the taper, not a choice for cavities.
Full lateral tracer mixing in film cells could also carry heat and salt
across the film. Most ISOMIP+ models use neither scheme. MPAS-Ocean
computes the Rossby-radius taper only when GM is on, so on those meshes
GM's only role is to set Redi's taper.
```

Rejected: GM and Redi on, as on E3SM's cavity meshes at 1 to 4 km.

### D29: WARM starts at the freezing point and COLD matches its density

Date last modified: 2026/12/08

Contributors: Xylar Asay-Davis, Claude

Outside the COM variants, WARM's surface temperature is MPAS-Ocean's
open-ocean freezing point at 33.8 PSU, −1.893 °C, read from its
namelist. WARM's salinity and bottom temperature are unchanged. COLD
has that temperature at every depth. Its salinity gives WARM's in-situ
density from `jm` at the pressure of each layer's depth, as the model
evaluates it ([D22](#decisions)): 33.8 PSU at the surface and
34.45 PSU at 720 m, against the protocol's 34.55. The COM variants keep
the profiles of [Asay-Davis et al. (2016)](https://doi.org/10.5194/gmd-9-2471-2016).

```{admonition} Rationale
The protocol's −1.9 °C at 33.8 PSU is 0.007 °C below the freezing point
MPAS-Ocean's frazil uses outside cavities. MISOMIP Ocean4 restores to
that water, and over years 1–85 it formed 526 km³ of frazil in the 230
tidally forced cells and 112 km³ in the other 22 restored cells, about
640 of the 706 km³ in the domain. The new COLD is nowhere below its
freezing point, and WARM reaches it only at the surface. With equal
densities, restoring to the other profile in `ocean1` and `ocean2`
drives less buoyancy-driven flow next to the restoring region.
```

Rejected: the protocol's profiles with E3SM's physics.
