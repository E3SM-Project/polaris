(e3sm-analysis-misomip-tasks)=

# MISOMIP Analysis Tasks

The `e3sm/analysis` `misomip` tasks analyze the ISOMIP+ experiments
Ocean0–4 and the MISOMIP1 experiments IceOcean1r and IceOcean1ra run in
E3SM with MPAS-Ocean coupled to MALI, from the inputs and case
configurations of the {ref}`e3sm-init-misomip-tasks`, and the standalone
MPAS-Ocean runs on the same inputs.  They compare E3SM with the standalone
run and check the coupler's budgets for the melt the two models exchange.

## Tasks

There is a task for each experiment on each pair of ocean and MALI meshes:

- `e3sm/analysis/<mesh_name>/misomip/<experiment>`

where `<mesh_name>` is `misomip-o4km-li1km` or `misomip-o2km-li1km` and
`<experiment>` is one of `ocean0` through `ocean4`, `iceocean1r` or
`iceocean1ra`.  IceOcean1ra continues from IceOcean1r's restart, so its
task reads IceOcean1r's initial conditions and needs IceOcean1r's run in
the config too.

## Pointing the tasks at runs

A config file names the runs.  An E3SM run is given by its case directory,
from which Polaris reads the run and archive directories and the streams
the ocean wrote.  A standalone run is given by the work directory of the
`ocean/planar/misomip/<mesh_name>/<experiment>/forward` step.  Either may
be left out:

```cfg
[misomip_analysis]
# the years analyzed: each run contributes every monthly mean it has in
# this range
start_year = 1
end_year = 1

[misomip_analysis_misomip-o4km-li1km]
ocean0_e3sm_case = /home/<user>/e3sm_cases/misomip/<case>
ocean0_standalone = <work dir>/ocean/planar/misomip/misomip-o4km-li1km/ocean0/forward
```

Set up a task with this config:

```bash
polaris setup -t e3sm/analysis/misomip-o4km-li1km/misomip/ocean0 \
    -w <analysis work dir> -f analysis.cfg
```

Some runs' ocean overstated its frazil under the ice: it kept reporting
frazil in columns that had stopped forming it.  For such a run, give
`never` if it always did, or the date it stopped, and the gallery's captions
of the products showing that frazil say so.  A run that never overstated
it needs no option.

```cfg
[misomip_analysis_misomip-o2km-li1km]
ocean4_e3sm_frazil_fix = 0090-01-01
iceocean1ra_e3sm_frazil_fix = 0106-01-01
```

With a date, a product is captioned only if the years analyzed start
before it.  Products of several runs name the runs that overstate it.

The steps are named for the months each run has, such as
`e3sm/diagnostics_0001-01_0001-12`, so setting up again after a run has
gone further adds new steps rather than reusing the old ones.  A month
missing between the first and last month of a run is an error.

## What the tasks compute

Every time axis shows the model year: a date `YYYY-MM-DD` is at
`YYYY + (day of year - 1) / 365`, so the start of year 18 is at 18.
Melt rates are water equivalent, at a fresh water density of
1000 kg m$^{-3}$, as the protocol's `meltRate` is (Asay-Davis et al. 2016).

For each run, from its monthly means:

- the total melt flux and the mean melt rate over the floating ice base,
  over all of it and where the draft is deeper than 300 m, and the mean
  thermal driving and friction velocity.  Melt here and below never
  includes frazil; the total melt flux is plotted beside the freshwater
  flux of the frazil that forms under the ice, and a flux that includes
  both says "melt + frazil";
- the ranges under the ice of the barotropic streamfunction and of the
  overturning streamfunction across lines of constant $x$;
- the strongest gyre in the open ocean, the barotropic streamfunction of
  largest magnitude between the ice front and the restoring region, and
  the largest and smallest values there, which are plotted;
- the open ocean's mean SSH there above the restoring region's, the height
  its density implies, and the residual, which is the excess pressure at
  the seafloor as a height of water;
