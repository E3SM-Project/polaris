(dev-e3sm-analysis-framework)=

# Framework

## Reading an E3SM case

{py:class}`polaris.e3sm.analysis.case.E3smCase` reads a case's variables
from the `env_*.xml` files in its case directory, without CIME. References
to other case variables (`$CASE`, `${CASE}`) and to environment variables
(`$ENV{USER}`) are expanded, so `RUNDIR` and `DOUT_S_ROOT` come back as
paths:

```python
from polaris.e3sm.analysis.case import E3smCase

case = E3smCase('/home/user/e3sm_cases/misomip/my_case')
files = case.find_stream_files('mpaso', 'timeSeriesStatsMonthlyOutput')
logs = case.find_logs('cpl')
```

A model's output is found from the streams file it read in the run
directory, `streams.ocean` for `mpaso` and `streams.landice` for `mali`,
through {py:func}`polaris.streams.find_stream_files`. Files are looked for
in the short-term archive (`<DOUT_S_ROOT>/ocn/hist` or `glc/hist`) and then
in the run directory, and a file in both is taken from the archive. Logs are
found the same way, in `<DOUT_S_ROOT>/logs` and the run directory.

A job's logs are compressed when the job ends, which may come after a step
is set up and before it runs. So a step doesn't link logs as input files.
It records their names at setup with
{py:meth}`polaris.e3sm.analysis.case.E3smCase.find_log_names`. When it
runs, it finds each log, plain or compressed, with
{py:func}`polaris.e3sm.analysis.case.resolve_logs`:

```python
from polaris.e3sm.analysis.case import resolve_logs

# in the step's constructor
self.log_dirs = case.log_dirs
self.log_names = case.find_log_names('cpl')

# in its run()
logs = resolve_logs(self.log_dirs, self.log_names)
```

## The runs being compared

{py:class}`polaris.e3sm.analysis.runs.E3smRun` is one model's output in an
E3SM case, and {py:class}`polaris.e3sm.analysis.runs.StandaloneRun` is a
standalone MPAS-Ocean run in the work directory of a Polaris forward step.
Both give the run's initial condition, which holds the mesh, the files of a
stream, and an option from the namelist the model read, so an analysis step
reads either through the same calls.
{py:func}`polaris.e3sm.analysis.runs.select_months` selects the monthly
means in a range of years and makes a missing month an error, and
{py:func}`polaris.e3sm.analysis.runs.month_range_key` names the months
found, for step directories.

## Coupler budgets

With `BUDGETS=TRUE`, the coupler writes net budgets of area, heat, water and
salt to its log for each period: `inst`, `daily`, `monthly`, `annual` and
`all_time`, at the levels the driver's namelist sets.
{py:func}`polaris.e3sm.analysis.budgets.read_budget_tables` reads every
table from a list of logs, compressed or not, and
{py:func}`polaris.e3sm.analysis.budgets.budget_time_series` gathers one
budget and period into a time series:

```python
from polaris.e3sm.analysis.budgets import (
    budget_time_series,
    read_budget_tables,
)

tables = read_budget_tables(case.find_logs('cpl'))
ds = budget_time_series(tables, budget='WATER', period='monthly')
exchanged = ds.budget.sel(row='wpolar', component=['ocn', 'glc', '*SUM*'])
```

The coupler prints global means over the sphere, scaled for printing, with
8 decimals. They are converted back to totals with E3SM's radius: kg s⁻¹
for water and salt, and W for heat. Values are read by position, as the
Fortran format writes them, since a value that fills its field touches the
one before it. A field the coupler could not fit, printed as asterisks, is
NaN. A date in more than one table, as when a run restarts, takes the last.

## Job starts

A stream that a job opens with clobber mode `truncate` loses the record the
previous job wrote at the job's start.  If the stream also writes on
startup, that record is replaced by one whose fluxes the job has not yet
computed.  {py:mod}`polaris.e3sm.analysis.jobs` finds these records from
the logs, never from the values:

- {py:func}`polaris.e3sm.analysis.jobs.read_jobs` reads each job's start,
  the restart the coupler reads or the case's start, and its last model
  date from the coupler's logs.
- {py:func}`polaris.e3sm.analysis.jobs.read_clobber_modes` reads a
  stream's clobber mode in each job from the model's logs, and
  {py:func}`polaris.e3sm.analysis.jobs.read_namelist_flag` reads whether it
  writes on startup from the namelist saved for the job, such as
  `mpaso_in.<job ID>` in the run directory.
