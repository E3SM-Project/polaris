import numpy as np
import xarray as xr

from polaris.tasks.ocean.realistic_global.hydrography.extrapolate import (
    coarsen_topography_to_grid,
)
from polaris.tasks.ocean.realistic_global.hydrography.woa23.viz import (
    Woa23VizStep,
)
from polaris.viz import mplstyle_context, plot_global_lat_lon_field


class CfsrVizStep(Woa23VizStep):
    """
    A step for visualizing extrapolated CFSR hydrography and optional SSH.
    """

    def setup(self):
        """
        Declare input and output files for the configured CFSR cycle.
        """
        super(Woa23VizStep, self).setup()
        self.add_input_file(
            filename='cfsr.nc',
            work_dir_target=(
                f'{self.extrapolate_step.path}/'
                f'{self.extrapolate_step.output_filename}'
            ),
        )
        self.add_input_file(
            filename='topography_0.25.nc',
            work_dir_target=(
                f'{self.combine_topo_step.path}/'
                f'{self.combine_topo_step.combined_filename}'
            ),
        )

        self.outputs = []
        for depth in self.config.getlist(
            'cfsr', 'horizontal_plot_depths', dtype=float
        ):
            depth_tag = self._depth_tag(depth)
            self.add_output_file(filename=f'ct_an_depth_{depth_tag}.png')
            self.add_output_file(
                filename=f'ct_an_depth_{depth_tag}_filled.png'
            )
            self.add_output_file(filename=f'sa_an_depth_{depth_tag}.png')
            self.add_output_file(
                filename=f'sa_an_depth_{depth_tag}_filled.png'
            )
        if self.config.getboolean('cfsr', 'include_ssh'):
            self.add_output_file(filename='ssh.png')
            self.add_output_file(filename='ssh_filled.png')

        self.add_output_file(filename='filchner_section.png')
        self.add_output_file(filename='filchner_section_filled.png')
        self.add_output_file(filename='ross_section.png')
        self.add_output_file(filename='ross_section_filled.png')

    def run(self):
        """
        Plot horizontal maps (and optional SSH) and two Antarctic transects.
        """
        with mplstyle_context():
            with xr.open_dataset('cfsr.nc', decode_times=False) as ds_cfsr:
                ds_cfsr = ds_cfsr.load()
            with xr.open_dataset('topography_0.25.nc') as ds_topo_fine:
                ds_topo = coarsen_topography_to_grid(
                    ds_topo=ds_topo_fine.load(),
                    target_lat=ds_cfsr.lat.values,
                    target_lon=ds_cfsr.lon.values,
                )

            self._plot_cfsr_horizontal(ds_cfsr=ds_cfsr, ds_topo=ds_topo)
            self._plot_cfsr_transects(ds_cfsr=ds_cfsr, ds_topo=ds_topo)

    def _plot_cfsr_horizontal(self, ds_cfsr, ds_topo):
        fields = [
            (
                'ct_an',
                'Conservative temperature',
                r'Conservative temperature ($^{\circ}$C)',
                'cfsr_viz_temperature',
            ),
            (
                'sa_an',
                'Absolute salinity',
                r'Absolute salinity (g kg$^{-1}$)',
                'cfsr_viz_salinity',
            ),
        ]
        requested_depths = self.config.getlist(
            'cfsr', 'horizontal_plot_depths', dtype=float
        )
        depth_values = ds_cfsr.depth.values

        for requested_depth in requested_depths:
            depth_index = int(
                np.abs(depth_values - requested_depth).argmin().item()
            )
            actual_depth = float(depth_values[depth_index])
            depth_tag = self._depth_tag(requested_depth)
            water_mask = self._get_level_water_mask(
                ds_topo=ds_topo, depth=actual_depth
            )
            for field_name, field_title, cbar_label, cmap_sec in fields:
                data = ds_cfsr[field_name].isel(depth=depth_index).values
                plot_global_lat_lon_field(
                    lon=ds_cfsr.lon.values,
                    lat=ds_cfsr.lat.values,
                    data_array=np.where(water_mask, data, np.nan),
                    out_filename=f'{field_name}_depth_{depth_tag}.png',
                    config=self.config,
                    colormap_section=cmap_sec,
                    title=(
                        f'{field_title} near {requested_depth:g} m '
                        f'(CFSR {actual_depth:g} m, ocean only)'
                    ),
                    colorbar_label=cbar_label,
                )
                plot_global_lat_lon_field(
                    lon=ds_cfsr.lon.values,
                    lat=ds_cfsr.lat.values,
                    data_array=data,
                    out_filename=f'{field_name}_depth_{depth_tag}_filled.png',
                    config=self.config,
                    colormap_section=cmap_sec,
                    title=(
                        f'{field_title} near {requested_depth:g} m '
                        f'(CFSR {actual_depth:g} m, filled field)'
                    ),
                    colorbar_label=cbar_label,
                )

        if 'ssh' in ds_cfsr:
            ssh_data = ds_cfsr['ssh'].values
            surface_mask = self._get_level_water_mask(
                ds_topo=ds_topo, depth=0.0
            )
            plot_global_lat_lon_field(
                lon=ds_cfsr.lon.values,
                lat=ds_cfsr.lat.values,
                data_array=np.where(surface_mask, ssh_data, np.nan),
                out_filename='ssh.png',
                config=self.config,
                colormap_section='cfsr_viz_ssh',
                title='CFSR sea surface height (ocean only)',
                colorbar_label='Sea surface height (m)',
            )
            plot_global_lat_lon_field(
                lon=ds_cfsr.lon.values,
                lat=ds_cfsr.lat.values,
                data_array=ssh_data,
                out_filename='ssh_filled.png',
                config=self.config,
                colormap_section='cfsr_viz_ssh',
                title='CFSR sea surface height (filled field)',
                colorbar_label='Sea surface height (m)',
            )

    def _plot_cfsr_transects(self, ds_cfsr, ds_topo):
        transects = [
            (
                'Filchner Trough',
                'filchner',
                'filchner_section.png',
                'filchner_section_filled.png',
            ),
            (
                'Ross Sea',
                'ross',
                'ross_section.png',
                'ross_section_filled.png',
            ),
        ]
        max_depth = self.config.getfloat('cfsr', 'section_max_depth')
        # Temporarily alias woa23 section colormap sections so Woa23VizStep's
        # _plot_transect helper can be reused directly.
        for suffix in ('temperature', 'salinity'):
            src_sec = f'cfsr_viz_section_{suffix}'
            dst_sec = f'woa23_viz_section_{suffix}'
            if not self.config.has_section(dst_sec):
                self.config.add_section(dst_sec)
                for key, val in self.config.items(src_sec):
                    self.config.set(dst_sec, key, val)

        for transect_name, prefix, out_filename, filled_filename in transects:
            start_lon = self.config.getfloat('cfsr', f'{prefix}_start_lon')
            start_lat = self.config.getfloat('cfsr', f'{prefix}_start_lat')
            end_lon = self.config.getfloat('cfsr', f'{prefix}_end_lon')
            end_lat = self.config.getfloat('cfsr', f'{prefix}_end_lat')
            for fname, filled in (
                (out_filename, False),
                (filled_filename, True),
            ):
                self._plot_transect(
                    ds_woa=ds_cfsr,
                    ds_topo=ds_topo,
                    title=transect_name,
                    start_lon=start_lon,
                    start_lat=start_lat,
                    end_lon=end_lon,
                    end_lat=end_lat,
                    out_filename=fname,
                    max_depth=max_depth,
                    filled=filled,
                )
