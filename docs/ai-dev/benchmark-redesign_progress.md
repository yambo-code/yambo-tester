# Benchmark mode redesign — progress

Plan: `benchmark-redesign_plan.md`.

## 2026-12-20 — implementation

- `benchmark.py`:
  - definitions: `list_benchmarks`, `load_benchmark` (`set = "benchmark"`);
  - settings merge: defaults, then `tests.toml`, then `config.toml`;
  - parallel strategy: `"*"` roles, `[benchmark.limits]` checked for every node count, Y5/Y6 names;
  - `-i --benchmark` config writer;
  - pw.x quantities (`o-<step>.etot`, `.efermi`, `.magn`);
  - report timers; `collect` writing `summary.csv`.
- `bench_runner.py`:
  - phase shells: `setup`, `module load`, then `exec` of the command;
  - per-phase checks of executables and launcher, plus `yambo -h`, before any step runs;
  - SAVE check against the Yambo major version;
  - local run, with core binding from `resources.build_core_list`;
  - SLURM chain: QE job → init job (`afterok`) → one job per node count (`afterok`), `--dry-run`, `--bench-job`;
  - frozen job `config.toml`;
  - step stdout written to `<step>.stdout` while the step runs.
- `runner.step_arguments`: `options` and `input_flag` (`pw.x -nk 2 -input scf.in`).
- `config.parse_yambo_info`: split out of `get_yambo_info`.
- `test_reference.py`: a missing reference file is skipped when `results.toml` has `missing_references_skip` (benchmarks only).
- CLI: `--benchmark NAME` (alone it overrides `[benchmark] name`), `--list-benchmarks`, `--dry-run`, `--collect DIR`, and the hidden `--bench-job`.
- Data: `benchmarks/GrCo/{PSEUDO,tiny,small,large}` (inputs from `benchmark-scripts/yambo/grco`):
  - Y6 inputs translated from the former `GW_bench` Y6 input; the develop dialect comes from `variants.toml`;
  - QE references of small from the 2026-12-19 Corvina run (QE 7.5, 16 MPI);
  - Y5 QP references of small and large from MaX (`grco-small-ppa` Leonardo DCGP, `grco-large-ppa` Leonardo Booster, Yambo 5.3.0).
- Tests:
  - `tests/test_bench_runner.py`: fake pw.x/p2y/yambo/mpirun; local run from QE and from `save_dir`, SAVE checks, missing executables, phase setup, limits, SLURM dry run, jobs of each phase, collect;
  - `tests/test_benchmark.py`: helpers.
- Fermi energy tolerance 5e-3. The tiny scf on 4 MPI vs the small reference on 16 MPI: etot equal to 1e-8, Fermi energy 2.6655 vs 2.6672 eV (6e-4 relative), magnetization equal.

## Runs

- Tiny, Yambo 5.3.0 (`yambo/5.3.0--openmpi-5.0.8--gcc-14.3.0-xpd4glq`) + QE 7.5 HDF5, 4 MPI x 1 thread, phase modules:
  - run dir `scratch-yt/20261220_155526_grco-tiny-y53/GrCo_tiny`;
  - config `scratch-yt/config/grco-tiny-y53-20261220`;
  - scf 3 min; whole run 1 h 20 min; GW Time-Profile 3674 s (Xo 2971 s, Self Energy 614 s);
  - one failure: on MPI runs p2y writes `== P2Y completed ==` only in `LOG/l_p2y_CPU_<n>`.
    `assert_stdout_or_log_contains` now also reads `LOG/l_<exe>_CPU_1` (generic fix, tested);
  - references of tiny taken from this run: `REFERENCE/QE/o-00_scf.{etot,efermi,magn}`,
    `o-01_nscf.efermi`, `REFERENCE/Y5/o-04_gw.qp`.
- Tiny, Yambo 6 (`yambo6/bin`, 6.0.0 r23880, variant `develop`), from QE
  (`scratch-yt/20261220_171742_grco-tiny-y6/GrCo_tiny`):
  - QE (energies against the tiny references), p2y and init pass;
  - the GW step stops after the Plasmon-Pole accumulation (1 h 25 min) with
    `Self-energies Perdew, Burke & Ernzerhof(X)+... and Plasmon-Pole have different bases`
    (`packages/QP/QPN_driver.F`). `BASIS_SE_create` widens the QP states at K 1 for degeneracy
    (`38-39,44-45 -> 37-40,43-45`) for the PPA self-energy but not for V_xc: a Yambo 6 bug of
    this build, not of the tester;
  - no Y6 reference yet. Decision of the user (2026-12-20): keep the Y6 inputs as they are
    (same QP states as Y5) and wait for a fix in Yambo 6; the missing Y6 references are skipped.
- Tiny, Yambo 5.3.0 from `save_dir` (the SAVE of the first run,
  `scratch-yt/20261220_171822_grco-tiny-y53-save/GrCo_tiny`): QE and init skipped, SAVE linked,
  QP and report references PASSED; Time-Profile 4339 s (it ran next to the Y6 run).
- Step stderr: the stderr of `setup` and `module load` now goes to `<step>.env.log`, so a failed
  step shows the error of the code instead of the module messages.
- Large, QE references (2026-12-20): QE 7.6 GPU (`opt/q-e/7.6-gpu-cuda`, CUDA Fortran, 2 MPI x
  4 threads, 2 TITAN V, `-nk 2`), in `tmp/agents/yambo-tester-grco-large-qe-ref`:
  - scf 1 min 52 s: etot -1249.41433603 Ry, Fermi 2.6052 eV, magnetization 5.82;
  - nscf with 2000 bands: Fermi 2.6055 eV, bands done in ~35 min; stopped while writing the
    wave functions (~105 GB, more than the free space of `/scratch`). An nscf with 100 bands
    gives the same Fermi energy (2.6055), as tiny (500 bands) and small (2000) do (2.6667);
  - these four values are `large/REFERENCE/QE/o-00_scf.{etot,efermi,magn}` and `o-01_nscf.efermi`.
  - Note for cluster runs of large: the nscf `outdir` needs ~110 GB.
