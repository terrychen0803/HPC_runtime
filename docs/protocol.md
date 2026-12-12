# HPC Pilot V1 — research protocol

## Design and collection

- 36 configurations, 12 base algorithm/size groups. N-body: direct softened all-pairs gravity, FP64 kick-drift-kick leapfrog, dt=0.001, fixed seeded initialization. Jacobi: FP64 2D five-point update, fixed boundaries and double buffers. BT: NASA NPB 3.4.4 OpenMP, native measured ADI loop with timing hooks. No artificial gaps or repeated short BT runs.
- 4/8/16 explicit OpenMP threads, no quota. taskset pins only the workload, not the worker/profiler; physical cores first, then siblings. Record actual topology and affinity. System-wide PMU is not process-attributed.
- G: 3 repeats, 60 s deadline, no Nsight. D: 2 repeats, 35 s deadline, PMU trace, 100 ms process telemetry, 1 s node telemetry, optional best-effort Netdata. Deadlines include application initialization; stop after a complete iteration; allow native BT completion. Watchdog adds 180 s for in-flight work. Calibration is separate: one G, 8 s.
- First three iterations flagged warm-up. CLOCK_MONOTONIC nanosecond timestamps recorded in iterations.csv. Each iteration timing excludes CSV logging, but logging still perturbs execution. Worker records Unix and monotonic anchors. Post-cutoff iterations stay in raw file but are excluded from causal prefixes/labels. Fewer than five post-warm-up complete iterations or CV >5% are warnings, not automatic failures.
- PMU events 0–6: Reference Cycles, CPU Cycles, Instructions Retired, Cache Misses (LLC), Cache References (LLC), Branch Misses, Branch Instructions. Nsight Systems --event-sample=system-wide --cpu-core-events=0,1,2,3,4,5,6 --event-sampling-interval=1 --cpuctxsw=process-tree. The legacy --cpu-core-events option is deprecated but supported on validated Nsight version. No silent migration to a different metric API.
- NPB timing patch is fail-closed on unexpected source pattern. A natural completion must pass official numerical verification. Deadline-bounded BT does not complete official verification; N-body/Jacobi have only finite/bounded sanity checks. These are performance traces, not certified NPB scores.

## Raw output schema

Run-level: run_config.json (host, manifest/source/binary hashes, Nsight path, timings, affinity), environment.json, collection_summary.json, cell_metrics.csv.

Per cell: cell.json, launcher.json, launcher.log, launch_info.json, workload.log, iterations.csv, summary.json, acceptance.json. D adds profile.nsys-rep, profile.sqlite, pmu_inventory.json, process_metrics.csv, node_metrics.jsonl, optional netdata.json. Iteration columns: iteration_id,start_monotonic_ns,end_monotonic_ns,duration_ns,warmup_flag.

Audit: pmu_cadence.csv and pmu_audit_errors.json. SQLite tables: TARGET_INFO_SESSION_START_TIME (utcEpochNs, systemClockNs); TARGET_INFO_PERF_METRIC; TARGET_INFO_COMPONENT; PERF_EVENT_SOC_OR_CPU_RAW_EVENT (start,end,componentId,eventId,count). Raw event counts are interval values; align time origin using worker anchors. Audit checks clock alignment discrepancy >20 ms, reports cadence, coverage, overlap and sample counts. Audit ERRORS counts caught exceptions, not all quality problems. Explicitly check missing/low coverage, jitter, and usable interval count. No inference of 1 kHz from the requested setting.

## Proposed offline analysis (not yet implemented or validated)

1. Dataset integrity, per-run iteration stability and between-repeat reproducibility. Construct stable labels using three independent G runs; distinguish stable and unstable cases; do not use a single preliminary median as a proven stationary label.
2. Compare D vs G iteration time and dispersion over comparable iteration regions; do not compare full wall times when iteration counts differ. Report instrumentation and profiling overhead separately where possible.
3. Analyze actual PMU cadence and support for 5/10/20/50/100/500 ms grids using overlap-weighted raw intervals. Fine rebinning does not create finer observations. Report coverage and per-stream cadence.
4. Oracle boundary analysis: align D intervals with actual D iteration timestamps only for offline evaluation; quantify within-iteration shape and repeat similarity, phase contrast, and null controls. A constant hardware signal cannot identify an iteration boundary.
5. Blind period detection (ACF, PSD, etc.) without iteration timing as input; compare detected periods with D timestamps, including harmonic ambiguities and reproducibility across D01/D02. Reject unsupported periods; report abstention coverage, false positives, and multiple testing as appropriate.
6. Hardware-only prediction of G stable iteration time using causal 2/5/10/20/30-second prefixes. Separate direct period estimates, statistical baselines and learned models. No application metadata, D timestamps, future samples or target-derived window selection in prediction features. Split by base algorithm/size group; repeats, thread variants and prefix windows must not cross folds. Report MAPE/MdAPE, coverage and uncertainty. 36 configs/12 groups is a pilot, not broad generalization evidence.
7. Preserve FFmpeg as a non-regular workload control; compare fairly with actual time-resolution limitations and differing target definitions. Do not claim periodicity or predictive accuracy until measured.

## Portability and reproducibility

Keep the same manifest and code on each node, build locally, record git revision and binary hashes. Different physical-core counts, hybrid topology, SIMD instructions, PMU availability and Nsight versions change actual measurements. Record them instead of silently modifying settings. No cross-device inference claim in V1. GB10 as an analysis host does not imply its ARM PMU supports this x86 collector. Raw datasets and external NASA sources remain outside Git.
