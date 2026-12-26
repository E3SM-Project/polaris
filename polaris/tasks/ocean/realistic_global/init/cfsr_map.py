from .lat_lon_map import LatLonMapStep


class CfsrMapStep(LatLonMapStep):
    """
    A step for building the mapping file from the 0.5-degree CFSR
    latitude-longitude grid to the culled MPAS ocean mesh.
    """

    def __init__(
        self,
        component,
        subdir,
        extrapolate_step,
        cull_mesh_step,
        mesh_name,
    ):
        super().__init__(
            component=component,
            name='cfsr_map',
            subdir=subdir,
            source_step=extrapolate_step,
            source_target=None,
            source_filename='cfsr_extrap.nc',
            source_mesh_name='cfsr_0.5deg',
            cull_mesh_step=cull_mesh_step,
            mesh_name=mesh_name,
        )

    def setup(self):
        """
        Link the extrapolated CFSR product for the configured cycle.
        """
        self.source_target = self.source_step.output_filename
        super().setup()
