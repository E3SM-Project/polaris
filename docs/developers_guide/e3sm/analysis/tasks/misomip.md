(dev-e3sm-analysis-misomip)=

# misomip

The tasks are
{py:class}`polaris.tasks.e3sm.analysis.misomip.task.MisomipAnalysisTask`,
one per experiment and pair of meshes, sharing the config
`e3sm/analysis/misomip_analysis.cfg`.  A task builds its steps in
`configure()`, once the user's config is read, from the runs
{py:func}`polaris.tasks.e3sm.analysis.misomip.runs.get_configured_runs`
finds.  Every task sharing the config is configured, including those not
being set up, so a task without runs gets only its `publish` step, whose
`setup()` reports the missing runs.

Each run gets two shared steps, named for the months it has:

- {py:class}`polaris.tasks.e3sm.analysis.misomip.diagnostics.RunDiagnostics`
  links the run's initial condition, monthly means and daily global
  statistics, and writes `time_series.nc`, `time_mean.nc`,
  `monthly_maps.nc` and `daily.nc`;
- {py:class}`polaris.tasks.e3sm.analysis.misomip.plots.RunPlots` plots them
  and describes each plot as a product.

`RunPlots` also links the run's year-start restarts, monthly means and
month-start snapshots where the run wets and dries, and reads which cells
are grounded, dry, in between or wet from them with
{py:func}`polaris.tasks.e3sm.analysis.misomip.wet_dry.read_wet_dry_states`,
for the panel below the melt movie.  These are read at plot time, not in
the diagnostics, so they are not cached and do not change the cache's key.

