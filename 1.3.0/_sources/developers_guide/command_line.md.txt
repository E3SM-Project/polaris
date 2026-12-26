(dev-command-line)=

# Command-line interface

The command-line interface for polaris acts essentially like 5 independent
scripts: `polaris list`, `polaris setup`, `polaris suite`, `polaris serial`
and `polaris parallel`.  These are the primary user interface to the package,
as described below.

When the `polaris` package is installed into your deployment environment, you can
run these commands as above.  If you are developing polaris from a local
branch off of <https://github.com/E3SM-Project/polaris>, you will need to create a
development environment appropriate for development (see {ref}`dev-conda-env`).
If you do, polaris will be installed in the environment in "development"
mode, meaning you can make changes to the branch and they will be reflected
when you call the `polaris` command-line tool.

(dev-polaris-list)=

## polaris list

The `polaris list` command is used to list tasks, suites, and
supported machines.  The command-line options are:

```none
$ polaris list --help
usage: polaris list [-h] [-t TASK] [-n NUMBER] [--machines] [--suites] [-v]
```

By default, all tasks are listed:

```none
$ polaris list
Tasks:
   0: ocean/planar/baroclinic_channel/10km/default
   1: ocean/planar/baroclinic_channel/10km/decomp
...
```

The number of each task is displayed, followed by the relative path that
will be used for the task in the work directory.

The `-h` or `--help` options will display the help message describing the
command-line options.

The `-t` or `--task_expr` flag can be used to supply a substring or regular
expression that can be used to list a subset of the tasks.  Think of this as
as search expression within the default list of task relative paths.

The flags `-n` or `--number` are used to list the name (relative path) of
a single task with the given number.

Instead of listing tasks, you can list all the supported machines that can
be passed to the `polaris setup` and `polaris suite` by using the
`--machines` flag.

Similarly, you can list all the available suites for all
{ref}`dev-components` by using the `--suites` flag.  The result are the flags
that would be passed  to `polaris suite` as part of setting up this suite.

The `-v` or `--verbose` flag lists more detail about each task,
including its path, short name, component, subdirectory and the names of
its steps:

```none
$ polaris list -n 0 -v
path:          ocean/planar/baroclinic_channel/10km/default
name:          default
component:     ocean
subdir:        planar/baroclinic_channel/10km/default
steps:
 - init:    ocean/planar/baroclinic_channel/10km/init
 - forward: ocean/planar/baroclinic_channel/10km/default/forward
 - viz:     ocean/planar/baroclinic_channel/10km/default/viz
```

See {ref}`dev-list` for more about the underlying framework.

(dev-polaris-setup)=

## polaris setup

The `polaris setup` command is used to set up one or more tasks.

:::{note}
You must have a built executable for the standalone component you want to run
unless you provide the new build flags below. With `--build`, Polaris can
build MPAS-Ocean or Omega automatically during `polaris setup`.
:::

The command-line options are:

```none
$ polaris setup --help
usage: polaris setup [-h] [-t PATH [PATH ...]] [-n NUM [NUM ...]] [-f FILE]
                     [-m MACH] -w PATH [-b PATH] [-p PATH]
                     [--suite_name SUITE] [--cached STEP [STEP ...]]
                     [--free_running STEP [STEP ...]] [--copy_executable]
                     [--clean_tasks] [--model MODEL] [--build]
                     [--branch BRANCH] [--clean_build] [--quiet_build]
                     [--cmake_flags CMAKE_FLAGS] [--debug]
                     [--ocean_model OCEAN_MODEL] [--ocean_path PATH]
                     [--ocean_branch PATH] [--seaice_model SEAICE_MODEL]
                     [--seaice_path PATH] [--seaice_branch PATH] [--serial |
                     -P]

```

The `-h` or `--help` options will display the help message describing the
command-line options.

The tasks to set up can be specified either by relative path or by number.
The `-t` or `--tasks` flag is used to pass the relative path of the task
within the resulting work directory.  The is the path given by
{ref}`dev-polaris-list`.  You can specify several tasks at once, separated by
spaces, this way.

Alternatively, you can supply the task numbers of any number of tasks to
the `-n` or `--task_number` flag.  Multiple test numbers are separated by
spaces.  These are the test numbers given by {ref}`dev-polaris-list`.

