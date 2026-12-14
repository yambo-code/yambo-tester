# Parallel Workflow Execution Progress

Plan: `docs/ai-dev/parallel-workflows_plan.md`.

## Checklist

- [x] 1. Plan and progress documents.
- [x] 2. Core pool (`resources.py`): CPU list parsing, `auto` detection, acquire/release.
- [x] 3. MPI launcher flags (`launcher.py`): flavour detection, binding arguments, escape hatch.
- [x] 4. Dependency graph and scheduler (`parallel.py`).
- [x] 5. Child entry point, console redirection, slot-exceeded step skip.
- [x] 6. Console output: progress lines, per-workflow blocks, final summary.
- [x] 7. Parallel tarball downloads.
- [x] 8. Tests.
- [x] 9. Documentation (`README.md`, `docs/platforms.md`, `AGENTS.md`).
- [x] Verification on Corvina (Yambo 5.3.0 and the Yambo 5.4 GPU build), serial run unchanged.

## Log

### 2026-12-02 (step 1)

- Discussion with the user. Agreed: `--parallel` flag, off by default, reading a `[parallel]`
  table of `config.toml` with CLI overrides (`--max-cores`, `--cores`, `--no-bind`); one child
  process per workflow; fixed core slot `nprocs x thrs` per workflow, with steps needing more
  cores skipped; disjoint core binding, `auto` core detection and parallel downloads in scope;
  GPUs, per-step reservation and SLURM out of scope for now.
- Starting point: an earlier design discussion (resource pool, per-MPI binding flags, escape
  hatch for custom `mpi_launcher` wrappers), adapted to the process-per-workflow model.
- Findings that shaped the plan: `run_pytest()` calls `pytest.main()` in-process (not
  thread-safe); Open MPI binds from core 0 by default, so concurrent `mpirun` calls collide
  without disjoint core sets; `download_workflow_tarball()` already returns a `Popen`;
  Si_bulk/GW-RUNTIME has steps with `nprocs` 3 and 4 that a 2-core slot will skip.
- Plan and progress files written. No code changes yet.

### 2026-12-02 (step 2)

- New `src/yambo_tester/resources.py`:
  - `parse_cpu_list()` / `format_cpu_list()` for Linux CPU lists ("0-3,8");
  - topology from `/sys/devices/system/cpu/cpu*/topology` (`physical_package_id`,
    `core_id`): the pool keeps one logical CPU per physical core (the first hyperthread),
    so a slot never puts two ranks on sibling hyperthreads. Corvina: 32 logical CPUs,
    16 cores, siblings `N` and `N+16`; the pool is `0-15`;
  - `detect_busy_cpus()`: per-CPU load from two `/proc/stat` samples (default 1 s, threshold
    50 %), plus the affinity set of user processes bound to a subset of the CPUs that used CPU
    time in the window. Kernel threads (empty `/proc/<pid>/cmdline`, e.g. `irq/N-nvidia`)
    are ignored: they are per-CPU by design and made idle CPUs look busy;
  - `build_core_list(spec)`: `"auto"` drops every physical core with a busy hyperthread;
    an explicit list must be inside the affinity of `yambo-tester` and collapses siblings;
  - `CorePool`: `acquire(n)` prefers consecutive CPUs on one socket, then any CPUs on one
    socket, then spreads over sockets; `release()`.
- `tests/test_resources.py`: 9 tests with fake `/proc` and `/sys` trees (parsing, topology,
  load, pinned and kernel-thread processes, auto and explicit lists, acquire/release).
- Checked on Corvina: idle machine -> `auto` = `0-15` in about 1 s; with a busy loop pinned
  to CPU 5 and one on CPU 25 (sibling of core 9), `auto` = `0-4,6-8,10-15`.
- Not yet wired into the CLI or the runner (steps 3-5).

### 2026-12-02 (step 3)

- New `src/yambo_tester/launcher.py`:
  - `detect_mpi_flavour(launcher)` (cached): `srun` by name; a script whose name is not an MPI
    launcher name (`mpirun`, `mpiexec`, `orterun`, `prterun`) is a user wrapper (e.g.
    `mpirun_cores`), no flags added; otherwise `<launcher> --version` -> `openmpi5`, `openmpi4`
    (HPC-X) or `unknown`. HPC-X's own `mpirun` is a bash script (`env.sh`), so "is a script"
    alone cannot identify a wrapper;
  - `binding_args(flavour, cpus, thrs)` returns `(prefix, mpi_args)`.
