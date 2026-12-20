# ocean

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean

.. autosummary::
   :toctree: generated/

   Ocean
   Ocean.configure
   Ocean.map_to_native_model_vars
   Ocean.map_var_list_to_native_model
   Ocean.write_model_dataset
   Ocean.write_forcing_dataset
   Ocean.map_from_native_model_vars
   Ocean.map_var_list_from_native_model
   Ocean.open_model_dataset

   add_tasks.add_ocean_tasks
```

## Tasks

### analysis

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.analysis

.. autosummary::
   :toctree: generated/

   add_analysis_tasks

   AnalysisTask
   AnalysisTask.configure
   AnalysisTask.year_range

   ClimatologyMapsTask
   GlobalStatsTask
   HeatContentSeriesTask
   MocTask
   PublishTask
   PublishTask.rebuild_steps

   accumulate.Accumulator
   accumulate.Accumulator.setup
   accumulate.Accumulator.run
   accumulate.Accumulator.setup_inputs
   accumulate.Accumulator.product_stamp
   accumulate.Accumulator.compute_month
   accumulate.Accumulator.finalize
   accumulate.Accumulator.provenance_stamp
   accumulate.read_stamp
   accumulate.stamp_attrs
   accumulate.stamp_difference

   analysis_step.AnalysisStep
   analysis_step.AnalysisStep.add_product
   analysis_step.AnalysisStep.get_sim_files
   analysis_step.AnalysisStep.add_sim_input_file
   analysis_step.AnalysisStep.add_sim_input_files
   analysis_step.AnalysisStep.read_fields
   analysis_step.AnalysisStep.valid_level_range
   analysis_step.AnalysisStep.log_inputs

   climatology.Climatology
   climatology.Climatology.setup
   climatology.Climatology.constrain_resources
   climatology.Climatology.runtime_setup
   climatology.get_climatology_variables

   climatology_commands.ClimatologyCommands
   climatology_commands.climatology_commands
   climatology_commands.computed_seasons
   climatology_commands.rename_commands
   climatology_commands.write_plan
   climatology_commands.interleave_ranks
   climatology_commands.run_rank
   climatology_commands.launcher_rank

   climatology_maps.ClimatologyMaps
   climatology_maps.ClimatologyMaps.setup
   climatology_maps.ClimatologyMaps.run
   climatology_maps.get_field_groups

   config_sections.camel_to_snake
   config_sections.map_section

   global_stats.GlobalStatsTimeSeries
   global_stats.GlobalStatsTimeSeries.setup
   global_stats.GlobalStatsTimeSeries.run

   heat_content_config.get_elevation_ranges

   heat_content_series.HeatContentSeries
   heat_content_series.HeatContentSeries.setup
   heat_content_series.HeatContentSeries.setup_inputs
   heat_content_series.HeatContentSeries.product_stamp
   heat_content_series.HeatContentSeries.run
   heat_content_series.HeatContentSeries.compute_month
   heat_content_series.HeatContentSeries.finalize
   heat_content_series.series_variable

   moc.Moc
   moc.Moc.setup
   moc.Moc.run

   ncclimo.run_ncclimo
   ncclimo.find_climatology_file

   publish.Publish
   publish.Publish.site_dirname

   sim_files.SimFile
   sim_files.AnalysisStream
   sim_files.OmegaConfig
   sim_files.OmegaConfig.stream_status
   sim_files.OmegaConfig.stream_filename
   sim_files.OmegaConfig.analysis_group_status
   sim_files.OmegaConfig.analysis_streams
   sim_files.SimulationFiles
   sim_files.SimulationFiles.mesh_filename
   sim_files.SimulationFiles.vert_coord_filename
   sim_files.SimulationFiles.monthly_mean_files
   sim_files.SimulationFiles.global_stats_files
   sim_files.SimulationFiles.global_stats_stream
   sim_files.SimulationFiles.moc_files
   sim_files.read_omega_config
   sim_files.expand_template
   sim_files.find_file
   sim_files.check_files_exist
   sim_files.check_month_covered
   sim_files.year_range_key
```

### baroclinic_channel

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.baroclinic_channel

.. autosummary::
   :toctree: generated/

   add_baroclinic_channel_tasks

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config

   init.Init
   init.Init.setup
   init.Init.run

   validate.Validate
   validate.Validate.run

   viz.Viz
   viz.Viz.run

   default.Default

   btr_halo.BtrHalo
   btr_halo.BtrHalo.configure

   decomp.Decomp

   restart.Restart

   threads.Threads

   rpe.Rpe
   rpe.Rpe.configure
   rpe.analysis.Analysis
   rpe.analysis.Analysis.setup
   rpe.analysis.Analysis.run
