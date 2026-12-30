import os
from dataclasses import dataclass, replace
from typing import Any, Dict, Optional, Tuple

import numpy as np

from polaris.config import PolarisConfigParser
from polaris.mpas.time import (
    duration_to_omega_period,
    duration_to_seconds,
    get_time_interval_string,
)
from polaris.tasks.ocean.realistic_global.cavities import (
    has_ice_shelf_cavities,
)

# Map from the neutral (MPAS-Ocean) time-integrator names to the Omega names.
# Only integrators with an Omega equivalent appear here; a neutral name that is
# absent (e.g. ``split_explicit_ab2``) is not supported for Omega.  Omega's
# split-explicit integrator, SplitExplicitRK2, goes by MPAS-Ocean's
# ``split_explicit``, as in the convergence framework.
_OMEGA_TIME_INTEGRATORS = {
    'RK4': 'RungeKutta4',
    'split_explicit': 'SplitExplicitRK2',
}

# Integrators that use split (barotropic/baroclinic) time stepping.  These use
# the long ``dt_per_km`` baroclinic step for ``config_dt`` and the short
# ``btr_dt_per_km`` step for ``config_btr_dt``.  Every other integrator (e.g.
# RK4 / Omega's RungeKutta4) has no barotropic subcycling and must advance on
# the short barotropic step.
_SPLIT_TIME_INTEGRATORS = {
    'split_explicit',
    'split_explicit_ab2',
}

# Map from the ``hmix_scaling`` config option to the MPAS-Ocean flags it sets.
#
# MPAS-Ocean spells this as two booleans, and they are *nested* rather than
# independent (``ocn_meshScaling`` in ``mpas_ocn_mesh.F``)::
#
#     if (config_hmix_scaleWithMesh) then
#        if (config_hmix_use_ref_cell_width) then
#           ! scale by (cellWidth / config_hmix_ref_cell_width)**n
#        else
#           ! scale by the meshDensity field
#     else
#        ! no scaling: meshScaling = 1 everywhere
#
# So ``config_hmix_use_ref_cell_width`` is read *only* when
# ``config_hmix_scaleWithMesh`` is true.  Setting the former without the latter
# reads as a request for width-based scaling and silently gets none, which is
# why ``ref_cell_width`` here sets both.
#
# The meshDensity branch is deliberately not offered.  ``meshDensity`` is a
# legacy field holding ``(cellWidthMin / cellWidth)**4``, and E3SM v4 meshes --
# including every mesh Polaris builds -- write it as uniformly 1.0, which makes
# that branch a no-op as well.  Mixing that is to follow resolution has to go
# through ``ref_cell_width``.
_HMIX_SCALING_FLAGS: Dict[str, Dict[str, bool]] = {
    'none': {
        'config_hmix_scaleWithMesh': False,
        'config_hmix_use_ref_cell_width': False,
    },
    'ref_cell_width': {
        'config_hmix_scaleWithMesh': True,
        'config_hmix_use_ref_cell_width': True,
    },
}