- Flags checked on Corvina with `--report-bindings` and `taskset -cp` run inside the ranks:

  | Stack | 1 thread per rank | threads per rank > 1 |
  | --- | --- | --- |
  | Open MPI 5.0.8 (gcc) | `--map-by pe-list=4,5:ordered --bind-to core` -> rank 0 on `4,20`, rank 1 on `5,21` | `--map-by pe-list=4,5,6,7:PE=2 --bind-to core` -> both ranks on `4-7,20-23` |
  | HPC-X 4.1.7 (nvhpc) | `--cpu-list 4,5 --bind-to cpu-list:ordered` -> `4`, `5` | `--cpu-list 4,5,6,7 --bind-to cpu-list` -> both on `4-7,20-23` |
  | no MPI / unknown MPI | `taskset -c <cpus>` before the command | same |

  With threads no form gave each rank its own `thrs` cores: Open MPI 5 `:ordered:PE=2` leaves
  one core per rank, and HPC-X rejects `PE` with a `cpu-list` binding ("conflicting binding
  policy"). Every rank is therefore bound to the whole workflow slot, which still keeps
  concurrent workflows on disjoint cores.
- `runner.build_run_command(run, parameters, cpus=None)`: binding only when `cpus` is given
  and `parameters['bind']` is not false; without `cpus` the command is unchanged (serial mode).
- `tests/test_launcher.py`: 16 tests (version parsing, srun/wrapper/HPC-X script detection,
  cache, flags per flavour with and without threads, `build_run_command` with and without
  `cpus`, no-MPI `taskset`, `bind = false`).
- Still to do in later steps: the warning when no binding is possible (wrapper, `srun`), and
  the `bind` option in `config.toml` / `--no-bind`.

### 2026-12-02 (step 4)

- New `src/yambo_tester/parallel.py`:
  - `workflow_dependencies(workflows, requires_of)`: the workflow each one waits for, taken
    from the run order of `expand_workflow_requirements()` (which already adds the required
    workflows);
  - `run_workflows_in_parallel(workflows, dependencies, pool, slot, executor, run_workflow,
    on_event)`: starts ready workflows in run order while the `CorePool` gives a slot,
    waits with `wait(FIRST_COMPLETED)`, releases the slot, and calls
    `on_event("started"/"finished", ...)` in the parent. A dependent starts after its
    required workflow whatever the outcome (the child marks its steps with `-9996`). An
    exception from a child is stored as that workflow's result and does not stop the others.
    It fails early when a slot is larger than the pool, or when pending workflows wait for a
    workflow that is not scheduled. On Ctrl-C it cancels queued futures and re-raises;
    running children receive the same SIGINT from the terminal.
  - The executor and the per-workflow function are arguments, so the scheduler is tested
    without Yambo; the CLI will pass a `ProcessPoolExecutor` and the child entry point of
    step 5.
- `tests/test_parallel.py`: 6 tests (dependency map, DFT before GW with independent
  workflows concurrent, peak concurrency = cores // slot with disjoint CPU sets and run
  order kept, failed DFT releases its slot and its GW still starts, early errors, a real
  `ProcessPoolExecutor` run). Repeated 5 times: stable.
- Not yet wired into the CLI: `[parallel]` options, `--parallel` and the child entry point
  come with step 5.

### 2026-12-02 (step 5)

- Configuration: `PARALLEL` defaults in `config.py` merged with the `[parallel]` table of
  `config.toml` (`max_cores = 0`, `cores = "auto"`, `busy_threshold = 50`, `bind = true`);
  the packaged `data/config.toml` (and so `yambo-tester -i`) has the table. CLI group
  "parallel mode": `--parallel`, `--max-cores`, `--cores`, `--no-bind`; the last three
  override `[parallel]`, `--parallel` sets `parameters['parallel']`.
- `cli.main()`: the per-workflow parameters (a required workflow runs in full with
  `--runlevel`) are computed once and used by both the serial loop and `run_parallel()`.
  Without `--parallel` the serial loop is unchanged.
- `parallel.py`:
  - `build_pool()`: core list from `build_core_list()`, cut to the first `max_cores`,
    slot = `step_cores({}, parameters)` (global `nprocs` x `thrs`), fails early when the
    slot is larger than the pool; warns when no binding is possible (`bind = false`,
    wrapper or `srun` launcher);
  - `run_workflow_child()`: in the child process, stdout/stderr (also at file-descriptor
    level) and the main logger go to `<scratch>/<label>/<system>_<workflow>.console.log`,
    then the serial path `setup_rundir` / `run_test(cpus=...)` / `run_pytest` runs;
  - `run_parallel()`: `ProcessPoolExecutor(max_workers=cores // slot,
    max_tasks_per_child=1)` (a fresh process per workflow, spawn start method),
    `functools.partial` task, start/finish lines and the console block of each finished
    workflow through the main logger (console and `yambo_tester.log`).
- `log.setup_stream_logger()`: main logger writing only to a stream (the console file).
- `runner.step_cores()` and the slot check in `run_test(cpus=...)`: a step needing more
  cores than the slot is recorded with `SLOT_EXCEEDED_RETURNCODE = -9994`,
  `skip_reason = "parallel-slot-exceeded"` and a message; its dependents follow the
  existing `step_skip_message()` propagation; `test_reference.py` reports it as skipped.
- Tests (`tests/test_parallel.py`, now 10): `step_cores`, slot-exceeded skip and its
  dependents (and no check in serial mode), CLI options, `build_pool` limits and errors.
  `pytest`: 237 passed, 2 skipped.
- Run on Corvina (Yambo 5.3.0, `OPENBLAS_CORETYPE=Haswell`, `nprocs = 2`, `thrs = 1`,
  `max_cores = 8`, `[tests]` C6H3Cl3 GW-OPTICS, H2 OPTICS, He DFT, AlAs DFT):
  - pool `0-7`, 4 workflows at once; the four DFT started together on cores 0-1, 2-3,
    4-5, 6-7; H2/OPTICS started on 2-3 right after H2/DFT, C6H3Cl3/GW-OPTICS on 0-1 after
    C6H3Cl3/DFT;
  - `taskset -cp` on the running `yambo` ranks: `0,16` / `1,17` (C6H3Cl3) and `2,18` /
    `3,19` (H2), disjoint;
  - console: one block per finished workflow, no interleaving;
  - AlAs/DFT 8 passed + 1 xfailed, H2/DFT, He/DFT, C6H3Cl3/DFT 9 passed, H2/OPTICS 35
    passed; C6H3Cl3/GW-OPTICS 43 passed, 5 failed (ALDA spectra `o-02_ALDA_diago*`,
    `o-03_ALDA_haydo`). The same 5 fail in a serial run with `nprocs = 2`: the C6H3Cl3 Y5
    references come from a 1-task run and the ALDA spectra change with the MPI task count
    (e.g. Re alpha -0.7095 vs -0.8688 near a zero crossing). Not a parallel-mode issue;
    to be handled in the C6H3Cl3 workflow.
- For step 6: the `[k/N]` counter of the "finished" lines counts finished workflows, which
  reads oddly next to the "started" numbering; use the workflow's own index, and add the
  final summary table.

### 2026-12-02 (step 6)

- `parallel.py`:
  - `[i/N]` is now the workflow's position in the run order, on both its "started" and
    "finished" lines (`[2/4] H2/OPTICS started on cores 0-1`,
    `[2/4] H2/OPTICS finished in 0.3 min: OK, 35 passed`);
  - the child returns passed/failed/skipped counts read from `pytest-report.xml`
    (`junit_counts()`; xfail counts as skipped); `outcome()` gives OK / FAILED / ERROR
    (exception in the child);
  - `summary_table()`: one row per workflow in run order (cores, minutes, counts, status;
    `NOT RUN` for workflows never started), logged at the end, also after Ctrl-C: the
    scheduler now fills a `results` dict passed by the caller, so finished workflows are
    kept when it is interrupted.
- Tests: `junit_counts`, `outcome`/`format_counts`, `summary_table` (13 in
  `tests/test_parallel.py`); `pytest`: 240 passed, 2 skipped.
- Run on Corvina (H2 OPTICS, He DFT, AlAs DFT, 2 cores per workflow, `max_cores = 8`):
  H2/DFT, He/DFT and AlAs/DFT started together; H2/OPTICS started on the cores freed by
  H2/DFT; every console block printed whole when its workflow ended; summary:

  ```text
  Workflow   Cores  Time     Passed  Failed  Skipped  Status
  ---------  -----  -------  ------  ------  -------  ------
  H2/DFT     0-1    0.0 min  9       0       0        OK
  H2/OPTICS  0-1    0.3 min  35      0       0        OK
  He/DFT     2-3    0.0 min  9       0       0        OK
  AlAs/DFT   4-5    0.0 min  8       0       1        OK
  ```

### 2026-12-02 (step 7)

- Correction to the plan: `download_workflow_tarball()` does not return a running `Popen`:
  `download.wget()` waits for `wget` (`communicate()`), so a download blocks. Concurrent
  downloads use a `ThreadPoolExecutor` instead (I/O only, at most `MAX_DOWNLOADS = 4`).
- `parallel.download_tarballs(workflows, workflow_parameters, logger)`: fetches every
  missing tarball before any workflow starts (workflows with `requires`, unsupported
  versions and cached tarballs are skipped by `download_workflow_tarball()`); after all
  downloads end, a failure removes the partial file left by `wget -O` and raises one error
  naming every failed workflow. Called by `run_parallel()` and by `--download_only
  --parallel`; serial `--download_only` is unchanged.
- Test: 3 tarballs fetched at the same time, the `requires` workflow skipped, a failed
  download removed and reported (`tests/test_parallel.py`, 14 tests; `pytest`: 241 passed,
  2 skipped).
- Corvina, empty cache, He/AlAs/hBN/Iron_Without-SOC/PA_chain DFT plus hBN GW (12 MB):
  `--parallel --download_only` 13.5 s, serial `--download_only` 13.1 s; all five
  sha256 match `tests.toml`. No gain here: the link to media.yambo-code.eu gives about
  1 MB/s in total, so the transfer is bandwidth-bound and concurrency does not help.
  Concurrent downloads only help when each transfer is latency-bound.

### 2026-12-02 (steps 8 and 9)

- Step 8: the unit tests were written with each step (`tests/test_resources.py` 9,
  `tests/test_launcher.py` 16, `tests/test_parallel.py` 15). Added the end-to-end
  validation case: a step skipped for exceeding its slot, run through the packaged
  pytest validation, is reported as skipped with "Step skipped in parallel mode: needs 4
  cores, workflow slot has 2" (no failure for its missing outputs). `pytest`: 242 passed,
  2 skipped.
- Step 9:
  - `README.md`: new "Parallel Execution" subsection (activation, `[parallel]` table and
    CLI overrides, core pool, binding per MPI and when it is not possible, slot-exceeded
    steps, dependencies, downloads, console output and summary); TODO item ticked;
  - `docs/platforms.md` (Corvina): pool `0-15`, use plain `mpirun` (not a binding
    wrapper), typical `nprocs = 2`, `thrs = 1`, `max_cores = 8`, OpenBLAS variable still
    needed;
  - `AGENTS.md` repository map: `parallel.py`, `resources.py`, `launcher.py`.
- Still open: the final verification item (full default `[tests]` selection with
  `--parallel` compared with a serial run of the same selection, and a check with the
  Yambo 5.4 GPU build / HPC-X).

### 2026-12-02 (verification)

- Default `[tests]` selection of the packaged `config.toml` (12 workflows), Yambo 5.3.0
  (gcc stack, Open MPI 5.0.8), `OPENBLAS_CORETYPE=Haswell`, `nprocs = 2`, `thrs = 1`,
  `mpi_launcher = "mpirun"`; parallel run with `max_cores = 8`, then a serial run of the
  same selection (no `--parallel`), one after the other:
  - outcomes: the 203 pytest cases of both runs have identical names and identical
    outcomes (compared case by case from the `pytest-report.xml` files); every workflow OK,
    Al_bulk/ELPH 14 skipped (`ypp` not registered), AlAs/DFT 1 xfail;
  - wall time: parallel 62 s, serial 81 s. The parallel run is bounded by
    PA_chain/PA_chain (about 1.0 min on its own); all other workflows finish within
    20 s. Ordering the longest workflows first would not help here, since that single
    workflow already sets the lower bound;
  - four workflows ran at once on cores 0-1, 2-3, 4-5, 6-7; dependent workflows started on
    freed slots.
- Yambo 5.4 GPU build (nvhpc stack, HPC-X 4.1.7) with `--parallel`, H2 OPTICS, He DFT,
  AlAs DFT: command `mpirun -np 2 --cpu-list 0,1 --bind-to cpu-list:ordered ...`,
  `taskset -cp` on the running ranks `0` and `1`; all workflows OK (AlAs/DFT 2 xfail: the
  whitelisted a2y G-vector ordering, here 5.4 vs the 5.3 reference). The reports say
  `GPU devices: no`: `CUDA_VISIBLE_DEVICES` is not set, so this build ran on the CPU. GPU
  assignment stays out of scope (plan); it is the natural follow-up for the GPU builds.
- Serial mode unchanged: the serial run above uses the new code without `--parallel`;
  its commands carry no binding flags and its results match the parallel run.
- Notes for later: C6H3Cl3/GW-OPTICS ALDA references depend on the MPI task count (step 5;
  the GPU build README also reports BSE+ALDA changes of ~1e-3 between 1 and 2 tasks);
  GPU pool and `CUDA_VISIBLE_DEVICES` per workflow.