```

### barotropic_channel

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.barotropic_channel

.. autosummary::
   :toctree: generated/

   add_barotropic_channel_tasks

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config

   init.Init
   init.Init.setup
   init.Init.run

   viz.Viz
   viz.Viz.run

   default.Default

   short.Short
```

### barotropic_gyre

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.barotropic_gyre

.. autosummary::
   :toctree: generated/

   add_barotropic_gyre_tasks

   BarotropicGyre

   analysis.Analysis
   analysis.Analysis.compute_error
   analysis.Analysis.exact_solution
   analysis.Analysis.run

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.compute_max_time_step
   forward.Forward.dynamic_model_config
   forward.Forward.setup

   init.Init
   init.Init.setup
   init.Init.run

```

### cosine_bell

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.cosine_bell

.. autosummary::
   :toctree: generated/

   add_cosine_bell_tasks

   CosineBell
   CosineBell.configure

   init.Init
   init.Init.run
   init.cosine_bell

   forward.Forward

   analysis.Analysis
   analysis.Analysis.exact_solution

   validate.Validate
   validate.Validate.run

   viz.Viz
   viz.Viz.run

   decomp.Decomp

   restart.Restart

   restart.RestartStep
   restart.RestartStep.dynamic_model_config

```

### customizable_viz

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.customizable_viz

.. autosummary::
   :toctree: generated/

   add_customizable_viz_tasks

   CustomizableViz

   VizHorizField
   VizHorizField.runtime_setup
   VizHorizField.run

   VizTransect
   VizTransect.runtime_setup
   VizTransect.run
```

### feature_masks

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.feature_masks

.. autosummary::
   :toctree: generated/

   ComputeOceanFeatureMasksStep
   ComputeOceanFeatureMasksStep._open_mesh_dataset
   ComputeOceanFeatureMasksStep._write_mask_dataset
   OceanFeatureMasksTask
   add_feature_mask_tasks
```

### geostrophic

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.geostrophic

.. autosummary::
   :toctree: generated/

   add_geostrophic_tasks

   Geostrophic
   Geostrophic.configure

   init.Init
   init.Init.run

   forward.Forward

   analysis.Analysis
   analysis.Analysis.exact_solution
   analysis.Analysis.get_output_field

   viz.Viz
   viz.Viz.run
```

### horiz_press_grad

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.horiz_press_grad

.. autosummary::
   :toctree: generated/

   add_horiz_press_grad_tasks

   task.HorizPressGradTask
   task.HorizPressGradTask.configure

   resting_state_task.HorizPressGradRestingStateTask
   resting_state_task.HorizPressGradRestingStateTask.configure

   column.get_array_from_mid_grad
   column.get_pchip_interpolator
   column.get_pchip_layer_mean

   edge.edge_delta
   edge.edge_mean

   eos_expansion.specvol_coefficients
   eos_expansion.edge_expansion
   eos_expansion.edge_specvol
   eos_expansion.edge_specvol_layer_mean

   finite_volume.centered_shift
   finite_volume.centered_shift_accumulated
   finite_volume.shift_increments
   finite_volume.hpga_from_shift
   finite_volume.hydrostatic_scale
   finite_volume.matched_pressure_pieces
   finite_volume.layer_containing_pressure
   finite_volume.delta_specvol_at_pressure
   finite_volume.anchor_difference
   finite_volume.column_scan
   finite_volume.scan_increments
   finite_volume.layer_mean_difference
   finite_volume.finite_volume_hpga

   reconstruction.linear_slope
   reconstruction.layer_deviation
   reconstruction.reconstruct

   metrics.get_internal_edge
   metrics.rms
   metrics.power_law_fit
   metrics.write_metric_dataset
   metrics.format_value_list
   metrics.format_value_error_pairs

   reference.ReferenceColumn
   reference.ReferenceColumn.specvol
   reference.ReferenceColumn.dalpha_dx
   reference.ReferenceColumn.hpga
   reference.ReferenceColumn.layer_mean_hpga

   init.Init
   init.Init.run
   init.Init.build_column_state

   forward.Forward
   forward.Forward.setup

   analysis.Analysis
   analysis.Analysis.setup
   analysis.Analysis.run

   resting_analysis.RestingAnalysis
   resting_analysis.RestingAnalysis.setup
   resting_analysis.RestingAnalysis.run
   resting_analysis.sweep_suffix
```

