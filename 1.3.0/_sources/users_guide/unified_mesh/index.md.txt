(unified-mesh)=

# Unified meshes

A unified mesh is one MPAS mesh of the whole globe that E3SM's ocean, sea-ice,
land and river components share.  Polaris builds it as a single *base mesh*
and then splits that along the coastline into two parts:

- the **ocean and sea-ice part** (`oi`), on which MPAS-Ocean (or Omega) and
  MPAS-Seaice run; and
- the **land and river part** (`lr`), on which ELM and MOSART run.

Every cell of the base mesh is in exactly one of the two parts, so the parts
meet along the coastline without gaps or overlap.  Each cell is wholly ocean
or wholly land, and the ocean and land models see the same coastline.

```{image} images/parts_u03.png
:align: center
:width: 700 px
```

*The two parts of `u03-oi240-lr240`, the coarsest unified mesh, with its
cells outlined.*

The atmosphere is not on a unified mesh.  It runs on its own grid, such as
`ne30pg2`, and E3SM maps fields between it and both parts of the unified mesh.

## Names

A unified mesh's name says which mesh it is and what resolution each part has.
For example, `u04-oi6to18-lr12p5` is:

- `u04`: the mesh's ID, which the unified mesh team assigns when the mesh
  goes into E3SM;
- `oi6to18`: an ocean and sea-ice part with cells from 6 to 18 km across;
  and
- `lr12p5`: a land and river part with cells 12.5 km across (`p` stands for
  the decimal point).

E3SM gives each part its own grid name, the mesh ID with that part's
resolution: `u04-oi6to18` for the ocean and sea ice and `u04-lr12p5` for the
land and river.  A resolution alias in E3SM pairs the mesh with an atmosphere
grid, for example `ne120pg2_u04-oi6to18-lr12p5` for fully coupled runs and
`TL319_u04-oi6to18` for runs forced by atmospheric data, such as G cases.

In Polaris, a mesh is named without its ID, since Polaris builds a mesh before
it has one: `u-oi6to18-lr12p5`.  Meshes built with earlier versions of the
Polaris workflow used dots instead of hyphens, as in `u.oi6to18.lr6to10`.  See
{ref}`e3sm-init-component-inputs-tasks` for how Polaris names map to E3SM
names.

The two parts can have very different resolutions.  On `u02-oi30-lr10`, the
ocean cells are 30 km across and the land cells 10 km, and cells change size
over a band on the land side of the coast:

```{image} images/coast_zoom_u02.png
:align: center
:width: 700 px
```

*Cell width along the northern Gulf of Mexico on `u02-oi30-lr10`.  The black
line is the boundary between the ocean and land parts.*

## More about unified meshes

```{toctree}
:titlesonly: true

catalog
products
conventions
```

## Making or changing a unified mesh

Most users of a unified mesh will not need to build one.  The tasks that do
so, and the options that control them, are described in:

- {ref}`mesh-tasks`, for the coastline, river network, sizing field and base
  mesh;
- {ref}`e3sm-init-topo-tasks`, for the topography and for culling the base
  mesh into its two parts; and
- {ref}`e3sm-init-component-inputs-tasks`, for the files Polaris stages for
  E3SM.

Adding a new mesh to E3SM takes steps that Polaris does not cover (see
{ref}`unified-mesh-products`).  Contact an expert on the E3SM team, such as
Jon Wolfe, before starting.

## The figures on these pages

The figures are made with [mosaic](https://mosaic.readthedocs.io/) by
[`make_figures.py`](https://github.com/E3SM-Project/polaris/blob/main/docs/users_guide/unified_mesh/figures/make_figures.py),
from the files in the E3SM inputdata directory on LCRC
(`/lcrc/group/e3sm/public_html/inputdata`) and, for the regional-refinement
example, a Polaris work directory.  To remake them, for example after adding a mesh, run it
from a Polaris environment on a Chrysalis compute node:

```bash
cd docs/users_guide/unified_mesh/figures
python make_figures.py
```

`--figures` makes only the figures named, and `--out-dir` writes them
somewhere other than `../images`.
