(unified-mesh-catalog)=

# Catalog

These are the unified meshes in E3SM.  Each new mesh gets a row here, a
section below and a Polaris tag when it goes into E3SM.

| Mesh | Ocean and sea ice | Land and river | Base cells | Ocean cells | Land cells | Created |
|---|---|---|---|---|---|---|
| `u01-oi6to18-lr6to10` | 6–18 km | 10 km, 6 km along rivers | 6,184,580 | 4,016,561 | 2,168,019 | 2026-08-11 |
| `u02-oi30-lr10` | 30 km | 10 km | 1,918,573 | 462,646 | 1,455,927 | 2026-08-11 |
| `u03-oi240-lr240` | 240 km | 240 km | 10,314 | 7,330 | 2,984 | 2026-08-11 |
| `u04-oi6to18-lr12p5` | 6–18 km | 12.5 km | 5,233,919 | 4,016,105 | 1,217,814 | 2026-10-20 |
| `u05-oi6to18-lr25` | 6–18 km | 25 km | 4,460,604 | 4,017,697 | 442,907 | 2026-10-20 |

The `6to18` ocean resolution is Rossby-radius scaled: cells are 18 km across
at the equator and shrink toward the poles, to 6 km, in step with the
distance over which ocean eddies form.  The other ocean and land resolutions
are the same everywhere, except along major rivers on `u01` and near the
coast, where the land side changes from the ocean's cell size to the land's.

The atmosphere grids E3SM pairs each mesh with are:

| Mesh | Fully coupled | Forced by atmospheric data |
|---|---|---|
| `u01-oi6to18-lr6to10` | `ne120pg2`, `ne128pg2`, `ne256pg2` | `TL319` |
| `u02-oi30-lr10` | `ne30pg2` | `TL319` |
| `u03-oi240-lr240` | `ne4pg2` | `T62` |
| `u04-oi6to18-lr12p5` | `ne120pg2`, `ne128pg2`, `ne256pg2` | `TL319` |
| `u05-oi6to18-lr25` | `ne120pg2`, `ne128pg2`, `ne256pg2` | `TL319` |

## Which Polaris made each mesh

Each mesh was built from a branch of Polaris that was not yet on `main`, and
the commit it was built from is tagged:

| Mesh | Polaris tag | Polaris mesh name |
|---|---|---|
| `u01-oi6to18-lr6to10` | [`mesh-u01.oi6to18.lr6to10`](https://github.com/E3SM-Project/polaris/tree/mesh-u01.oi6to18.lr6to10) | `u.oi6to18.lr6to10` |
| `u02-oi30-lr10` | [`mesh-u02.oi30.lr10`](https://github.com/E3SM-Project/polaris/tree/mesh-u02.oi30.lr10) | `u.oi30.lr10` |
| `u03-oi240-lr240` | [`mesh-u03.oi240.lr240`](https://github.com/E3SM-Project/polaris/tree/mesh-u03.oi240.lr240) | `u.oi240.lr240` |
| `u04-oi6to18-lr12p5` | [`mesh-u04-oi6to18-lr12p5`](https://github.com/E3SM-Project/polaris/tree/mesh-u04-oi6to18-lr12p5) | `u-oi6to18-lr12p5` |
| `u05-oi6to18-lr25` | [`mesh-u05-oi6to18-lr25`](https://github.com/E3SM-Project/polaris/tree/mesh-u05-oi6to18-lr25) | `u-oi6to18-lr25` |

To see exactly how a mesh was made, check out its tag.  `u02` to `u05` also
have configurations on `main`, named as in {ref}`users-mesh-unified-base-mesh`,
but the workflow has changed since they were built, so building one from
`main` gives a similar mesh rather than the same one.  `u01` has a
configuration only at its tag.

## u01-oi6to18-lr6to10

The first high-resolution unified mesh.  Its land part is refined to 6 km
along major rivers.

```{image} images/cell_width_u01.png
:align: center
:width: 700 px
```

## u02-oi30-lr10

A low-resolution ocean with a high-resolution land.

```{image} images/cell_width_u02.png
:align: center
:width: 700 px
```

## u03-oi240-lr240

A very coarse mesh, for fast tests.

```{image} images/cell_width_u03.png
:align: center
:width: 700 px
```

## u04-oi6to18-lr12p5 and u05-oi6to18-lr25

These two share the ocean resolution of `u01` with coarser land.  Their ocean
parts are not identical, since each base mesh was generated separately, but
they have nearly the same number of cells.

```{image} images/cell_width_u04.png
:align: center
:width: 700 px
```

```{image} images/cell_width_u05.png
:align: center
:width: 700 px
```

```{image} images/land_resolution_u04_u05.png
:align: center
:width: 700 px
```

*Northern Europe on `u04-oi6to18-lr12p5` (left) and `u05-oi6to18-lr25`
(right).  The black line is the boundary between the ocean and land parts.*

## Regional refinement

A unified mesh can also be refined in one region.  Polaris includes one such
mesh, `u-oi-so12to30-lr10`, with 12 km ocean cells in the Southern Ocean and
30 km elsewhere.  It is an example of what the workflow can do, and no mesh
with regional refinement is supported in E3SM.  Its placeholder ID, `uXX`,
marks anything staged for it as a test product.

```{image} images/cell_width_so12to30.png
:align: center
:width: 700 px
```