### ice_shelf_2d

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.ice_shelf_2d

.. autosummary::
   :toctree: generated/

   add_ice_shelf_2d_tasks

   default.Default

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config

   init.Init
   init.Init.run

   validate.Validate
   validate.Validate.run

   viz.Viz
   viz.Viz.run
```

### isomip_plus

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.isomip_plus

.. autosummary::
   :toctree: generated/

   add_isomip_plus_tasks

   IsomipPlusTest

   cell_count.estimate_cell_count

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config

   init.Init
   init.Init.setup
   init.Init.run

   mesh.CullMesh
   mesh.CullMesh.run
   mesh.PlanarMesh
   mesh.PlanarMesh.run
   mesh.xy.add_isomip_plus_xy

   projection.get_projection_string
   projection.get_projections

   ssh_forward.SshForward
   ssh_forward.SshForward.compute_cell_count
   ssh_forward.ThinFilmSshForward
   ssh_forward.ThinFilmSshForward.dynamic_model_config

   topo.TopoMap
   topo.TopoMap.run
   topo.TopoRemap
   topo.TopoRemap.run
   topo.TopoScale
   topo.TopoScale.run
   topo.calving.calve_thin_ice

   validate.Validate
   validate.Validate.run

   viz.Viz
   viz.Viz.run

   xtime.get_record_times
```

### frazil

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.single_column.frazil

.. autosummary::
   :toctree: generated/

   Frazil
   Frazil.configure
   MeltingAnalysis
   MeltingAnalysis.run
```

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.single_column

.. autosummary::
   :toctree: generated/

   frazil.init.FrazilInit
   frazil.init.FrazilInit._compute_temperature_salinity

   frazil.one_layer.FrazilOneLayer
   frazil.one_layer.FrazilOneLayer.configure

   frazil.one_layer.viz.OneLayerViz
   frazil.one_layer.viz.OneLayerViz.run

   frazil.melting_short.FrazilMeltingShort
   frazil.melting_short.FrazilMeltingShort.configure

   frazil.melting_short.viz.MeltingShortViz
   frazil.melting_short.viz.MeltingShortViz.run

   forward.Forward
   forward.Forward.dynamic_model_config
```

### inertial_gravity_wave

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.inertial_gravity_wave

.. autosummary::
   :toctree: generated/

   add_inertial_gravity_wave_tasks

   InertialGravityWave

   analysis.Analysis
   analysis.Analysis.exact_solution

   exact_solution.ExactSolution
   exact_solution.ExactSolution.ssh
   exact_solution.ExactSolution.normal_velocity

   forward.Forward
   forward.Forward.compute_cell_count

   init.Init
   init.Init.run

   viz.Viz
   viz.Viz.run
```

### internal_wave

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.internal_wave

.. autosummary::
   :toctree: generated/

   add_internal_wave_tasks

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config

   init.Init
   init.Init.run

   viz.Viz
   viz.Viz.run

   default.Default

   rpe.Rpe
   rpe.Rpe.configure
   rpe.analysis.Analysis
   rpe.analysis.Analysis.run
```


### manufactured_solution

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.manufactured_solution

.. autosummary::
   :toctree: generated/

   add_manufactured_solution_tasks

   ManufacturedSolution

   analysis.Analysis
   analysis.Analysis.exact_solution
   analysis.Analysis.convergence_parameters

   exact_solution.ExactSolution
   exact_solution.ExactSolution.ssh
   exact_solution.ExactSolution.normal_velocity

   forward.Forward
   forward.Forward.compute_cell_count

   init.Init
   init.Init.run
   init.Init.setup

   viz.Viz
   viz.Viz.run
```

### merry_go_round

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.merry_go_round

.. autosummary::
   :toctree: generated/

   add_merry_go_round_tasks

   default.Default
   default.viz.Viz
   default.viz.Viz.setup
   default.viz.Viz.run

   forward.Forward
   forward.Forward.compute_cell_count
   forward.Forward.setup
   forward.Forward.dynamic_model_config

   init.Init
   init.Init.setup
   init.Init.run

   analysis.Analysis

   viz.Viz
   viz.Viz.setup
   viz.Viz.run
```

### mixed_layer_eddies

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.mixed_layer_eddies

