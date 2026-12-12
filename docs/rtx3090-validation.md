# RTX3090 worker — V1 collection record (2026-12-12)

Source: operator-reported terminal output, not an independently downloaded raw dataset.

- CPU: Intel Core i9-11900, 8 physical cores / 16 logical CPUs; Ubuntu 24.04; Python 3.12.3; GCC/GFortran 13.3.0; Nsight Systems 2026.5.1.161.
- Class C initially failed with a Fortran section type conflict between lhs and njac in work_lhs.f90. Adding -mlarge-data-threshold=1048576 to both -mcmodel=medium compiler/linker flag occurrences resolved it. All five workload binaries passed SHA256 verification. No solver change.
- 36/36 calibration cells passed; variable and short iterations retained as warnings/limitations.
- Formal: 180/180 cells, 108 G, 72 D; 72 SQLite profiles, 180 iteration CSV files, reported disk usage 3.6G. perf_event_paranoid restored to 4.
- Full PMU audit: AUDITED STREAMS 8064 ERRORS 0. This is exception-free audit execution, not proof that every stream has perfect coverage.
- Smoke G median-of-three run medians vs D median-of-two run medians: NB10 69.768 ms vs 70.754 ms (~+1.41%); JC10 38.521 vs 38.550 ms (~+0.07%); BT07 128.439 vs 129.596 ms (~+0.90%). Preliminary, not a full overhead characterization.
- Smoke actual median allocated-stream rates: BT07 D01/D02 197.55/197.56 Hz, JC10 193.40/193.43 Hz, NB10 196.86/197.37 Hz. Reported min coverage rounded to 1.0.
- Additional audit examples: NB08 111.66/112.04 Hz; NB09 66.11/66.43 Hz; NB11 111.09/110.97 Hz; NB12 65.11/65.20 Hz (D02 min coverage 0.999). Requested 1 ms does not mean actual 1000 Hz. Effective sampling varies with configuration.
- The source release retains the original collector and workload manifest; only build flags and documentation are revised. Other nodes require a new build and smoke.
- No raw trace, host IP, credential, full log or binary published. Full cadence distribution and periodicity/prediction analysis remain offline.
