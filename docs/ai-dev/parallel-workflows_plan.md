# Parallel Workflow Execution Plan

Plan for running workflows in parallel. Progress is tracked in
`docs/ai-dev/parallel-workflows_progress.md`. The steps below are implemented one at a time,
each followed by an update of the progress file.

## Context

`yambo-tester` runs the selected workflows one after the other (`cli.main()` loop over
`expand_workflow_requirements()`), each step with `<mpi_launcher> -np N` (`runner.build_run_command()`).
On many-core machines such as Corvina (16 cores) most cores stay idle: a full run with 2 MPI x 1
thread uses 2 cores. README TODO: "Parallel execution of tests".

Goals:
- run independent workflows at the same time, within a user-given core budget
  (e.g. 2 MPI x 1 thread, at most 8 cores -> 4 workflows at once);
- respect workflow dependencies (`requires = "DFT"`: the dependent starts after its DFT);
- keep console output readable: no interleaving between workflows;
- off by default: serial behaviour and output unchanged unless `--parallel` is given.

## Decisions (agreed with the user)

- **Activation**: CLI flag `--parallel` (off by default). When set, options are read from a new
  `[parallel]` table in `config.toml`, each overridable on the command line.
- **Execution model**: one child process per workflow. The parent process owns the scheduler,
  the dependency graph, the core pool, and the console. Children run the unchanged
  `setup_rundir()` / `run_test()` / `run_pytest()` path, so pytest (`pytest.main`, not thread-safe)
  stays in-process inside each child.
- **Core slot**: fixed per workflow, `slot = nprocs x thrs` from the global parameters (`thrs`
  only when Yambo has OpenMP), held from start to end of the workflow. A step whose `nprocs`
  is smaller leaves cores idle; a step whose `nprocs x thrs` exceeds the slot is **skipped** with
  a new skip reason (see step 5).
- **In scope**: disjoint core binding, `auto` core detection, parallel tarball downloads.
- **Out of scope for now**: GPU pool / `CUDA_VISIBLE_DEVICES`, per-step dynamic reservation,
  SLURM/`srun` scheduling (benchmark `--submit` mode is untouched).

## Why binding is required, not optional

Open MPI binds ranks to cores by default starting from core 0. Two concurrent `mpirun -np 2`
both land on cores 0-1 even when the core budget is respected. Each workflow therefore gets a
disjoint core set from the pool, and the launcher pins its ranks to that set. Only the parent
process can hand out disjoint sets: independent wrappers started at the same time would all see
the same cores as free.

## Configuration

New table in `src/yambo_tester/data/config.toml` (and the `-i` template):

```toml
[parallel]                 # used only with --parallel
max_cores = 0              # core budget for all running workflows; 0 = every core in `cores`
cores = "auto"             # "auto", or an explicit list such as "0-7" or "0-3,8-11"
busy_threshold = 50        # auto: a core busier than this (% over ~1 s) is excluded
bind = true                # false: no binding flags (e.g. custom mpi_launcher wrapper)
```

CLI: `--parallel`, `--max-cores N`, `--cores LIST`, `--no-bind`. Validation in
`config.check_parameters()`: fail early if the pool has fewer cores than one slot.
Number of concurrent workflows = `min(max_cores, len(pool)) // slot`.

## Implementation steps

1. **Plan and progress docs** — write `docs/ai-dev/parallel-workflows_plan.md` and
   `docs/ai-dev/parallel-workflows_progress.md` (checklist of steps 2-9, dated log).

2. **Core pool** — new `src/yambo_tester/resources.py`:
   - `parse_cpu_list("0-3,8")`, `available_cpus()` (`os.sched_getaffinity(0)`);
   - `detect_free_cpus(threshold)`: per-CPU load from two `/proc/stat` samples ~1 s apart
     (no `mpstat` dependency), plus cores pinned by running processes of any user
     (`Cpus_allowed_list` in `/proc/<pid>/status` when it is narrower than the full set and the
     process is running/using CPU);
   - `CorePool(cpus)`: `acquire(n) -> list[int] | None` (prefers contiguous cores on one socket,
     via `/sys/devices/system/cpu/cpu*/topology/physical_package_id`), `release(cpus)`.
     Used only by the parent process, so no locking across processes is needed.

3. **MPI launcher flags** — new `src/yambo_tester/launcher.py`:
   - `detect_mpi_flavour(launcher)` from `<launcher> --version` (cached): `openmpi5`,
     `openmpi4` (includes HPC-X), `unknown`; `srun` recognised by name;
   - `binding_args(flavour, cpus, nprocs, thrs)`:
     - Open MPI 5: `--map-by pe-list=<cpus>:ordered --bind-to core`
       (`:PE=<thrs>` with threads),
     - Open MPI 4.1 / HPC-X: `--cpu-list <cpus> --bind-to cpu-list:ordered`
       (threads: `--map-by slot:PE=<thrs> --bind-to core`),
     - unknown MPI or no MPI: prefix the command with `taskset -c <cpus>`,
     - `srun`, `bind = false`, or a custom wrapper as `mpi_launcher` (its `--version` does not
       identify an `mpirun`): no flags, one warning that concurrent workflows may share cores;
   - `build_run_command(run, parameters, cpus=None)` in `runner.py` inserts these args only when
     `cpus` is given; serial mode passes `None` and is unchanged.
   - Also export `OMP_PLACES`/`OMP_PROC_BIND` only if needed after testing (keep out unless a
     measurement shows threads escaping their cores).