.. autosummary::
   :toctree: generated/

   add_mixed_layer_eddies_tasks

   init.Init
   init.Init.setup
   init.Init.run
   init.Init.init_tracers
   init.read_itp77_salinity
   init.compute_background_salinity
   init.compute_density_anomaly

   forward.Forward
   forward.Forward.setup
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config

   diagnostics.get_frontal_lines
   diagnostics.get_frontal_cell_mask
   diagnostics.get_flux_thickness
   diagnostics.get_density
   diagnostics.get_geom_thickness
   diagnostics.get_z_mid
   diagnostics.compute_mu
   diagnostics.compute_buoyancy_gradient
   diagnostics.compute_line_overturning
   diagnostics.compute_line_interface_depths
   diagnostics.compute_eddy_overturning
   diagnostics.fit_mu_amplitude
   flux.analyze_combined_flux
   flux.get_snapshot_days
   flux.compute_combined_flux
   diagnostics.compute_fk11_stream_function
   diagnostics.compute_model_stream_function
   diagnostics.get_consistent_edges
   diagnostics.compute_potential_energy
   diagnostics.compute_mixed_layer_n2

   viz.plot_surface_salinity

   resolved.Resolved
   resolved.analysis.Analysis
   resolved.analysis.Analysis.run

   coarse.Coarse
   coarse.verify.Verify
   coarse.verify.Verify.run

   comparison.Comparison
   comparison.analysis.Analysis
   comparison.analysis.Analysis.run
```

### overflow

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.overflow

.. autosummary::
   :toctree: generated/

   add_overflow_tasks

   smoke_test.SmokeTest

   forward.Forward
   forward.Forward.dynamic_model_config
   forward.Forward.compute_cell_count

   init.Init
   init.Init.setup
   init.Init.run

   init_utils.build_overflow_mesh
   init_utils.compute_bottom_depth
   init_utils.compute_initial_density
   init_utils.compute_initial_temperature

   pstar_init.PStarInit
   pstar_init.PStarInit.setup
   pstar_init.PStarInit.run
   pstar_init.PStarInit.init_tracers

   rpe.Rpe
   rpe.Rpe.configure

   rpe.analysis.Analysis
   rpe.analysis.Analysis.run

   viz.Viz
   viz.Viz.run

```

### realistic_global

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global

.. autosummary::
   :toctree: generated/

   add_realistic_global_tasks

   mesh_info.estimate_cell_count
   mesh_info.estimate_ocean_cell_count

   models.model_subdir
   models.get_configured_model
   models.replace_steps
```

### realistic_global.cavities

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.cavities

.. autosummary::
   :toctree: generated/

   check_cavities_supported
   copy_antarctic_boundary_convention
   get_antarctic_boundary_convention
   has_ice_shelf_cavities
```

### realistic_global.mesh_configs

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.mesh_configs

.. autosummary::
   :toctree: generated/

   add_realistic_global_mesh_config
   get_realistic_global_mesh_config
   get_mesh_config_names
   get_unified_twin
```

### realistic_global.forcing.jra55

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.forcing.jra55

.. autosummary::
   :toctree: generated/

   Jra55
   get_jra55_steps

   Jra55StressStep
   Jra55StressStep.setup
   Jra55StressStep.run

   stress.wind_stress

   Jra55VizStep
   Jra55VizStep.setup
   Jra55VizStep.run
```

### realistic_global.forcing.shortwave_extinction

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.forcing.shortwave_extinction

.. autosummary::
   :toctree: generated/

   get_shortwave_extinction_steps

   ShortwaveExtinctionProductStep
   ShortwaveExtinctionProductStep.setup
   ShortwaveExtinctionProductStep.run

   product.compute_extinction
   product.monthly_insolation
```

### realistic_global.analysis_output

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.analysis_output

.. autosummary::
   :toctree: generated/

   add_realistic_global_analysis_output_tasks

   AnalysisOutput
   AnalysisOutput.configure

   AnalysisOutputForward
   AnalysisOutputForward.setup
   AnalysisOutputForward.dynamic_model_config

   forward.get_monthly_filenames

   AnalysisRestart

   AnalysisRestartStep
   AnalysisRestartStep.setup
   AnalysisRestartStep.dynamic_model_config

   AnalysisRestartValidate
   AnalysisRestartValidate.run

   restart.get_analysis_restart_filenames
   restart_validate.compare_datasets_exactly

   SamplingConvergence

   SampledForward
   SampledForward.setup
   SampledForward.dynamic_model_config

   SamplingAnalysis
   SamplingAnalysis.run

   sampling.get_sampling_mean_filenames
   sampling_analysis.fit_order
   sampling_analysis.get_history_fields
   sampling_analysis.get_sample_times
   sampling_analysis.relative_l2_error
   sampling_analysis.relative_max_difference
   sampling_analysis.select_period
   sampling_analysis.weighted_mean
   start_time.check_start_time
```