@dataclass
class ForwardStage:
    """
    Model-agnostic settings for a single realistic-global forward run (or one
    stage of a multi-stage workflow such as dynamic adjustment).

    A simple forward run builds one of these from a
    ``[realistic_global_forward]`` config section via :py:meth:`from_config`.
    Future workflows (restart tests, dynamic adjustment) build a sequence of
    them and set the restart-in fields to chain runs.

    Attributes
    ----------
    name : str
        A name for the stage.

    run_duration : str
        The run duration as an MPAS-style duration string
        (``DDDD_HH:MM:SS``).

    output_interval : str
        The interval between writes to the output stream.

    restart_interval : str
        The interval between writes to the restart stream.

    stats_interval : str
        The interval between writes of the global statistics, which is
        deliberately separate from ``output_interval``: the statistics are a
        handful of scalars, so they can be written far more often than the 3-D
        output and are what makes an excursion within a stage visible.  It
        drives MPAS-Ocean's ``globalStatsOutput`` stream and Omega's
        ``GlobalStats`` snapshot period alike.

    mpaso_time_integrator : str
        The time integrator to use for MPAS-Ocean.  With ice-shelf cavities,
        ``split_explicit_ab2``, which has no wetting and drying, is replaced
        by the ``mpaso_cavity_time_integrator`` config option.

    omega_time_integrator : str
        The time integrator to use for Omega, in neutral (MPAS-Ocean) naming;
        it is translated to the Omega name in
        :py:meth:`model_replacements`.

    dt : str or None
        An explicit baroclinic time step for split time stepping; when
        ``None`` it is derived from ``dt_per_km`` and the mesh minimum
        resolution.

    btr_dt : str or None
        An explicit barotropic time step for split time stepping; when
        ``None`` it is derived from ``btr_dt_per_km`` and the mesh minimum
        resolution.

    rk4_dt : str or None
        An explicit time step for a non-split integrator such as RK4; when
        ``None`` it is derived from ``btr_dt_per_km`` and the mesh minimum
        resolution.  It is separate from ``dt`` so that one mesh config can
        give both a split and an RK4 time step.

    dt_per_km : float or None
        The baroclinic time step per km of minimum resolution (s/km).

    btr_dt_per_km : float or None
        The barotropic time step per km of minimum resolution (s/km).

    damping : float or None
        A Rayleigh damping coefficient (1/s); ``None`` disables Rayleigh
        damping.

    mom_del2 : float or None
        The harmonic momentum viscosity (m^2/s); ``None`` turns it off.

    mom_del4 : float or None
        The biharmonic momentum viscosity (m^4/s); ``None`` turns it off.

    mom_del4_div_factor : float or None
        A factor applied to the divergence part of the biharmonic momentum
        operator alone, leaving the rotational part at ``mom_del4``; ``None``
        leaves the model default of 1.0, the true biharmonic.

    tracer_del2 : float or None
        The harmonic tracer diffusivity (m^2/s); ``None`` turns it off.

    tracer_del4 : float or None
        The biharmonic tracer diffusivity (m^4/s); ``None`` turns it off.

    use_Leith_del2 : bool
        Whether to use the Leith closure for harmonic momentum mixing.

    hmix_scaling : str
        How horizontal mixing coefficients are scaled across the mesh; either
        ``'none'`` or ``'ref_cell_width'``.

    hmix_ref_cell_width : float or None
        The reference cell width (m), used only when ``hmix_scaling`` is
        ``'ref_cell_width'``.  The ``del2`` coefficients then apply at this
        width and scale as ``cellWidth``, and the ``del4`` ones as
        ``cellWidth**3``.  ``None`` means the mesh's median cell width (see
        :py:func:`omega_median_cell_width`), which the forward step fills in
        once the mesh exists.

    use_GM : bool
        Whether to use the Gent-McWilliams eddy transport parameterization.

    GM_closure : str or None
        The GM closure; ``None`` leaves the model default.

    GM_constant_kappa : float or None
        The constant GM kappa (m^2/s); ``None`` leaves the model default.

    use_Redi : bool
        Whether to use Redi isopycnal mixing.

    use_KPP : bool
        Whether to use the CVMix KPP boundary-layer scheme, in both models.

    use_submesoscale : bool
        Whether to use the submesoscale eddy parameterization, in both models.
        On as in E3SM rather than at both models' default of off.

    pressure_gradient_type : str or None
        The MPAS-Ocean horizontal pressure gradient formulation; ``None``
        leaves the Registry default of ``pressure_and_zmid``, which is the
        ordinary counterpart to Omega's ``Centered``.  ``Jacobian_from_TS`` is
        how E3SM runs and has no Omega equivalent.

    use_frazil_ice_formation : bool
        Whether to form frazil ice.

    land_ice_flux_mode : str
        MPAS-Ocean's land-ice flux mode when the ocean has ice-shelf cavities:
        ``'off'`` applies the land-ice pressure without melting, and
        ``'active'`` also computes the melt fluxes.

    output_density : bool
        Whether to write ``density`` to the 3-D output stream.  It is there so
        that MPAS-Ocean and Omega can be compared on the same fields, and it is
        the one field in that stream expensive enough to deserve a switch: it
        is 3-D and accounts for roughly 13% of the output volume, which on a
        long staged spin-up is tens of gigabytes per stage.  A run that is not
        being compared with Omega, and is not being read for stratification,
        can turn it off.  MPAS-Ocean only; Omega's ``History`` stream carries
        specific volume through its ``Eos`` group instead.

    do_restart : bool
        Whether the run continues from an existing restart.

    start_time : str
        The simulation start time.

    restart_in : str or None
        The restart file to continue from when ``do_restart`` is ``True``, as a
        path relative to the task work directory (e.g.
        ``restarts/rst.0001-01-11_00.00.00.nc``).  The forward step declares it
        as an input, and the model reaches it through the restart stream's
        ``filename_template`` at ``start_time``; there is no separate
        restart-pointer file.

    restart_out : str or None
        The restart file this stage produces for the next stage, as a path
        relative to the task work directory.  When set, the forward step writes
        restarts to the shared ``restarts`` directory and declares this file as
        an output so the chain is inspectable.
    """

    name: str = 'forward'
    run_duration: str = '0001_00:00:00'
    output_interval: str = '0001_00:00:00'
    restart_interval: str = '0001_00:00:00'
    stats_interval: str = '0001_00:00:00'
    mpaso_time_integrator: str = 'split_explicit_ab2'
    omega_time_integrator: str = 'split_explicit'
    dt: Optional[str] = None
    btr_dt: Optional[str] = None
    rk4_dt: Optional[str] = None
    dt_per_km: Optional[float] = None
    btr_dt_per_km: Optional[float] = None
    damping: Optional[float] = None
    mom_del2: Optional[float] = None
    mom_del4: Optional[float] = None
    mom_del4_div_factor: Optional[float] = None
    tracer_del2: Optional[float] = None
    tracer_del4: Optional[float] = None
    use_Leith_del2: bool = False
    hmix_scaling: str = 'none'
    hmix_ref_cell_width: Optional[float] = None
    use_GM: bool = False
    GM_closure: Optional[str] = None
    GM_constant_kappa: Optional[float] = None
    use_Redi: bool = False
    use_KPP: bool = False
    use_submesoscale: bool = False
    pressure_gradient_type: Optional[str] = None
    use_frazil_ice_formation: bool = False
    land_ice_flux_mode: str = 'off'
    output_density: bool = True
    do_restart: bool = False
    start_time: str = '0001-01-01_00:00:00'
    restart_in: Optional[str] = None
    restart_out: Optional[str] = None

    @classmethod
    def from_config(
        cls,
        config: PolarisConfigParser,
        name: str = 'forward',
        section: str = 'realistic_global_forward',
    ) -> 'ForwardStage':
        """
        Build a stage from a config section.

        Parameters
        ----------
        config : polaris.config.PolarisConfigParser
            The config options containing ``section``.

        name : str, optional
            A name for the stage.

        section : str, optional
            The config section to read the settings from.

        Returns
        -------
        ForwardStage
            The settings read from config.
        """
        run_duration = config.get(section, 'run_duration').strip()
        restart_interval = _opt_str(config, section, 'restart_interval')
        if restart_interval is None:
            restart_interval = run_duration
        mpaso_time_integrator = config.get(
            section, 'mpaso_time_integrator'
        ).strip()
        if (
            has_ice_shelf_cavities(config)
            and mpaso_time_integrator == 'split_explicit_ab2'
        ):
            mpaso_time_integrator = config.get(
                section, 'mpaso_cavity_time_integrator'
            ).strip()
        return cls(
            name=name,
            run_duration=run_duration,
            output_interval=config.get(section, 'output_interval').strip(),
            restart_interval=restart_interval,
            stats_interval=config.get(section, 'stats_interval').strip(),
            mpaso_time_integrator=mpaso_time_integrator,
            omega_time_integrator=config.get(
                section, 'omega_time_integrator'
            ).strip(),
            dt=_opt_str(config, section, 'dt'),
            btr_dt=_opt_str(config, section, 'btr_dt'),
            rk4_dt=_opt_str(config, section, 'rk4_dt'),
            dt_per_km=_opt_float(config, section, 'dt_per_km'),
            btr_dt_per_km=_opt_float(config, section, 'btr_dt_per_km'),
            damping=_opt_float(config, section, 'damping'),
            mom_del2=_opt_float(config, section, 'mom_del2'),
            mom_del4=_opt_float(config, section, 'mom_del4'),
            mom_del4_div_factor=_opt_float(
                config, section, 'mom_del4_div_factor'
            ),
            tracer_del2=_opt_float(config, section, 'tracer_del2'),
            tracer_del4=_opt_float(config, section, 'tracer_del4'),
            use_Leith_del2=config.getboolean(section, 'use_Leith_del2'),
            hmix_scaling=_hmix_scaling(config, section),
            hmix_ref_cell_width=_opt_float(
                config, section, 'hmix_ref_cell_width'
            ),
            use_GM=config.getboolean(section, 'use_GM'),
            GM_closure=_opt_str(config, section, 'GM_closure'),
            GM_constant_kappa=_opt_float(config, section, 'GM_constant_kappa'),
            use_Redi=config.getboolean(section, 'use_Redi'),
            use_KPP=config.getboolean(section, 'use_KPP'),
            use_submesoscale=config.getboolean(section, 'use_submesoscale'),
            pressure_gradient_type=_opt_str(
                config, section, 'pressure_gradient_type'
            ),
            use_frazil_ice_formation=config.getboolean(
                section, 'use_frazil_ice_formation'
            ),
            land_ice_flux_mode=config.get(
                section, 'land_ice_flux_mode'
            ).strip(),
            output_density=config.getboolean(section, 'output_density'),
            start_time=config.get(section, 'start_time').strip(),
        )

    def model_replacements(
        self, model: str, min_res: float, at_setup: bool = False
    ) -> Dict[str, Any]:
        """
        Map the stage onto template replacements for ``forward.yaml``.

        This is the single place where model-agnostic settings become
        model-facing values.  The neutral values (run duration, time step,
        time integrator) are auto-translated to Omega by ``mpaso_to_omega``;
        only the time-integrator name is mapped here because its value differs.

        The time integrator is the one setting that is chosen per model rather
        than shared, since the two models do not currently support the same
        integrators; see ``mpaso_time_integrator`` and
        ``omega_time_integrator``.  The time step follows from that choice, so
        the two models can also end up with different time steps.

        Parameters
        ----------
        model : str
            The configured ocean model, ``'mpas-ocean'`` or ``'omega'``.

        min_res : float
            The mesh minimum resolution in km, used to derive the time step
            from ``dt_per_km``/``btr_dt_per_km`` when it is not explicit.

        at_setup : bool, optional
            Whether the replacements are being built during setup, as opposed
            to at run time.  An unsupported time integrator is only an error at
            run time, so that a user can set the step up and change the config
            option before running.

        Returns
        -------
        dict
            The template replacements for ``forward.yaml``.  The values are
            strings, which are substituted into the template, except for the
            few that a ``{% if %}`` tests rather than substitutes; those are
            bools, because jinja counts the string ``'false'`` as true.
        """
        if model == 'omega':
            time_integrator = self.omega_time_integrator
        else:
            time_integrator = self.mpaso_time_integrator
        if time_integrator in _SPLIT_TIME_INTEGRATORS:
            # split time stepping: a long baroclinic step (config_dt) and a
            # short barotropic subcycling step (config_btr_dt)
            dt = _time_step_string(
                self.dt, self.dt_per_km, min_res, 'dt_per_km'
            )
            btr_dt = _time_step_string(
                self.btr_dt, self.btr_dt_per_km, min_res, 'btr_dt_per_km'
            )
        else:
            # non-split integrators (RK4, Omega RungeKutta4) have no
            # barotropic subcycling and must advance on the short barotropic
            # time step; config_btr_dt is unused, so mirror config_dt into it
            dt = _time_step_string(
                self.rk4_dt, self.btr_dt_per_km, min_res, 'btr_dt_per_km'
            )
            btr_dt = dt
        if model == 'omega':
            if time_integrator in _OMEGA_TIME_INTEGRATORS:
                time_integrator = _OMEGA_TIME_INTEGRATORS[time_integrator]
            elif not at_setup:
                # only an error at run time; at setup the user may still change
                # the config option to a supported integrator before running
                supported = ', '.join(sorted(_OMEGA_TIME_INTEGRATORS))
                raise ValueError(
                    f'omega_time_integrator {time_integrator!r} is not '
                    f'supported for Omega; supported integrators are: '
                    f'{supported}.'
                )
        output_freq = int(round(duration_to_seconds(self.output_interval)))
        if model == 'omega':
            # Omega has no counterpart to MPAS-Ocean's write on startup, so a
            # run shorter than its output interval would write no output at
            # all; it writes its final state instead
            run_seconds = int(round(duration_to_seconds(self.run_duration)))
            output_freq = min(output_freq, run_seconds)
        stats_freq = int(round(duration_to_seconds(self.stats_interval)))
        restart_freq = int(round(duration_to_seconds(self.restart_interval)))
        return dict(
            run_duration=self.run_duration,
            output_interval=self.output_interval,
            restart_interval=self.restart_interval,
            stats_interval=self.stats_interval,
            output_freq=str(output_freq),
            restart_freq=str(restart_freq),
            stats_freq=str(stats_freq),
            stats_period=self.stats_period(),
            dt=dt,
            btr_dt=btr_dt,
            time_integrator=time_integrator,
            start_time=self.start_time,
            do_restart='true' if self.do_restart else 'false',
            use_frazil_ice_formation=(
                'true' if self.use_frazil_ice_formation else 'false'
            ),
            # a real bool, not the 'true'/'false' strings above: this one is
            # tested by a jinja {% if %} rather than substituted into the
            # text, and jinja counts the string 'false' as true
            output_density=self.output_density,
        )

    def time_step_seconds(self, model: str, min_res: float) -> float:
        """
        The time step ``model`` advances on, in seconds: the baroclinic time
        step for split time stepping and the only one otherwise.

        Parameters
        ----------
        model : str
            The configured ocean model, ``'mpas-ocean'`` or ``'omega'``.

        min_res : float
            The mesh minimum resolution in km.

        Returns
        -------
        float
            The time step in seconds.
        """
        replacements = self.model_replacements(model, min_res, at_setup=True)
        return duration_to_seconds(replacements['dt'])

    def stats_period(self) -> str:
        """
        ``stats_interval`` as an Omega analysis period string.

        Omega's ``GlobalStats`` group takes its cadence as a period string
        rather than an interval in seconds, and echoes that same string into
        the name of the file it writes, which is why
        :py:meth:`stats_filename` is built on top of this.

        Returns
        -------
        str
            The period, e.g. ``'1Day'``.
        """
        return duration_to_omega_period(self.stats_interval)

    def stats_filename(
        self, model: str, output_filename: str = 'global_stats.nc'
    ) -> str:
        """
        The name of the global-statistics file ``model`` writes for this stage.

        MPAS-Ocean writes the configured name as given, because
        ``forward.yaml`` sets a ``filename_template`` with no time fields in
        it.  Omega treats the same name as a *prefix* and builds the real one
        from the analysis period and the kind of output: an instantaneous
        chain writes ``<prefix>_<period>Instants`` and a temporal reduction
        writes ``<prefix>_<period>TimeStats``, neither with a ``.nc``
        extension (``AnalysisGroup::createAnalysisGroupStreams``).  The
        realistic_global forward runs configure instantaneous samples, whose
        variable names carry no time-mean period.

        This lives on the stage rather than in either of its callers because
        the period is a property of the stage, and because a reader who wants
        to know what file a stage produces should not have to find out from a
        plotting step.

        Parameters
        ----------
        model : str
            The ocean model, as ``[ocean] model`` spells it.

        output_filename : str, optional
            The name MPAS-Ocean writes its statistics to, and the stem Omega
            uses as a prefix.

        Returns
        -------
        str
            The filename the model writes.
        """
        if model != 'omega':
            return output_filename
        prefix = output_filename.split('.')[0]
        return f'{prefix}_{self.stats_period()}Instants'

    def bottom_drag_options(self) -> Dict[str, Any]:
        """
        MPAS-Ocean bottom-drag config options implied by the damping setting.

        When ``damping`` is set, this turns Rayleigh damping on with that
        coefficient.  When it is not, the coefficient is set to zero rather
        than left at the MPAS-Ocean Registry default of 1.0e-4: the default is
        unused, because ``forward.yaml`` pins the drag type to ``constant``,
        but a namelist that says ``config_Rayleigh_damping_coeff = 1.0e-4``
        reads as though the run were damped.  An undamped stage should look
        undamped.

        Applied by the forward step for MPAS-Ocean only; Omega's counterpart
        is :py:meth:`omega_damping_replacements`.

        Returns
        -------
        dict
            The MPAS-Ocean config options to add.
        """
        if self.damping is None:
            return {'config_Rayleigh_damping_coeff': 0.0}
        return {
            'config_implicit_bottom_drag_type': 'constant_and_rayleigh',
            'config_Rayleigh_damping_coeff': self.damping,
        }

    def omega_damping_replacements(self) -> Optional[Dict[str, str]]:
        """
        Template replacements for ``omega_damping.yaml``, or ``None`` for a
        stage with no damping.

        Omega's ``RayleighDamping`` group applies the damping in every layer
        inside the implicit vertical-mixing solve, as MPAS-Ocean's
        ``constant_and_rayleigh`` bottom-drag type does.  It has no counterpart
        in ``mpaso_to_omega``, because MPAS-Ocean turns damping on through the
        drag type rather than a switch of its own.

        Unlike :py:meth:`bottom_drag_options`, an undamped stage leaves the
        group out rather than stating it off.  Omega's default is off, and an
        Omega build without Rayleigh damping, which Polaris rejects any
        ``RayleighDamping`` option against, can then still run every stage
        that has no damping.

        Returns
        -------
        dict of str or None
            The template replacements for ``omega_damping.yaml``.
        """
        if self.damping is None:
            return None
        # exponent notation with a decimal point, which reads back as a float
        # whichever YAML version parses it
        return {'damping_coeff': f'{self.damping:.6e}'}

    def restart_stream_replacements(self) -> Dict[str, str]:
        """
        Template replacements for ``restart_streams.yaml``.

        MPAS-Ocean needs nothing here -- its restart stream is both an input
        and an output stream, so ``config_do_restart`` and
        ``config_start_time`` from ``forward.yaml`` already drive the read
        side.  Omega decides whether to read a restart from its
        ``StartType``, and finds the restart through a pointer file.  Each
        stage writes into a directory of its own (see
        :py:meth:`omega_restart_write_dir`), and a restarting stage reads its
        predecessor's, which is the directory named for ``restart_in``.

        Returns
        -------
        dict of str
            The template replacements for ``restart_streams.yaml``.
        """
        write_dir = self.omega_restart_write_dir()
        if self.do_restart:
            if self.restart_in is None:
                raise ValueError(
                    f'Stage {self.name!r} restarts but has no restart_in.'
                )
            return dict(
                start_type='Continue',
                restart_read_dir=_omega_restart_dir(self.restart_in),
                restart_write_dir=write_dir,
            )
        return dict(
            start_type='StartUp',
            restart_read_dir=write_dir,
            restart_write_dir=write_dir,
        )

    def omega_restart_write_dir(self) -> str:
        """
        The directory Omega writes this stage's restart and pointer file into,
        relative to the step's work directory.

        It is ``restart_out`` without its extension, e.g.
        ``../restarts/rst.0001-01-11_00.00.00``, so that the next stage, whose
        ``restart_in`` is the same path, can find it without knowing which
        stage came before it.

        Returns
        -------
        str
            The directory, relative to the step's work directory.
        """
        if self.restart_out is None:
            raise ValueError(f'Stage {self.name!r} has no restart_out.')
        return _omega_restart_dir(self.restart_out)

    def restart_files(self, model: str) -> Tuple[Optional[str], Optional[str]]:
        """
        The restart file this stage reads and the one it writes, as ``model``
        names them, relative to the step's work directory.

        MPAS-Ocean reads and writes ``restart_in`` and ``restart_out``
        themselves.  Omega writes ``ocn.restart.<time>.nc`` into the stage's
        own directory (see :py:meth:`omega_restart_write_dir`), with the same
        time stamp as the MPAS-Ocean name.

        Parameters
        ----------
        model : str
            The ocean model, ``'mpas-ocean'`` or ``'omega'``

        Returns
        -------
        restart_in : str or None
            The restart this stage continues from, if any

        restart_out : str or None
            The restart this stage writes for the next one, if any
        """
        if model == 'omega':
            return (
                _omega_restart_file(self.restart_in),
                _omega_restart_file(self.restart_out),
            )
        return (
            _mpaso_restart_file(self.restart_in),
            _mpaso_restart_file(self.restart_out),
        )

    def horiz_mixing_options(
        self, model: str, median_cell_width: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Horizontal mixing options that both models support.

        These are given in MPAS-Ocean naming and applied with
        ``config_model='ocean'``, so that they are translated to Omega by
        ``mpaso_to_omega``.  A coefficient of ``None`` turns its term off
        rather than leaving the model default, so that the config is the only
        thing deciding whether a term is active.  The divergence factor of the
        biharmonic momentum operator is the exception: ``None`` leaves both
        models at their default of 1.0.

        With ``hmix_scaling = ref_cell_width``, MPAS-Ocean scales the
        coefficients from ``hmix_ref_cell_width`` and Omega from the global
        median cell width (see :py:func:`omega_median_cell_width`).  When the
        two differ, Omega's coefficients are converted so that both models run
        the same mixing at every cell width: by
        ``median_cell_width / hmix_ref_cell_width`` for ``del2`` and by its
        cube for ``del4``.

        Parameters
        ----------
        model : str
            The configured ocean model, ``'mpas-ocean'`` or ``'omega'``.

        median_cell_width : float, optional
            Omega's median cell width (m).  It is computed from the mesh, so
            it is not known at setup for a mesh that has not been made yet;
            without it, the coefficients are left unconverted.  Run time
            overwrites them.

        Returns
        -------
        dict
            The model config options to add.
        """
        ratio = self.omega_hmix_ratio(model, median_cell_width)
        options: Dict[str, Any] = {}
        for coeff, factor, use_option, coeff_option in [
            (self.mom_del2, ratio, 'config_use_mom_del2', 'config_mom_del2'),
            (
                self.mom_del4,
                ratio**3,
                'config_use_mom_del4',
                'config_mom_del4',
            ),
            (
                self.tracer_del2,
                ratio,
                'config_use_tracer_del2',
                'config_tracer_del2',
            ),
            (
                self.tracer_del4,
                ratio**3,
                'config_use_tracer_del4',
                'config_tracer_del4',
            ),
        ]:
            options[use_option] = coeff is not None
            if coeff is not None:
                options[coeff_option] = coeff * factor
        if self.mom_del4_div_factor is not None:
            options['config_mom_del4_div_factor'] = self.mom_del4_div_factor
        return options

    def with_median_reference(
        self, median_cell_width: Optional[float]
    ) -> 'ForwardStage':
        """
        This stage with a blank ``hmix_ref_cell_width`` filled in with the
        mesh's median cell width, the default reference.

        Parameters
        ----------
        median_cell_width : float or None
            The mesh's median cell width (m), or ``None`` when it is not yet
            known.

        Returns
        -------
        ForwardStage
            A copy with the reference filled in, or this stage unchanged when
            it states a reference, does not scale, or the median is unknown.
        """
        if (
            self.hmix_scaling != 'ref_cell_width'
            or self.hmix_ref_cell_width is not None
            or median_cell_width is None
        ):
            return self
        return replace(self, hmix_ref_cell_width=median_cell_width)

    def omega_hmix_ratio(
        self, model: str, median_cell_width: Optional[float]
    ) -> float:
        """
        The ratio by which the ``del2`` coefficients are converted for
        ``model``, cubed for the ``del4`` ones.

        Parameters
        ----------
        model : str
            The configured ocean model, ``'mpas-ocean'`` or ``'omega'``.

        median_cell_width : float or None
            Omega's median cell width (m), or ``None`` when it is not known.

        Returns
        -------
        float
            ``median_cell_width / hmix_ref_cell_width`` for Omega with
            ``hmix_scaling = ref_cell_width``, a known median and a reference
            of its own, and 1 otherwise.
        """
        _check_hmix_scaling(self.hmix_scaling)
        if (
            model != 'omega'
            or self.hmix_scaling != 'ref_cell_width'
            or median_cell_width is None
        ):
            return 1.0
        if self.hmix_ref_cell_width is None:
            # the reference defaults to the median, so there is nothing to
            # convert
            return 1.0
        return median_cell_width / self.hmix_ref_cell_width

    def vert_mixing_options(self) -> Dict[str, Any]:
        """
        Vertical mixing options that both models support.

        Like :py:meth:`horiz_mixing_options`, these are given in MPAS-Ocean
        naming and applied with ``config_model='ocean'``.  The KPP boundary
        layer is stated either way rather than only when on: Omega turns it on
        by default, so leaving it out would give Omega a boundary layer that
        MPAS-Ocean does not have.

        Returns
        -------
        dict
            The model config options to add.
        """
        return {'config_use_cvmix_kpp': self.use_KPP}

    def submesoscale_options(self) -> Dict[str, Any]:
        """
        Submesoscale eddy parameterization options that both models support.

        Like :py:meth:`vert_mixing_options`, these are given in MPAS-Ocean
        naming and applied with ``config_model='ocean'``.  The
        parameterization is stated either way rather than only when on, so
        that turning it off in a user or per-mesh config undoes a default that
        turned it on.  Its parameters are fixed in ``forward.yaml``.

        Returns
        -------
        dict
            The model config options to add.
        """
        return {'config_submesoscale_enable': self.use_submesoscale}

    def mpaso_physics_options(self) -> Dict[str, Any]:
        """
        Physics options that only MPAS-Ocean has.

        The Leith closure, the horizontal-mixing scaling, Gent-McWilliams,
        Redi and the pressure-gradient formulation have no Omega
        counterpart in ``mpaso_to_omega``, and GM and Redi are not expected to
        gain one, so these are applied with ``config_model='mpas-ocean'``.
        An option moves
        to the neutral options once Omega has a counterpart: left here, it
        would never reach Omega, which would run its own default instead.
        The scaling flags are the exception that stays: Omega's scaling is not
        a translation of them, and :py:meth:`omega_physics_options` sets it.

        They are on by default, so that every forward run is as close to
        production as each model allows.  They live in config rather than here
        so that a run comparing MPAS-Ocean with Omega can turn off what Omega
        lacks, as ``compare_with_omega.cfg`` does.

        Returns
        -------
        dict
            The MPAS-Ocean config options to add.
        """
        options: Dict[str, Any] = {
            'config_use_Leith_del2': self.use_Leith_del2,
            'config_use_GM': self.use_GM,
            'config_use_Redi': self.use_Redi,
        }
        if self.pressure_gradient_type is not None:
            options['config_pressure_gradient_type'] = (
                self.pressure_gradient_type
            )

        _check_hmix_scaling(self.hmix_scaling)
        # both flags every time, so that turning scaling off in a user config
        # undoes a per-mesh config that turned it on
        options.update(_HMIX_SCALING_FLAGS[self.hmix_scaling])
        if (
            self.hmix_scaling == 'ref_cell_width'
            and self.hmix_ref_cell_width is not None
        ):
            options['config_hmix_ref_cell_width'] = self.hmix_ref_cell_width

        if self.use_GM:
            if self.GM_closure is not None:
                options['config_GM_closure'] = self.GM_closure
            if self.GM_constant_kappa is not None:
                options['config_GM_constant_kappa'] = self.GM_constant_kappa
        return options

    def omega_physics_options(self) -> Dict[str, Any]:
        """
        Physics options that only Omega has, applied with
        ``config_model='Omega'``.

        Omega's ``MeshScalingEnable`` is not a translation of MPAS-Ocean's
        scaling flags, because Omega scales from the median cell width rather
        than from ``hmix_ref_cell_width``, so it is set here and
        :py:meth:`horiz_mixing_options` converts the coefficients to match.  It
        is stated either way, so that Omega's default does not decide it.

        Returns
        -------
        dict
            The Omega config options to add.
        """
        _check_hmix_scaling(self.hmix_scaling)
        return {'MeshScalingEnable': self.hmix_scaling == 'ref_cell_width'}


def omega_median_cell_width(area_cell: Any) -> float:
    """
    The global median cell width that Omega scales its horizontal mixing
    from, computed as Omega does.

    Each cell's width is the diameter of a circle of the same area, and the
    median of an even number of cells is the mean of the two middle values.

    Parameters
    ----------
    area_cell : array-like
        The area of every cell in the mesh (m^2).

    Returns
    -------
    float
        The median cell width (m).
    """
    widths = 2.0 * np.sqrt(np.asarray(area_cell, dtype=float) / np.pi)
    return float(np.median(widths))


def _omega_restart_dir(restart_path: str) -> str:
    """
    The Omega restart directory for an MPAS-style restart path, relative to a
    step's work directory.
    """
    return f'../{os.path.splitext(restart_path)[0]}'


def _omega_restart_file(restart_path: Optional[str]) -> Optional[str]:
    """
    The restart file Omega writes for an MPAS-style restart path such as
    ``restarts/rst.0001-01-11_00.00.00.nc``, relative to a step's work
    directory, or ``None`` for no path
    """
    if restart_path is None:
        return None
    directory = _omega_restart_dir(restart_path)
    stamp = os.path.basename(directory).removeprefix('rst.')
    return f'{directory}/ocn.restart.{stamp}.nc'


def _mpaso_restart_file(restart_path: Optional[str]) -> Optional[str]:
    """
    An MPAS-style restart path relative to a step's work directory, or
    ``None`` for no path
    """
    if restart_path is None:
        return None
    return f'../{restart_path}'


def _time_step_string(
    explicit: Optional[str],
    per_km: Optional[float],
    min_res: float,
    name: str,
) -> str:
    """The explicit time step if set, else ``per_km * min_res`` as a string."""
    if explicit is not None:
        return explicit
    if per_km is None:
        raise ValueError(f'Set an explicit time step or {name} on the stage')
    return get_time_interval_string(seconds=per_km * min_res)


def _hmix_scaling(config: PolarisConfigParser, section: str) -> str:
    """Read and validate the ``hmix_scaling`` option."""
    value = config.get(section, 'hmix_scaling').strip()
    _check_hmix_scaling(value)
    return value


def _check_hmix_scaling(value: str) -> None:
    """Raise unless ``value`` names a supported ``hmix_scaling``."""
    if value in _HMIX_SCALING_FLAGS:
        return
    valid = ', '.join(sorted(_HMIX_SCALING_FLAGS))
    raise ValueError(
        f'Unknown hmix_scaling {value!r}; valid options are: {valid}.'
    )


def _opt_str(
    config: PolarisConfigParser, section: str, option: str
) -> Optional[str]:
    """Read a config option, returning ``None`` when it is blank."""
    value = config.get(section, option).strip()
    return value or None


def _opt_float(
    config: PolarisConfigParser, section: str, option: str
) -> Optional[float]:
    """Read a float config option, returning ``None`` when it is blank."""
    value = config.get(section, option).strip()
    return float(value) if value else None