The diagnostics read each of the run's files once, keeping only the fields
they use (`MONTHLY_MEAN_FIELDS`, `DAILY_MEAN_FIELDS`, `DAILY_FIELDS` and
`LANDICE_FIELDS`), with {py:func}`polaris.mpas.read_time_series()`.  A field
used only where a run writes it belongs in these lists too, since the
diagnostics test for it by name.  As each file of monthly means is read,
{py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.below_seafloor_check()`
raises an error if a field in `ZERO_BELOW_SEAFLOOR_FIELDS` is not zero below
the seafloor.  MPAS-Ocean writes these fields without a fill value there,
and the diagnostics sum them over layers.

In an E3SM run, the diagnostics also link each job's coupler and ocean logs
and any ocean namelist saved for a job, and find the job starts at which the
daily global statistics are wrong or missing, as
{py:mod}`polaris.e3sm.analysis.jobs` describes.  At those records, only the
fields of the ocean's state in `STARTUP_STATE_FIELDS` are kept, and every
other field is NaN.  Each year's key in the cache holds only the job starts
in that year.  MALI's applied melt at a snapshot comes only from its daily
record at that time, which a job start lacks.  The model-exchange
comparison leaves out a period that MALI's steps don't fully cover.

MALI names a stream's file for the time it opens it, which is a job's start
unless the stream has a `reference_time`, so a job that starts mid-year
writes a history file that crosses into the next year.
{py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.select_records`
selects the records of MALI's history, daily output and global statistics by
their times:

- The date in a file's name and its stream's `filename_interval` give the
  times it holds ({py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.file_span`).
  Only the files whose times overlap another's or cross the start of a year
  are opened to read their times.  A file opened that holds a record outside
  its times is an error.
- Where more than one record has a time, the record kept is from a file
  last changed by the job that last ran up to that time
  ({py:func}`polaris.e3sm.analysis.jobs.job_reaching`): after that job
  started, within an hour of the coupler's last stamp and before the next
  job started.  No such file, or two with different values, is an error,
  never the latest file.  The steps log how many times they resolved.
- {py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.records_between`
  gives each year's records.  Where a year has only some of a file's
  records, {py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.subset_files`
  writes those to a file in `landice_subsets` in the cache directory, named
  for its source and the records, which each year's key then holds.

The diagnostics mark each month's columns that are wet, rather than holding
only the thin film, as `wetColumn`, with
{py:func}`polaris.ocean.ice_shelf.get_film_columns()` on that month's mean
column.  `time_mean.nc` and the comparison's mean maps come from
{py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.compute_time_means`:
the fields of the ocean's state in `WET_MEAN_WEIGHTS` are averaged over the
months each column is wet, by
{py:func}`polaris.ocean.ice_shelf.compute_wet_time_mean()`, weighted by
layer thickness on layers.  Fluxes, such as melt, are averaged over all
months, and the transports, the barotropic and overturning
streamfunctions, come from the plain means of velocity, layer thickness
and the layer thickness flux.  `partlyWetColumn` marks the columns wet in
only some months, which
{py:func}`polaris.tasks.e3sm.analysis.misomip.plots.get_hatched_cells`
hatches in the maps and sections of the state.

{py:class}`polaris.tasks.e3sm.analysis.misomip.comparison.RunComparison`
compares the two runs' diagnostics.  It compares the daily melt from each
run's daily means of `landIceFreshwaterFlux`, with
{py:func}`polaris.tasks.e3sm.analysis.misomip.comparison.daily_melt`, and
only where both runs write them, logging why not otherwise
({py:func}`polaris.tasks.e3sm.analysis.misomip.comparison.daily_melt_missing`).
It never takes the melt from the ocean's global statistics.
{py:class}`polaris.tasks.e3sm.analysis.misomip.conservation.CouplerConservation`
reads the coupler's budgets.  A run with daily global statistics and
daily means, or with tidal forcing and monthly snapshots of layer thickness,
gets a
{py:class}`polaris.tasks.e3sm.analysis.misomip.conservation.OceanVolumeBudget`
step, which plots the ocean's volume budgets that
{py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.compute_daily_volume_budget`
and
{py:func}`polaris.tasks.e3sm.analysis.misomip.diagnostics.compute_monthly_volume_budget`
compute in the run's diagnostics.  Every E3SM run gets a
{py:class}`polaris.tasks.e3sm.analysis.misomip.performance.RunPerformance`
step, which plots the run's performance from each segment's timing files,
coupler log and memory profile.  It splits the ocean's and MALI's run times
into the parts its `RUN_TIME_PARTS` names, from the models' timers.  In the coupled experiments, IceOcean1r and
IceOcean1ra,
{py:class}`polaris.tasks.e3sm.analysis.misomip.exchange.ModelExchange`
compares the flux the ocean sends with the melt + frazil MALI applies over the
same period, from MALI's global statistics, and
{py:class}`polaris.tasks.e3sm.analysis.misomip.ice_sheet.IceSheetComparison`
compares MALI's ice sheet with standalone MALI runs of MISMIP+ and the
entries of Cornford et al. (2020), which
`[misomip_analysis_mismip_plus]` names.  IceOcean1ra reads IceOcean1r's
initial conditions, since it continues from IceOcean1r's restart.  None of
these reads model output twice: the comparison reads only the diagnostics
steps' files.
{py:class}`polaris.tasks.e3sm.analysis.misomip.publish.MisomipPublish`
publishes a task's products under its mesh and experiment.  It titles every
page with the run's name and gives every page the same bar of links, from
{py:func}`polaris.tasks.e3sm.analysis.misomip.publish.get_site_links`, with
the summary as the site's home.
An experiment with `<experiment>_summary` set also gets a
{py:class}`polaris.tasks.e3sm.analysis.misomip.summary.SummaryPage`, a
{py:class}`polaris.analysis.page.PageStep` that depends on the steps making
products.  It reads their fragments to find the name each plot is
published under, and links each plot it shows at `../plots/<name>`, where
the publish step puts it, rather than copying it.  It leads the page with
how the run was made, from the case and namelist as the task is set up,
and the years it covers.

Each run also gets a
{py:class}`polaris.tasks.e3sm.analysis.misomip.health_page.RunHealthPage`,
a page of the checks of the run's health that the diagnostics step
computes year by year with the functions in
{py:mod}`polaris.tasks.e3sm.analysis.misomip.health`.  That module is one
of the reducing modules in `years.py`, so a change to it makes the cached
years stale.  The page's tables are in a module of their own, so changing
them does not.  The checks read the density of the seawater the land ice
displaces, `config_land_ice_rho_ocean`, and the minimum thickness of
wetting and drying from the run's namelist, and the restoring salinity
from the run's `interior_restoring` stream where the namelist turns
interior restoring on.

An ocean built from code without `config_density0` and
`config_land_ice_rho_ocean` takes them from the Physical Constants
Dictionary as `seawater_density_reference` and
`ice_shelf_seawater_density_reference`.  For an E3SM run, the diagnostics
find each from the jobs in the months analyzed with
{py:func}`polaris.e3sm.analysis.builds.job_namelist_value`: the option in
the namelist saved for a job, or in the case's current namelist for a job
without one.  Where that namelist has no such option, the value is the
constant in `share/pcd.yaml` at the commit of the job's build, provided
MPAS-Ocean's Registry at that commit doesn't define the option.  The
case's `CaseStatus` gives the build, and the build directory's `GIT_LOG`,
stamped during the build, gives its commit.  A case made with
`create_clone --keepexe` runs the build of the case its `README.case`
says it was cloned from, in the same build directory.  Every job must
agree, and a value that can't be found is an error.  The step's log gives
each value and where it came from, with the jobs of each source where
there is more than one.  A standalone run's namelist must have both
options.

With `write_protocol_fields = True`, each run also gets a
{py:class}`polaris.tasks.e3sm.analysis.misomip.protocol.ProtocolMapStep`,
which writes SCRIP files of the run's mesh and the protocol's grid in
`runtime_setup()` and makes a conservative map between them, and a
{py:class}`polaris.tasks.e3sm.analysis.misomip.protocol.ProtocolFields`
step, which writes the protocol's file from the run's monthly means.

Lines of constant $x$ and the sections use the protocol's coordinates,
`xIsomipCell` and `yIsomipCell`, which the inputs' ocean mesh keeps.