### realistic_global.restart

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.restart

.. autosummary::
   :toctree: generated/

   Restart

   restart_step.RestartStep
   restart_step.RestartStep.setup
   restart_step.RestartStep.get_stage
   restart_step.RestartStep.dynamic_model_config
   restart_step.RestartStep.runtime_setup

   validate.Validate
   validate.Validate.run
```

### realistic_global.forward

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.forward

.. autosummary::
   :toctree: generated/

   tasks.add_realistic_global_forward_tasks
   tasks.add_realistic_global_cached_forward_tasks
   tasks.get_cached_initial_condition

   task.RealisticGlobalForward
   task.RealisticGlobalForward.configure
   task.swap_init_model

   forward.Forward
   forward.Forward.set_init_condition
   forward.Forward.setup
   forward.Forward.get_stage
   forward.Forward.get_stats_filename
   forward.Forward.compute_cell_count
   forward.Forward.dynamic_model_config
   forward.add_land_ice_yaml_files

   stage.ForwardStage
   stage.ForwardStage.from_config
   stage.ForwardStage.model_replacements
   stage.ForwardStage.time_step_seconds
   stage.ForwardStage.stats_period
   stage.ForwardStage.stats_filename
   stage.ForwardStage.bottom_drag_options
   stage.ForwardStage.omega_damping_replacements
   stage.ForwardStage.restart_stream_replacements
   stage.ForwardStage.horiz_mixing_options
   stage.ForwardStage.omega_hmix_ratio
   stage.ForwardStage.with_median_reference
   stage.ForwardStage.vert_mixing_options
   stage.ForwardStage.submesoscale_options
   stage.ForwardStage.mpaso_physics_options
   stage.ForwardStage.omega_physics_options
   stage.omega_median_cell_width

   initial_condition.InitialCondition
   initial_condition.InitialCondition.add_input_files
   initial_condition.InitialCondition.get_forcing_filename

   initial_condition.StepInitialCondition
   initial_condition.StepInitialCondition.add_input_files
   initial_condition.StepInitialCondition.for_init_steps

   initial_condition.DatabaseInitialCondition
   initial_condition.DatabaseInitialCondition.add_input_files
   initial_condition.DatabaseInitialCondition.get_forcing_filename

   stats_analysis.StatsAnalysis
   stats_analysis.StatsAnalysis.setup
   stats_analysis.StatsAnalysis.run

   viz.Viz
   viz.Viz.setup
   viz.Viz.run
```

### realistic_global.hydrography.woa23

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.hydrography.woa23

.. autosummary::
   :toctree: generated/

   Woa23
   get_woa23_steps
   select_woa23_antarctic_dataset

   month.get_woa23_month
   month.get_month_abbreviation

   CombineStep
   CombineStep.setup
   CombineStep.run

   ExtrapolateStep
   ExtrapolateStep.setup
   ExtrapolateStep.run

   Woa23VizStep
   Woa23VizStep.setup
   Woa23VizStep.run
```

### realistic_global.init

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.init

.. autosummary::
   :toctree: generated/

   tasks.add_realistic_global_init_tasks

   task.RealisticGlobalInit
   task.RealisticGlobalInit.configure

   steps.get_realistic_init_steps
   steps.init_subdir

   cull_topo.CullTopoStep
   cull_topo.CullTopoStep.setup
   cull_topo.CullTopoStep.run
   cull_topo.cull_topography

   lat_lon_map.LatLonMapStep
   lat_lon_map.LatLonMapStep.setup
   lat_lon_map.LatLonMapStep.constrain_resources
   lat_lon_map.LatLonMapStep.runtime_setup

   woa23_map.Woa23MapStep

   remap_woa23.RemapWoa23Step
   remap_woa23.RemapWoa23Step.setup
   remap_woa23.RemapWoa23Step.run

   jra55_map.Jra55MapStep

   remap_jra55.RemapJra55Step
   remap_jra55.RemapJra55Step.setup
   remap_jra55.RemapJra55Step.run
   remap_jra55.check_no_missing_cells
   remap_jra55.stress_to_cartesian
   remap_jra55.cartesian_to_stress

   shortwave_extinction_map.ShortwaveExtinctionMapStep
   shortwave_extinction_map.ShortwaveExtinctionMapStep.setup
   shortwave_extinction_map.ShortwaveExtinctionMapStep.runtime_setup

   remap_shortwave_extinction.RemapShortwaveExtinctionStep
   remap_shortwave_extinction.RemapShortwaveExtinctionStep.setup
   remap_shortwave_extinction.RemapShortwaveExtinctionStep.run

   pstar_init.RealisticPStarInitStep
   pstar_init.RealisticPStarInitStep.setup
   pstar_init.RealisticPStarInitStep.run
   pstar_init.RealisticPStarInitStep.init_tracers
   pstar_init.estimate_level_count
   pstar_init.shorten_loaded_columns
   pstar_init.compute_land_ice_load
   pstar_init.fill_thin_film_tracers
   pstar_init.add_land_ice_fields

   initial_state.InitialStateStep
   initial_state.InitialStateStep.setup
   initial_state.InitialStateStep.run

   forcing.ForcingStep
   forcing.ForcingStep.setup
   forcing.ForcingStep.run
   forcing.mask_wind_stress_under_land_ice

   viz.VizInitStep
   viz.VizInitStep.setup
   viz.VizInitStep.run
```