- the part of that residual that the gyres make, the geostrophic height of
  the flow in a slab above the seafloor (`bottom_slab_thickness`, 100 m by
  default), and the rest, a uniform offset from the restoring region.
  Ageostrophic flow near the seafloor and the choice of slab make the split
  good to about 0.1–0.2 cm;
- the ocean's volume and mean temperature and salinity;
- with a thin film, the area of dry columns under grounded ice and the
  open ocean's mean sea-surface height;
- in an E3SM run, the share of MALI's floating area in cells next to the
  grounding line that the ocean holds at the thin film, and an estimate of
  the share of melt missed there;
- time-mean maps of melt rate, thermal and haline driving, friction
  velocity, the top layer's velocity under the ice, the barotropic
  streamfunction, bottom temperature and salinity, SSH where there is no
  land ice, ice draft and bathymetry, sections of temperature and salinity
  at $y = 40$ km and $x = 520$ km against $x$ and $y$, the overturning
  streamfunction, and the melt rate in bins of draft.

A run with daily means also gets an animation of the daily-mean melt
rate under the ice, the thin film included, with MALI's grounding line.
In a run with wetting and drying, a map below it shows where the ocean's
barotropic flow is closed.  A cell is dry where every edge is closed
(`wettingVelocityBarotropicSubcycle` is 0), and grounded where the ocean's
floating mask is 0 under land ice.  The map comes from the restart at the
start of each year, held until the next.  Where the run writes the
monthly mean of `wettingVelocityBarotropicSubcycle`, and its month-start
snapshots hold `landIceMask` and `landIceFloatingMask`, the map updates
each month instead: a cell is dry or wet when its edges were closed or
open the whole month, and grounded as at the start of the month.

The overturning streamfunction is minus the transport across each line
of constant $x$ below each elevation, integrated up from the seafloor, so
that the transport per unit height is $-\partial \psi / \partial z$, as
the protocol defines it.  Where
the run writes the monthly mean of `normalLayerThicknessFlux`, as cases
set up by the MISOMIP case configuration with that option on do, it comes
from that flux on the line's edges, each integrated to each elevation by
its own layers' heights.  This is exact but for the flux's spread within
each layer.  A run without the flux gets the transport from its monthly
means of velocity and thickness, which streaks where columns wet and dry
within a month.

In the 2 km Ocean0 and IceOcean1r runs, the line along the ice front,
where the draft steps from about −180 m to 0 over two partly floating
cells, shows a narrow dipole in the overturning, 0.10–0.16 Sv, 40–110 m
deep.  It is in the exact flux, not from the method: finer placements of
the flux in depth change it by −22% to +40%.  Whether it is physical or a
model error at the steep step in draft, such as in the pressure gradient,
is open.  From the second month on, it changes the overturning's strength
by at most 2%.

The color ranges of maps and sections are in
`[misomip_analysis_color_ranges]`, as `minimum, maximum`.  Temperature,
draft and bathymetry have fixed ranges by default, the same in every run,
experiment and resolution, so their plots compare.  Salinity has fixed,
uneven bins instead (`salinity_bounds`, with `salinity_ticks`): coarse
up to 33.5 PSU, where the thin film's fresh water falls, and 0.1 PSU wide
above, over the cavity and the open ocean.  A blank range comes from each
plot's data, leaving out the film: the columns under grounded ice and the
dry columns, whose water keeps the initial condition's salinity.  The film
is still drawn.

The time means are over the last 6 months of Ocean0, as the protocol's
tuning does, and the last 12 months of the other experiments, or all of a
shorter run.  Partly floating cells melt only over their floating fraction,
so means over the ice base are weighted by floating area.

