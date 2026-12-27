# MISOMIP Experiments in E3SM

Creation date: 2026/10/16

Contributors:

- Xylar Asay-Davis
- Claude

## Summary

This document plans running the ISOMIP+ ocean experiments (Ocean0–4) and
the MISOMIP1 coupled experiments (IceOcean1r and IceOcean1ra) in E3SM.
MPAS-Ocean and MALI exchange melt and geometry through the coupler.
Polaris builds the meshes and every input the runs need, gains a landice
component to spin up MISMIP+, and analyzes the output. E3SM runs the
simulations. The E3SM code comes from one shared development branch of
FAnSSIE, the Framework for Antarctic System Science in E3SM, which Polaris
pins as a submodule. This document calls the branch FAnSSIE. Section, table
and equation numbers refer to the protocol
([Asay-Davis et al. 2016](https://doi.org/10.5194/gmd-9-2471-2016)).

The experiments are a step toward realistic coupling of MPAS-Ocean and
MALI in Antarctica. They rehearse, on a problem whose behavior is well
understood, what realistic runs will need. The results will not be
submitted to MISOMIP, so the protocol is followed where it helps
comparison with published results, not for its own sake.

The work divides into twelve packages, each with its own design document or
E3SM pull request ([work packages](#implementation-work-packages)). This
document records what was established before designing, the requirements
and principles the packages share, and the order in which they land.

The configuration serves two purposes:

- **A test of geometry coupling.** E3SM's coupling of ice-shelf melt
  between MPAS-Ocean and MALI
  ([E3SM#8887](https://github.com/E3SM-Project/E3SM/pull/8887)) can also
  import MALI's geometry into the ocean. Import is off by default because
  no ocean initial condition matches a MALI geometry. Here, the ocean's
  initial condition is built from MALI's geometry through the coupler's
  own map, so import can be on even when MALI is static. The two models'
  meshes are independent, so partly grounded ocean cells appear at the
  grounding line, as they will in realistic runs. A coarse version is cheap
  enough to serve as a quick test of coupling changes.
- **A test of the thin film in coupled runs.** Every experiment keeps a
  thin film of water under grounded ice and uses wetting and drying,
  including Ocean0–2, whose geometry does not change.

| Experiment  | MALI       | Initial T, S | Restoring | Years | Ice geometry      |
|-------------|------------|--------------|-----------|-------|-------------------|
| Ocean0      | static     | WARM         | WARM      | 1     | Ocean1 input      |
| Ocean1      | static     | COLD         | WARM      | 20    | Ocean1 input      |
| Ocean2      | static     | WARM         | COLD      | 20    | Ocean2 input      |
| Ocean3      | data       | WARM         | WARM      | 100   | Ocean3 input      |
| Ocean4      | data       | COLD         | COLD      | 100   | Ocean4 input      |
| IceOcean1r  | prognostic | COLD         | WARM      | 100   | MALI steady state |
| IceOcean1ra | prognostic | from 1r      | COLD      | 100   | from IceOcean1r   |

The input geometry comes from BISICLES's MISMIP+ runs
([Cornford and Asay-Davis 2016](https://doi.org/10.5880/PIK.2016.002)).
The Ocean3 and Ocean4 inputs hold 101 yearly snapshots.

Success means:

- Ocean0–4, IceOcean1r and IceOcean1ra complete in E3SM at 2 km with
  geometry import on;
- at the first coupling step, the geometry the ocean imports equals its
  initial condition to round-off;
- the coupler budgets close for the exchanged melt;
- Polaris diagnoses melt, grounding-line position, volume above flotation
  and conservation from E3SM's history files;
- a 4 km Ocean0 serves as a quick test of changes on FAnSSIE.

## Status

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

The figures show where each work package stands and how the pull requests
that carry the work fit together. They are updated as the work
progresses, from the sources next to them in `misomip/`.

```{image} misomip/work_packages.svg
:alt: Status of the twelve work packages and the first stage that needs each
:width: 100%
```

```{image} misomip/code_flow.svg
:alt: How the E3SM, E3SM-Ocean-Discussion, FAnSSIE and Polaris pull requests fit together
:width: 100%
```

## What we established

These findings are from 2026-10-16. Items marked *(inferred)* come from
reading code, not from runs.

### Ice-shelf melt coupling in E3SM

- MPAS-Ocean sends MALI its net melt per unit floating area and its
  ice–ocean interface temperature. MALI sends its ice pressure, its
  floating, grounded and below-sea-level masks, and its basal conductive
  flux. The coupling is MCT only; the MOAB driver aborts if it is
  requested.
- MALI's pressure is $\rho_i g H$ wherever the bed is at or below sea
  level, grounded ice included. MPAS-Ocean divides each imported field by
  the remapped below-sea-level mask.
- Geometry import is off by default. With SOwISC12to30E3r4 and ais4to20 it
  produced NaNs within one coupling interval. In about 50 partly grounded
  cells, MALI's pressure put the ice base below the seafloor or left less
  than the initial condition's 10 m water column.
- With no atmosphere, the coupler keeps the ocean's model areas, while
  glc's areas come from the glc-to-ocean map. Conservation then needs the
  map's ocean areas to equal the ocean's model areas.
- E3SM's gravity is 9.80616 m s⁻². Polaris's constants use 9.80665.

### Idealized cases in E3SM

- E3SM has no idealized MPAS-Ocean or MALI configuration. MALI-only
  compsets with stub partners exist and are tested.
- Both drivers abort when a prognostic ocean has no atmosphere. With that
  check removed, the coupler would still compute atmosphere–ocean fluxes
  from a zero atmosphere *(inferred: non-finite)*.
- A user grid file and case variables can supply new grids, maps and
  compsets without editing E3SM's XML. Neither MPAS driver reads a domain
  file.
- The `buildnml` scripts of MPAS-Ocean and MALI pick initial conditions
  from hard-coded grid lists, so an unknown grid fails.
- On a planar mesh, MPAS-Ocean reads `sphere_radius` only for its coupler
  areas and for features these runs leave off: GM, Redi, self-attraction
  and loading, scaled freshwater fluxes and particle tracking. Planar meshes
  have a zero `sphere_radius`, so the coupler areas are not finite unless
  it is set.
- E3SM's MPAS-Ocean namelist omits the `wetting_drying` and
  `tidal_forcing` groups, and its run loop never builds the tidal forcing.
  E3SM never writes the stream that holds the interior-restoring fields.
- MALI's E3SM defaults differ from the protocol. The ice density is
  910 kg m⁻³, and ice removed at the calving front reaches the ocean as
  runoff.

### A moving grounding line

- MALI's data mode reads only thickness. It checks for a new record each
  month and takes the latest one, without interpolation. The one existing
  data-mode file, for ais8to30, holds no thickness, so no E3SM test has run
  a changing thickness. Static and data modes send no conductive flux.
- With wetting and drying, MPAS-Ocean resets its floating mask and
  fraction at every step: 0 where the draft is below the bed, 1 elsewhere.
  Nothing checks for ice, so open-ocean cells become floating and receive
  land-ice fluxes. In Polaris's 2 km Ocean0, after one month with
  MPAS-Ocean from Polaris's E3SM submodule, all 4,336 open-ocean cells were
  floating, and their freshwater flux was 5 % of that under the ice. The
  code is on E3SM master
  ([E3SM#7301](https://github.com/E3SM-Project/E3SM/pull/7301)).
- The same reset overwrites the floating fraction imported from MALI with
  0 or 1. The melt MPAS-Ocean sends MALI is normalized by MALI's own
  remapped fraction, which the melt coupling keeps separately. The two
  differ in partly floating cells.
- Without a cap on the land-ice pressure under grounded ice
  ([E3SM-Ocean-Discussion#119](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/119)),
  imported pressure puts the draft below the bed. Fluxes must also be
  zeroed where the ice is grounded
  ([E3SM-Ocean-Discussion#141](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/141)).
  The melt coupling has neither.

### Wetting and drying

- E3SM master supports wetting and drying with RK4 only, apart from local
  time stepping, which E3SM does not use.
- Carolyn Begeman's split-explicit work is the first 43 commits of
  [cbegeman/E3SM:alt-wetting-drying-se](https://github.com/cbegeman/E3SM/tree/alt-wetting-drying-se),
  ending at `abc3b5daee`. The same series is in
  `ocn-add-wetting-drying-se-and-fix-vlr`, bundled with other work. It is
  unreviewed research code, and no pull request exists. Its barotropic
  factor has no land-ice terms. It also replaces master's RK4 wetting
  factor, dropping its ssh-gradient and subgrid branches, and the
  grounded-ice pressure cap edits the first of these. Merging it onto
  [xylar/E3SM:ocn/thin-film-wetting-drying](https://github.com/xylar/E3SM/tree/ocn/thin-film-wetting-drying)
  therefore takes a design decision, not only conflict resolution.
- The RK4 thin-film runs of Polaris's `inception` task took, on Chrysalis
  on 2026-10-07:

  | Mesh        | Cells  | MPI tasks | Time per step |
  |-------------|--------|-----------|---------------|
  | 4 km planar | 2,916  | 8         | 56 ms         |
  | 2 km planar | 11,590 | 36        | 64 ms         |

  At 2 km and 12 s per step on 36 tasks, a year takes about 2 days and 100
  years about 195 days. RK4 suffices for Ocean0 and short tests only.

### Polaris and Compass

- Polaris's standalone ISOMIP+ tasks, not yet merged, run Ocean0–2 and
  three thin-film tasks with MPAS-Ocean. They need the grounded-ice
  pressure cap and E3SM's new land-ice melt equations
  ([E3SM#8047](https://github.com/E3SM-Project/E3SM/pull/8047)), which are
  not in Polaris's E3SM submodule.
- Polaris builds MPAS-Ocean from one E3SM checkout per work directory,
  `e3sm_submodules/E3SM-Project` by default. `ice_shelf_2d` runs in
  `mpaso_pr`, `mpaso_nightly` and `framework_pr`.
- The spherical ISOMIP+ meshes are JIGSAW meshes. Their projection is true
  at 75°S, but the domain lies at 65–72°S, so lengths are scaled by 1.008
  to 1.032.
- Polaris has no landice component. Albany was removed from Polaris's
  deployment, and the `MALI-Dev` submodule, from 2024-10-31, is unused.
- Unmerged Polaris tasks stage SCRIP files, initial conditions and graph
  partitions for realistic E3SM meshes, but no coupler maps and nothing
  for MALI.
- Compass's MISMIP+ spin-up runs MALI's first-order velocity solver, which
  needs Albany, for 20,000 years from a 100 m slab in one job. Its
  pre-spun 2 km state puts the centerline grounding line at 423–425 km,
  outside the protocol's 450 ± 10 km.
- Compass's ocean `misomip` step computes the COM standard output from
  monthly means. No landice code in Compass relates to MISOMIP1.

### What the first E3SM run showed

These findings are from 2026-10-31: 4 km Ocean0 for 5 days, with a static
MALI on the shallow-ice solver, RK4, the MCT driver, and the inputs from
`e3sm/init`.

- A planar ocean runs in E3SM with `sphere_radius` set. Its mesh needs no
  mapping onto the sphere. MPAS-Ocean reads the Coriolis parameter from
  the initial condition.
- It runs with five small changes to FAnSSIE: the driver without an
  atmosphere, the wetting-and-drying and tidal-forcing namelist groups,
  inputs named by case variables for MPAS-Ocean and MALI, and MALI's
  namelist without the removed lapse rate.
- Every ocean input from the coupler other than glc's is zero. At the
  first coupling step, the imported land-ice pressure, land-ice fraction
  and floating fraction equal the initial condition bit for bit.
- Runs with import on and off first differed after the first coupling
  interval, in the 146 partly floating cells: by day 5, SSH by up to
  1.8 cm. Wetting and drying reset the floating fraction to 0 or 1, and
  each import restored MALI's fractional value before the land-ice fluxes
  were computed. With floating cells keeping the input's fraction, the two
  runs are bit for bit over 5 days, and melt in partly floating cells
  drops by about a quarter, since they melt only over their floating
  fraction.
- The coupler reads the glc-to-ocean runoff maps whenever ice-shelf
  coupling is on, so the run uses the conservative glc-to-ocean map for
  them.
- The ocean's coupler area factor is exactly 1, and glc's is 1 to
  $1 + 4\times10^{-5}$.
- After 5 days, before the floating-fraction change, E3SM's melt was within
  4 % of standalone Polaris's (50.3 and 52.4 Gt yr⁻¹). The standalone tasks
  kept the evaporation inherited from Compass in the restoring region,
  while E3SM's coupler sets those fluxes to zero ([D8](#decisions)).

## Requirements

### Requirement: The experiments run in E3SM

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Ocean0–4, IceOcean1r and IceOcean1ra run in E3SM with MPAS-Ocean and MALI
as the only active components. MALI is static in Ocean0–2, replays the
prescribed geometry in Ocean3–4, and evolves in IceOcean1r and
IceOcean1ra.

### Requirement: Imported geometry matches the ocean's initial condition

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

At the first coupling step, the land-ice pressure, land-ice fraction and
floating fraction that MPAS-Ocean imports from MALI equal those in its
initial condition, to round-off.

### Requirement: Exchanged fluxes are conserved

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The meltwater and heat one model sends are what the other receives, to
the precision of the coupler budgets.

### Requirement: A thin film lies under all grounded ice

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

In every experiment, each ocean cell under grounded ice holds a thin film
of water, and the ocean uses wetting and drying.

### Requirement: The experiments follow the protocol

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Each experiment follows the protocol, except for the departures listed
under [Decisions](#decisions).

### Requirement: Polaris provides everything the E3SM cases need

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

For ocean resolutions of 4 and 2 km, Polaris produces the meshes, initial
conditions, MALI data-mode files, mapping files, graph partitions and case
configuration for each experiment.

### Requirement: Polaris spins up MISMIP+ with MALI

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Polaris builds and runs MALI. It produces a MISMIP+ steady state whose
grounding line crosses the centerline at 450 ± 10 km.

### Requirement: Polaris analyzes the E3SM runs

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

From E3SM history files, Polaris computes melt, grounding-line position,
volume above flotation and conservation. Its plots compare runs with each
other, with standalone runs and with published results.

### Requirement: A coarse configuration tests the coupling

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

A short 4 km Ocean0 run exercises melt coupling and geometry import, as a
quick test of changes to E3SM's coupling.

### Requirement: The E3SM code comes from one branch

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Polaris's standalone builds and the E3SM cases use E3SM code from one
branch, which Polaris pins. A change can land there before E3SM,
E3SM-Ocean-Discussion or MALI-Dev merges it. Each change on the branch can
be traced to the branch it came from and to its upstream pull request, if
there is one. A Polaris suite regression-tests every change to the branch.

## Algorithm Design: shared principles

Each principle is stated once here and cited by name in the package
designs.

### Principle: independent meshes, one projection

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

MALI and MPAS-Ocean run on separate planar meshes. MALI's resolution is
chosen for the ice dynamics, for example 1 km or finer near the grounding
line. The ocean's is 4 or 2 km. Both meshes take latitude and longitude
from one transverse Mercator projection whose central meridian runs along
the domain's long axis, on a sphere of E3SM's radius. The ocean's E3SM
initial condition sets `sphere_radius` to E3SM's radius, which MPAS-Ocean
uses only for its coupler areas.

```{admonition} Rationale
Across the domain's 80 km width, the projection's scale error is below
$2\times10^{-5}$ and its area error below $4\times10^{-5}$, so planar model
areas and the map's spherical areas differ by no more than that. Fluxes
conserve exactly because E3SM takes the ocean's coupler areas from the
map, as it does MALI's, and corrects for areas under the ice shelves.
[D2](#decisions) and [D13](#decisions) record the alternatives.
```

### Principle: the ocean follows MALI

Date last modified: 2026/11/05

Contributors: Xylar Asay-Davis, Claude

The ocean's land-ice fields are what the coupler would deliver from MALI's
initial geometry. Polaris applies the coupler's own glc-to-ocean geometry
map $R$ to MALI's initial export, then the normalization MPAS-Ocean
applies when it imports geometry. $R$ smooths: it is built with each ocean
cell inflated by one ocean cell width, 4 km at 4 km and 2 km at 2 km, and
the ocean's bed is smoothed the same way ([D25](#decisions)). Fluxes keep
the conservative map. With $m$ MALI's below-sea-level mask and $\phi_f$ and
$\phi_g$ its floating and grounded masks, the land-ice pressure is

$$
p = \frac{R(m \rho_i g H)}{R(m)},
$$

and the floating and land-ice fractions are $R(m\phi_f)/R(m)$ and
$R(m(\phi_f + \phi_g))/R(m)$, each capped at 1. All three are zero where
$R(m) = 0$ and where the land-ice fraction is at most 10⁻³, so slivers at
the calving front are open ocean. MALI's mesh reaches past its calving
front, so $R(m)$ is 1 in the open ocean beyond it and the pressure tapers
to zero across the front ([D30](#decisions)). In data mode, the initial
condition matches the record MALI reads at the start.

The constants are E3SM's and the protocol's ([D6](#decisions)):
$\rho_i = 918$ kg m⁻³, $g = 9.80616$ m s⁻², and an ocean density of
1028 kg m⁻³ in both MALI's flotation test and MPAS-Ocean's draft. The
ocean's bed comes from the same source as MALI's, on the ocean's mesh, with
no minimum water column imposed, and partial bottom cells keep every
bottom layer at least a tenth of a full layer ([D26](#decisions)). The thin
film and the grounded-ice pressure cap handle cells whose pressure exceeds
flotation.

```{admonition} Rationale
Separate remaps of the input for each model would disagree at grounding
lines, which is where the realistic test of geometry import failed.
Going through the coupler's map makes the first import a no-op for any
MALI mesh, and it is how realistic initial conditions will need to be
built.
```

### Principle: pressure is prescribed and SSH adjusts

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

Polaris never changes the land-ice pressure, as in the standalone ISOMIP+
tasks. Before the E3SM run, SSH adjustment with standalone
MPAS-Ocean brings the SSH into balance with the pressure, so the import
stays a no-op.

### Principle: a thin film and an outflow

Date last modified: 2026/11/02

Contributors: Xylar Asay-Davis, Claude

As in the standalone thin-film tasks, every ocean cell under grounded ice
holds a fresh film, 5 cm per layer ([D23](#decisions)), at MPAS-Ocean's
pressure cap, and the SSH is held at zero in the restoring region by
MPAS-Ocean's tidal forcing, in its direct mode with zero amplitude. Meltwater and the water the ice displaces leave
there with the local temperature and salinity. Every E3SM experiment
takes the wetting-and-drying settings of the thin-film tasks, including
the velocity ramp of split-explicit wetting and drying, since every
experiment keeps a film.

```{admonition} Rationale
E3SM adds meltwater as a volume, and in Ocean3–4 and MISOMIP1 the ice load
also changes. The protocol suggests evaporation to remove the meltwater
but accepts other strategies (Sect. 3.1.8). The outflow handles both, and
the thin-film tasks found evaporation unstable at the rates a changing
load needs.
```

### Principle: E3SM's physics

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

The ocean uses E3SM's MPAS-Ocean physics and coefficients, including the
heat and salt transfer coefficients, overridden only where the idealized
domain or wetting and drying requires, or where E3SM's default predates a
better option, as its explicit top drag does. The protocol supplies the
geometry, the initial profiles and the restoring. Ocean0–2 also have
variants with the COM physics (Table 4) for comparison with Yung et al.
(2026). The standalone tasks keep the COM physics until they are moved
to E3SM's physics ([D16](#decisions)).

### Principle: stub partners

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The atmosphere, land, sea ice, river and wave components are stubs. With
no atmosphere, the coupler skips the atmosphere–ocean fluxes, so the only
fluxes the ocean receives come from MALI. MALI's calving and face-melt
runoff are kept out of the ocean, since calved ice adds no freshwater in
the protocol (Sects. 3.1.2 and 4).

### Principle: one E3SM branch

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

All E3SM code this work needs comes from FAnSSIE, a long-lived, shared
development branch of the Framework for Antarctic System Science in E3SM,
`fanssie-ocn-glc-coupling` on E3SM-Ocean-Discussion/E3SM, that Polaris pins
as the submodule `e3sm_submodules/FAnSSIE`. Builds of MPAS-Ocean and MALI
for this work point to it explicitly, as they would to any MPAS-Ocean
development branch, and E3SM cases are created from it. Changes land on
FAnSSIE when they work. A ledger on the branch, `FANSSIE.md`, lists each
change, the branch it came from and its upstream pull request, if any.
Moving changes upstream is encouraged but is not a condition for landing
them. Polaris's `fanssie_pr` suite is the standard regression test for
every change to the branch.

```{admonition} Rationale
E3SM and MALI-Dev will not merge these changes at the pace this work
needs; E3SM's new land-ice melt equations have waited since February for
master to take non-BFB changes. Without one branch, Polaris pull requests
wait on, or stack onto, chains of unmerged E3SM pull requests.
```

### Principle: a first E3SM run before the cases

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

The first E3SM run is 4 km Ocean0 on FAnSSIE, with a static MALI and RK4,
and it is WP7's first step. FAnSSIE could not run it: its driver stopped
when a prognostic ocean had no atmosphere, and MPAS-Ocean's namelist
builder had no wetting-and-drying or tidal-forcing groups. WP7 makes the
smallest changes that let a hand-built case run, and its design follows
from what that run shows, before WP6 writes case configurations. The run
reads WP5's meshes and maps and WP6's Ocean0 initial conditions, so it
tests the inputs that will merge. Its findings go into this document and
the package designs ([What the first E3SM run
showed](#what-the-first-e3sm-run-showed)).

```{admonition} Rationale
A separate prototype script, the first plan, would build the meshes, maps
and initial conditions twice, and its findings would then have to be
carried over to the code that merges.
```

## Implementation: work packages

Date last modified: 2026/11/03

Contributors: Xylar Asay-Davis, Claude

E3SM code for these packages lands on FAnSSIE. Every package's design
document lives in Polaris, as close to its code as possible: in the
Polaris pull request that implements it, as that branch's first commit. A
package whose code is in E3SM has its design in the Polaris pull request
that first tests or uses it. This document covers WP0 and the plan as a
whole. Task, step and file names are working names.

| Package                   | Code in       | Delivers                                                  | Design lives in                                   |
|---------------------------|---------------|-----------------------------------------------------------|---------------------------------------------------|
| WP0 FAnSSIE               | Polaris, E3SM | the shared development branch and Polaris submodule       | this document                                     |
| WP1 Standalone ISOMIP+    | Polaris, E3SM | Ocean0–2 and thin-film tasks; the floating-mask fix       | `isomip_plus.md`                                  |
| WP2 Split-explicit W&D    | E3SM          | wetting and drying with a thin film in split-explicit     | `split_explicit_wetting_drying.md`                |
| WP3 Landice component     | Polaris       | component, MALI build, Albany                             | `landice_component.md`                            |
| WP4 MISMIP+               | Polaris       | MALI mesh for MISOMIP1, spin-up, experiments              | `mismip_plus.md`                                  |
| WP5 Meshes and maps       | Polaris       | projection, SCRIP files and maps in `e3sm/init`           | `misomip_e3sm_init.md`, shared with WP6           |
| WP6 E3SM inputs           | Polaris       | initial conditions, data files, partitions, cases         | `misomip_e3sm_init.md`, shared with WP5           |
| WP7 Idealized cases       | E3SM          | no atmosphere, coupler areas, namelists, user grids       | `misomip_e3sm_cases.md`                           |
| WP8 Moving grounding line | E3SM          | grounded-ice cap and fluxes; fractions; data mode         | `misomip_moving_grounding_line.md`                |
| WP9 Analysis              | Polaris       | diagnostics and comparisons                               | `misomip_analysis.md`                             |
| WP10 Subgrid W&D          | E3SM, Polaris | subgrid wetting and drying in partly grounded cells       | the PR that first tests it                        |
| WP11 E3SM's physics       | Polaris, E3SM | E3SM's physics in the ISOMIP+ tasks; COM variants         | `isomip_plus.md`, in the PR that switches physics |

### WP0: The FAnSSIE branch

FAnSSIE starts from E3SM master with the work this plan already depends
on:

- E3SM's new land-ice melt equations
  ([E3SM#8047](https://github.com/E3SM-Project/E3SM/pull/8047)) and their
  fixes;
- two-way land-ice coupling with MOAB
  ([E3SM#8661](https://github.com/E3SM-Project/E3SM/pull/8661));
- the ocean–MALI melt coupling with MCT
  ([E3SM#8887](https://github.com/E3SM-Project/E3SM/pull/8887));
- the thin film and pressure cap under grounded ice
  ([E3SM-Ocean-Discussion#119](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/119));
- land-ice fluxes only under floating ice, and the floating-mask fix
  ([E3SM-Ocean-Discussion#141](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/141),
  [#142](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/142)).

Pull requests for this work then target FAnSSIE rather than
E3SM-Ocean-Discussion's master, as Omega's target its `develop` branch.

Polaris pins FAnSSIE as a submodule, so that Polaris's work can be
reviewed and merged without waiting for E3SM. E3SM-Project stays the
default for every other Polaris build ([D15](#decisions)). No framework
change is needed: a setup that needs FAnSSIE points to the submodule.

A `fanssie_pr` suite comes with the submodule. The ice-shelf tasks leave
`mpaso_pr`, `mpaso_nightly` and `framework_pr` for it, since they use
options E3SM-Project lacks. Every task that needs FAnSSIE joins
`fanssie_pr`, and every change to FAnSSIE is tested with it against a
baseline from the branch's previous commit.

### WP1: Standalone ISOMIP+

The standalone ISOMIP+ tasks, Ocean0–2 and the thin-film tasks, build
MPAS-Ocean from FAnSSIE. Every later package reuses their initial
condition, SSH adjustment, thin film and forcing. All of them, with or
without a film, use the outflow, not the evaporation inherited from
Compass ([D8](#decisions)).

The floating mask over the open ocean is fixed first, on FAnSSIE, so that
the reset applies only where there is land ice. The standalone tasks are
rerun with the fix before they merge. The same work drops the JIGSAW
spherical meshes and most of the spherical tasks ([D2](#decisions)). The
tasks use partial bottom cells, and the thin film is placed on the bed
that partial cells leave ([D26](#decisions)).

### WP2: Split-explicit wetting and drying

WP2 starts from `abc3b5daee` merged onto FAnSSIE ([D10](#decisions)).
RK4 keeps master's wetting factor, with the grounded-ice changes and its
ssh-gradient and subgrid branches. Carolyn Begeman's factors serve only
the split-explicit scheme. They see grounded ice through the cap on the
land-ice pressure, as RK4's factor does. In both schemes, water flows into a
cell under ice heavier than flotation only where it could lift the ice.
WP2 must also:

- fix the known defects, such as a loop over cells that fills an edge
  array, and remove the debugging output;
- make the direct tidal forcing work with the split-explicit scheme;
- find the largest stable time step with a thin film.

Polaris adds split-explicit variants of the thin-film tasks and Ocean0 to
test it. The work lands on FAnSSIE, and an upstream pull request can
follow when it is ready. E3SM's default `split_explicit_ab2` stays
without wetting and drying ([D18](#decisions)).

WP2 also makes the thin film robust under the split-explicit scheme and
makes grounded cells drain faster, since the film stays too thick for too
long. The E3SM runs showed that the series alone is not enough: the film
went unstable under KPP, and the melt exceeded RK4's at the shelf margin.
One pull request
([E3SM-Ocean-Discussion#175](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/175))
brings the series and these fixes to FAnSSIE, after Carolyn Begeman's
review, and a temporary branch combines it with FAnSSIE for runs until
then ([D19](#decisions)). It replaces the first such pull request
([E3SM-Ocean-Discussion#144](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/144)).
Until split-explicit is on FAnSSIE, the other packages use RK4.

Comparing split-explicit with RK4 on Ocean0 found three defects that the
thin film alone did not explain:

- The split-explicit integrators add Coriolis to the barotropic and
  baroclinic velocities without the thickness weighting of RK4's
  potential-vorticity flux form, so they do net work where layer
  thickness varies across edges. An option splits RK4's form between the
  modes instead ([D27](#decisions)). It is on FAnSSIE, and MISOMIP's
  configurations turn it on.
- Split-explicit limited drying per column, so a thin layer in a thicker
  column could drain, and a floating film blew up. It now limits drying
  per layer, as RK4 does, and its stage 3 uses the same edge thickness as
  the rest of the step ([D28](#decisions)).
- Remnant bottom layers, millimeters thick, came from the initial
  condition, not from split-explicit ([D26](#decisions)).

With these fixed, split-explicit still melted about 9% more than RK4 after
three weeks of Ocean0, through a stronger depth-mean cavity circulation.
The excess came from the outer iteration: it converges with alternating
sign, so the state handed to vertical mixing carries a residual whose sign
depends on whether the number of iterations is odd or even, and switch-like
mixing in near-neutral cavity water turns that sign into a systematic
difference. No fix tried so far removes it without a cost or accuracy
penalty, so split-explicit keeps two outer iterations and the excess is
documented ([D29](#decisions)).

### WP3: Landice component

A `landice` component joins `ocean` and `seaice`, with its framework in
`polaris/landice/`, its tasks in `polaris/tasks/landice/`, a MALI model
step, a MALI build and a landice database area. Albany returns through
Polaris's own deployment, `./deploy.py --with-albany`. MALI-Dev's
`develop` stays the landice default, which FAnSSIE also merges in, and
builds for this work point to FAnSSIE explicitly, as for the ocean
([D15](#decisions)). The first tasks are Compass's `dome`, with both
velocity solvers, and they join `fanssie_pr`. Setup builds MALI only when
a MALI step will run, not when every MALI step's outputs are cached: a
build takes minutes and writes its products into the MALI-Dev submodule.

Static and data-mode initial conditions need only MALI's mesh conversion,
which lives in the landice framework, not a MALI build, so WP6 can start
before Albany is back.

### WP4: MISMIP+

Tasks `landice/mismip_plus/1km/...` port Compass's spin-up to Polaris.
The 1 km MALI mesh for MISOMIP1 is a shared step in the `mesh` component,
which WP5's steps build on. MISOMIP's copy of it reaches about 20 km past
the calving front, with the steady state copied onto it by cell position
([D30](#decisions)). The tasks have:

- the bed (Eqs. 1–4), Weertman friction, and the densities 918 and
  1028 kg m⁻³;
- a spin-up from Trevor Hillebrand's 1 km state, in restartable segments,
  until the grounding line and ice volume converge;
- the rate factor $A$ tuned so the grounding line crosses the centerline
  at $450 \pm 10$ km;
- Ice0, Ice1r, Ice1ra, Ice2r and Ice2ra, which run, and Ice1rr and Ice2rr,
  which exist but do not;
- in every experiment but not the spin-up, calving of floating ice thinner
  than 10 m, removal of icebergs, and a calving front held at 640 km
  ([D32](#decisions));
- the MISMIP+ output: grounding line, volume above flotation and grounded
  area, computed in a public `landice` module from any dataset with MALI's
  thickness, bed and mesh, with the densities as arguments, so WP9 can
  apply it to E3SM's output.

The steady state, cached with `polaris cache`, is MALI's initial condition
for IceOcean1r.

### WP5: Meshes and maps

The meshes come from the standalone tasks: the ocean's planar meshes at 4
and 2 km from the ISOMIP+ tasks' shared steps, and MALI's 1 km mesh from
WP4. Every experiment uses that MALI mesh, which covers all of the ISOMIP+
box's ice, so each ocean resolution has one set of SCRIP files and maps.

Shared steps in `e3sm/init`, under `e3sm/init/<mesh_name>/` as the
realistic component inputs (`component_inputs`) are, build from them:

- latitude, longitude and SCRIP files for each mesh, from the projection;
- conservative maps between the ocean and each MALI mesh in both
  directions, in the variants E3SM's coupler expects.

Polaris makes no runoff map, since MALI's runoff stays out of the ocean
(WP7).

These products exist only for E3SM, so they sit with the other files
`e3sm/init` makes from meshes before a run. If the first E3SM run finds that
E3SM needs a spherical ocean, the ocean mesh is mapped onto the sphere
with the same projection ([D2](#decisions)).

### WP6: E3SM inputs

Tasks `e3sm/init/<mesh_name>/misomip/<experiment>` build:

- MALI initial conditions: static and data-mode ones from the protocol
  input, remapped to MALI's cells and calved, and prognostic ones from
  WP4;
- data-mode files for Ocean3–4 ([D7](#decisions));
- MPAS-Ocean initial conditions that follow MALI through WP5's smoothed
  geometry map, on a bed smoothed the same way ([D25](#decisions)), with
  partial bottom cells, the thin film, profiles, restoring and outflow
  forcing, after SSH adjustment;
- graph partitions for both models at the planned task counts;
- the case configuration: a grid file and a user-mods directory with
  namelists, streams and XML changes ([D12](#decisions)).

MALI's namelists set `config_always_compute_fem_grid = .false.`
([D20](#decisions)). The tasks reuse the realistic component inputs' code
rather than copy it: E3SM short names for the grids are required options,
`gpmetis` builds the partitions, and an assembly step stages the files in
an inputdata-style tree. Unlike the realistic inputs, which are one set
per mesh, the initial conditions and case configuration are per
experiment. A standalone forward run on the same inputs serves the
comparison in WP9.

### WP7: Idealized cases in E3SM

WP7 starts with the first E3SM run
([principle](#algorithm-design-shared-principles)), which cannot run
without some of the changes below. These changes land on FAnSSIE. None is
specific to ISOMIP+, so they can go upstream when E3SM wants them:

- a prognostic ocean without an atmosphere: relax the driver check and
  skip the atmosphere–ocean fluxes ([D4](#decisions));
- the ocean's coupler areas from the glc-to-ocean map when there is no
  atmosphere, as glc's already are, with area corrections under the ice
  shelves too, so the exchanged fluxes conserve exactly;
- the `wetting_drying` and `tidal_forcing` namelist groups, with the tidal
  forcing built every step;
- initial conditions, data-mode files and graph partitions named by case
  variables, for MPAS-Ocean and MALI, so `buildnml` accepts grids it does
  not list;
- a driver option, the case variable `GLC_RUNOFF_TO_OCN`, that turns off
  glc-to-ocean runoff while keeping ice-shelf coupling, so MALI's calving
  and face-melt runoff stay out of the ocean and no runoff map is needed;
- wetting and drying that decides only where ice floats: grounded cells
  get a floating fraction of 0, and floating cells keep the fraction from
  their input (the initial condition, land-ice forcing or MALI) rather
  than 1, in standalone runs as in E3SM, with no option; without it, runs
  with import on and off diverge even with static geometry;
- MALI's E3SM namelist without the surface-air-temperature lapse rate,
  which MALI-Dev removed from MALI's Registry but not from its namelist
  defaults, so every E3SM case with MALI fails at initialization.

Everything specific to the experiments comes from Polaris's user-mods
directory ([D12](#decisions)): namelists, the streams for interior
restoring, the tidal mask and MALI's data mode, and the XML changes.
Compsets are given by long name. The grid files are staged on inputdata,
whether or not E3SM's code on master uses them.

### WP8: A moving grounding line

On FAnSSIE:

- make the grounded-ice pressure cap safe for threaded runs;
- use one ocean density in that cap, MPAS-Ocean's draft and MALI's
  flotation test;
- make MALI's masks and pressure agree at each export in data mode: when
  a new thickness record takes effect, MALI's export carries the new
  pressure and ice fraction but the previous record's floating fraction
  for one glc coupling interval, as the 4 km Ocean3 runs in E3SM showed;
- stop MALI restoring its initial calving front outside prognostic mode,
  as it already stops calving and iceberg removal there, so that ice
  advancing in a data-mode record is not removed, as in Ocean4;
- keep the ocean's land-ice mask fixed during a run, in E3SM and in
  standalone time-varying forcing, while the imported land-ice fractions
  follow MALI ([D36](#decisions)); cells whose ice fraction is at most
  10⁻³, slivers at the calving front, get no land-ice fractions, in the
  import and in the inputs;
- compute melt in every cell where glc's floating fraction is above 10⁻³,
  in proportion to that fraction, including cells that wetting and
  drying holds as a thin film, so floating ice next to the grounding line
  is not left without melt; the film's physics may limit that melt, but
  it is not zeroed, freezing does not thin the film, and the pressure and
  its cap do not change ([D24](#decisions));
- form no frazil and compute no melt under ice where glc's floating
  fraction is at most 10⁻³, the threshold below which the coupler sends glc
  no fluxes, so the ocean's budget no longer books frazil that glc never
  receives;
- book in glc's heat budget the enthalpy of the melted ice at the interface
  temperature, which the ocean's budget books and glc's leaves out, with
  MPAS-Ocean taking the ice's heat capacity from E3SM's shared constants,
  as MALI does, and send glc's side the ocean's frazil under the ice for
  the budgets alone, so frazil is booked at 0 °C on both sides, as
  open-ocean frazil is for sea ice;
- write the land-ice geometry the ocean imports to E3SM's monthly ocean
  output, which Ocean3–4 need for their mean melt rate and checks;
- map the geometry MALI exports with the smoothed map that built the
  ocean's initial condition, and the fluxes and the floating fraction
  that normalizes them with the conservative map, so the first import
  still matches the initial condition and the fluxes still conserve
  ([D25](#decisions));
- ramp the land-ice pressure the ocean imports over one glc coupling
  interval, keeping the fractions and mask on MALI's latest geometry, with
  the ramp's starting pressure in the ocean's restart files
  ([D31](#decisions)).

The notes on the melt-coupling pull request name wetting-and-drying runs
as the next project after melt coupling. This package is that project.

### WP9: Analysis

Analysis tasks `e3sm/analysis/<mesh_name>/misomip/<experiment>` find an
E3SM run from its case directory and the standalone run on the same inputs
from its work directory. Both write the same monthly means. On the native
meshes, the tasks compute:

- melt rates and fluxes, grounding-line position, volume above flotation
  and grounded area;
- conservation from the coupler budgets, and in IceOcean1r and 1ra, where
  MALI evolves and records the melt it receives, the ocean's melt against
  MALI's;
- the floating area the ocean holds as a film and the melt it misses
  there ([D24](#decisions));
- plots comparing E3SM with standalone Polaris on the same inputs, across
  experiments, and with published results: the Ocean0–2 ensemble of Yung
  et al. (2026) and
  [Cornford et al. (2020)](https://doi.org/10.5194/tc-14-2283-2020) for
  MISMIP+.

Compass's `misomip` and streamfunction steps can be ported where they
help. The protocol's file format is not a goal; writing its fields is an
option, off by default. WP9 also runs stage B's
E3SM cases, Ocean0–2 at 4 and 2 km, from WP6's case configurations, since
its analysis needs their output.

### WP10: Subgrid wetting and drying

MPAS-Ocean's subgrid wetting and drying
([E3SM#6288](https://github.com/E3SM-Project/E3SM/pull/6288),
[E3SM#8608](https://github.com/E3SM-Project/E3SM/pull/8608)) corrects
partly wet cells using lookup tables built in init mode from fine-scale
topography. It supports one layer, RK4, standalone runs and a free surface
over static topography. WP10 extends it to partly grounded cells under ice
shelves, with RK4 and static geometry first, so that cells next to the
grounding line hold water where the ice floats and melt there
([D24](#decisions)). Its own design settles the details.

### WP11: E3SM's physics

The standalone ISOMIP+ tasks move to E3SM's physics
([principle](#algorithm-design-shared-principles)), including
`Jacobian_from_TS` for the pressure gradient and E3SM's land-ice flux
coefficients. Ocean0–2 keep COM variants. The equation of state is `jm`,
evaluated at each layer's actual depth ([D17](#decisions)). Next to a thin
film, `Jacobian_from_TS` extrapolates the film's fresh water into depths
where that cell holds ice, so a new option limits it to each cell's water
column. MPAS-Ocean's submesoscale eddies, KPP's friction velocity with
implicit top drag, the sea-ice salt limit and the melt rate in nearly
fresh water also needed fixes to run with a thin film. These MPAS-Ocean
changes land on FAnSSIE. The design amends
`isomip_plus.md` in the pull request that makes the change.

### Order

| Stage | Experiments            | Needs                                                |
|-------|------------------------|------------------------------------------------------|
| A     | 4 km Ocean0, first run | WP0, WP1, WP3, WP5, WP11; parts of WP4, WP6, WP7     |
| B     | Ocean0–2               | stage A, WP6, WP7, WP9                               |
| C     | Ocean3–4               | stage B, WP8                                         |
| D     | IceOcean1r, 1ra        | stage C, all of WP4                                  |
| E     | all, at full length    | stage D, WP2                                         |

Stages A–D use RK4 runs of at most about 2 years, which test the coupling
but not the protocol's long-term results ([D22](#decisions)). Stage E
repeats the experiments at the protocol's length with split-explicit
wetting and drying. Stage D already uses everything else stage E will:
the smoothed geometry in the initial condition and the coupling
([D25](#decisions)), and partial bottom cells ([D26](#decisions)). Stage A needs only WP4's MALI mesh, WP6's Ocean0 initial conditions
and the E3SM changes from WP7 that let a hand-built case run; WP4's steady
state waits until stage D. WP3 needs nothing, WP4 needs only WP3, and WP11
needs only WP1. WP10 follows WP2, and no stage needs it. WP5 and WP6 start
from Polaris's realistic component inputs, even while that work is a draft,
and it follows the realistic dynamic adjustment, so stage B waits for both
to merge ([D21](#decisions)). The [figures](#status) show where each pull
request stands.

## Testing and Validation

Date last modified: 2026/11/03

Contributors: Xylar Asay-Davis, Claude

Each step builds on the one before it.

1. **Polaris unit tests.** The ocean's land-ice fields equal the coupler's
   map and the import's normalization applied to MALI's initial export.
   Model and map areas agree to $4\times10^{-5}$.
2. **The first E3SM run.** The planar ocean runs in E3SM with its
   `sphere_radius` set. In coupler history, every ocean input except glc's
   is zero. At the first coupling step, the imported fields equal the
   initial condition to round-off. With static MALI, runs with import on
   and off differ only by growth from round-off over 5 days.
3. **E3SM against standalone.** E3SM's Ocean0 and standalone Polaris's
   Ocean0, on the same inputs with RK4 at 4 km, are compared after a
   month. Each difference is traced to the coupler or to a recorded
   configuration difference.
4. **Conservation.** With `BUDGETS=TRUE`, the water and heat budgets close
   for the exchanged melt and frazil from the second day of a new run. On
   its first day, the MCT driver skips the ocean's first coupling
   interval, as it does in every E3SM run, yet the ocean's budget books the
   initial export there, so the ocean's column exceeds glc's. Restarts are
   exact.
5. **Published results.** E3SM's Ocean0–2 are plotted against the
   ensemble of Yung et al. (2026). They use E3SM's physics, not the
   protocol's common configuration, so the comparison is qualitative.
   Stage B compares Ocean0 and the first years of Ocean1–2; stage E
   compares the full runs.
6. **Ocean3–4.** The geometry the ocean imports over each day equals the
   data-mode record of the month containing that day. The grounding line
   moves without failure, and no open-ocean cell
   receives land-ice fluxes. The open-ocean SSH matches the height its
   density implies relative to the restoring region, as in runs with
   static geometry, leaving out the narrow open strips along the side
   walls. It is not zero: the outflow removes nearly all the meltwater,
   but a freshened open ocean stands above the restoring region, where the
   SSH is held at zero.
7. **MISOMIP1.** The melt MALI receives equals the melt the ocean sends,
   each from its own model's output (stage D). In stage E, MALI's
   grounding-line retreat and volume above flotation in IceOcean1r are
   compared with its own Ice1r, which uses the protocol's melt
   parameterization.
8. **Split-explicit.** At 4 km, split-explicit and RK4 Ocean0 agree in
   melt to within a few percent over a month.

Every change to FAnSSIE runs `fanssie_pr` against a baseline from the
branch's previous commit. The 4 km Ocean0 case also repeats steps 2 and 4.

## Scope and non-goals

- Omega does not yet support ice-shelf cavities, so it is out of scope.
- IceOcean2r and IceOcean2ra are out of scope ([D9](#decisions)).
- The results are not submitted to MISOMIP, and no publication centers on
  them. The protocol's output files are not a goal.
- Matching realistic Antarctic initial conditions, "option B" in the notes
  on the melt-coupling pull request, is separate work. It can reuse the
  principle that the ocean follows MALI.
- The MOAB driver is out of scope until it supports ice-shelf coupling.
- Moving changes from FAnSSIE upstream is not a requirement of this work.
  The ledger keeps them from being lost.
- Polaris makes the inputs and the case configuration. People create and
  run the E3SM cases.

## Decisions

### D1: The ocean follows MALI

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The ocean's land-ice fields come from MALI's initial export, remapped by
the coupler's own map. A separate remap of the protocol input for each
model is rejected because it would disagree with MALI at grounding lines.

*Effect:* partly grounded and partly floating ocean cells occur at the
grounding line, as they will in realistic coupling. The comparison with
standalone runs uses the E3SM inputs.

### D2: The ocean runs on the planar mesh in E3SM

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

MPAS-Ocean runs in E3SM on the standalone tasks' planar mesh, with
`sphere_radius` set in its initial condition. No E3SM configuration has
run a planar ocean before, so the first E3SM run checks for assumptions of
a sphere.

Alternatives:

- **The planar mesh mapped onto the sphere.** This is the fallback if the
  first E3SM run finds such an assumption. Its lengths would differ from the
  planar mesh's by less than $2\times10^{-5}$, and the standalone tasks
  would need the mapped mesh too for comparisons.
- **The existing spherical meshes.** Rejected: their projection scales
  lengths by 1.008 to 1.032 across the domain. The standalone ISOMIP+
  work drops them, along with most of the spherical tasks.

### D3: Every experiment has a thin film

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

Ocean0–2 keep a thin film under grounded ice although their geometry is
static. They test the capability in coupled runs before the grounding line
moves.

### D4: No atmosphere, through a driver change

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

The drivers accept a prognostic ocean without an atmosphere and skip the
atmosphere–ocean fluxes. A data atmosphere on the ocean grid, with
MPAS-Ocean's bulk forcing off, is rejected. It needs no driver change, but
it needs data-atmosphere inputs, and the coupler computes fluxes that the
ocean then ignores.

### D5: The MCT driver

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

All runs use the MCT driver, the only one in which E3SM couples ice-shelf
melt.

### D6: E3SM's constants

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

The inputs use E3SM's gravity, 9.80616 m s⁻², and its sphere radius,
6,371,220 m, not the values in Polaris's constants. MALI's ice density is
set to the protocol's 918 kg m⁻³, replacing E3SM's 910. MPAS-Ocean uses
MALI's ocean density, 1028 kg m⁻³, wherever it converts pressure to
draft.

```{admonition} Rationale
The import must be a no-op. MALI's coupler areas assume E3SM's radius, and
the ocean's planar areas must use the same one.
```

### D7: Data-mode files hold monthly records

Date last modified: 2026/11/03

Contributors: Xylar Asay-Davis, Claude

The protocol interpolates the yearly geometry linearly in time and calves
after interpolating (Sects. 3.1.2 and 3.2.4). MALI's data mode steps from
record to record without interpolation. Polaris therefore writes monthly
records, each interpolated in time and then calved. Yearly records are
rejected because the geometry would move in yearly jumps.

Monthly steps are still about 30 times larger than the daily changes of
prognostic coupling, and each one drives a transient of a few hours at thin
cells near the grounding line. Interpolating thickness in time within MALI's
data mode would remove them, but data mode is a stepping stone to
prognostic coupling, so that is left as a possible future improvement.

### D8: An outflow, not evaporation

Date last modified: 2026/10/31

Contributors: Xylar Asay-Davis, Claude

Water leaves through the tidal forcing in the restoring region, not
through evaporation, in E3SM and in every standalone ISOMIP+ task, with or
without a thin film. The outflow holds the SSH there and removes both the
meltwater and the water a changing ice load displaces. See
[the thin-film principle](#algorithm-design-shared-principles).

```{admonition} Rationale
The protocol suggests evaporation but accepts other strategies (Sect.
3.1.8), and the evaporation came from Compass. E3SM's coupler sets the
evaporation fluxes to zero without an atmosphere. With one approach in
every task, E3SM and standalone runs on the same inputs differ only by the
coupling.
```

### D9: IceOcean2 is out of scope

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

IceOcean2r and IceOcean2ra are optional in the protocol. They need MALI to
calve ice thinner than 100 m, and a new spin-up with Ice0 and Ice1 rerun
(Sect. 4.2).

### D10: Split-explicit work starts from Carolyn Begeman's series

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

WP2 starts from `abc3b5daee`, the most recent split-explicit series.
`alt-wetting-drying-se` adds stale copies of the grounded-ice changes and
of the thin-film viscosity work on top of it.
`ocn-add-wetting-drying-se-and-fix-vlr` carries the same series with
vertical-remap and debugging commits.

### D11: Ocean resolutions are 4 and 2 km

Date last modified: 2026/11/05

Contributors: Xylar Asay-Davis, Claude

The ocean uses 2 km for the protocol runs, the COM resolution
(Sect. 3.1.5), and 4 km for development and the quick coupling test.
MALI's resolution is set in the MISMIP+ design ([D13](#decisions)). The
long runs take what they take. Coupled with MALI and with split-explicit
wetting and drying, 2 km runs at about 5.3 simulated years per day on four
Chrysalis nodes, the most its partitions can use. The 200 years of
IceOcean1r and IceOcean1ra, run one after the other, take about 38 days
and 3,600 node-hours. RK4 would take about half a year per 100 years, so
only runs of a few years use RK4 ([D22](#decisions)).

Rejected: a wall-clock target for 100-year runs, first set at a week. It
would need a time step about twice what the thin film allows. Also
rejected: running the long experiments at 4 km, whose dynamics are not
physically useful.

### D12: The E3SM configuration lives in Polaris

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

For each experiment, Polaris writes a user-mods directory and a grid file
from the same physics configuration as the standalone tasks. FAnSSIE
carries only E3SM's general changes for idealized cases.

Rejected: compset modifiers, namelist defaults and grid entries in E3SM.
They would split the physics between two repositories, and idealized tests
are not a priority for E3SM integration.

```{admonition} Rationale
One source for the physics keeps the E3SM and standalone runs identical,
so comparing them tests the coupling rather than the configuration.
```

### D13: MALI and ocean meshes are independent

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

MALI's mesh is chosen for the ice dynamics and need not share cells with
the ocean's.

Rejected: cutting both meshes from one planar mesh so that their cells
coincide. It would tie MALI's resolution to the ocean's, and MALI may need
finer resolution than the ocean can afford, as BISICLES had through
adaptive refinement in POPSICLES. Every ocean cell would also be wholly
grounded, floating or open, which hides the partly grounded cells that
realistic coupling must handle. A run with MALI on the ocean's mesh
remains available as a diagnostic if remapping is suspected.

### D14: FAnSSIE only gains commits

Date last modified: 2026/10/18

Contributors: Xylar Asay-Davis, Claude

FAnSSIE is a long-lived, shared development branch, like Omega's
`develop`, for the few people doing ocean–ice-sheet coupling work. It
lives on E3SM-Ocean-Discussion/E3SM, a neutral home. Every E3SM change
for this work starts from FAnSSIE and merges into it through a pull
request on E3SM-Ocean-Discussion/E3SM. Small fixes and changes to the
branch's ledger may be committed directly. Upstream pull requests that
the work depends on are merged in as they are, and E3SM master is merged
in from time to time. Nothing on the branch is rewritten, so every commit
Polaris pins stays reachable. Pull requests are merged with a merge
commit, and each ledger row is added by a direct commit afterward, so a
pull request holds only code.

```{admonition} Rationale
A pull request into FAnSSIE from a branch based on E3SM master can carry
changes unrelated to it, which makes it confusing to review.
```

*Effect:* a change made here reaches E3SM when its pull request's commits
are cherry-picked onto master. Changes made in upstream review come back
to FAnSSIE before master is next merged in.

Rejected:

- feature branches based on E3SM master, the first version of this
  decision;
- regenerating the branch from master and a list of feature branches, as
  E3SM's `next` is. Its history is cleaner, but each rebuild must be
  tagged so that pinned commits survive, and conflicts are resolved again
  at every rebuild.

### D15: E3SM-Project stays Polaris's default

Date last modified: 2026/10/16

Contributors: Xylar Asay-Davis, Claude

E3SM-Project remains the E3SM source for every Polaris build except those
for ocean–ice-sheet coupling work, which point to FAnSSIE explicitly. The
tasks that need FAnSSIE, including all the ice-shelf tasks, run in
`fanssie_pr` and not in the regular suites.

Rejected: making FAnSSIE the default. FAnSSIE is specialized for coupled
ocean–ice-sheet work, and every suite, nightly CDash runs included, would
then test it rather than E3SM. Also rejected: keeping `ice_shelf_2d` in the
regular suites on its current options. Tasks that work with one source but
not the other would then be hard to tell apart as the two diverge.

### D16: E3SM's physics, not COM's

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

The ocean uses E3SM's MPAS-Ocean physics and coefficients, overridden only
where the idealized domain or wetting and drying requires, or where E3SM's
default predates a better option. The experiments rehearse realistic
coupling, so they exercise the physics realistic runs will use.

*Effect:* top drag is implicit, with the coefficient of E3SM's cavity
meshes, since E3SM's explicit top drag predates the implicit option.

Rejected: the COM physics (Table 4) throughout, which the standalone tasks
use today. It would make the E3SM runs override E3SM's defaults with
Laplacian viscosity, constant mixing and a tuned $\Gamma_T$. It stays as a
variant of Ocean0–2, the only experiments with published results to
compare against.

*Effect:* the standalone ISOMIP+ tasks merge with the COM physics first,
and then move to E3SM's physics.

### D17: `jm` at each layer's actual depth

Date last modified: 2026/11/16

Contributors: Xylar Asay-Davis, Claude

The ocean uses the `jm` equation of state, evaluated at the pressure of
each layer's actual depth, possibly lagged by a time step, rather than its
reference depth. The change is an MPAS-Ocean option on FAnSSIE, off by
default, so other runs are unchanged.

```{admonition} Rationale
`jm` evaluates each layer at a pressure computed once from
`refBottomDepth`. With z-star, layers under the ice sit far deeper than
their reference depths, so under 700 m of ice the top layers are evaluated
at near-surface pressure. Under floating ice, the actual depth gives the
right pressure, since the ice weighs as much as the water it displaces.
```

Rejected:

- a linear equation of state until Omega supports ice-shelf cavities,
  which has no thermobaricity or cabbeling;
- `wright`, which uses each layer's actual depth but has never worked
  correctly;
- making the option the default, since E3SM v3's meshes have ice-shelf
  cavities even where melt is off, so it would change production results
  under every ice shelf;
- `jm` at reference depths, as on E3SM master.

### D18: Wetting and drying uses `split_explicit`, not `split_explicit_ab2`

Date last modified: 2026/10/19

Contributors: Xylar Asay-Davis, Claude

Runs with wetting and drying use MPAS-Ocean's `split_explicit` time
integrator (WP2), not E3SM's default, `split_explicit_ab2`.

```{admonition} Rationale
`split_explicit_ab2` takes one baroclinic iteration per step and is about
37% cheaper. It has no wetting and drying or direct tidal reset, and it
is unstable with the upwinded thickness flux that wetting and drying
needs in thin columns. A port would repeat much of WP2's debugging for a
modest saving, in a model that Omega will replace.
```

Rejected: porting wetting and drying to `split_explicit_ab2`. This is
revisited if realistic E3SM runs with wetting and drying need its savings.

### D19: Split-explicit merges after Carolyn Begeman's review

Date last modified: 2026/11/03

Contributors: Xylar Asay-Davis, Claude

Split-explicit wetting and drying merges into FAnSSIE only after Carolyn
Begeman has reviewed it carefully, as she asked at the FAnSSIE ocean
meeting of 2026-10-27. Until then, development continues in one pull
request, so that she reviews a current branch, not one that later fixes
have left behind. The first pull request was closed when the E3SM runs
showed it was not enough; its successor carries the same commits and the
fixes. A temporary branch, on Xylar's fork, merges FAnSSIE and that pull
request, and only gains commits. It is the one exception to building from
FAnSSIE: stage E's runs build from it until split-explicit is on FAnSSIE,
and then it is dropped. It is not in the ledger.

*Effect:* Polaris's split-explicit ISOMIP+ variants stay a draft, and no
Polaris pull request that pins the temporary branch merges to main. The
variants join `fanssie_pr` once split-explicit wetting and drying is on
FAnSSIE.

### D20: MALI rebuilds Albany's grid only when its masks change

Date last modified: 2026/11/07

Contributors: Xylar Asay-Davis, Claude

MALI rebuilt Albany's finite-element grid at every velocity solve, since
`config_always_compute_fem_grid` defaulted to `.true.`, and each rebuild
leaks Albany's timers
([sandialabs/Albany#1232](https://github.com/sandialabs/Albany/issues/1232)).
Memory and the time MALI's finalize spends writing the timer report grow
with the number of rebuilds since MALI started, which limits forward MALI
runs to short segments. Data-mode MALI never calls the velocity solver.

MALI's change
([MALI-Dev/E3SM#211](https://github.com/MALI-Dev/E3SM/pull/211)), which
rebuilds the grid only when the masks change and makes `.false.` the
default, was cherry-picked onto FAnSSIE ahead of MALI-Dev's review, so
that the long runs can use segments of several years. It has since merged
into MALI-Dev's `develop`, and FAnSSIE now has the merged change. Changes to Trilinos
([trilinos/Trilinos#15877](https://github.com/trilinos/Trilinos/pull/15877),
in Trilinos's `develop`) and Albany
([sandialabs/Albany#1237](https://github.com/sandialabs/Albany/pull/1237))
stop the leak even when MALI rebuilds at every solve. They reach E3SM and
Polaris through the Spack builds of Trilinos and Albany, once those builds
move to versions that contain them.

```{admonition} Rationale
In the 1 km MISMIP+ spin-up, wall time per 50 years grew from 16 to
35 minutes over about 1,200 steps, and some ranks reached 19 GB. After
550 years in one job, MALI's finalize took 10.2 of the job's 14.7 hours.
Over 50 years, MALI's change cut the wall time from 20.0 to 11.8 minutes,
and the Trilinos change to 14.1 minutes. In a 4-month coupled IceOcean1r
job, MALI's finalize took 232 s without the change and 0.14 s with it:
MALI rebuilt its grid once in 366 solves, and memory stayed flat. With
queue waits of hours, one-month segments are impractical: 100 years at
2 km would take 1,200 jobs. At 2 km, cells at the restored calving front
change MALI's masks every day or two
([MALI-Dev/E3SM#221](https://github.com/MALI-Dev/E3SM/issues/221)), so
IceOcean1r's grid was rebuilt 513 times in years 2–5. Even then, a 4-year
job's finalize took 461 s, under 1% of the job.
```

Rejected: waiting for MALI-Dev's `develop` to bring the change, which
held coupled runs to one-month segments.

### D21: WP5 and WP6 build on the realistic component inputs

Date last modified: 2026/10/30

Contributors: Xylar Asay-Davis, Claude

WP5 and WP6 share one branch, `add-misomip-e3sm-init`, and one design
document. The branch starts from `add-e3sm-init-component-inputs`, which
adds Polaris's realistic component inputs and follows the realistic
dynamic adjustment. It starts there even while that branch is a draft,
and stays a draft until it merges. The helpers WP5 and WP6 reuse, for
graph partitions, inputdata paths and staging, are in
`polaris/e3sm/init/` on that branch, not in its tasks. Until the
standalone ISOMIP+, landice and MISMIP+ work reaches main, the branch
merges it in with temporary merge commits, which are rebased out later.

```{admonition} Rationale
One copy of the naming, partitioning and staging code serves both the
realistic meshes and MISOMIP. Moving the helpers is cheapest before that
branch is reviewed. WP5 and WP6 are intertwined: both live under
`e3sm/init/<mesh_name>/`, and WP6's ocean initial conditions follow MALI
through WP5's maps.
```

Rejected: moving the helpers to a small pull request from main, so that
WP5 and WP6 start from main; and waiting for the component inputs to be
under review, or
for the realistic stack to merge, before WP5 and WP6 start.

### D22: RK4 runs stay short

Date last modified: 2026/11/01

Contributors: Xylar Asay-Davis, Claude

No RK4 run goes beyond about 2 simulated years. Stages A–D test the
coupling with short runs, and the protocol's full-length runs wait for
split-explicit wetting and drying in stage E. Making the thin film robust
under the split-explicit scheme is part of this work.

```{admonition} Rationale
At 2 km, RK4 takes about 40 days for 20 years and half a year for 100.
The coupling's problems show within months, so the long runs would spend
that time on results split-explicit gives at a fraction of the cost.
```

Rejected: running stages B–D at full length with RK4, as planned before.

### D23: The thin film is 5 cm per layer

Date last modified: 2026/11/02

Contributors: Xylar Asay-Davis, Claude

Each layer of the thin film is 5 cm thick, not 1 mm, in the standalone
thin-film tasks and so in every E3SM experiment. MPAS-Ocean's minimum layer
thickness and the start of its drying velocity ramp match it. The thickness
is a working choice, and a thinner film may be revisited later.

```{admonition} Rationale
The film's thickness is also the threshold for capping: a cell whose
floating column would be thinner than the film is capped and holds the
film. With the pressure capped at MALI's ocean density ([D6](#decisions)),
a 1 mm film leaves cells near the grounding line fully wet with columns of
about a meter split into layers of a few centimeters, beside layers of
meters, and upwinding into them goes unstable: 4 km Ocean4 within days,
and the 2 km drying task within hours. A cap at 1026 kg m⁻³ had hidden
these cells, capping any cell within 0.2% of flotation. A 5 cm film turns
them into film cells. Every thin-film task then passes with RK4 and split-explicit,
and 4 km Ocean4 runs quietly through its first geometry change. The film
holds about 10 km³ of nearly fresh water at 4 km, 0.06% of the ocean's
volume. RK4, but not split-explicit, drains some film columns to about 87%
of the film.
```

Rejected:

- capping the pressure at 1026 kg m⁻³ again, since the density stays
  MALI's;
- a negative overburden height, since it is constant while the offset
  needed grows with depth, and the 2 km RK4 drying task still fails;
- upwinding only in thinner columns (0.25 to 0.5 m), which fixes
  split-explicit but not 2 km RK4 drying, and with a 5 cm film takes every
  film edge off pure upwind;
- a drying velocity ramp up to 0.5 to 1 m, which would smooth the step from
  film to fully wet but damp the flow in every column thinner than about
  12 to 25 m near the grounding line;
- 1026 kg m⁻³ for MALI's flotation as well, which would leave every
  floating column at least 0.2% of its depth thick, but departs from the
  protocol and moves MALI's grounding line.

### D24: Melt next to the grounding line waits for subgrid wetting and drying

Date last modified: 2026/11/02

Contributors: Xylar Asay-Davis, Claude

Cells that MALI floats in part but whose column would be thinner than the
film compute melt in proportion to the floating fraction, as every floating
cell does, but freezing there does not thin the film. The melt they miss is
left to subgrid wetting and drying (WP10), and the analysis reports it.

```{admonition} Rationale
These cells are partly grounded, a subgrid problem. The film holds no heat:
it is fresh, at the freezing point and exchanges nothing with its
neighbors, so its melt is about zero. In 4 km Ocean4, 41 such cells hold
0.5% of MALI's floating area and miss about 2.5% of the melt. Subgrid
wetting and drying gives these cells water where the ice floats, and
with it the heat to melt.
```

Rejected:

- blending in the neighbors' boundary-layer temperature and salinity, which
  gives melt but takes its heat from a film that has none unless the heat
  loss moves to the neighbors;
- computing these cells' melt from the adjacent fully wet cell and applying
  the fluxes there, a new parameterization that subgrid wetting and drying
  would replace;
- lowering the pressure in these cells to hold more water, since the ocean
  needs the ice's full weight.

### D25: The geometry is smoothed onto the ocean

Date last modified: 2026/11/05

Contributors: Xylar Asay-Davis, Claude

MALI's geometry reaches the ocean through a glc-to-ocean map built with
each ocean cell inflated by one cell width (4 km at 4 km, 2 km at 2 km),
in the initial condition and in the coupling. MALI's land-ice fields are
normalized by the remapped below-sea-level mask, as the import does. The
ocean's bed, from the protocol's input, is remapped conservatively onto
the same inflated cells. Fluxes, and the floating fraction that
normalizes them, keep the conservative map. The map is an option of Polaris's shared
map-building code for any glc–ocean pair, and the driver maps MALI's
geometry with it (WP8). The ocean still follows MALI ([D1](#decisions)),
through the smoothed map.

```{admonition} Rationale
Without smoothing, steps of up to 140 m in draft and bed separate cells at
the grounding line at 4 km, beside columns a few meters thick, and the
instabilities found so far started at such steps. Smoothing both
surfaces leaves no step over 100 m next to the film, and the grounding
line retreats 0.4 km net. Realistic coupling will need the same. It is not
a fix for split-explicit's excess melt, which WP2 pursues on its own.
```

Rejected:

- smoothing only the draft, since the largest steps at the grounding line
  come from the bed;
- smoothing in the initial condition only, since the first import would
  then differ from it;
- MALI's bed, since MALI's mesh ends about 20 km past the calving front
  ([D30](#decisions)) and the ocean's runs to 800 km.

### D26: Partial bottom cells

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

The ISOMIP+ and MISOMIP ocean grids use partial bottom cells, with no
bottom layer thinner than a tenth of a full layer. The thin film is set on
the bed that partial cells leave, by raising the SSH, not by deepening the
bed.

```{admonition} Rationale
Without partial cells, which Compass's configuration left off, the bottom
layer kept whatever remained above the bed, down to millimeters: 61 such
layers in MISOMIP's 4 km Ocean0. They crashed split-explicit runs and
added to their excess melt. Partial cells move the bed by at most 1 m in
about 6% of the cells, and leave a month of RK4 Ocean0 unchanged.
```

Rejected: placing the film before partial cells move the bed, which left
grounded cells with columns of up to 1 m instead of a film.

### D27: Split-explicit Coriolis follows RK4's form

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

An MPAS-Ocean option, `config_split_pv_coriolis`, splits RK4's
potential-vorticity flux form of the planetary Coriolis term between the
modes in `split_explicit`, `split_explicit_ab2` and `split_implicit`. The
barotropic subcycles get its flux-thickness-weighted column mean, and each
layer gets the rest. It is off by default and on in MISOMIP's
configurations. It is on FAnSSIE
([E3SM-Ocean-Discussion#176](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/176)),
is proposed against master
([E3SM-Ocean-Discussion#177](https://github.com/E3SM-Ocean-Discussion/E3SM/pull/177)),
and Omega has the same defect
([E3SM-Project/Omega#675](https://github.com/E3SM-Project/Omega/issues/675)).

```{admonition} Rationale
Without thickness weighting, the split form does net work where layer
thickness varies across edges: about 6,000 GJ over 11 days in Ocean0's
cavity. In a channel with a shelf, split-explicit's kinetic energy is 5–7%
above RK4's with a centered thickness flux, and several times RK4's with
upwinding. With the option, all three integrators come within 0.5% of
RK4, the Coriolis work is near zero, and the cost does not change
measurably. With it off, results are bit-for-bit.
```

Rejected, but kept as a fallback for reviewers: a correction toward RK4's
form computed once per step, which lags the subcycles and leaves 1–15% of
the pressure-gradient work as Coriolis work.

### D28: Split-explicit limits drying per layer

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

Split-explicit wetting and drying closes each layer that would dry, as
RK4 does, rather than limiting whole columns. Closed layers are at rest,
and the barotropic forcing and column thickness count only open layers.
Stage 3 moves thickness with the edge thickness diagnosed for the rest of
the step, RK4's blend of centered and upwind, with no separate upwinding
or cap.

```{admonition} Rationale
With column-wise limits, the top layer of a floating film accelerated
and every variant blew up within 14 hours; with per-layer limits the film
stays at rest for 10 days, as in RK4. The stage-3 upwinding and cap
differed from the thickness the rest of the step used. A cap at the donor
thickness seemed to help near the grounding line, but the gain reversed
when the time step was shortened, so it was compensating for a time-step
error. With per-layer limits and no cap, the split-explicit thin-film
tasks pass on both partial-cell and earlier initial conditions.
```

Rejected: capping the stage-3 edge thickness at the donor's; keeping the
column-wise factors.

### D29: Split-explicit keeps two outer iterations

Date last modified: 2026/11/04

Contributors: Xylar Asay-Davis, Claude

Split-explicit runs keep MPAS-Ocean's default two outer iterations, with
no change to the iteration. In Ocean0, its melt then exceeds RK4's by
about 9%, and that excess is documented with stage E's results.

```{admonition} Rationale
The outer iteration converges with alternating sign, and switch-like
mixing in near-neutral cavity water turns the sign of its residual into
a systematic difference: Ocean0's melt excess over RK4 is +8.6% with two
iterations, +1.2% with three and +9.0% with four. Every fix that removes
the excess either costs about 38% more or breaks the scheme's accuracy.
Split-explicit is still about 7.5 times cheaper than RK4 here.
```

Rejected:

- three outer iterations, which cost 38% more and match RK4 only because
  the odd-count branch happens to;
- under-relaxing every intermediate iteration, which removes the excess
  at two iterations but moves the first predictor off mid-step, so a
  baroclinic mode grows at longer time steps;
- under-relaxing from the second iteration, which keeps the accuracy but
  needs three iterations;
- extrapolating the first iteration's hand-off from the previous step,
  which passes an idealized channel but raises Ocean0's melt excess to
  30–40%;
- computing vertical mixing from a state that does not depend on the
  iteration count, which removes the signature in one step but not the
  month-scale excess.

### D30: MALI's mesh extends past the calving front

Date last modified: 2026/11/05

Contributors: Xylar Asay-Davis, Claude

MISOMIP's MALI mesh runs about 20 km past the 640 km calving front, and
MALI still removes any ice beyond 640 km ([D32](#decisions)). The added
cells start
with no ice, on the protocol's bed. MISMIP+'s own mesh and spin-up do not
change: the steady state is copied onto the longer mesh by cell position,
which is exact because every cell of the shorter mesh lies in the longer
one. The copy calves the ice the steady state holds beyond 640 km, in
what were the shorter mesh's last columns. The 1 km mesh keeps its E3SM name, `misomip-li1km`. The standalone
MALI runs that MISOMIP compares against are rerun on the longer mesh.

```{admonition} Rationale
The import renormalizes MALI's land-ice fields by the remapped
below-sea-level mask, so ocean cells that reach past MALI's side walls
keep their full pressure. With MALI's mesh ending at its calving front,
the open ocean past the front looked like the gap at a wall, and the front
was renormalized to full pressure too: the ocean's ice front sat about
5 km past MALI's, and a calving changed the ocean's load 2.7 times more
than MALI's. With open ocean past the front in MALI's mesh, its mask is 1
there, and the smoothed pressure tapers to zero across the front. 20 km
is well beyond what the smoothing reaches.
```

Rejected:

- treating the area outside MALI's mesh as below sea level, which would
  also lower the pressure at the side walls;
- extending MALI's mesh to the ocean's end at 800 km, a quarter more cells
  with no benefit;
- accepting the inflated pressure at the front.

### D31: The ocean ramps MALI's load over a coupling interval

Date last modified: 2026/12/20

Contributors: Xylar Asay-Davis, Carolyn Begeman, Claude

When a new geometry arrives from MALI, the ocean ramps its land-ice
pressure linearly from its current value to MALI's over the next glc
coupling interval, one day in MISOMIP, so it sees MALI's load one interval
late. The land-ice fractions follow MALI at once, as before, so the fluxes
exchanged with MALI are computed exactly as without the ramp. The land-ice
mask stays fixed ([D36](#decisions)).
The ramp's starting pressure is always kept in the ocean's restart files.

```{admonition} Rationale
Abrupt changes in MALI's geometry set off transients in the ocean. After
a monthly data-mode record, the open ocean's SSH drops by about half a
meter within an hour and rings for hours, film cells fill to meters, and
velocities reach 5.5 m/s in the smoothed Ocean3. These follow the change
in load.
With the fractions on MALI's geometry, the ocean's floating area still
covers MALI's, so melt sent to MALI and MALI's conductive heat stay exact.
For one interval, a cell can carry load without ice or ice without its
full load.

A shorter ramp would shorten the ocean's lag behind MALI, but brings back
the transients. After a 1.15 Gt calving event in IceOcean1r at 2 km, the
range of open-ocean SSH, 0.085 m before the event, peaked at 0.87 m with
no ramp, 0.73 m with a 1-hour ramp, 0.35 m with 3 hours, 0.18 m with 6
hours and 0.105 m with one day. Peak speeds and melt hardly changed, and
every run was stable.
```

Rejected:

- ramping the fractions with the load and exchanging fluxes over the
  overlap of the two floating areas, which needs a new rule for
  conductive heat where the overlap is small;
- interpolating MALI's data-mode records in time inside MALI, for now,
  since the ramp serves coupled and data-mode runs alike;
- no ramp, or one shorter than the coupling interval, given the
  transients;
- an exponential ramp, which would apply more of the change early. It was
  not tested, but is expected to bring back transients as a shorter linear
  ramp does.

### D32: MALI restores its calving front

Date last modified: 2026/11/05

Contributors: Xylar Asay-Davis, Claude

MALI holds the protocol's calving front at 640 km by restoring its initial
ice extent: each step, ice that has crossed the front is removed and
booked as calving, and a front that retreats is not refilled. This holds in
MISOMIP's coupled experiments, in the standalone MALI runs they are
compared with, and in the MISMIP+ experiments. Each starts from ice that
ends at 640 km: the strip the cached steady state holds beyond the front is
removed first. IceOcean1ra, a branch run, takes its extent from
IceOcean1r's final ice, so it holds only if that ice has no ice-free holes
behind the front.

```{admonition} Rationale
MALI's mask calving now starts only from dynamic ice at a marine margin,
and MALI keeps a partly filled front cell non-dynamic until it is 95% as
thick as the ice behind it. Ice crossing 640 km therefore fills one column
of cells past the front, about 25 m a month, until a cell turns dynamic and
all 95 calve at once: every 8 months in a 20-year Ice0, and twice in the
first year of IceOcean1r, each time setting off ocean transients of up to
13 m/s. Restoring the extent left no ice past 640 km in any monthly record
of a 20-year Ice0, with the same drift as without it.
```

Rejected:

- the longer mesh alone ([D30](#decisions)), which shows the same cycle;
- relying on mask calving until it can start from non-dynamic ice, a change
  for MALI's developers;
- refilling a retreating front with thin ice, which does not conserve mass.

### D33: Stage E runs on eight nodes

Date last modified: 2026/11/11

Contributors: Xylar Asay-Davis, Claude

Stage E runs every experiment at 2 km with split-explicit wetting and
drying, on eight nodes. Four run IceOcean1r and then IceOcean1ra, about
38 days. The other four run the ocean-only experiments in pairs on two
nodes each: Ocean1 and Ocean2, then Ocean3 and Ocean4, about 30 days.
Ocean0 runs three years on four more nodes beside them, about half a day.
Jobs run several model years
each ([D20](#decisions)). Daily output keeps the two-dimensional fields and
the daily speed maximum throughout; daily three-dimensional fields are
written for every year of Ocean0, the first year of the other runs and the
last year of the 100-year runs, and monthly means otherwise. For the
overturning streamfunction, the monthly means add the vertical transport
through each layer interface, and a snapshot stream writes the layer
thicknesses at each month boundary. The thickness flux the integrator
applies at each edge, a new MPAS-Ocean diagnostic, joins the monthly
means. The analysis computes the streamfunction both ways, checks that
they agree to a tolerance, and plots the one from vertical transport.

```{admonition} Rationale
IceOcean1r and IceOcean1ra form the longest chain, since IceOcean1ra
starts from IceOcean1r's final state, and 2 km can use no more than four
nodes, so that slot sets the stage's length. At 2 km, four nodes run only
about 1.4 times as fast as two, so the ocean-only experiments finish sooner
and cheaper in pairs on two nodes: about 30 days and 120 node-days, against
43 days and 170 node-days one at a time on four. The whole stage then takes
about 38 days and 6,600 node-hours. Ocean0 melts less than the ISOMIP+
models with the protocol's common settings. Run a year at a time, it
settled only in its third year. Each year costs only about four hours, so
it runs beside the other runs rather than delaying the pairs.
Daily
three-dimensional output for all of stage E's roughly 440 model years would
be several terabytes. MPAS-Ocean's monthly means are plain averages of
samples, so a monthly-mean velocity times a monthly-mean thickness gives a
false transport where a column wets and dries within the month. The
vertical transport is a flux per unit area, so its monthly mean gives the
streamfunction to within 0.1% in a 2 km test, and it has given the cleaner
streamfunction. The edge flux closes each column's volume budget exactly
and is the independent check.
```

Rejected:

- Ocean0–4 one at a time on four nodes, which takes longer than the
  IceOcean1 chain;
- Ocean1–4 all at once on one node each, which would take as long as the
  IceOcean1 chain and leave no margin;
- deciding Ocean0's length a year at a time again, when its first run
  needed three years;
- the overturning from monthly-mean velocity and thickness alone, which is
  wrong where columns wet and dry.

### D34: Stage E starts over with a fix for film openings

Date last modified: 2026/11/07

Contributors: Xylar Asay-Davis, Claude

In year 5 of IceOcean1r at 2 km, the velocity on one edge next to a film
cell reached 25–73 m/s and took about 15 hours to settle. A rerun with
every momentum term at that edge showed three steps:

- a film cell under ice just heavier than flotation counted as dry, and
  the drying limit closed its edges at rest as well as those flowing out,
  so no water entered while the head across it grew;
- the load ramp of [D31](#decisions) brought the ice to flotation between
  coupling steps, and the film opened fully in one time step, taking in
  the barotropic velocity its closed edges had kept;
- on the edge between the film and the deep column, the vertical
  advection of momentum, divided by the film's thin layer, grew each
  surge into spikes of a few time steps.

The vertical advection of momentum in FAnSSIE now uses the edge's mean
thickness, which turns this opening into a gentle filling at about 5 m/s;
the ocean's volume budget closes with it. Every stage E run starts over on
one executable that has it and the edge flux of [D33](#decisions):
IceOcean1r and Ocean0–2 from their beginnings, then the rest in D33's
order. The dam itself remains.

```{admonition} Rationale
Films open next to deep columns more often as the grounding line retreats,
and year 6 already had a smaller opening. The years already run are about
2.5% of the stage's computation, so starting over costs about a day and
gives each run one model version. The edge-mean thickness removes the
amplifier at any film edge, including openings without a dam. It changes
melt by up to 4% over six months and raises the largest speeds slightly in
short thin-film tests.
```

Rejected:

- continuing the running cases, which keeps the year-5 jet;
- switching each run to the fixed executable at its next job, which mixes
  two model versions in one run;
- restarting IceOcean1r from year 5, which saves about a day but also
  mixes versions;
- counting an edge at rest as open in the drying limit, which lets every
  dry film with a higher neighbor fill and made the peaks worse;
- resetting the barotropic velocity on edges without water, which does
  not stop the break;
- letting inflow into a film under land ice open gradually as its layers
  fill, which builds a dam of its own wherever the ice changes: a film
  that must take on meters of water fills only to its layers' ramp and
  then floods, as in Polaris's RK4 wetting task, however gently its ice
  is thinned.

### D35: The ocean melts at most the floating ice MALI has

Date last modified: 2026/12/04

Contributors: Xylar Asay-Davis, Claude

When MALI is prognostic, the ocean's melt is limited by the floating ice
MALI has to give:

- MALI sends the mass $\rho_i \min(H, H_\mathrm{ref})$ of each floating
  cell and nothing from other cells. $H_\mathrm{ref}$ is a namelist option,
  10 m by default, that must exceed the largest melt in one glc coupling
  interval.
- The existing conservative glc-to-ocean map turns this into $C$, the mass
  under each ocean cell.
- Over each glc coupling interval, the ocean melts $M = \min(P, C)$, where
  $P$ is its potential melt. Heat it does not use for melt stays in the
  ocean.
- The ocean sends the fraction $f = M/C$, and MALI removes
  $f \min(H, H_\mathrm{ref})$ from each floating cell.

Ice thicker than $H_\mathrm{ref}$ keeps today's uniform melt per unit
area. Only cells thinner than $H_\mathrm{ref}$ get less.

Parts of some MALI cells lie outside the ocean's domain, and parts of some
ocean cells lie outside MALI's. Each model's initial condition holds the
fraction of each of its cells that the other covers, computed from the
maps' overlaps. MALI removes ice only from the covered part of a cell, and
$C$ counts only that part, so the ocean's melt and MALI's melt are equal to
roundoff.

MALI removes the melt at the start of the interval's first step, before
advection, iceberg removal, calving and the restored calving front
([D32](#decisions)), however many steps it takes. Where a cell's ice
falls short, MALI takes the rest from the floating ice of its immediate
neighbors and carries what they cannot cover to later steps, recording
both. It also counts the cells thicker than $H_\mathrm{ref}$ that lose all
of $H_\mathrm{ref}$, which happens only if $H_\mathrm{ref}$ is too small.

Refreezing and frazil reach MALI as a separate rate with no limit. In data
mode, the ocean's melt is not limited.

IceOcean1r takes the fix at a job boundary once it is tested, and its
analysis marks the year. The other stage E runs need no change.

Melt that no neighbor can cover stays with its cell. IceOcean1r keeps
repayment from neighbors and records what can never be repaid: in years 84
and 99, calving at the front left a cell and all its neighbors without ice,
and about $1.9 \times 10^5$ kg is carried in the two cells, a few parts per
billion of a year's melt. IceOcean1ra instead spreads such melt over the
floating ice of its labeled basin, the whole domain in MISOMIP, and starts
once that scheme is tested. Calving can remove many cells at once, so
repayment from neighbors will not always be enough. Realistic meshes need
a mask of potentially contiguous ice-sheet basins anyway, to give each
basin a common calving-front depth in vertical layers, and the same mask
can label the basins here.

```{admonition} Rationale
In IceOcean1r, MALI dropped the melt it could not apply: 0.2–0.35 Gt/yr
from year 11 and 4.4 Gt by year 25. All of it was in floating cells
holding at most 12 cm of ice, the margin row that thickness-threshold
calving keeps next to thick ice. Each day thin ice flowed into those
cells, and the ocean melted them at its full rate, so its melt there came
from ice MALI did not have. Limiting the ocean's melt to the ice MALI has
removes the source. Removing it at the start of MALI's step leaves nothing
for advection or calving to take first. Ice as thin as 10 m is unphysical,
so melt can be distributed over it however the scheme needs, while melt
over thicker ice stays as it was. The largest melt MALI applied in one day
in IceOcean1r's first 28 years is 0.24 m, so 10 m leaves a margin of about
40. The loss is under 1% of the melt, so
IceOcean1r continues and switches rather than starting over as in
[D34](#decisions).
```

Rejected:

- returning the melt MALI cannot apply to the ocean a day later, which
  conserves water and heat but lets the ocean melt ice that is not there;
- weighting by the full thickness, which shifts melt toward thick ice
  wherever thickness varies within an ocean cell, including at the
  grounding line;
- spreading the melt over MALI's steps or stages, which exposes it to
  outflow, iceberg removal and calving first;
- a new map pair with matched areas, which would hide real non-overlap at
  the side walls instead of accounting for it;
- accounting for the loss in the analysis only.

### D36: The ocean's land-ice mask stays fixed during a run

Date last modified: 2026/12/04

Contributors: Xylar Asay-Davis, Claude

The ocean's land-ice mask never changes during a run, in any
configuration: neither the import from glc nor standalone time-varying
forcing updates it. The imported land-ice fractions still follow MALI, so
the ocean melts only where glc's floating fraction is above 10⁻³. This
holds until E3SM can couple through a mask that changes.

Frazil follows the mask: frazil in the sea-ice domain goes to sea ice, and
frazil in the fixed land-ice domain goes to the land-ice model, even where
MALI has no ice there. Delivering that frazil to MALI where glc has no
floating ice still needs a design. Until then, the ocean books it in a
separate budget term that is not sent to glc.

All three stage E runs took the fixed mask at their next job boundary,
with the mask in the restart set back to its initial value.

```{admonition} Rationale
With an active atmosphere or sea ice, the coupler sets the ocean's domain
from the land-ice mask at initialization, and sea ice's mask is fixed
too, so a mask that changes cannot be coupled. A restart aborted in the
coupler's domain check after the import had grown the mask. In
IceOcean1r, side-wall cells where the ocean had melted through the ice
left the mask, 10 at the start of year 21 and 106 at the start of year
37, and their frazil went to the stub sea ice and was lost.
```

Rejected:

- updating the mask from the imported ice fraction, which breaks restarts
  with active partners and sends frazil under the ice to sea ice.