- {py:func}`polaris.e3sm.analysis.jobs.startup_record_days` gives the
  starts whose records are wrong or missing.  A job that overwrites without
  writing on startup keeps the previous job's record, and a later job that
  ran through a start wrote its record again.  A job that overwrites with
  no saved namelist is an error, not an assumption.
- {py:func}`polaris.e3sm.analysis.jobs.check_jobs_cover` makes a gap in
  the logs an error, since a job start in it would go unnoticed.

The analysis treats these records as missing and never fills them.

## Performance

{py:mod}`polaris.e3sm.analysis.performance` reads what CIME and the driver
write for each segment of a run, the job that runs one stretch of model
time.  Each segment's files end in its LID, `<job ID>.<date>-<time>`:

- {py:func}`polaris.e3sm.analysis.performance.find_timing_files` finds the
  timing summary and timer statistics in the case's `timing` directory, in
  the order the segments ran;
- {py:func}`polaris.e3sm.analysis.performance.read_segment` reads a
  segment's throughput, cost, start-up, run and finishing times, each
  component's run time and the largest time of each timer, and takes the
  segment's model period from its coupler log;
- {py:func}`polaris.e3sm.analysis.performance.read_wall_clock_stamps`
  reads the coupler's daily wall-clock stamps, as wall-clock seconds per
  model day;
- {py:func}`polaris.e3sm.analysis.performance.read_root_memory` reads the
  memory of the coupler's root task from the coupler's logs, and
  {py:func}`polaris.e3sm.analysis.performance.read_node_memory` reads the
  memory of a root task's node from the driver's profiles at level 3, and
  {py:func}`polaris.e3sm.analysis.performance.memory_traces` splits either
  into lines to plot, starting a new one where the segment changes or the
  model time goes back;
- {py:func}`polaris.e3sm.analysis.performance.read_slurm_jobs` reads each
  job's queue wait and largest task memory from `sacct`, where Slurm's
  accounting is available.

```python
from polaris.e3sm.analysis.performance import (
    find_lid,
    find_timing_files,
    read_segment,
)

logs = {find_lid(path): path for path in case.find_logs('cpl')}
segments = [
    read_segment(summary, stats, logs[lid])
    for lid, (summary, stats) in find_timing_files(case.case_dir).items()
]
```

Each segment starts new processes, so memory records are kept for every
segment, even where the last record of one and the first of the next share
a model time.  A model day that a later segment runs again takes the later
segment's wall-clock stamp.

## Provenance

{py:class}`polaris.e3sm.analysis.provenance.CaseProvenance` is a
{py:class}`polaris.analysis.page.PageStep` that records what made a case's
run on a page of its own, which the bar of links on every page links to:

- the code, from the `GIT_*` files and `build_environment.txt` CIME writes
  in the build directory, including where Albany and Trilinos were found;
- the commands that created and changed the case, from its `replay.sh`,
  and the current value of each case variable an `xmlchange` set;
- the options set in each `user_nl_*` file, with the namelist group each
  is in, and the files under `SourceMods`;
- copies of the namelists, streams files, `drv_in`, `seq_maps.rc` and
  Albany's input from the run directory, published with a `.txt` suffix so
  a browser shows them.

The page is meant for a public web portal, so of the environment dumps
CIME writes, `build_environment.txt` and `software_environment.txt`, only
the loaded modules, the compilers and the libraries' locations are
published: the rest of the shell's environment can hold tokens and
addresses.  Credentials in a URL are removed, and a copied file that still
has what looks like a token, password, or secure-shell or session variable
stops the step.

The options are those set explicitly, whether or not they differ from the
defaults.  The files are copied when the step runs, so they are those of the
run's most recent job, and the page gives the date of its latest restart.
Each section from the case directory gives the time it was copied.  Given
the months the page goes with, the step finds the job that ran the first
of them in the coupler's logs, with
{py:func}`polaris.e3sm.analysis.jobs.read_jobs`, and a case directory's
file changed after that job began says the months may have run with an
earlier version.  A file changed after the model reached the end of the
months, by the wall clock the coupler stamps in the last job that ran
through it ({py:func}`polaris.e3sm.analysis.jobs.wall_time_at`), says they
ran with an earlier version.

A job can keep its own copy of a file the models read in the run
directory, as `<file>.<job ID>`, such as `mpaso_in.1342817`.  For each
file kept for every job that ran part of the months shown, a table gives
each job's copy, with the model dates the job ran and when it started.  If
only some of those jobs kept a file, its copies are left out and the page
says so.
