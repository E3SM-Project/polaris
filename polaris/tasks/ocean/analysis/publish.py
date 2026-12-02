import os

from polaris.analysis.publish_step import PublishStep
from polaris.tasks.ocean.analysis.sim_files import year_range_key


class Publish(PublishStep):
    """
    The step that publishes the ocean analysis's products, with its options
    in ``[ocean_analysis]``
    """

    def __init__(self, component, subdir, product_steps):
        """
        Create the publish step

        Parameters
        ----------
        component : polaris.tasks.ocean.Ocean
            The ocean component the step belongs to

        subdir : str
            The subdirectory for the step

        product_steps : list of polaris.Step
            The steps that make products, each of which becomes a dependency
        """
        super().__init__(
            component=component,
            subdir=subdir,
            product_steps=product_steps,
            section='ocean_analysis',
        )

    def site_dirname(self):
        """
        Get the directory under ``output_path`` this analysis is published
        into, named for its time-series and climatology ranges as zppy names
        the output of MPAS-Analysis

        Returns
        -------
        dirname : str
            For example, ``ts_0001-0010_climo_0001-0010``
        """
        return (
            f'ts_{self._range_key("ocean_analysis_time_series")}_'
            f'climo_{self._range_key("ocean_analysis_climatology")}'
        )

    def _range_key(self, section):
        """The zero-padded range of years in a config section"""
        return year_range_key(
            self.config.getint(section, 'start_year'),
            self.config.getint(section, 'end_year'),
        )

    def provenance_sources(self):
        """
        Get the files that record what produced the results, adding the
        simulation's own Omega configuration to those of every analysis

        Returns
        -------
        sources : list of tuple of str
            Each file as ``(label, source, name)``
        """
        sources = super().provenance_sources()
        filename = self.config.get('ocean_analysis', 'omega_config_filename')
        if filename:
            sources.append(
                ('simulation config', filename, os.path.basename(filename))
            )
        return sources