`polaris setup` requires a few basic pieces of information to be able to set
up a task.  These include places to download and cache some data files
used in the tasks and the location where the MPAS model has been or will be
built.  There are a few ways to supply these.  The `-m` or `--machine`
option is used to tell `polaris setup` which supported machine you're running
on (leave this off if you're working on an "unknown" machine).  See
{ref}`dev-polaris-list` above for how to list the supported machines.

You can supply the directory where the MPAS component is or will be built with
the `-p` or `--component_path` flag.  This can be a relative or absolute path.
The default for the `landice` component is
`e3sm_submodules/MALI-Dev/components/mpas-albany-landice`.
For the `ocean` component, the default value of `component_path` comes from the
ocean configuration file; by default, MPAS-Ocean uses the `mpas_ocean_build`
subdirectory and Omega the `omega_build` subdirectory of the base work
directory supplied with `-w`.  If
you use MPAS-Ocean or Omega in a different location, supply that directory
explicitly with `-p` or via a config file.

`-p`, `--model` and `--branch` apply to the component that owns the tasks you
are setting up.  A task may also include shared steps from another component,
and that component may have a model of its own to find or build.  Each
component with a model has its own flags for this:

```bash
polaris setup -t e3sm/init/<mesh>/component_inputs/tasks/mpas-ocean/all \
  -m $MACHINE -w $WORKDIR --ocean_path $OCEAN_BUILD
```

The available flags are `--<component>_model`, `--<component>_path` and
`--<component>_branch` (`--ocean_model`, `--seaice_path` and so on); a `/` in
a component name becomes `_`.  If the component that owns the tasks has no
model of its own, as `e3sm/init` does not, `-p`, `--model` and `--branch` have
nothing to apply to and polaris raises an error naming the flags to use
instead.

When `-p` is provided for the `ocean` component, Polaris first checks whether
the component executable and required files are already present in that
directory.  If found, they are used as-is and no build is performed.  If the
component is not found there, Polaris builds automatically at that location.
Use `--build` only when you want to force a rebuild of an already-built
component (for example, after updating source code).

You can also supply a config file with config options pointing to the
directories for cached data files, the location of the MPAS component, and much
more (see {ref}`config-files` and {ref}`dev-polaris-setup`).  Point to your config
file using the `-f` or `--config_file` flag.

The `-w` or `--work_dir` flags point to a relative or absolute path that
is the base path where the task(s) should be set up.  It is required that
you supply a work directory, and we recommend not using the polaris repo itself
but instead use a temp or scratch directory to avoid confusing the polaris code
with tasks setups and output within the branch.

To compare tasks with a previous run of the same tasks, use the
`-b` or `--baseline_dir` flag to point to the work directory of the
previous run.  Many tasks validate variables to make sure they are
identical between runs, compare timers to see how much performance has changed,
or both.  See {ref}`dev-validation`.

The tasks will be included in a "custom" suite in the order they are
named or numbered.  You can give this suite a name with `--suite_name` or
leave it with the default name `custom`.  You can run this suite with
`polaris serial [suite_name]` as with the predefined suites (see
{ref}`dev-polaris-suite`).

Tasks within the custom suite are run in the order they are supplied to
`polaris setup`, so keep this in mind when providing the list.  Any test
cases that depend on the output of other tasks must run after their
dependencies.

You can uses `--cached` to specify steps of a test case to download from
pre-generated files if they are available (see {ref}`dev-polaris-cache`.)
This overrides a task that would otherwise run those steps free (see
{ref}`dev-step-default-cached`).

You can use `--free_running` to force specific steps of a task to run free
(not cached), overriding any `default_cached = True` setting on those steps
(see {ref}`dev-step-default-cached`). Like `--cached`, `--free_running`
accepts a list of step names or the special value `_all` to force every step
free-running. A step may not appear in both `--cached` and `--free_running`.
Both flags require exactly one task to be specified.

If you specify `--copy_executable`, the model executable will be copied to the
work directory rather than just symlinked.  This is useful if wish to run
the tasks again later but anticipate that you may have removed (or replaced)
the model code.

Finally, if you specify `--clean_tasks`, the work directories for all of the
tasks and steps will be deleted before setting them up again. This is useful if
you want to do a fresh run, since polaris will not rerun steps that have
already been run. This flag does not remove the build directory before
rebuilding the model.  Use `--clean_build` for this purpose.

See {ref}`dev-setup` for more about the underlying framework.

### Automatic component builds (MPAS-Ocean and Omega)

For the `ocean` component, Polaris automatically checks for an existing build
at `-p`/`--component_path` and builds the component if it is not already present.
The following flags give additional control over this behavior:

- `--build`: Force a build during setup, even when the component executable is
   already present at `-p`/`--component_path`.  Without this flag, Polaris checks
   whether the component is already built at the path; if found, setup proceeds
   without rebuilding.  Use `--build` when you want to rebuild after updating
   source code.
- `--branch <path>`: Path to the development branch to build (E3SM-Project for
   MPAS-Ocean or Omega repo for Omega). Defaults to the corresponding submodule
   inside your Polaris branch (e.g., `e3sm_submodules/E3SM-Project` or
   `e3sm_submodules/Omega`). Submodules required by the component are checked
   out automatically.
- `--clean_build`: Start from a clean build directory (removes prior CMake/
   configure state, implying `--build`). Without this flag, an incremental build
   is performed to save time when appropriate.
- `--quiet_build`: Write build output to a log file in the base work directory
   but not to stdout/stderr. By default, output is written to both. This
   flag implies `--build`.
- `--cmake_flags <string>`: Extra build flags. For MPAS-Ocean, this string is
   passed through to `make` (e.g., `-j 8` for parallel builds, or additional
   variable assignments); for Omega, it is passed through to CMake as additional
   `-D` definitions.
- `--debug`: Build in debug mode (Omega sets `CMAKE_BUILD_TYPE=Debug`; MPAS-
   Ocean adds `DEBUG=true` to make flags).

Defaults and paths:

- Build output directory (`-p`/`--component_path`) defaults to the
  `mpas_ocean_build` or `omega_build` subdirectory of the base work directory
  you pass with `-w`.  It is named after the model so that two models in the
  same work directory do not build over one another.
- Generated build scripts are saved to:
   - Omega: `./build_omega/build_omega_<machine>_<compiler>.sh`
   - MPAS-Ocean: `./build_mpas_ocean/build_mpas_ocean_<machine>_<compiler>_<mpi>.sh`

MPAS-Ocean specifics:

- Files required by Polaris (defaults, inputs needed by setup) are copied into
   the build directory, so you can reuse the same MPAS-Ocean source tree to
   produce multiple builds with different machines, compilers, and/or MPI
   libraries.

### Physical constants version compatibility check

For ocean components (`mpas-ocean` and `omega`), `polaris setup` and
`polaris suite` check that Polaris' packaged
[Physical Constants Dictionary (PCD)](https://github.com/E3SM-Project/PhysicalConstantsDictionary)
version
(`polaris/constants/pcd.yaml`) matches the `share/pcd.yaml` version of the
branch the model is built from: the `--branch` being built, or else the branch
that the existing build in the component path was made from.

- If the versions differ, setup stops with an error.
- If `share/pcd.yaml` is not found in the branch, or Polaris cannot tell which
   branch an existing build was made from, Polaris warns and skips the check.

When working with a branch that has a newer PCD version, update
`polaris/constants/pcd.yaml` to the matching version in Polaris. In general,
avoid downgrading PCD in Polaris, except possibly for short-term testing.

See {ref}`dev-build` for details on the build helpers and script generation.

(dev-polaris-suite)=

## polaris suite

The `polaris suite` command is used to set up a suite. The command-line
options are:

```none
$ polaris suite --help
usage: polaris suite [-h] -c COMPONENT -t SUITE [-f FILE] [-m MACH] [-b PATH]
                     -w PATH [-p PATH] [--copy_executable] [--clean_tasks]
                     [--model MODEL] [--build] [--branch BRANCH]
                     [--clean_build] [--quiet_build]
                     [--cmake_flags CMAKE_FLAGS] [--debug]
                     [--ocean_model OCEAN_MODEL] [--ocean_path PATH]
                     [--ocean_branch PATH] [--seaice_model SEAICE_MODEL]
                     [--seaice_path PATH] [--seaice_branch PATH] [--serial |
                     -P]
```

The `-h` or `--help` options will display the help message describing the
command-line options.

The required argument are `-c` or `--component`, one of the {ref}`dev-components`,
where the suite and its tasks reside; and `-t` or `--task_suite`,
the name of the suite.  These are the options listed when you run
`polaris list --suites`. As with {ref}`dev-polaris-setup`, you must supply a
work directory with `-w` or `--work_dir`.

As in {ref}`dev-polaris-setup`, you can supply one or more of: a supported
machine with `-m` or `--machine`; a path where the MPAS model is or will be
built via `-p` or `--component_path`; and a config file containing config
options to override the defaults with `-f` or `--config_file`.  As with
{ref}`dev-polaris-setup`, you may optionally supply a baseline directory for
comparison with `-b` or `--baseline_dir`.  If supplied, each task in the
suite that includes {ref}`dev-validation` will be validated against the
previous run in the baseline.  The same auto-build behavior described in
{ref}`dev-polaris-setup` applies: if the component is not found at
`-p`/`--component_path`, Polaris builds it automatically.

The flags `--copy_executable` and `--clean_tasks` are the same as in
{ref}`dev-polaris-setup`.

See {ref}`dev-suite` for more about the underlying framework.

### Automatic component builds in suites

`polaris suite` applies the same auto-build logic and accepts the same build
flags as `polaris setup`. The component is built automatically if not already
present, and `--build` forces a rebuild even when already present:

- `--build`, `--branch`, `--clean_build`, `--quiet_build`, `--cmake_flags`,
  `--debug`

Defaults for the build output directory and generated script locations are the
same as listed above for `polaris setup`.

(dev-polaris-run)=

(dev-polaris-serial)=

## polaris serial

The `polaris serial` command is used to run (in sequence, as opposed to in task
parallel) a suite, task or step  that has been set up in the current
directory:

```none
$ polaris serial --help
usage: polaris serial [-h] [--steps STEPS [STEPS ...]]
                      [--skip_steps SKIP_STEPS [SKIP_STEPS ...]] [-q]
                      [--step_is_subprocess]
                      [suite]
```

Whereas other `polaris` commands are typically run in the local clone of the
polaris repo, `polaris serial` needs to be run in the appropriate work
directory. If you are running a suite, you may need to provide the name
of the suite if more than one suite has been set up in the same work
directory.  You can provide either just the suite name or
`<suite_name>.pickle` (the latter is convenient for tab completion).  If you
are in the work directory for a task or step, you do not need to provide
any arguments.

If you want to explicitly select which steps in a task you want to run,
you have two options.  You can either edit the `steps_to_run` config options
in the config file:

```cfg
[task]
steps_to_run = init full_run restart_run
```

Or you can use `--steps` to supply a list of steps to run, or `--skip_steps`
to supply a list of steps you do not want to run (from the defaults given in
the config file).  For example,

```none
polaris serial --steps init full_run
```

or

```none
polaris serial --skip_steps restart_run
```

Would both accomplish the same thing in this example -- skipping the
`restart_run` step of the task.

:::{note}
If changes are made to `steps_to_run` in the config file and `--steps`
is provided on the command line, the command-line flags take precedence
over the config option.
:::

To see which steps are are available in a given task, you need to run
{ref}`dev-polaris-list` with the `-v` or `--verbose` flag.

The `--step_is_subprocess` flag is for internal use by the framework so you
shouldn't need to use that flag.

See {ref}`dev-run` for more about the underlying framework.

(dev-polaris-parallel)=

## polaris parallel

The `polaris parallel` command runs the steps of a suite or task at the same
time, rather than one after another as {ref}`dev-polaris-serial` does:

```none
$ polaris parallel --help
usage: polaris parallel [-h] [-q] [suite]
```

Like `polaris serial`, it is run in a work directory rather than in a clone
of the polaris repo, and takes the name of a suite when more than one has
been set up in the same place.  With no argument it looks for a `task.pickle`
in the current directory.

It must be run inside a job allocation.  Everything it does depends on
knowing how many nodes and cores it has, and a login node has neither the
resources nor the launcher to place work on them.

### What it does differently

It works out what may run at the same time from what each step **declares**:
the dependencies a step names directly, and the files one step produces that
another consumes.  The order steps happen to be listed in contributes nothing
except as a tie-break.  A suite that relies on listed order without declaring
a real dependency is reported as an unrunnable graph before anything starts,
rather than failing forty minutes in.

Each step still runs in its own process, so a step may change the working
directory or set library defaults exactly as it does today.  The scheduler
forks a child for each step rather than starting a new `polaris serial`,
which is what makes starting one cost almost nothing.

A run that is interrupted, with Ctrl-C or with the SIGTERM Slurm sends when
a job is cancelled or runs out of time, stops the steps it started before
it exits.

Every step is confined to the part of the allocation it was given.  An MPI
step's placement reaches its launcher; a step that is not launched is bound
to its cores by the child itself, which can only be done on the node the
scheduler is running on -- so such steps are given cores there, and Python
concurrency is bounded by one node's worth of cores.

A step starts once its width, the geometric mean of its target and its
minimum, is free, and it is given everything free up to its target.  On an
idle allocation a step grows to its target; on a busy one it starts at its
width rather than waiting for its target.  How many tasks a step runs on
therefore depends on what else is running, which model steps are tested to
tolerate: their results are bit-for-bit identical across task counts.

A step whose results depend on its task count, such as one that makes a
mapping file, sets `fixed_task_count`.  Its width is then its target, sized
against the whole allocation before anything starts, so it waits until that
many cores are free.  It runs on the same task count as `polaris serial`
gives it in the same allocation.

### Choosing a serial or concurrent job script

`polaris setup` and `polaris suite` write a `polaris parallel` job script by
default.  To have one write a `polaris serial` script instead, pass
`--serial`:

```none
polaris suite -c ocean -t omega_pr --serial -w <work dir>
```

The flag sets the `[job] concurrent_steps` config option, so the same thing
can be asked for in a config file passed with `-f`, and either way the choice
is recorded in the config the run was set up with:

```cfg
[job]
concurrent_steps = False
```

`--parallel`, or `-P`, asks for the concurrent path explicitly, overriding a
config file that sets the option to `False`.  A single step's job script is
unaffected, having nothing to run at the same time.

### How many nodes a concurrent job asks for

A serial job script asks for the geometric mean of what the widest step wants
and what that step can be squeezed to.  That is the right question when steps
take turns: nothing else is running, so no more of the machine can be used
than the widest step can use.

A concurrent job script gives each step a width, the geometric mean of its
own target and minimum, and asks for the geometric mean of two extremes:

```none
serial:      sqrt(widest target x widest minimum)
concurrent:  sqrt(widest step width x widest concurrent width)
```

The widest step width is what a suite would need if its steps took turns.
The widest concurrent width is the largest total width of steps that could
all be running at once: two steps count together only if neither depends,
directly or through others, on the other.  For a single step both are that
step's own width, so a one-step job is sized as it would be serially.

The allocation grows with a suite, but as the square root of how much of it
can run at once, and steps that have to wait for one another add nothing.
Measured on Chrysalis, a concurrent suite's wall time falls as the inverse
square root of the nodes it is given, so a suite that doubles what it can
run at once gets about 1.4 times the nodes and takes about 1.7 times as long,
where a fixed allocation would take twice as long.

On a machine whose nodes are counted by GPUs, the same rule is applied in
GPUs to the steps that use them and in cores to all steps, and the job asks
for whichever needs more nodes.

Memory is counted the same way, from the steps that declared it, each at its
width, and the job asks for whichever of its cores and its memory needs more
nodes.  A step that declared no memory is budgeted its cores' share of a
node, which the cores already size the job for, so only a step that said it
needs more than that can make a job bigger.  A job whose steps take turns is
not sized by memory: `polaris serial` launches a step on as few nodes as its
tasks need, so a node added for its memory would go unused.

### Reading a run afterwards

Steps no longer take turns, so their output cannot share a stream.  Each
step's log goes to `case_outputs/<step path>.log`, and the scheduler writes
`<suite>_events.jsonl` beside it recording what started when, what each step
held, what it was waiting for and how it ended.  That file is what to read
when a run was slower than expected, because the interesting question -- why
was nothing running at this moment -- cannot be answered from a step's own
log.

The run also writes the `<suite>_results.json` and `<suite>_output_for_pr.md`
that `polaris serial` writes (see {ref}`suites-results`).  A task's result is
filled in when its last step finishes.

See {ref}`dev-run` for more about the underlying framework.

(dev-polaris-cache)=

## polaris cache

Polaris supports caching outputs from any step in a special database
called `polaris_cache` (see {ref}`dev-step-input-download`). Files in this
database have a directory structure similar to the work directory (but without
the component subdirectory, which is redundant). The files include a date stamp
so that new revisions can be added without removing older ones (supported by
older polaris versions).  See {ref}`dev-step-cached-output` for more details.

The command `polaris cache` is used to update the file `cached_files.json`
within a component.  This command is only available on Chrysalis,
since developers can only copy files from a Polaris work directory onto the
LCRC server from Chrysalis.
```none
$ polaris cache --help
usage: polaris cache [-h] [-i STEP [STEP ...]] [-d DATE] [-r]
```

Developers run `polaris cache` from the base work directory, giving the
relative paths of the step whose outputs should be cached:

```bash
polaris cache -i ocean/spherical/*/base_mesh/* \
    ocean/spherical/*/cosine_bell/init/*
```

This will:

1. copy the output files from the steps directories into the appropriate
   `polaris_cache` location on the LCRC server and
2. add these files to a local `ocean_cached_files.json` that can then be
   copied to `polaris/ocean` as part of a PR to add a cached version of a
   step.

The resulting `ocean_cached_files.json` will look something like:

```json
{
    "ocean/spherical/icos/base_mesh/120km/mesh.msh": "spherical/icos/base_mesh/120km/mesh.230914.msh",
    "ocean/spherical/icos/base_mesh/120km/base_mesh.nc": "spherical/icos/base_mesh/120km/base_mesh.230914.nc",
    "ocean/spherical/icos/base_mesh/120km/cellWidthVsLatLon.nc": "spherical/icos/base_mesh/120km/cellWidthVsLatLon.230914.nc",
    "ocean/spherical/icos/base_mesh/120km/graph.info": "spherical/icos/base_mesh/120km/graph.230914.info",
    "ocean/spherical/icos/base_mesh/240km/mesh.msh": "spherical/icos/base_mesh/240km/mesh.230914.msh",
    "ocean/spherical/icos/base_mesh/240km/base_mesh.nc": "spherical/icos/base_mesh/240km/base_mesh.230914.nc",
    "ocean/spherical/icos/base_mesh/240km/cellWidthVsLatLon.nc": "spherical/icos/base_mesh/240km/cellWidthVsLatLon.230914.nc",
    "ocean/spherical/icos/base_mesh/240km/graph.info": "spherical/icos/base_mesh/240km/graph.230914.info",
    "ocean/spherical/qu/cosine_bell/init/210km/initial_state.nc": "spherical/qu/cosine_bell/init/210km/initial_state.230914.nc",
    "ocean/spherical/qu/cosine_bell/init/240km/initial_state.nc": "spherical/qu/cosine_bell/init/240km/initial_state.230914.nc",
    "ocean/spherical/qu/cosine_bell/init/60km/initial_state.nc": "spherical/qu/cosine_bell/init/60km/initial_state.230914.nc",
    "ocean/spherical/qu/cosine_bell/init/90km/initial_state.nc": "spherical/qu/cosine_bell/init/90km/initial_state.230914.nc"
}
```

An optional flag `--date_string` lets the developer set the date string to
a date they choose.  The default is today's date.

The flag `--dry_run` can be used to sanity check the resulting `json` file
and the list of files printed to stdout without actually copying the files to
the LCRC server.

See {ref}`dev-cache` for more about the underlying framework.


(dev-mpas-to-yaml)=

## mpas_to_yaml

For convenience of translating from compass to polaris, we have added an
`mpas_to_yaml` tool that can be used to convert a namelist and/or streams file
into a yaml file.  You need to point to a namelist template (e.g.
`namelist.ocean.forward` from the directory where you have built MPAS-Ocean)
because the compass namelist files don't include the namelist sections,
required by the yaml format.  Note that, for the `ocean` component, the `model`
is a keyword that will be added at the top of the yaml file but is ignored when
the yaml file gets parsed, so its value doesn't matter.  We recommend using
`omega` since the yaml file is in Omega's format, but it will also be usable
when the task is configured for MPAS-Ocean.