Near a moving grounding line, a column can hold only the thin film in some
months and meters of water in others.  The time means of the ocean's state
(temperature, salinity, velocity, layer thickness, sea-surface height and
the drivers of melt) take only the months each column is wet, weighted by
layer thickness on layers.  Maps and sections of these fields hatch the
columns wet in only some months, whose means cover fewer months than the
rest, and their captions say so.  A column wet in no month holds only the
film and keeps its plain mean.  Melt and the streamfunctions are means over
all months.

For an E3SM run, MALI's history gives the ice sheet's volume, volume above
flotation, grounded area and grounding line along $y = 40$ km, from MALI's
thickness and bed with the densities in its namelist.  A map shows the
ocean's floating fraction with MALI's grounding line at the start and end
of the period drawn over it.  Each of MALI's records goes into the year
its time falls in.  Where files hold records at the same time, the analysis
keeps the one written by the job that ran up to that time, and stops with an
error if it can't tell which that is.

With both runs, a `comparison` step overlays their monthly and daily time
series and maps the E3SM run's difference from the standalone run in each
field, averaged over the months both have.  It writes the RMS and largest
difference of each field to `map_differences.csv`.

With `BUDGETS=TRUE` in the E3SM case, a `conservation` step reads the
coupler's daily (with `budget_daily = 1` in `user_nl_cpl`), monthly and
annual budgets from its log and plots the ocean's and
glc's columns of the ice-shelf water (`wpolar`) and heat (`hpolar`) rows
and their sum, as totals.  `exchange_residuals.csv` lists the sum relative
to the ocean's column for each budget.  The coupler prints global means to
8 decimals, which limits how small a residual it can show.  The monthly
water plot also shows the ocean's own melt and the frazil it forms under
the ice shelf, from its monthly means: the ocean's column is their sum, so
frazil the coupler doesn't pass to glc shows as a residual.

At an initial start, the driver skips the ocean's first coupling interval.
The coupler still books the ocean's initial export for that interval in
the ocean's column, and glc never receives it, so the first daily, monthly
and annual budgets of a run don't close by that amount.  `exchange_residuals.csv` marks them
in its `initial_start` column, and the step's log gives the largest
residual of the others.  Daily budgets show whether the rest of the first
month closes.

A run with daily global statistics and daily means also gets a
`volume_budget` step, which plots the ocean's volume budget.  The
volume changes by the melt under the ice
shelf, by frazil and by the volume the tidal forcing adds in the cells of
the restoring region whose sea-surface height it holds.
As the ice shelf grows heavier, the water it displaces leaves through
those cells; when it grows lighter, as when MALI calves, water comes back
in.  A second plot compares the volume change, less melt and frazil, with
the change in the land ice's load on the ocean, as a volume of seawater.
Where the tidal forcing is a thickness source
(`config_tidal_forcing_type = 'thickness_source'`) and the ocean writes
daily means of `tidalLayerThicknessTendency`, the volume the tidal forcing
adds comes from them and is exact.  Forcing that sets the thickness
directly (`'direct'`) leaves that tendency at zero, and no daily mean gives
it.  The volume change less melt and frazil is then the tidal forcing's
term, labelled as inferred, so the daily budget checks nothing, and it is
summed from the start only for a run without the monthly budget below.  On
a few days, as when MALI calves, the volume changes far more than on the
others; the daily plot then adds a lower panel zoomed in on most of the
days, with triangles at its edges for the days off its scale.  That nothing else adds
volume is shown by the cells outside the forced ones: where the run writes monthly snapshots of layer
thickness (`layerThicknessSnapshot`) and the monthly mean of
`normalLayerThicknessFlux`, the step also plots their budget each month,
summed from the start.  Their volume changes by their melt, their frazil
in the rest of the restoring strip, under land ice and in the fully wet
interior, and the transport in across the
edges they share with the forced cells, from the monthly mean of the
thickness flux the ocean applies, and the rest is round-off.  The exception
is the first month of a run from its initial condition, which in the 2 km
Ocean1 and IceOcean1r runs misses by about a fifth of that month's melt;
the log gives the largest rest.  A third plot, the ocean's volume budget
summed from the start, sums the whole ocean's budget each month: melt and
frazil, all from the monthly means, the tidal forcing and the rest.  The
tidal forcing is measured, from the monthly mean of
`tidalDirectLayerThicknessTendency`, in the months that have it, and the
rest then also checks the forced cells' budget.  In the other months, it is
inferred as what is left of the forced cells' budget after their frazil
and the transport in, and the rest is the interior's round-off.  Frazil is split into four regions, each cell in
one: the tidally forced cells, the rest of the restoring strip (where the
interior restoring of temperature or salinity acts at any level), under
land ice and the fully wet interior.  Where the restoring target is at
or below the surface freezing point, as in Ocean4 and IceOcean1ra, most
frazil forms in the restoring strip.  A run that continues another from
its restart has no snapshot at its start, so its first month's volume
there comes from that restart.
Each day's frazil is the mean over the day of the global statistic
`frazilLayerThicknessTendencySum`, the whole ocean's frazil volume rate,
sampled each time the statistics are written (hourly in the MISOMIP runs),
since the daily means have `frazilLayerThicknessTendency` only in some
years.  Where they have it, the log gives how far the samples are from it,
and each month how far their sum is from the monthly mean.  Frazil's
freshwater flux is not used: it is only the frazil that forms under the
ice.  The load
needs the daily means of `landIcePressure`.  The
statistics are instantaneous and a segment writes none at its start, so
the volume there comes from the snapshot of layer thickness at the start of
the month, which gives the same volume.

