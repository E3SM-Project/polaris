import numpy as np
import pandas as pd
import xarray as xr
from scipy.interpolate import interp1d

from polaris import Step
from polaris.mpas import area_for_field
from polaris.ocean.model import get_time_since_start


class Analysis(Step):
    """
    A step for computing SSH errors against analytical drying-slope data.
    """

    def __init__(
        self,
        component,
        indir,
        damping_coeffs,
    ):
        super().__init__(component=component, name='analysis', indir=indir)

        self.damping_coeffs = damping_coeffs
        self.times = ['0.05', '0.15', '0.25', '0.30', '0.40', '0.50']

        self.add_input_file(
            filename='init.nc',
            target='../init/initial_state.nc',
        )
        for damping_coeff in damping_coeffs:
            step_name = f'forward_{damping_coeff:03g}'
            self.add_input_file(
                filename=f'output_{damping_coeff:03g}.nc',
                target=f'../{step_name}/output.nc',
            )
            for atime in self.times:
                filename = f'r{damping_coeff}d{atime}-analytical.csv'
                self.add_input_file(
                    filename=filename,
                    target=filename,
                    database='drying_slope',
                )

        self.add_output_file(filename='ssh_l2_norm.csv')

    def run(self):
        ds_mesh = xr.open_dataset('init.nc')
        x_offset = get_shoreline_y(ds_mesh, self.config)
        x_mpas = ds_mesh.yCell.values / 1000.0

        rows = []
        for damping_coeff in self.damping_coeffs:
            ds = xr.open_dataset(
                f'output_{damping_coeff:03g}.nc',
                decode_times=False,
            )
            time_days = get_time_since_start(ds, units='days')

            for atime in self.times:
                tidx = int(np.argmin(np.abs(time_days - float(atime))))
                mpas_ssh = ds.ssh.isel(Time=tidx)

                filename = f'r{damping_coeff}d{atime}-analytical.csv'
                data = pd.read_csv(filename, header=None)
                x_exact = data[0].to_numpy() + x_offset
                ssh_exact = -data[1].to_numpy()

                interpolate = interp1d(
                    x_exact,
                    ssh_exact,
                    bounds_error=False,
                    fill_value=np.nan,
                )
                exact_ssh = interpolate(x_mpas)

                diff = mpas_ssh.values - exact_ssh
                area = area_for_field(ds_mesh, mpas_ssh).values
                valid = (
                    np.isfinite(diff)
                    & np.isfinite(exact_ssh)
                    & np.isfinite(area)
                    & (area > 0.0)
                )

                weights = area[valid]
                diff_valid = diff[valid]
                exact_valid = exact_ssh[valid]
                weight_sum = np.sum(weights)

                l2_norm = np.sqrt(np.sum(weights * diff_valid**2) / weight_sum)
                exact_norm = np.sqrt(
                    np.sum(weights * exact_valid**2) / weight_sum
                )
                relative_l2_norm = (
                    l2_norm / exact_norm if exact_norm != 0.0 else np.nan
                )

                rows.append(
                    {
                        'damping_coeff': damping_coeff,
                        'day': float(atime),
                        'time_index': tidx,
                        'l2_norm_m': l2_norm,
                        'relative_l2_norm': relative_l2_norm,
                    }
                )
            ds.close()

        ds_mesh.close()
        pd.DataFrame(rows).to_csv('ssh_l2_norm.csv', index=False)


def get_shoreline_y(ds_mesh, config):
    """Return the mesh y coordinate (km) where the sloping bed reaches zero."""
    section = config['drying_slope_barotropic']
    length = section.getfloat('ly_analysis')
    right = section.getfloat('right_bottom_depth')
    left = section.getfloat('left_bottom_depth')
    if right == left:
        raise ValueError('A flat bed has no unique shoreline offset.')
    y_max = ds_mesh.yCell.max().item() / 1000.0
    return y_max - length * right / (right - left)
