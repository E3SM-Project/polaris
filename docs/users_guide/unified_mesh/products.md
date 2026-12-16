(unified-mesh-products)=

# What goes into E3SM

An E3SM run on a unified mesh reads files of two kinds: those Polaris makes
from the mesh, and those the E3SM team makes afterward, mostly from what
Polaris made.

```{warning}
Polaris makes only part of what E3SM needs for a new mesh.  The remaining
steps are outside the scope of Polaris.  Contact an expert on the E3SM team,
such as Jon Wolfe, rather than trying to add a mesh to E3SM yourself.
```

## Made by Polaris

The `e3sm/init` component-input tasks make these files and stage them under
the directories and names E3SM reads them from.  The paths are given in
{ref}`e3sm-init-component-inputs-tasks`.

| File | Used by | What it is for |
|---|---|---|
| base mesh | the coupler | The whole mesh, with maps from each base-mesh cell, edge and vertex to the two parts (see {ref}`unified-mesh-conventions`).  E3SM's coupler maps fields to and from it. |
| ocean and land meshes | making other inputs | Each part as an MPAS mesh of its own.  The ocean mesh carries the vertical coordinate as well. |
| SCRIP files | making mapping files; MOSART | Each part's cells as polygons, for the tools that make mapping files.  MOSART reads the land SCRIP file as its mesh. |
| ocean initial condition | MPAS-Ocean or Omega | Temperature, salinity and velocity at the end of a dynamic adjustment that starts from World Ocean Atlas 2023 (see {ref}`ocean-realistic-global`). |
| sea-ice initial condition | MPAS-Seaice | The sea-ice mesh and its initial state. |
| graph partitions | MPAS-Ocean and MPAS-Seaice | How to divide the cells among processors, for a range of processor counts. |
| MOC masks | MPAS-Ocean | The basins and transects MPAS-Ocean uses to compute the meridional overturning circulation and heat transport while it runs. |

```{image} images/ocean_ic_u04.png
:align: center
:width: 700 px
```

*Sea-surface temperature (top) and ocean depth (bottom) in the
`u04-oi6to18-lr12p5` ocean initial condition.*

MPAS-Ocean and MPAS-Seaice partition their cells differently.  The sea-ice
partitions give each processor a piece of the ice-covered polar oceans and a
piece of the rest, so that the processors share the work of the sea ice
evenly.

```{image} images/partitions_u03.png
:align: center
:width: 700 px
```

*The ocean (top) and sea-ice (bottom) partitions of `u03-oi240-lr240` for 32
processors, each in its own color.  One processor's cells are in black: a
single region of the ocean, but for sea ice, one piece near Antarctica and
one farther north.*

```{image} images/moc_masks_u02.png
:align: center
:width: 700 px
```

*The MOC basins on `u02-oi30-lr10`, and the transects along their southern
boundaries.*

## Made outside Polaris

The E3SM team makes these files after Polaris has made the mesh.

| File | Used by |
|---|---|
| domain files, which give the area and land or ocean fraction of each cell of each part, with one set per atmosphere grid | the coupler |
| maps between the atmosphere grid and each part | the coupler |
| maps from the river model to the ocean | the coupler |
| ELM surface data | ELM |
| the MOSART parameter file | MOSART |
| ocean and sea-ice restarts spun up in G cases | MPAS-Ocean and MPAS-Seaice |

The MOSART parameter file describes the river network on the land part: for
each cell, the cell its water flows to next, and the properties of the
channel.  It is made by tracing the HydroRIVERS river network across the cells
of the land mesh, with terrain from HydroSHEDS.

```{image} images/mosart_drainage_u04.png
:align: center
:width: 700 px
```

*The area upstream of each cell of the `u04-oi6to18-lr12p5` land part, from
its MOSART parameter file.  The major rivers stand out as the cells with the
largest drainage areas.*

### The snow-capping runoff map (planned)

Polaris will also make the map that carries snow-capping runoff from MOSART to
the ocean.  This is the ice runoff ELM makes from snowfall beyond its snow
cap, most of it from the ice sheets.  The current maps send runoff to the
ocean near each river mouth, spread over a fixed distance.  Around
Antarctica, where the ocean of these meshes ends at the ice-shelf fronts,
that concentrates the runoff of a whole drainage basin in a few ocean cells.
The new map spreads snow-capping runoff over a wider area of ocean, as far as
needed to keep its concentration below a limit.  It will be staged as
`cpl/cpl6/map_<land grid>_to_<ocean grid>_snowcap.<date>.nc`.

```{image} images/runoff_maps_u04.png
:align: center
:width: 700 px
```

*How much the current (left) and planned (right) maps concentrate runoff
around Antarctica on `u04-oi6to18-lr12p5`: the runoff each ocean cell
receives per unit area when the same runoff per unit area falls on every
land cell.*