## Performance

A `performance` step plots each E3SM run's performance over the segments
of the run, the jobs that each run one stretch of model time.  Only the
segments that start in the years analyzed are read, here and in the
`conservation` step's coupler budgets.  It reads
CIME's timing files in the case's `timing` directory, the coupler's logs
and, with memory profiling at level 3, the driver's memory profiles:

- `throughput.png`: simulated years per day over model time, for each
  segment from its timing summary and for each model day from the
  coupler's wall-clock stamps;
- `run_time_breakdown.png`: each segment's wall-clock seconds per model
  day, in parts: the ocean's time integration, its analysis members and the
  rest of the ocean; MALI's build of its finite-element grid, the rest of its
  velocity solve and the rest of MALI; and the coupler and driver;
- `cost.png`: each segment's cost in processor hours per simulated year,
  and the minutes it spends starting up, finishing and, from Slurm, waiting
  in the queue;
- `memory.png`: the memory of the coupler's root task over model time, each
  segment its own line, with the largest task memory Slurm records, and the
  memory of the task's node where the case profiles it.

`performance.csv` lists each segment's numbers.  Queue waits and Slurm's
memory are left out where `sacct` isn't available.  Set the task up again
as a run goes on to add its new segments.

## The health of a run

Each run gets a page beside its galleries, `<kind>_run_health`, with three
checks as tables:

- Fast cells: the days on which a cell's daily largest kinetic energy at
  its center, as the speed $\sqrt{2 \, \mathrm{KE}}$, is above
  `spike_speed`, 3 m/s by default, with the fastest cells.  It needs the
  daily maxima of kinetic energy.
- Salt above the source: the largest monthly salinity of each year above
  the largest the run starts with or restores to, the cells more than
  0.1 PSU above it, and the salt above it in PSU km³ near the grounding
  line (within `salt_near_distance`, 10 km, of a partly floating cell),
  under the rest of the ice shelf and beyond the ice front at
  `ice_front_x`, 640 km.
- Dry columns: at the start of each year and the end of the last, the
  columns with every layer at the minimum thickness of wetting and drying,
  and each one's deficit: the column its land-ice pressure calls for, at
  the namelist's `config_land_ice_rho_ocean`, less its actual column.

## Coupled experiments

