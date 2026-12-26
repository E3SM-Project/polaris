(ocean-baroclinic-channel)=

# baroclinic channel

## description

Baroclinic channel tasks implements variants of the Baroclinic Eddies test case
from [Ilicak et al. (2012)](https://doi.org/10.1016/j.ocemod.2011.10.003).

Polaris includes includes 5 baroclinic channel test cases.  All test cases have
at least 2 steps, `init`, which defines the mesh and initial conditions for the
model, and some variation on `forward` (given another name in many test cases
to distinguish multiple forward runs), which performs time integration of the
model.

The tasks use the split-explicit time stepper.  So that the two time steppers
can be run side by side, the `decomp`, `restart` and `threads` tests are also
available at 10 km under `ocean/planar/baroclinic_channel/split_explicit`,
identical to those under `ocean/planar/baroclinic_channel/10km`, and under
`ocean/planar/baroclinic_channel/rk4` with the RK4 time stepper, whose stages
and halo exchanges differ from those of the split-explicit stepper.  The
Omega-only `btr_halo` test is available at 10 km under
`ocean/planar/baroclinic_channel/split_explicit`.

## supported models

These tasks support both Omega and MPAS-Ocean, except for the  `btr_halo`
task that is only supported by Omega.

## mesh

The domain is zonally periodic with solid northern and southern boundaries.
The domain size is 160 km in the zonal dimension by 500 km in the meridional
dimension. These dimensions are set in the config file by `lx` and `ly`.
Variants of the test case are available at 1-km, 4-km and 10-km horizontal
resolution.

## vertical grid

By default, all tests have 20 vertical layers of 50-m uniform thickness. The
domain bottom is flat.

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = uniform

# Number of vertical levels
vert_levels = 20

# Depth of the bottom of the ocean
bottom_depth = 1000.0

# The type of vertical coordinate (e.g. z-level, z-star)
coord_type = z-star

# Whether to use "partial" or "full", or "None" to not alter the topography
partial_cell_type = None

# The minimum fraction of a layer for partial cells
min_pc_fraction = 0.1
```

## initial conditions

Salinity is constant throughout the domain (at 35 PSU).  The initial
temperature is cooler in the southern half of the domain than in the north,
with a gradient between the two halves that is sinusoidally perturbed in the
meridional direction.

First the temperature in the depth dimension is defined:
$$
T_0(z) = T_b + (T_s - T_b)(z - z_b)/z_b\\
y_{perturb}(x) = \Delta y_{perturb} \sin(6 \pi x/l_x)\\
$$
where $y_{perturb}$ corresponds to the config option `perturb_width`, $T_s$ to
`surface_temperature and `$T_b$ to `bottom_temperature`. The surface
temperature is warmer than at depth. $z_b$ is the bottom depth.

A fraction is defined to scale the horizontal temperature perturbations, which
are uniform with depth:
$$
f(y) = \begin{cases}
    1 &\text{ if } y < y_{mid} - y_{perturb}\\
    1 - (y - (y_{mid} - y{perturb}))/\Delta y_{perturb} &
    \text{ if } y \ge y_{mid} - y_{perturb}\\
    0 & \text{otherwise}
\end{cases}
$$
where $\Delta y_{perturb}$ corresponds to the perturbation width in the
y-dimension defined by `gradient_width_dist` or `gradient_width_fraction` *
`ly`. $y_{mid} = \frac{1}{2} l_y$.

The temperature field is constructed using this fraction of the
`temperature_difference`, $\Delta T$, and a fraction of $\Delta T_{crest}$,
hard-coded as 0.3, applied over a more limited x-extent.
$$
T_0(y) = \begin{cases}
    T_0(z) - \Delta T \: f(y) + \Delta T_{crest} \:
    (1-(y - (y_{mid} - y_{crest}(x))/\frac{1}{2} \Delta y_{perturb}) &
    \text{ if } y_{min}(x) \le y \le y_{max}(x);
    \frac{4}{6} l_x \le x \le \frac{5}{6} l_x \\
    T_0(z) - \Delta T \: f(y) & \text{otherwise}
\end{cases}
$$
where
$$
y_{crest}(x) = ~ & \frac{1}{2} \Delta y_{perturb}
               \sin\left[\pi (x - \frac{4}{6} l_x)/(\frac{1}{6} l_x)\right], \\
y_{min}(x) = ~ & y_{mid} - y_{crest}(x) - \frac{1}{2}\Delta y_{perturb}, \\
y_{max}(x) = ~ & y_{mid} - y_{crest}(x) + \frac{1}{2}\Delta y_{perturb}.
$$

```{image} images/baroclinic_channel.png
:align: center
:width: 500 px
```

The flow is initially stationary and the Coriolis parameter is uniform across
the domain and defined in the config file by `coriolis_parameter`.

## forcing

N/A

## time step and run duration

The time step is determined by the config options `dt_per_km` so that the time
step is proportional to the resolution. By default, a 10 km-resolution test
has a time step of 5 min. Run duration will be specified for each test case.
Run duration will be discussed for individual test cases.

## config options

All 5 test cases share the same set of config options:

```cfg
# config options for baroclinic channel testcases
[baroclinic_channel]

# Time integration scheme
time_integrator = split_explicit

# the size of the domain in km in the x and y directions
lx = 160.0
ly = 500.0

# time step per resolution (s/km), since dt is proportional to resolution
dt_per_km = 60.0

# barotropic time step per resolution (s/km), since btr_dt is proportional to
# resolution
btr_dt_per_km = 2.0

# Logical flag that determines if locations of features are defined by distance
# or fractions. False means fractions.
use_distances = False

# Viscosity values to test for rpe test case
viscosities = 1, 5, 10, 20, 200

# Temperature of the surface in the northern half of the domain.
surface_temperature = 13.1

# Temperature of the bottom in the northern half of the domain.
bottom_temperature = 10.1

# Difference in the temperature field between the northern and southern halves
# of the domain.
temperature_difference = 1.2

# Fraction of domain in Y direction the temperature gradient should be linear
# over. Used when use_distances = False.
gradient_width_frac = 0.08

# Width of the temperature gradient around the center sin wave. Default value
# is relative to a 500km domain in Y. Used when use_distances = True.
gradient_width_dist = 40e3

# Salinity of the water in the entire domain.
salinity = 35.0

# Coriolis parameter for entire domain.
coriolis_parameter = -1.2e-4
```

The default domain size (`lx` and `ly`) is designed to be consistent with the
literature, but can be modified by users to suit their needs.

The config options `dt_per_km` and `btr_dt_per_km` are used to determine a
time steps that is consistent with a given resolution.  Changing these config
options is likely to break the `restart`, since it assumes a time step of
5 minutes at 10 km, consistent with the default `dt_per_km`.  A user can
safely modify `dt_per_km` and `btr_dt_per_km` to control the time step for any
other baroclinic channel tests.

All units are mks, with temperature in degrees Celsius and salinity in PSU.

The `long_forward` test has the following additional options:

```cfg
[baroclinic_channel_long]

# Number of days to run the long_forward case
run_duration = 30.0

# Output interval
output_interval = 2 

# Units assocaited with output interval
output_interval_units = hours
```

The tasks under `ocean/planar/baroclinic_channel/rk4` also read these
overrides, which switch to RK4 and the shorter time step it needs:

```cfg
# Overrides for the baroclinic channel tasks that use the RK4 time stepper
[baroclinic_channel]

# Time integration scheme
time_integrator = RK4

# time step per resolution (s/km), shorter since RK4 is unsplit
dt_per_km = 5.0
```

## default

### description

`ocean/baroclinic_channel/10km/default` is the default version of the
baroclinic eddies test case.  It includes a `forward` step for a short
(15 min) test run and validation of prognostic variables for regression
testing, a `long_forward` step for a longer (30 day) integration, and a
`viz` step for visualizing the output.

### mesh

See {ref}`ocean-baroclinic-channel`. Currently, only 10-km horizontal
resolution is supported.

### vertical grid

See {ref}`ocean-baroclinic-channel`.

### initial conditions

See {ref}`ocean-baroclinic-channel`.

### forcing

See {ref}`ocean-baroclinic-channel`.

### time step and run duration

See {ref}`ocean-baroclinic-channel` for time step. The `forward` step run
duration is 3 time steps. The `long_forward` step runs for 30 days.

### config options

See {ref}`ocean-baroclinic-channel`.

### cores

The number of processors is hard-coded to be 4 for this case.

## decomp

### description

`ocean/planar/baroclinic_channel/10km/decomp` runs a short (3 time step)
integration of the model forward in time on 4 (`4proc` step) and then on 8
processors (`8proc` step) to make sure the resulting prognostic variables are
bit-for-bit identical between the two runs.
`ocean/planar/baroclinic_channel/split_explicit/10km/decomp` is the same test,
and `ocean/planar/baroclinic_channel/rk4/10km/decomp` repeats it with the RK4
time stepper.

### mesh

See {ref}`ocean-baroclinic-channel`. Currently, only 10-km horizontal
resolution is supported.

### vertical grid

See {ref}`ocean-baroclinic-channel`.

### initial conditions

See {ref}`ocean-baroclinic-channel`.

### forcing

See {ref}`ocean-baroclinic-channel`.

### time step and run duration

See {ref}`ocean-baroclinic-channel` for time step. The run duration is 3 time
steps.

### config options

See {ref}`ocean-baroclinic-channel`.

### cores

This test is run on 4 cores for the `4proc` step and 8 cores for the `8proc`
step.  When Omega runs on GPUs, the steps run on 1 and 2 GPUs instead.

## btr_halo

### description

`ocean/planar/baroclinic_channel/split_explicit/10km/btr_halo` runs a short
(3 time step) integration of Omega forward in time with the barotropic
decomposition's halo width (`BarotropicHaloWidth`) set to the 3D
decomposition's `HaloWidth` (`btr_halo1x` step), and then to 3 times
`HaloWidth` (`btr_halo3x` step), so that several barotropic subcycles run
between halo exchanges.  The 3D decomposition is the same in both runs.  The
test makes sure the resulting prognostic variables are bit-for-bit identical
between the two runs.  It is skipped for MPAS-Ocean, which has no separate
barotropic decomposition.

### mesh

See {ref}`ocean-baroclinic-channel`. Currently, only 10-km horizontal
resolution is supported.

### vertical grid

See {ref}`ocean-baroclinic-channel`.

### initial conditions

See {ref}`ocean-baroclinic-channel`.

### forcing

See {ref}`ocean-baroclinic-channel`.

### time step and run duration

See {ref}`ocean-baroclinic-channel` for time step. The run duration is 3 time
steps.

### config options

See {ref}`ocean-baroclinic-channel`.

### cores

Both model steps are run on 4 cores, or on 2 GPUs when Omega runs on GPUs.

## threads

### description

`ocean/planar/baroclinic_channel/10km/threads` runs a short (3 time step)
integration of the model forward in time on 1 thread per processor (`1thread`
step) and then on 2 threads (`2thread` step) to make sure the resulting
prognostic variables are bit-for-bit identical between the two runs.
`ocean/planar/baroclinic_channel/split_explicit/10km/threads` is the same test,
and `ocean/planar/baroclinic_channel/rk4/10km/threads` repeats it with the RK4
time stepper.  The task is skipped when Omega runs on GPUs, where OpenMP
threads are not used.

### mesh

See {ref}`ocean-baroclinic-channel`. Currently, only 10-km horizontal
resolution is supported.

### vertical grid

See {ref}`ocean-baroclinic-channel`.

### initial conditions

See {ref}`ocean-baroclinic-channel`.

### forcing

See {ref}`ocean-baroclinic-channel`.

### time step and run duration

See {ref}`ocean-baroclinic-channel` for time step. The run duration is 3 time
steps.

### config options

See {ref}`ocean-baroclinic-channel`.

### cores

The model steps are run on 4 cores. The `1thread` step is run on 1 thread
per processor and the `2thread` step is run on 2 threads per processor.

## restart

### description

`ocean/planar/baroclinic_channel/10km/restart` runs a short (2 time step)
integration of the model forward in time (`full_run` step), saving a restart
file after every time step.  Then, a second run (`restart_run` step) is
performed from the restart file one time step into the simulation and
prognostic variables are compared between the "full" and "restart" runs at
the end of the second time step to make sure they are bit-for-bit identical.
`ocean/planar/baroclinic_channel/split_explicit/10km/restart` is the same test,
and `ocean/planar/baroclinic_channel/rk4/10km/restart` repeats it with the RK4
time stepper.

### mesh

See {ref}`ocean-baroclinic-channel`. Currently, only 10-km horizontal
resolution is supported.

### vertical grid

See {ref}`ocean-baroclinic-channel`.

### initial conditions

See {ref}`ocean-baroclinic-channel`.

### forcing

See {ref}`ocean-baroclinic-channel`.

### time step and run duration

See {ref}`ocean-baroclinic-channel` for time step. The full run is two time
steps and the restart run is one time step long.

### config options

See {ref}`ocean-baroclinic-channel`.

### cores

The number of processors is hard-coded to be 4 for this case.

## rpe

`ocean/baroclinic_channel/1km/rpe`,
`ocean/baroclinic_channel/4km/rpe`, and
`ocean/baroclinic_channel/10km/rpe` perform longer (20 day) integration
of the model forward in time at 5 different values of the viscosity (with steps
named `rpe_1_nu_1`, `rpe_2_nu_5`, etc.) at any of the 3 supported
horizontal resolutions (1, 4 and 10 km).  Results of these tests have been used
to show that MPAS-Ocean has lower spurious dissipation of reference potential
energy (RPE) than POP, MOM and MITgcm models
([Petersen et al. 2015](https://doi.org/10.1016/j.ocemod.2014.12.004)).

### mesh

See {ref}`ocean-baroclinic-channel`.

### vertical grid

See {ref}`ocean-baroclinic-channel`.

### initial conditions

See {ref}`ocean-baroclinic-channel`.

### forcing

See {ref}`ocean-baroclinic-channel`.

### time step and run duration

See {ref}`ocean-baroclinic-channel` for time step. Each run lasts 20 days.

### config options

See {ref}`ocean-baroclinic-channel`. The config option that is specific to
this case is:

```
# Viscosity values to test for rpe test case
viscosities = 1, 5, 10, 20, 200
```

### cores

The number of cores is dynamically computed based on the number of cells. See
{ref}`dev-ocean-model`.
