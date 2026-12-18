(ocean-vertical)=

# Vertical coordinate

The vertical coordinate used in most ocean tasks is determined by
config options in the `vertical_grid` section of the config file:

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = 100layerE3SMv1

# Number of vertical levels
vert_levels = 100

# Depth of the bottom of the ocean
bottom_depth = 2500.0

# The minimum layer thickness
min_layer_thickness = 3.0

# The maximum layer thickness
max_layer_thickness = 500.0

# The characteristic number of levels over which the index_tanh_dz
# transition between the min and max occurs
transition_levels = 28

# The type of vertical coordinate (e.g. z-level, z-star)
coord_type = z-star

# Whether to use "partial" or "full", or "None" to not alter the topography
partial_cell_type = full

# The minimum fraction of a layer for partial cells
min_pc_fraction = 0.1

# The minimum number of vertical levels for z-star coordinate
min_vert_levels = 1

# Minimum thickness of each layer for z-star coordinate
min_layer_thickness = 0
```

The vertical coordinate is typically defined based on a 1D reference grid.
Possible 1D grid types are: `uniform`, `tanh_dz`, `index_tanh_dz`,
`60layerPHC`, `80layerE3SMv1`, and `100layerE3SMv1`.

The meaning of the config options `vert_levels`, `bottom_depth`,
`min_layer_thickness`, `max_layer_thickness`, and `transition_levels` depends
grid type and is described below.

The options `coord_type`, `partial_cell_type` and `min_pc_fraction`
relate to {ref}`ocean-vert-3d`, described below.

## 1D Grid type

### uniform

Uniform vertical grids have vertical layers all of the same thickness. The
layer thickness is simply `bottom_depth` (the positive depth of the bottom
interface of the deepest layer) divided by the number of layers
(`vert_levels`).  In this example, the vertical grid would have 10 vertical
layers, each 100 m thick.

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = uniform

# Number of vertical levels
vert_levels = 10

# Depth of the bottom of the ocean
bottom_depth = 1000.0
```

### tanh_dz