In IceOcean1r and IceOcean1ra, where MALI evolves, a `model_exchange` step
compares the net mass flux out of the ice shelves that the ocean sends with
the melt + frazil MALI applies, each from its own model's output.  The ocean sends
its melt + frazil under the land ice, and only where MALI floats
more than `config_glc_ice_shelf_coupling_min_floating_fraction`.  Its
frazil is the mass it forms, from `frazilLayerThicknessTendency` and
`density`, in the monthly means.  The daily means have neither, so the
daily frazil is `frazilIceFreshwaterFlux`, and the daily plots carry the
frazil caption where a run overstates it.  MALI's
global statistics give the melt + frazil it applies in each time step.  MALI's
step over each glc coupling interval applies the coupler's average of what
the ocean sent over the same interval, so each month of the ocean's means
is compared with the same month in MALI.  Where the case writes the
ocean's daily means, days are compared too, and the step's log gives the
RMS difference with MALI 0, 1 and 2 intervals later, which confirms the
alignment.  Without
`landIceFreshwaterFluxNotSentToGlc` in the ocean's output, the flux sent
is estimated from the floating fraction MALI gives the ocean, and the plots
say so.  `model_exchange.csv` lists every period, and a period that
contains the initial start, or that MALI's steps do not yet cover, is
reported apart.

