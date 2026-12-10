# e3sm/analysis

```{eval-rst}
.. currentmodule:: polaris.tasks.e3sm.analysis

.. autosummary::
   :toctree: generated/

   add_tasks.add_e3sm_analysis_tasks
```

## Tasks

### misomip

```{eval-rst}
.. currentmodule:: polaris.tasks.e3sm.analysis.misomip

.. autosummary::
   :toctree: generated/

   add_misomip_analysis_tasks
   task.MisomipAnalysisTask
   task.MisomipAnalysisTask.configure
   runs.ConfiguredRun
   runs.get_configured_runs
   runs.get_mean_months
   runs.get_frazil_caption
   runs.add_frazil_caption
   runs.runs_section
   diagnostics.RunDiagnostics
   diagnostics.RunDiagnostics.run
   diagnostics.read_initial_condition
   diagnostics.below_seafloor_check
   diagnostics.compute_daily_volume_budget
   diagnostics.compute_monthly_volume_budget
   diagnostics.isomip_mesh
   diagnostics.compute_time_means
   diagnostics.StreamRecords
   diagnostics.get_filename_interval
   diagnostics.file_span
   diagnostics.select_records
   diagnostics.records_between
   diagnostics.subset_files
   diagnostics.read_records
   plots.RunPlots
   plots.RunPlots.run
   plots.scale_with_units
   plots.shows_frazil
   plots.get_label_units
   plots.get_map_mask
   plots.get_range_mask
   plots.get_hatched_cells
   plots.get_color_range
   plots.get_color_norm
   plots.get_section_colors
   plots.plot_section
   comparison.RunComparison
   comparison.RunComparison.run
   comparison.daily_melt
   comparison.daily_melt_missing
   conservation.CouplerConservation
   conservation.CouplerConservation.run
   conservation.OceanVolumeBudget
   conservation.OceanVolumeBudget.run
   performance.RunPerformance
   performance.RunPerformance.run
   exchange.ModelExchange
   exchange.ModelExchange.run
   exchange.get_coupling_interval
   exchange.read_landice_steps
   exchange.compare_with_landice
   ice_sheet.IceSheetComparison
   ice_sheet.IceSheetComparison.setup
   ice_sheet.IceSheetComparison.run
   ice_sheet.read_landice_history
   ice_sheet.read_landice_stats
   ice_sheet.get_lines_range
   published.PublishedComparison
   published.PublishedComparison.run
   yung2026.Yung2026
   yung2026.Yung2026.run
   yung2026.get_yung2026_step
   protocol.ProtocolMapStep
   protocol.ProtocolMapStep.runtime_setup
   protocol.ProtocolFields
   protocol.ProtocolFields.run
   protocol.write_protocol_scrip
   protocol.bin_column
   comparisons.SeriesComparison
   comparisons.SeriesComparison.run
   comparisons.MisomipExperimentsTask
   comparisons.MisomipExperimentsTask.configure
   comparisons.MisomipResolutionsTask
   comparisons.MisomipResolutionsTask.configure
   task.get_diagnostics_steps
   task.get_resolution
   task.get_experiment_name
   publish.MisomipPublish
   publish.MisomipPublish.setup
   publish.MisomipPublish.output_path
   publish.MisomipPublish.site_title
   publish.MisomipPublish.site_links
   publish.MisomipPublish.site_home
   publish.get_site_links
   runs.get_summary_captions
   runs.get_final_year
   summary.SummaryPage
   summary.SummaryPage.run
   summary.get_run_highlights
   summary.get_years_text
   summary.get_published_plots
   summary.read_captions
   summary.add_captions
   health.get_source_max_salinity
   health.compute_spike_cells
   health.compute_salt_excess
   health.compute_dry_cells
   health_page.RunHealthPage
   health_page.RunHealthPage.run
   health_page.add_health_sections
   wet_dry.WetDryStates
   wet_dry.WetDryStates.state_at
   wet_dry.WetDryStates.has_year_start
   wet_dry.WetDryStates.has_monthly
   wet_dry.classify_cells
   wet_dry.get_wet_dry_caption
   wet_dry.find_wet_dry_inputs
   wet_dry.read_wet_dry_states
```

## Framework

### case

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.case

.. autosummary::
   :toctree: generated/

   E3smCase
   E3smCase.get_value
   E3smCase.read_streams
   E3smCase.find_stream_files
   E3smCase.find_logs
   E3smCase.log_dirs
   E3smCase.find_log_names
   resolve_logs
   log_name
```

### budgets

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.budgets

.. autosummary::
   :toctree: generated/

   BudgetTable
   read_budget_tables
   read_initial_start
   budget_time_series
```

### jobs

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.jobs

.. autosummary::
   :toctree: generated/

   Job
   read_jobs
   job_running_at
   job_reaching
   read_clobber_modes
   read_namelist_flag
   startup_record_days
   check_jobs_cover
   log_job_id
   log_wall_start
   wall_time_at
```

### builds

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.builds

.. autosummary::
   :toctree: generated/

   Build
   NamelistValue
   read_case_status
   job_build_commits
   keepexe_clone_source
   option_in_registry
   pcd_constant_at
   job_namelist_value
   describe_namelist_value
   fortran_float
```

### provenance

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.provenance

.. autosummary::
   :toctree: generated/

   CaseProvenance
   CaseProvenance.run
   read_case_commands
   xmlchange_variables
   read_user_namelist
   read_namelist_groups
   read_environment
   read_case_entries
   summarize_environment
   has_local_changes
   read_restart_date
```

### performance

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.performance

.. autosummary::
   :toctree: generated/

   Segment
   WallClockStamps
   Memory
   Job
   find_lid
   find_timing_files
   read_segment
   read_timers
   read_segment_period
   read_segment_start
   select_segment_logs
   read_wall_clock_stamps
   read_root_memory
   read_node_memory
   memory_traces
   read_slurm_jobs
   date_to_days
```

### calendar

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.calendar

.. autosummary::
   :toctree: generated/

   xtime_to_days
   month_start_days
   days_to_date
```

### runs

```{eval-rst}
.. currentmodule:: polaris.e3sm.analysis.runs

.. autosummary::
   :toctree: generated/

   E3smRun
   E3smRun.find_stream_files
   E3smRun.namelist_option
   E3smRun.input_filename
   StandaloneRun
   StandaloneRun.find_stream_files
   StandaloneRun.namelist_option
   StandaloneRun.input_filename
   select_months
   month_range_key
   namelist_option
```