4. **Dependency graph and scheduler** — new `src/yambo_tester/parallel.py`:
   - build nodes from `expand_workflow_requirements()` and the `requires` map already computed in
     `cli.main()`; a node is ready when its required workflow finished (success or failure: the
     existing `required_workflow_problem()` / `-9996` path marks dependents in the child);
   - loop: while nodes remain, start ready nodes while the pool can give a slot
     (`concurrent.futures.ProcessPoolExecutor`, `max_workers` = concurrent workflows; the core
     list and parameters are passed as arguments), wait with `wait(FIRST_COMPLETED)`, release
     the slot, print the finished workflow's output (step 6), repeat;
   - the order of ready nodes follows the serial order, so runs stay reproducible;
   - Ctrl-C: cancel pending futures, let running children finish their current `Popen` or kill
     their process group, report what was not run.
   - a required workflow added by `requires` runs in full even with `--runlevel`, as in serial.

5. **Child entry point and oversized steps** — `run_workflow(test, parameters, cpus, console_file)`
   in `parallel.py` (picklable, top-level): redirects `sys.stdout`/`sys.stderr` and the main
   logger's console handler to `console_file`, then calls `setup_rundir`, `run_test`
   (with `cpus`), `run_pytest`; returns pytest's exit code and the run directory.
   In `run_test()`, when `cpus` is given and a step needs `nprocs x thrs > len(cpus)`, record it
   like the other skips: new `SLOT_EXCEEDED_RETURNCODE = -9994`,
   `SLOT_EXCEEDED_REASON = "parallel-slot-exceeded"` in `selection.py`; its dependents follow the
   existing `step_skip_message()` propagation, and pytest reports them as skipped.
   Note: Si_bulk/GW-RUNTIME has steps with `nprocs` 3 and 4, which are skipped with a 2-core
   slot; the log line says so.

6. **Console output** — parent prints one line per event as it happens:
   `[i/N] started Si_bulk/DFT (cores 0-1)`, `[i/N] finished Si_bulk/DFT: 9 passed, 1.2 min`.
   When a workflow finishes, the parent prints its whole `console_file` as one block between
   header/footer lines and appends it to the main log file (children never write
   `yambo_tester.log`, avoiding concurrent writes). Console files live in
   `<scratch>/<label>/<system>_<workflow>.console.log` and are kept. Final summary table:
   workflow, cores, time, passed/failed/skipped.

7. **Parallel downloads** — before scheduling, start `download_workflow_tarball()` for every
   workflow that needs a tarball (it already returns a `Popen`), wait for all, fail early on
   errors; `setup_rundir()` then finds the tarballs in the cache. `--download_only` in parallel
   mode also uses this.

8. **Tests** (pytest, no Yambo needed):
   - `resources`: CPU list parsing, `auto` detection with mocked `/proc/stat` and
     `/proc/<pid>/status`, acquire/release, contiguity, pool exhaustion;
   - `launcher`: flavour detection from sample `--version` outputs, flags for each flavour
     with/without threads, wrapper/`bind = false`/`srun` cases;
   - scheduler: a fake `run_workflow` checks the DAG order (DFT before GW), the concurrency
     limit, release on failure, dependents still started after a failed DFT;
   - slot-exceeded skip recorded in `results.toml` and reported as skipped.

9. **Docs** — `README.md` (new "Parallel execution" subsection: `--parallel`, `[parallel]`,
   output behaviour, slot rule, binding escape hatch; tick the TODO), `docs/platforms.md`
   (Corvina: recommended `[parallel]` values, OpenBLAS `OPENBLAS_CORETYPE=Haswell` still
   required), `AGENTS.md` repository map (new modules).

## Verification

- `pytest` (unit tests above) on any machine.
- On Corvina, Yambo 5.3.0, `OPENBLAS_CORETYPE=Haswell`, `[parallel] max_cores = 8`,
  `nprocs = 2`, `thrs = 1`, default `[tests]`:
  - 4 workflows run at once; `mpirun --report-bindings` (or `taskset -cp` on the yambo PIDs)
    shows disjoint core sets; `mpstat -P ALL` shows no more than 8 busy cores;
  - every DFT finishes before its GW/GW-OPTICS/OPTICS starts;
  - console shows one block per workflow, not interleaved;
  - results equal to a serial run of the same selection (same pass/fail per reference);
  - wall time compared with the serial run, recorded in the progress log.
- Same check with the Yambo 5.4 GPU build (HPC-X flags) limited to CPU binding.
- Serial run without `--parallel`: output and `results.toml` unchanged.

## Open points to confirm during implementation

- Whether `auto` should also exclude cores of the user's own running yambo-tester jobs (it does
  by construction if they are pinned or busy).
- Default `max_cores` (0 = whole free pool) vs. requiring an explicit value.