An `ice_sheet_comparison` step plots MALI's grounding line on the
centerline, volume above flotation and grounded area against standalone
MALI runs of the matching MISMIP+ experiment, Ice1r or Ice1ra, and the
range of the entries of
[Cornford et al. (2020)](https://doi.org/10.5194/tc-14-2283-2020), against
the coupled run's model year, with the other runs aligned at its start.  The volume above flotation and
grounded area come from each MALI run's global statistics.  MALI writes its
history only at the end of a step, and the MISMIP+ runs take steps of
several months, so a run with steps forced to end on each month gives the
grounding line over the first years.  The primary reference is such a run
with MALI built from the coupled run's source, and the coupled run less it
is the main difference shown.  Runs with another MALI version are drawn as
secondary lines:

```cfg
[misomip_analysis_mismip_plus]
cornford2020_dir = <work dir>/landice/mismip_plus/cornford2020
ice1r_coupled_mali_monthly_forward = <work dir of a run with the coupled run's MALI and monthly-forced steps>
ice1r_forward = <work dir>/landice/mismip_plus/1km/ice1r/forward
ice1r_monthly_forward = <work dir of a run with monthly-forced steps>
```

To build MALI from the coupled run's source, set up the MISMIP+ task with
`--build --branch <E3SM source of the coupled run>`.

## Comparing experiments and resolutions

Two more tasks compare runs named in the same config, one kind of run at a
time:

- `e3sm/analysis/<mesh_name>/misomip/experiments` overlays the time series
  of every experiment with runs on that mesh;
- `e3sm/analysis/misomip/resolutions/<experiment>` overlays the time series
  of the experiment at 4 and 2 km and draws its time-mean maps side by
  side, each on its own mesh.

They share the diagnostics steps of the experiment tasks, so setting them
up together computes each run's diagnostics once.

## Published results

For Ocean0–2, a `published` step compares the runs with the COM results of
[Yung et al. (2026)](https://doi.org/10.5194/tc-20-2053-2026).  A shared
step, `e3sm/analysis/misomip/yung2026/<experiment>`, downloads each model's
submission for the experiment from the Open Science Framework into the
ocean database, at setup, and reduces it.  Each model's files are licensed
CC-BY 4.0 and the step's `README` gives the paper's citation and each
model's registration.  For COCO's and NEMO-CNRS's Ocean0, which have
several runs, the file is the one tuned to the protocol's target melt rate.

The step plots the runs' time series over the ensemble's range, with
MPAS-Ocean's 2019 entry marked, the melt rate by draft, the streamfunctions'
strengths against the mean melt rate, and the runs' time-mean melt rate
beside the ensemble's mean.  The runs use E3SM's physics, not the protocol's
COM physics, and are labeled as such: the comparison places them among the
COM models rather than validating them.  The time means are over different
months: the runs' last months, as above, and each COM submission's last
months, the end of a 20-year Ocean1 or Ocean2 run.  Each plot names both.

## Output on the protocol's grid

Set `write_protocol_fields = True` to also write each run's monthly means
on the output grid of the MISOMIP protocol
([Asay-Davis et al. 2016](https://doi.org/10.5194/gmd-9-2471-2016),
Sect. 3.3), 2 km in $x$ and $y$ and 5 m in $z$.  A `protocol_map` step
makes a conservative map from the run's mesh to the grid, and a
`protocol_fields_<months>` step writes `<Experiment>_TYP_Polaris-<kind>.nc`
with the protocol's variables.  Fields under the ice are averaged over the
floating area in each grid cell and the others over its ocean area.  The
overturning streamfunction is computed across each of the grid's lines of
constant $x$, in the same way as above, and the sections take the nearest
cell to each point of the grid.  The tasks don't plot these files.

## Publishing

Each task's `publish` step copies its plots into a gallery under
`[misomip_analysis] output_path`, in a directory for the mesh and the
experiment.  Set `copy_netcdf = True` to publish the data of each plot as
well.
The `publish` step won't replace an `index.html` that Polaris didn't
publish, such as a hand-written page above several galleries; it stops
with an error instead.

Every page is titled with the run's name, such as Ocean3, and has the same
bar of links at its top and in its footer: Summary, Gallery, Run health,
Provenance and All runs, leaving out the page it is on and any page the
task doesn't make.  All runs links to a page above the task's gallery,
such as a hand-written page of every run, if you give it, relative to the
gallery's directory or as a full URL:

```cfg
[misomip_analysis]
all_runs_href = ../../../index.html
```

With an E3SM run, the Provenance page records:
the E3SM commit and libraries it was built with, the commands that created
and changed the case, the options set in its `user_nl_*` files and its
`SourceMods`, and copies of the namelists, streams files and Albany input
the models read in its latest job.  Each section says when its files were
copied.  A file in the case directory changed after the job that ran the
first month shown began says those months may have run with an earlier
version, and one changed after they ended says they did.  If the run directory keeps a copy of a file for every job
of the months shown, such as `mpaso_in.<job ID>`, the page gives each
job's.

### A summary page

A summary page, beside the galleries and first in the bar of links, shows
notes, tables and chosen plots with their captions.  It comes
from a captions file you write for the run, named in the section of the
run's mesh:

```cfg
[misomip_analysis_misomip-o2km-li1km]
ocean1_e3sm_case = /home/<user>/e3sm_cases/misomip/<case>
ocean1_summary = /home/<user>/misomip/captions_ocean1.txt
```

Each line of the captions file is one of these:

```text
NOTE|About this run|The ocean is MPAS-Ocean on a 2 km mesh ...
NOTE|-|A second paragraph under the same heading.
TABLE|Monthly means over each year|Year ; Melt (Gt/yr)
ROW|1 ; 3.1–12.8
ROW|5 ; 23.6–24.3
LINK|The run's provenance|../provenance/index.html
e3sm_total_melt_flux.png|Total melt flux|Monthly means ...
```

A `NOTE` starts a new heading unless its heading is `-`.  A table and its
rows go under the `NOTE` before them, with ` ; ` between cells.  A plot is
named as it is in the gallery's `plots` directory, and appears under its
own heading.  Links are relative to the summary page, which is in the
`summary` directory beside `plots`.  A plot name the task doesn't publish
is an error that lists the names it does.

The page starts with how the run was made, in bold, from the run itself:
MALI's mode (static, data mode or prognostic), the ocean's time integrator
and its resolution.  Then come the years it covers, such as "years 1–5".
Give the model year the E3SM run is to end with, and the page also says
whether the run is finished, as "years 1–20, finished" or "years 1–5 of
100, running":

```cfg
[misomip_analysis_misomip-o2km-li1km]
ocean1_e3sm_final_year = 20
```