### realistic_global.dynamic_adjustment

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.dynamic_adjustment

.. autosummary::
   :toctree: generated/

   tasks.add_realistic_global_dynamic_adjustment_tasks

   task.RealisticGlobalDynamicAdjustment
   task.RealisticGlobalDynamicAdjustment.configure

   steps.get_realistic_dynamic_adjustment_steps
   steps.get_dynamic_adjustment_config
   steps.adjustment_subdir

   schedule.load_schedule_stages
   schedule.excluded_days_in_stage

   checks.check_temperature_max
   checks.check_temperature_min
   checks.check_salinity_max
   checks.check_cfl_max

   summary.Summary
   summary.Summary.run

   validate.StageCheck
   validate.StageCheck.run

   viz.VizDynamicAdjustmentStep
   viz.VizDynamicAdjustmentStep.run
   viz.TracerChange
   viz.tracer_changes
   viz.plot_tracer_changes
```

### realistic_global.ssh_adjustment

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.realistic_global.ssh_adjustment

.. autosummary::
   :toctree: generated/

   tasks.add_realistic_global_ssh_adjustment_tasks

   task.RealisticGlobalSshAdjustment
   task.RealisticGlobalSshAdjustment.configure

   steps.get_realistic_ssh_adjustment_steps
   steps.add_ssh_adjustment_steps
   steps.get_ssh_adjustment_config
   steps.ssh_adjustment_subdir

   forward.SshForward
   forward.SshForward.get_stage
   forward.SshForward.dynamic_model_config

   adjust.RealisticSshAdjustment
   adjust.RealisticSshAdjustment.update_layer_thickness
```

### seamount

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.seamount

.. autosummary::
   :toctree: generated/

   add_seamount_tasks

   analysis.Analysis
   analysis.Analysis.run

   default.Default
   default.Default.configure

   forward.Forward
   forward.Forward.dynamic_model_config
   forward.Forward.compute_cell_count
   forward.forward_step_name

   init.Init
   init.Init.setup
   init.Init.run

   init_utils.compute_target_density
   init_utils.compute_tracers
   init_utils.compute_tracers_linear_in_pressure

   short.Short

   viz.Viz
   viz.Viz.run
```

### single_column

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.single_column

.. autosummary::
   :toctree: generated/

   add_single_column_tasks

   vmix.VMix

   ekman.Ekman
   ekman.analysis.Analysis
   ekman.analysis.Analysis.setup
   ekman.analysis.Analysis.run

   forward.Forward
   forward.Forward.dynamic_model_config

   ideal_age.IdealAge

   inertial.Inertial
   inertial.analysis.Analysis
   inertial.analysis.Analysis.run

   init.Init
   init.Init.run

   conservation_summary.ConservationSummary
   conservation_summary.ConservationSummary.run

   thermo.Thermo
   thermo.analysis.Analysis
   thermo.analysis.Analysis.run

   shortwave_pen.ShortwavePen
   shortwave_pen.analysis.Analysis
   shortwave_pen.analysis.Analysis.run
   shortwave_pen.extinction.Extinction
   shortwave_pen.forward.ShortwavePenForward
   shortwave_pen.viz.Viz
   shortwave_pen.viz.Viz.run

   viz.Viz
   viz.Viz.run
```

### sphere_transport

