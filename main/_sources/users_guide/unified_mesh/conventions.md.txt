(unified-mesh-conventions)=

# Conventions

## MPAS meshes

The base mesh and the meshes of its two parts are MPAS meshes.  The variables
an MPAS mesh holds, what they mean and how they are ordered are given in
Omega's
[MPAS Mesh Specification](https://docs.e3sm.org/Omega/Omega/userGuide/MpasMesh.html).
The staged files use the Earth radius from E3SM's physical constants,
6371008.7714 m, and record it in their `sphere_radius` attribute.

## Where the ocean ends

The coastline that divides the two parts follows the `calving_front`
convention (see {ref}`users-mesh-unified-coastline`): ice shelves belong to
the land part, so around Antarctica the ocean ends at the front of the ice
shelves and has no cavities beneath them.

```{image} images/calving_front_u04.png
:align: center
:width: 600 px
```

*The Ross Sea on `u04-oi6to18-lr12p5`.  The ocean (colored by depth) ends at
the front of the Ross Ice Shelf, which is in the land part (tan).*

Polaris also makes an `ocean_no_cavities` SCRIP file, for use in making
mapping files.  On meshes without cavities it describes the same cells as
the ocean SCRIP file.

## From the base mesh to its parts

The staged base mesh holds nine integer variables that give, for each cell,
edge and vertex of the base mesh, its index in each part:

`mapBaseTo{Ocean,OceanNoCavities,Land}{Cell,Edge,Vertex}`

The indices are one-based, as in MPAS's own index variables such as
`cellsOnCell`, and zero means the element is not in that part.  For example,
to put a field from the ocean mesh onto the base mesh:

```python
import numpy as np
import xarray as xr

ds_base = xr.open_dataset('u04-oi6to18-lr12p5.base.20261020.nc')
ocean_index = ds_base.mapBaseToOceanCell.values
in_ocean = ocean_index > 0

field_base = np.full(ds_base.sizes['nCells'], np.nan)
field_base[in_ocean] = field_ocean[ocean_index[in_ocean] - 1]
```

Every base-mesh cell has a nonzero index in exactly one of
`mapBaseToOceanNoCavitiesCell` and `mapBaseToLandCell`.  Edges and vertices
on the coastline are in both parts.

## File names

Each staged file's name begins with the mesh's E3SM name and ends with the
date it was created, as in `u04-oi6to18-lr12p5.base.20261020.nc`.  Files that
belong to one component use that component's grid name instead, as in
`mpaso.u04-oi6to18.20261020.nc`.  The ocean initial condition carries its own
date, so that an initial condition for a second ocean model can be added to a
mesh later.  The full list of names is in
{ref}`e3sm-init-component-inputs-tasks`.
