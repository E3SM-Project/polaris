(design-ocean-analysis-run-comparison)=

# Comparing Two Omega Runs

Creation date: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

## Summary

This design adds comparison of one Omega run, the test, with another, the
control, to the Polaris analysis. It is part of Phase 2 of
{ref}`design-ocean-analysis`, and it is what MPAS-Analysis calls a "main vs.
control" analysis.

A comparison produces:

- climatology maps of the test, the control and the test minus the control,
  with the area-weighted mean and root-mean-square difference, for the same
  fields, seasons and elevations as the analysis of a single run;
- the time series of both runs on one plot: global statistics, ocean heat
  content, and the AMOC and Ekman transport at 26.5°N;
- the overturning streamfunctions of both runs and their difference.

Runs on the same mesh are compared on that mesh. Runs on different meshes are
compared on the coarser of the two, by default the one with fewer cells, with
the other run remapped to it by bilinear interpolation (D1–D3). Each run's
climatologies and time series come from its own Polaris analysis where that
analysis matches, and are computed otherwise (D4). A comparison has its own
work directory and gallery (D5).

Success is that a user, by hand or through zppy, compares two Omega runs on
the same or different meshes and gets one gallery for the pair, at little
more cost than the two runs' own analyses.

Out of scope:

- MPAS-Ocean runs, which Polaris's analysis does not read;
- more than one test against a control, which the design leaves room for but
  does not build (D8);
- each run's bias against observations, which its own analysis already
  shows;
- the drift diagnostics, until they exist for a single run.

### Open questions

1. **Aliasing.** Bilinear interpolation from a fine mesh to a coarse one
   samples the fine field rather than averaging it. In a climatology, eddies
   are mostly averaged out, but sharp fronts such as the Gulf Stream and the
   Antarctic Circumpolar Current may alias. How large is this from RRS6to18
   to a 30 km mesh, and does it call for smoothing before interpolation? The
   lean is against smoothing.

## Requirements

### Requirement: The analysis compares two Omega runs

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

For two Omega runs, the analysis shall produce:

- for each compared field, season and elevation, maps of the test, the
  control and their difference, with the area-weighted mean and
  root-mean-square difference over the ocean both cover;
- each time series of the single-run analysis, for both runs on one plot;
- each overturning streamfunction of both runs, and their difference.

The data behind every plot shall be written beside it.

### Requirement: Runs on one mesh are compared without remapping

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

When both runs are on the same mesh, no field shall be remapped.

### Requirement: Runs on different meshes are compared on the coarser mesh

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

When the runs are on different meshes, the analysis shall remap the run on
the finer mesh to the coarser one and compare them there. The user shall be
able to choose the target mesh and the interpolation method.

### Requirement: Year ranges may differ

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The two runs' climatology ranges and time-series ranges may differ. Time
series shall be plotted against each run's own model years, and the user
shall be able to offset one run's years.

### Requirement: Each run's own analysis is reused

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Where a run already has a Polaris analysis whose products match what the
comparison needs, the comparison shall use those products rather than
recompute them. It shall compute whatever does not match or is missing.

### Requirement: A comparison has its own gallery

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A comparison shall be published as a gallery of its own, separate from either
run's single-run gallery, and named for both runs.

### Requirement: More runs can be added later

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Phase 2 compares two runs. Nothing in the design shall prevent comparing
several tests with one control later.

### Requirement: zppy options mirror MPAS-Analysis's

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A zppy user shall ask for a comparison with options that mirror those of
zppy's `[mpas_analysis]` task for a "main vs. control" analysis.

### Requirement: The comparison work can run on any node

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The comparison work shall divide into independent pieces that task
parallelism can run on any node, as
{ref}`design-ocean-analysis-observations` requires of observational
comparisons.

## Algorithm Design

### Algorithm Design: The analysis compares two Omega runs

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A map comparison passes through the stages of an observational comparison
({ref}`design-ocean-analysis-observations`), with the control in the
observations' place:

1. **Climatologies** of both runs, each on its own mesh (D4).
2. **Selection** of the plotted seasons and elevations on each run's own
   mesh, with Phase 1's elevation selection
   ({ref}`design-ocean-analysis-initial`). Velocity is reconstructed into
   zonal and meridional components on its own mesh first.
3. **Remapping** of the finer run's selected fields to the coarser mesh, when
   the meshes differ.
4. **Comparison** on the target mesh, with the metrics, the valid fraction
   and the three-panel figure of the observational comparison.

The difference is always the test minus the control, whichever mesh is the
target.

Time series need no remapping. Each plot carries both runs' series, labelled
by simulation name.

The overturning streamfunctions are on fixed latitudes and elevations, set by
configuration ({ref}`design-ocean-analysis-regional-moc`). When both runs'
match, the difference is taken point by point. When they do not, the
comparison reports it and skips the difference (D7).

### Algorithm Design: Runs on one mesh are compared without remapping

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Two runs are on the same mesh when their mesh files have the same cell count
and the same checksum of cell coordinates. That is the mesh identity the
observational comparison already stamps on remapped products. A mesh renamed
or copied is still the same mesh, and two meshes with one name but
different cells are not.