This vertical coordinate is a variant on
[Stewart et al. (2017)](https://doi.org/10.1016/j.ocemod.2017.03.012).  Layer
thickness is defined by:

$$
\Delta z\left(z\right) = (\Delta z_2 - \Delta z_1)
           \mathrm{tanh}\left(\frac{-\pi z}{\Delta}\right) + \Delta z_1,
$$

where $\Delta z_1$ is the value of the layer thickness
$\Delta z$ at $z = 0$ and $\Delta z_2$ is the same as
$z \rightarrow \infty$.  Interface locations `z_k` are defined by:

$$
z_0 = 0, \\
z_{k+1} = z_k - \Delta z\left(z_k\right).
$$

We use a root finder to solve for $\Delta$, such that
$z_{n_z+1} = -H_\mathrm{bot}$, where $n_z$ is `nVertLevels`, the
number of vertical levels (one less than the number of layer interfaces) and
$H_\mathrm{bot}$ is `bottom_depth`, the depth of the seafloor.

The following config options are all required.  This is an example of a
64-layer vertical grid that has been explored in E3SM v2:

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = tanh_dz

# Number of vertical levels
vert_levels = 64

# Depth of the bottom of the ocean
bottom_depth = 6000.0

# The minimum layer thickness
min_layer_thickness = 2.0

# The maximum layer thickness
max_layer_thickness = 210.0
```

### index_tanh_dz

This is similar to `tanh_dz` but the hyperbolic tangent function is defined
in layer index space rather than physical depth. Layer thickness is defined by:

$$
\Delta z\left(k\right) = (\Delta z_2 - \Delta z_1)
           \mathrm{tanh}\left[\frac{\pi \left(k - k_0\right)}{\Delta}\right]+ \Delta z_1,
$$

where $\Delta z_1$ (`min_layer_thickness`) is the value of the layer
thickness $\Delta z$ at $z = 0$ and $\Delta z_2$
(`max_layer_thickness`) is the same as $z \rightarrow \infty$.  The
vertical layer index is $k$, $\Delta$ (`transition_levels`) is the number of
vertical levels over which the `tanh` transitions from the finer to the
coarser resolution, and $k_0$ is the origin in vertical index space of the
transition. Interface locations $z_k$ are defined by:

$$
z_0 = 0, \\
z_{k+1} = z_k - \Delta z\left(k\right).
$$

We use a root finder to solve for $k_0$, such that
$z_{n_z+1} = -H_\mathrm{bot}$, where $n_z$ is `vert_levels`, the
number of vertical levels (one less than the number of layer interfaces) and
$H_\mathrm{bot}$ is `bottom_depth`, the depth of the seafloor.

The following config options are all required.  This is an example of a
64-layer vertical grid that has been explored in E3SM v3:

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = index_tanh_dz

# Number of vertical levels
vert_levels = 64

# Depth of the bottom of the ocean
bottom_depth = 5500.0

# The minimum layer thickness
min_layer_thickness = 10.0

# The maximum layer thickness
max_layer_thickness = 250.0

# The characteristic number of levels over which the index_tanh_dz
# transition between the min and max occurs
transition_levels = 28
```

### 60layerPHC

This is the vertical grid used by the Polar science center Hydrographic Climatology
([PHC](http://psc.apl.washington.edu/nonwp_projects/PHC/Climatology.html)).
Layer thicknesses vary over 60 layers from 10 m at the surface to 250 m at the
seafloor, which is at 5500 m depth.  To get the default grid, use:

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = 60layerPHC
```

If the `bottom_depth` option is also defined, the depths will be renormalized
so that bottom of the deepest layer is at `z = -bottom_depth`

### 80layerE3SMv1

This is the vertical grid was used in some E3SM v1 and v2 meshes, such as the
ARRM10to60 mesh. Layer thicknesses vary over 80 layers from 2 m at the surface
to 146 m at the seafloor, which is at 5550 m depth.  To get the default grid,
use:
```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = 80layerE3SMv1
```
If the `bottom_depth` option is also defined, the depths will be renormalized
so that bottom of the deepest layer is at `z = -bottom_depth`.

### 100layerE3SMv1

This is the vertical grid was used in some E3SM v1 experiments. Layer
thicknesses vary over 100 layers from 1.51 m at the surface to 221 m at the
seafloor, which is at 6000 m depth.  To get the default grid, use:

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = 100layerE3SMv1
```

If the `bottom_depth` option is also defined, the depths will be renormalized
so that bottom of the deepest layer is at `z = -bottom_depth`.  This is
the default approach in several ocean tasks such as {ref}`ocean-overflow`:

```cfg
# Options related to the vertical grid
[vertical_grid]

# the type of vertical grid
grid_type = 100layerE3SMv1

# Depth of the bottom of the ocean
bottom_depth = 2500.0
```

In this case, the thickness of the 100 layers vary between ~0.63 m and 92.1 m,
with the sea floor at 2500 m.

(ocean-vert-3d)=

## 3D vertical coordinates

Currently, `z-star`, `z-level`, `sigma`, and `p-star` vertical coordinates
are supported (`coord_type`).  The `z-star`, `z-level`, and `p-star` types
support 3 options for
`partial_cell_type`: `full` meaning the topography (bottom depth and
sea-surface height) are expanded so that all layers have their full thickness;
`partial` meaning that cells adjacent to the topography are allowed to be a
small fraction of a full layer thickness; or `None` to indicate that no
alteration is needed for full or partial cells.

Tasks with topography should use `partial`, usually with
`min_pc_fraction = 0.1`. `None` is for flat beds, or for tests that need the
bed left exactly where it is configured, such as the
{ref}`horizontal pressure gradient tests <ocean-horiz-press-grad>`.

If `partial_cell_type = partial`, the option `min_pc_fraction` indicates
the smallest fraction of a layer that a partial cell is allowed to have before
it must either be expanded to the minimum or collapsed to the next adjacent
valid layer (whichever would cause the smallest change).

(ocean-z-star)=

### z-star

Most ocean tasks currently use the z\* vertical coordinate
([Adcroft and Campin, 2004](https://doi.org/10.1016/j.ocemod.2003.09.003))
by default.  Typically (in the absence of ice-shelf cavities), the initial
"resting" grid uses a {ref}`ocean-z-level` coordinate.  As the sea-surface
height evolves, the coordinate stretches and squashes in proportion to changes
in the local water-column thickness.

In configurations with {ref}`ocean-ice-shelf` cavities, the ice draft
(elevation of the ice shelf-ocean interface) also acts the sea-surface height
for a z-star coordinate.  This means that the initial layers are squashed
significantly from their "resting" thickness under ice shelves as if they were
being pressed down by the weight of the ice.

(ocean-z-star-ice-shelves)=

#### Columns under ice shelves

Under deep ice, squashing the whole column leaves thin top layers whose
interfaces slope steeply across calving fronts and steps in the draft.  With

```cfg
[vertical_grid]
ice_shelf_top_level = front_draft
```

columns under ice shelves start at a top depth instead, and z-star applies
to the reference column below it:

- Each ice shelf has a top depth, a percentile
  (`ice_shelf_front_percentile`) of the drafts along its calving front.
  The percentile is weighted by the length of each front and by its weight,
  which ramps up as the open water's bed deepens below the draft and as the
  ice cell's column thickens beyond a thin film.
- Each column under the shelf starts at the shallower of its own draft and
  its shelf's top depth.  At a calving front no deeper than the shelf's top
  depth, its layers line up with those of the open ocean.
- Where neighboring columns are still steeper than `ice_shelf_max_rx1`, the
  cell with the deeper draft starts at the shallowest deeper top depth that
  meets it.

Reference levels entirely above the top depth are dropped, and the level
containing it becomes a partial top level, like a partial bottom cell upside
down.  A partial top level thinner than `ice_shelf_min_top_fraction` of its
reference thickness merges into the level below.  So does a top level that
shares its level with fewer than two neighboring columns, since its flow
cannot reach geostrophic balance, unless no level of the column has two such
neighbors.  Every column keeps at least `min_vert_levels` levels, and
thin-film cells under grounded ice start at the surface.  Each ice shelf's
basin is numbered once, at init, by a flood fill of its floating cells and
then of every other cell it reaches, and the initial state records the
basins in `iceBasinId`, 0 where no ice shelf reaches.  With the default,
`surface`, every column starts at the top reference level.  The same options apply to
the {ref}`ocean-p-star` initialization.

(ocean-z-level)=

### z-level

In the absence of {ref}`ocean-ice-shelf` cavities, the z-level coordinate in
ocean is the same as the {ref}`ocean-z-star` coordinate.

When ice-shelf cavities are included, rather than depressing the vertical grid
under the weight of the ice, the z-level coordinate used top cells to mask out
parts of the mesh as "land" in the same way that cells below the batymetry are
masked as land.  The topography at the top of the ocean is represented by
"stair steps", using either "full" or "partial" cells to represent these steps
in exactly the same way as at the seafloor.

(ocean-sigma)=

### sigma

The `sigma` coordinate is a terrain-following coordinate that stretches a 1D
reference coordinate between `z = -bottomDepth` and `z = ssh`.

(ocean-p-star)=

### p-star

The `p-star` coordinate is Omega's ALE pseudo-compressible variant of its
z-tilde (pseudo-height) vertical coordinate.  Pseudo-height is defined as

$$
\tilde{z} = -p\,/\,(\rho_0 g),
$$

where $p$ is sea gauge pressure, $\rho_0$ is a reference seawater density, and
$g$ is gravitational acceleration.  With the p-star coordinate, Omega stores a
set of reference pseudo-thicknesses (``RefPseudoThickness``) — the
pseudo-thicknesses each layer would have if the sea-surface pressure were zero
— together with vertical-coordinate movement weights that control how changes
in total column mass are distributed across layers.  With uniform weights (the
current default), every layer scales proportionally and the coordinate behaves
as a pseudo-compressible z-star: total column pseudo-thickness tracks total
column pressure.

The reference 1-D grid is specified in pseudo-height (metres) using the same
`grid_type`, `vert_levels`, and `bottom_depth` config options as the other
coordinates.  The `partial_cell_type` and `min_pc_fraction` options likewise
apply in pseudo-height space rather than geometric height.

Because establishing the p-star coordinate requires knowledge of the
thermohaline state (via the equation of state), the initialization involves a
fixed-point iteration.  Two `vertical_grid` config options control that
iteration:

```cfg
# Number of outer iterations; increase if bathymetry is steep or the EOS
# is highly nonlinear
pseudothickness_iter_count = 6

# Early-stopping threshold: iteration halts when the maximum fractional
# change in geometric water-column thickness falls below this value
water_col_adjust_frac_change_threshold = 1.0e-12
```

Unlike the other coordinate types, `p-star` is not initialized through the
general {py:func}`polaris.ocean.vertical.init_vertical_coord()` function.
Instead, init steps must inherit from
{py:class}`polaris.ocean.vertical.pstar_init.PStarInitStep` and call
{py:meth}`~polaris.ocean.vertical.pstar_init.PStarInitStep.run_pstar_init()`;
see {ref}`dev-ocean-framework-vertical` for details.