```{eval-rst}
.. currentmodule:: polaris.tasks.ocean.sphere_transport

.. autosummary::
   :toctree: generated/

   add_sphere_transport_tasks

   SphereTransport
   SphereTransport.configure

   init.Init
   init.Init.run

   forward.Forward

   analysis.Analysis
   analysis.Analysis.convergence_parameters

   mixing_analysis.MixingAnalysis
   mixing_analysis.MixingAnalysis.run

   filament_analysis.FilamentAnalysis
   filament_analysis.FilamentAnalysis.run

   viz.Viz
   viz.Viz.run
```

## Ocean Framework

### Analysis plots

```{eval-rst}
.. currentmodule:: polaris.ocean.analysis_plots

.. autosummary::
   :toctree: generated/

   plot_global_stats
```

### Global statistics

```{eval-rst}
.. currentmodule:: polaris.ocean.global_stats_names

.. autosummary::
   :toctree: generated/

   available_stats
   global_stats_var_names
   discover_fields
   select_global_stats
```

### Conservation utilities

```{eval-rst}
.. currentmodule:: polaris.ocean.conservation

.. autosummary::
   :toctree: generated/

   compute_total_mass
   compute_total_salt
   compute_total_energy
```

### Convergence Tests

```{eval-rst}
.. currentmodule:: polaris.ocean.convergence

.. autosummary::
   :toctree: generated/

   get_resolution_for_task
   get_timestep_for_task

   forward.ConvergenceForward
   forward.ConvergenceForward.compute_cell_count
   forward.ConvergenceForward.dynamic_model_config

   analysis.ConvergenceAnalysis
   analysis.ConvergenceAnalysis.compute_error
   analysis.ConvergenceAnalysis.convergence_parameters
   analysis.ConvergenceAnalysis.exact_solution
   analysis.ConvergenceAnalysis.get_output_field
   analysis.ConvergenceAnalysis.plot_convergence
   analysis.ConvergenceAnalysis.run
   analysis.ConvergenceAnalysis.setup
```
### Spherical Convergence Tests

```{eval-rst}
.. currentmodule:: polaris.ocean.convergence.spherical

.. autosummary::
   :toctree: generated/

   SphericalConvergenceForward
   SphericalConvergenceForward.compute_cell_count
```

### Ice Shelf

```{eval-rst}
.. currentmodule:: polaris.ocean.ice_shelf

.. autosummary::
   :toctree: generated/

   IceShelfTask
   IceShelfTask.configure
   IceShelfTask.setup_ssh_adjustment_steps

   SshAdjustment
   SshAdjustment.run
   SshAdjustment.update_layer_thickness

   SshForward
   SshForward.compute_cell_count
   SshForward.dynamic_model_config

   add_wetting_drying_yaml_files
   compute_freezing_temperature
   compute_land_ice_draft_from_pressure
   compute_land_ice_pressure_from_draft
   compute_land_ice_pressure_from_thickness
   ssh_solve.compute_depth_mean_acceleration
   ssh_solve.solve_for_ssh_change
```

### Ocean Model

```{eval-rst}
.. currentmodule:: polaris.ocean.model

.. autosummary::
   :toctree: generated/

   OceanIOStep
   OceanIOStep.setup
   OceanIOStep.process_inputs_and_outputs
   OceanIOStep.add_produced_file
   OceanIOStep.add_horiz_mesh_input_file
   OceanIOStep.add_vert_coord_input_file
   OceanIOStep.add_init_input_file
   OceanIOStep.add_forcing_input_file
   OceanIOStep.add_output_files_for_ocean_model_input
   OceanIOStep.get_horiz_mesh_filename
   OceanIOStep.get_vert_coord_filename
   OceanIOStep.get_init_filename
   OceanIOStep.get_forcing_filename
   OceanIOStep.open_vert_coord_dataset
   OceanIOStep.map_to_native_model_vars
   OceanIOStep.write_model_dataset
   OceanIOStep.write_horiz_mesh_dataset
   OceanIOStep.write_forcing_dataset
   OceanIOStep.map_from_native_model_vars
   OceanIOStep.open_model_dataset

   OceanModelStep
   OceanModelStep.setup
   OceanModelStep.check_properties
   OceanModelStep.check_cf
   OceanModelStep.constrain_resources
   OceanModelStep.compute_cell_count
   OceanModelStep.map_yaml_options
   OceanModelStep.map_yaml_configs

   omega_runs_on_gpus

   OceanModelFilesMixin

   get_layer_mass
   get_time_since_start
   get_simulation_years
   days_per_year
   get_time_interval_string
```