### Algorithm Design: Runs on different meshes are compared on the coarser mesh

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The target is the mesh with fewer cells, unless the `comparison_mesh` option
names `test` or `control` (D2).

Interpolation is bilinear unless the `remap_method` option names another,
`neareststod` or `conserve` (D3). The mapping weights from the finer mesh to
the coarser one are made once per comparison and reused by every range.

Masks follow the observational comparison. A target cell is valid for the
remapped run when at least a configured fraction of its weight falls on
valid source cells, and fields are renormalized by that fraction. The metrics
cover the cells valid for both runs. A coastal cell that is ocean in the
coarser mesh and land in the finer one is therefore left out where the finer
run has too little ocean around it.

Where the coarser mesh is locally finer than the other, as when a mesh
refined in one region is compared with a uniform mesh, the comparison there
is interpolation from coarse to fine. It is smooth but adds nothing.

### Algorithm Design: Year ranges may differ

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Each run has its own climatology range and time-series range. The control's
default to the test's. Maps are titled with both ranges.

Time series are plotted against model years as each run wrote them. Runs that
start in different years usually do so on purpose, such as a branch from a
spin-up, so nothing is shifted by default. An option, `control_year_offset`,
adds a number of years to the control's time axis for a user who wants the
series aligned.

### Algorithm Design: Each run's own analysis is reused

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

Each run may name the work directory of its own Polaris analysis. The
comparison looks there for completed steps that produced what it needs, for
the run's ranges:

- the climatologies;
- the time series, including the heat content and overturning series.

A candidate is used only if its provenance stamp matches what the comparison
would compute: the simulation, the options that govern the product, and the
kernel version. Otherwise the comparison computes the product in its own work
directory, from the run's output. This is principle 7 of
{ref}`design-ocean-analysis` with one named search location per run, the
"additional search location" that principle provides.

A run's description, such as its Omega configuration file and output
directory, comes from its own analysis's config when a work directory is
named. Otherwise it is given directly, as for a single run.

### Algorithm Design: A comparison has its own gallery

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A comparison is set up in a work directory of its own and publishes into a
staging tree of its own. Its gallery is titled with both simulation names,
and every page names both runs and their ranges.

### Algorithm Design: More runs can be added later

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The comparison's config names one control and one test, but the code treats
the runs as a list whose first entry is the control. Map comparisons are
always made in pairs, so several tests would mean one pair per test. The
time-series plots take any number of runs.

### Algorithm Design: zppy options mirror MPAS-Analysis's

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The `[polaris]` section of {ref}`design-ocean-analysis-zppy` gains the
options zppy's `[mpas_analysis]` uses for a "main vs. control" analysis:

| Option | Meaning |
| --- | --- |
| `reference_data_path` | the control case's zppy output directory, or `[[ subsection ]]` for a subsection of the same configuration |
| `reference_case` | the control's case name, needed with a path |
| `ref_ts_years`, `ref_climo_years` | the control's ranges, defaulting to the test's |

A section or subsection with `reference_data_path` set runs a comparison
rather than a single-run analysis. zppy names the control's Polaris work
directory at its standard path under `reference_data_path`, and the test's
under its own output, as the locations to reuse from.

A comparison's work directory and portal directory are siblings of the
single-run ones, never inside them:
`<output>/post/analysis/polaris/<suite>_vs_<reference_case>/` and
`${www}/${case}/polaris/<suite>_vs_<reference_case>/`. Inside the single-run
directory, the single-run job's `rsync --delete` would remove them. A
comparison job joins the suite's chain after the single-run jobs of the test,
so their products exist to be reused.

### Algorithm Design: The comparison work can run on any node

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The units are those of the observational comparison. Making mapping weights
is an MPI step. Remapping one season of one run, at every selected elevation,
is a piece. One comparison figure, with its netCDF file and metrics, is a
piece.

## Implementation

### Implementation: The analysis compares two Omega runs

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

- A new suite, `omega_comparison`, in `polaris/suites/ocean/`, with tasks
  under `polaris/tasks/ocean/analysis/` beside the single-run ones.
- The comparison metrics and the three-panel figure are the ones the
  observational comparison adds to `polaris/analysis/` and `polaris/viz/`,
  with the panel titles taken from the inputs.
- The time-series plots take a list of runs rather than one.
- A new config section, `[ocean_analysis_control]`, describes the control as
  `[ocean_analysis]` describes the test. It also takes `work_dir`, the
  control's analysis to reuse, and the control's ranges. `[ocean_analysis]`
  gains `work_dir` for the test's.

### Implementation: Runs on different meshes are compared on the coarser mesh

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

- The mapping step is a `MappingFileStep` from one MPAS mesh to the other,
  with the method from `remap_method`.
- `comparison_mesh` (`auto`, `test` or `control`), `remap_method` and
  `valid_fraction` go in a `[ocean_analysis_comparison]` section, with
  `control_year_offset`.
- Whether the weights are applied with `ncremap` or in the piece's own
  process follows whatever the observational comparison measures and
  chooses.

