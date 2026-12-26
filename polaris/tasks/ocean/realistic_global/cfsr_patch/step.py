import os
import shutil

from polaris import Step
from polaris.e3sm.init.inputdata import get_nonempty_option
from polaris.ocean.cfsr.cycle import (
    cleanup_staged_cfsr_input,
    get_cfsr_year_month,
    stage_cfsr_input_at_setup,
)
from polaris.ocean.cfsr.patch import (
    patch_initial_condition,
    resolve_versioned_output_path,
)


class CfsrPatchStep(Step):
    """
    A step for offline patching of an existing MPAS-Ocean or Omega initial
    condition or restart with a CFSR/CFSv2 cycle, staging source GRIB2 data
    during ``polaris setup`` and writing a new versioned file in ``run()``.
    """

    def __init__(self, component, subdir):
        super().__init__(
            component=component,
            name='patch',
            subdir=subdir,
            ntasks=1,
            min_tasks=1,
        )
        self._source_filename = 'cfsr_source.grib2'

    @property
    def output_filename(self) -> str:
        """
        Versioned output filename resolved from ``[cfsr_patch]`` and
        ``[cfsr]``.
        """
        config = self.config
        explicit_out = get_nonempty_option(config, 'cfsr_patch', 'output_file')
        if explicit_out is not None:
            return explicit_out

        input_file = get_nonempty_option(config, 'cfsr_patch', 'input_file')
        if input_file is None:
            raise ValueError(
                '[cfsr_patch] input_file must be set before setup.'
            )
        velocities_only = config.getboolean('cfsr_patch', 'velocities_only')
        year: int | None = None
        month: int | None = None
        if not velocities_only and not get_nonempty_option(
            config, 'cfsr', 'cfsr_file'
        ):
            year, month = get_cfsr_year_month(config)
        creation_date = get_nonempty_option(
            config, 'cfsr_patch', 'creation_date'
        )
        default_path = resolve_versioned_output_path(
            input_path=input_file,
            year=year,
            month=month,
            creation_date=creation_date,
            overwrite=True,
        )
        return os.path.basename(default_path)

    def setup(self):
        """
        Declare input symlinks and the versioned output file.
        """
        super().setup()
        config = self.config
        input_file = get_nonempty_option(config, 'cfsr_patch', 'input_file')
        if input_file is None:
            raise ValueError(
                'Set [cfsr_patch] input_file to the MPAS-Ocean or Omega file '
                'to patch.'
            )
        input_abs = os.path.abspath(input_file)
        horiz_abs = _optional_abspath(config, 'cfsr_patch', 'horiz_mesh_file')
        vert_abs = _optional_abspath(config, 'cfsr_patch', 'vert_coord_file')
        steric_abs = _optional_abspath(
            config, 'cfsr_patch', 'steric_reference_file'
        )

        out_name = self.output_filename
        if os.path.isabs(out_name):
            resolve_versioned_output_path(
                input_path=input_abs,
                year=None,
                month=None,
                output_path=out_name,
                extra_inputs=(horiz_abs, vert_abs),
                overwrite=config.getboolean('cfsr_patch', 'overwrite'),
            )

        self.add_input_file(filename='target_in.nc', target=input_abs)
        if horiz_abs is not None:
            self.add_input_file(filename='horiz_mesh.nc', target=horiz_abs)
        if vert_abs is not None:
            self.add_input_file(filename='vert_coord.nc', target=vert_abs)
        if steric_abs is not None:
            self.add_input_file(filename='steric_ref.nc', target=steric_abs)

        self.add_output_file(filename=os.path.basename(out_name))

    def process_inputs_and_outputs(self):
        """
        Stage the CFSR GRIB2 file during setup.
        """
        velocities_only = self.config.getboolean(
            'cfsr_patch', 'velocities_only'
        )
        if not self.cached and not velocities_only:
            self._source_filename = stage_cfsr_input_at_setup(self)
        super().process_inputs_and_outputs()

    def run(self):
        """
        Patch ``target_in.nc`` offline and write the versioned output file.
        """
        config = self.config
        velocities_only = config.getboolean('cfsr_patch', 'velocities_only')
        year: int | None = None
        month: int | None = None
        cfsr_path: str | None = None
        if not velocities_only:
            cfsr_path = self._find_staged_source()
            if not get_nonempty_option(config, 'cfsr', 'cfsr_file'):
                year, month = get_cfsr_year_month(config)

        input_orig = os.path.abspath(
            config.get('cfsr_patch', 'input_file').strip()
        )
        horiz_orig = _optional_abspath(config, 'cfsr_patch', 'horiz_mesh_file')
        vert_orig = _optional_abspath(config, 'cfsr_patch', 'vert_coord_file')

        out_spec = self.output_filename
        local_out = os.path.basename(out_spec)
        if os.path.isabs(out_spec):
            resolve_versioned_output_path(
                input_path=input_orig,
                year=year,
                month=month,
                output_path=out_spec,
                extra_inputs=(horiz_orig, vert_orig),
                overwrite=config.getboolean('cfsr_patch', 'overwrite'),
            )

        stats = _invoke_patch(
            config=config,
            local_out=local_out,
            cfsr_path=cfsr_path,
            year=year,
            month=month,
            velocities_only=velocities_only,
            input_orig=input_orig,
            horiz_orig=horiz_orig,
            vert_orig=vert_orig,
        )

        if os.path.isabs(out_spec) and os.path.abspath(
            local_out
        ) != os.path.abspath(out_spec):
            os.makedirs(os.path.dirname(out_spec), exist_ok=True)
            shutil.copy2(local_out, out_spec)
        if not velocities_only:
            cleanup_staged_cfsr_input(
                self, local_filename=self._source_filename
            )
        self.logger.info(
            f'Wrote patched initial condition: {stats["output_file"]}'
        )

    def _find_staged_source(self) -> str:
        for candidate in (
            self._source_filename,
            'cfsr_source.grib2',
            'cfsr_source.nc',
        ):
            if os.path.exists(candidate):
                return candidate
        raise FileNotFoundError(
            'Staged CFSR source file not found in step work directory.'
        )