### Equations of state (EOS)

```{eval-rst}
.. currentmodule:: polaris.ocean.eos

.. autosummary::
   :toctree: generated/

   compute_density
   compute_specvol
   convert_tracer_pair
   convert_tracers
   ct_from_potential_density

   constant.compute_constant_density
   linear.compute_linear_density
   teos10.compute_specvol
   teos10.ct_from_potential_density
```


### Heat content

```{eval-rst}
.. currentmodule:: polaris.ocean

.. autosummary::
   :toctree: generated/

   heat_content.heat_content

```

### Initial state

```{eval-rst}
.. currentmodule:: polaris.ocean.init_state

.. autosummary::
   :toctree: generated/

   layer_thickness_from_geom_interfaces
   apply_min_max_layer_thickness
   add_quiescent_normal_velocity
   add_density_from_specvol
   pressure_for_tracer_conversion
```


### Reference Potential Energy (RPE)

```{eval-rst}
.. currentmodule:: polaris.ocean

.. autosummary::
   :toctree: generated/

   rpe.compute_rpe

```

### Overturning

```{eval-rst}
.. currentmodule:: polaris.ocean.overturning

.. autosummary::
   :toctree: generated/

   get_line_edges
   interp_cell_to_line_edges
   compute_line_transport
   compute_overturning
   bin_line_transport
```

### Surface pressure

```{eval-rst}
.. currentmodule:: polaris.ocean

.. autosummary::
   :toctree: generated/

   surface_pressure.surface_pressure_from_config

```

### Vertical coordinates

```{eval-rst}
.. currentmodule:: polaris.ocean

.. autosummary::
   :toctree: generated/

   vertical.init_vertical_coord
   vertical.bathymetry_holes.fill_max_level_holes
   vertical.diagnostics.geom_thickness_from_ds
   vertical.diagnostics.pseudothickness_from_ds
   vertical.diagnostics.spec_vol_from_ds
   vertical.diagnostics.vert_velocity_top_from_ds
   vertical.diagnostics.vert_pseudo_velocity_from_ds
   vertical.diagnostics.get_z_mid_and_interface
   vertical.diagnostics.depth_from_thickness
   vertical.diagnostics.vertical_coord_from_location
   vertical.diagnostics.surface_relative_vertical_coords
   vertical.diagnostics.location_for_field
   vertical.diagnostics.compute_zint_zmid_from_layer_thickness
   vertical.elevation.VerticalReduction
   vertical.elevation.parse_vertical_reduction
   vertical.elevation.apply_vertical_reduction
   vertical.elevation.get_valid_level_range
   vertical.elevation.elevation_label
   vertical.elevation.range_bound_label
   vertical.elevation.is_whole_column
   vertical.elevation.elevation_range_weights
   vertical.grid_1d.generate_1d_grid
   vertical.grid_1d.write_1d_grid
   vertical.ice_shelf.compute_ice_shelf_top_depth
   vertical.ice_shelf.compute_ice_basins
   vertical.ice_shelf.weighted_percentile
   vertical.ice_shelf.start_columns_at_top_depth
   vertical.partial_cells.alter_bottom_depth
   vertical.partial_cells.alter_ssh
   vertical.sigma.init_sigma_vertical_coord
   vertical.sigma.update_sigma_layer_thickness
   vertical.sigma.compute_sigma_layer_thickness
   vertical.update_layer_thickness
   vertical.zlevel.init_z_level_vertical_coord
   vertical.zlevel.update_z_level_layer_thickness
   vertical.zlevel.compute_min_max_level_cell
   vertical.zlevel.compute_z_level_layer_thickness
   vertical.zlevel.compute_z_level_resting_thickness
   vertical.zstar.init_z_star_vertical_coord
   vertical.zstar.update_z_star_layer_thickness
   vertical.ztilde.z_tilde_from_pressure
   vertical.ztilde.pressure_from_z_tilde
   vertical.ztilde.pressure_from_geom_thickness
   vertical.ztilde.pressure_from_pseudothickness
   vertical.ztilde.pressure_and_spec_vol_from_state_at_geom_height
   vertical.ztilde.geom_height_from_pseudo_height
   vertical.pstar.init_pstar_vertical_coord
   vertical.pstar_init.PStarInitStep
   vertical.pstar_init.PStarInitStep.init_tracers
   vertical.pstar_init.PStarInitStep.run_pstar_init
```