### Implementation: Each run's own analysis is reused

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The accumulator support of Phase 1 already discovers candidates, checks their
stamps and reports what it inherited. It gains a named search location. The
climatology step, which has no stamp today, gains one, so that its files can
be inherited across work directories.

### Implementation: zppy options mirror MPAS-Analysis's

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

`zppy/polaris.py` resolves `reference_data_path`, `[[ subsection ]]`
references and the control's ranges as `zppy/mpas_analysis.py` does, but
with an identifier per comparison that includes the reference case. The
suite's row in the module's table names its comparison suite and template,
`zppy/templates/polaris/omega_comparison.cfg.jinja`.

### Implementation: order of work

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

1. The shared comparison metrics and figure, from the observational
   comparison.
2. Stamps on climatologies, and a named search location for reuse.
3. Comparisons on one mesh: maps, time series and the MOC.
4. Remapping between meshes.
5. The zppy options.

## Decisions

Alternatives considered and set aside, cited from the sections they affect.

### D1: Runs on different meshes are compared on the coarser mesh

Xylar, 2026/12/02. It keeps the comparison on an MPAS mesh, with the plotting
the rest of the analysis uses, and leaves one run as it was computed.

Set aside:

- A common latitude-longitude grid. It is symmetric and well defined for any
  pair of meshes, but both runs are interpolated, and it needs polar grids
  of its own.
- Always the control's mesh. It is simple, but it interpolates from coarse to
  fine whenever the control is the coarser run.

### D2: The coarser mesh is the one with fewer cells, unless the user says otherwise

Xylar, 2026/12/02. For two uniform meshes it is the obvious choice. For a
mesh refined in one region against a uniform mesh, neither is coarser
everywhere, and the cell count is a simple, predictable rule that a user can
override.

### D3: Bilinear interpolation, unless the user says otherwise

Xylar, 2026/12/02. Conservative remapping is not right for most model
fields, and bilinear interpolation is a little better than nearest neighbour.
See open question 1.

### D4: Reuse each run's analysis where its stamp matches, and compute otherwise

Xylar, 2026/12/02.

Set aside: always reusing, as zppy's MPAS-Analysis task does, which fails
whenever the control was analyzed with other options or another version. Also
set aside: always computing, which repeats work that usually exists.

### D5: A gallery of its own

Xylar, 2026/12/02. A comparison is read for different reasons than a single
run's analysis, and MPAS-Analysis keeps the two apart too.

Set aside: adding comparison products to the test's own gallery.

### D6: Model years, with an optional offset

Xylar, 2026/12/02. Runs that start in different years usually do so on
purpose.

Set aside: aligning the runs' first years by default.

### D7: Overturning streamfunctions are differenced only where their latitudes and elevations match

Xylar, 2026/12/02. Both are configuration options of Omega's MOC group and
of the offline basins, so runs of one configuration match. Where they do not,
the comparison skips the difference and says so.

Set aside, for now: interpolating one run's streamfunction to the other's
latitudes and elevations. It would put a difference where neither run had a
value, and it can follow if there is demand.

### D8: Two runs now, with room for more

Xylar, 2026/12/02.

Set aside: several tests against one control in Phase 2.

### D9: zppy options mirror MPAS-Analysis's

Xylar, 2026/12/02. zppy users already know them.

## Testing

### Testing and Validation: The analysis compares two Omega runs

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

- A comparison of a run with itself has zero differences everywhere.
- A comparison of two short low-resolution runs that differ in one parameter
  produces every product.

### Testing and Validation: Runs on one mesh are compared without remapping

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

The comparison of two runs on one mesh makes no mapping step. A copy of the
mesh file under another name is still recognized as the same mesh.

### Testing and Validation: Runs on different meshes are compared on the coarser mesh

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

- Unit tests: the target is the mesh with fewer cells, `comparison_mesh`
  overrides it, and the difference is the test minus the control whichever
  mesh is the target.
- A smooth analytic field on two meshes remaps to within the interpolation
  error of bilinear weights.
- A comparison of an RRS6to18 run with a coarser run measures the aliasing
  of open question 1.

### Testing and Validation: Year ranges may differ

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A unit test plots two series with different years, with and without an
offset, and checks the time axes.

### Testing and Validation: Each run's own analysis is reused

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

- A comparison pointed at both runs' completed analyses computes no
  climatology or time series, as its log reports.
- A changed option in the comparison's config makes it compute the affected
  products itself, and the log says which stamp entry differed.

### Testing and Validation: A comparison has its own gallery

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

After a single-run job and a comparison job in zppy, both galleries are on
the portal, and rerunning the single-run job leaves the comparison's in
place.

### Testing and Validation: More runs can be added later

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A unit test plots time series for three runs.

### Testing and Validation: zppy options mirror MPAS-Analysis's

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

zppy's snapshot tests render a comparison against a `[[ subsection ]]` and
against a path, and check that the comparison job depends on the test's
single-run jobs.

### Testing and Validation: The comparison work can run on any node

Date last modified: 2026/12/02

Contributors: Xylar Asay-Davis, Claude

A comparison writes identical netCDF files and metrics under `polaris serial`
and under `polaris parallel` across two nodes.