def _optional_abspath(config, section: str, option: str) -> str | None:
    value = get_nonempty_option(config, section, option)
    return os.path.abspath(value) if value is not None else None


def _invoke_patch(
    config,
    local_out: str,
    cfsr_path: str | None,
    year: int | None,
    month: int | None,
    velocities_only: bool,
    input_orig: str,
    horiz_orig: str | None,
    vert_orig: str | None,
):
    resolve_versioned_output_path(
        input_path=input_orig,
        year=year,
        month=month,
        output_path=os.path.abspath(local_out),
        extra_inputs=(horiz_orig, vert_orig),
        overwrite=True,
    )
    return patch_initial_condition(
        input_file='target_in.nc',
        output_file=local_out,
        cfsr_file=cfsr_path,
        year=year,
        month=month,
        horiz_mesh_file=(
            'horiz_mesh.nc' if os.path.exists('horiz_mesh.nc') else None
        ),
        vert_coord_file=(
            'vert_coord.nc' if os.path.exists('vert_coord.nc') else None
        ),
        model=config.get('cfsr_patch', 'model').strip(),
        ssh_mode=config.get('cfsr_patch', 'ssh_mode').strip(),
        eos_type=config.get('cfsr_patch', 'eos_type').strip(),
        steric_reference_file=(
            'steric_ref.nc' if os.path.exists('steric_ref.nc') else None
        ),
        zero_velocities=config.getboolean('cfsr_patch', 'zero_velocities'),
        velocities_only=velocities_only,
        prepare_hybrid_ic=config.getboolean('cfsr_patch', 'prepare_hybrid_ic'),
        ic_date=get_nonempty_option(config, 'cfsr_patch', 'ic_date'),
        cavity_mode=config.get('cfsr_patch', 'cavity_mode').strip(),
        merge_inactive_resting_layers=config.getboolean(
            'cfsr_patch', 'merge_inactive_resting_layers'
        ),
        temp_min=config.getfloat('cfsr_patch', 'temp_min'),
        temp_max=config.getfloat('cfsr_patch', 'temp_max'),
        salt_min=config.getfloat('cfsr_patch', 'salt_min'),
        salt_max=config.getfloat('cfsr_patch', 'salt_max'),
        clip=config.getboolean('cfsr_patch', 'clip'),
        creation_date=get_nonempty_option(
            config, 'cfsr_patch', 'creation_date'
        ),
        overwrite=True,
    )
