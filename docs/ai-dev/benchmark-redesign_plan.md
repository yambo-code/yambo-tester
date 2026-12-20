# Benchmark mode redesign — plan

Status: **implemented** (2026-12-20), see `benchmark-redesign_progress.md`. Discussion with the
user on 2026-12-20; the old benchmark mode was removed the same day (see "Removed" below).

## Goal

A lean benchmark procedure, mainly for a workstation without SLURM, plus strong-scaling
runs on several nodes of a SLURM cluster, with the same `config.toml` in both cases and
flexible distribution of MPI tasks over the Yambo parallel levels.

## Removed (2026-12-20)

- `benchmark.py`: formula evaluator (`eval_formula`), `parallel_lines`, `write_job`,
  `submit`, `prepare_jobs`, `link_save`, `collect`.
- CLI options `--submit`, `--dry-run`, `--collect`, `--nodes`; runner hooks (shared
  read-only SAVE from the tarball, input patching with `--nodes`).
- `[cluster]` table (`config.py` `CLUSTER`, packaged `config.toml`), `data/slurm_job.sh`.
- Workflow `tests/GrCo/GW_bench` (its tarball was empty, no references).

Kept in `benchmark.py`, with tests in `tests/test_benchmark.py`:
- `load_parallel_names` + `data/parallel_names.toml`: generic block → Y5/Y6 variable name.
- `patch_input`: rewrites/appends `NAME= "..."` lines of a Yambo input.
- `time_in_seconds`, `load_timer_labels`, `parse_report` + `data/benchmark_timers.toml`:
  timers from `r-` reports, Y5 and Y6.

## Benchmark definition

- Benchmarks live in their own tree, never selected as test workflows:
  `src/yambo_tester/benchmarks/<system>/<variant>/` (e.g. `GrCo/small`).
- Each has a `tests.toml` with `set = "benchmark"` (marker), steps, references, and these
  tables:

```toml
set = "benchmark"

[benchmark]                # defaults copied by -i
nodes = [1, 2, 4]
tasks_per_node = 8
threads = 4

[benchmark.parallel]       # block -> role -> tasks; at most one "*" per block = remaining tasks
dip  = { k = 1, c = "*", v = 1 }
chi  = { q = 1, g = 1, k = 1, c = "*", v = 1 }
fock = { q = 1, qp = 1, b = "*" }
gw   = { q = 1, qp = 1, b = "*" }

[benchmark.limits]         # max tasks per role, 0 = no limit; stays in tests.toml only
chi = { q = 7, k = 7 }
gw  = { q = 7, qp = 16, b = 2000 }

[benchmark.qe]             # defaults copied by -i
options = "-nk 2"
```

## config.toml (`yambo-tester -i --benchmark <system>/<variant>`)

No `[tests]` table. A config with `[benchmark]` makes a plain `yambo-tester` run the
benchmark; only one benchmark per launch.

```toml
[parameters]               # as today: yambo_bin, scratch_dir, cache_dir, yambo_version, label...

[benchmark]
name = "GrCo/small"
launcher = "local"         # "local" | "slurm"
save_dir = ""              # initialized SAVE; empty = start from QE
nodes = [1, 2, 4]          # slurm only
tasks_per_node = 8         # local: total MPI tasks
threads = 4
bind = true                # local: bind ranks to cores

[benchmark.parallel]       # from tests.toml; limits written as comments

[benchmark.qe]
nodes = 1                  # slurm only
tasks_per_node = 0         # 0 = as [benchmark]
threads = 0                # 0 = as [benchmark]
options = "-nk 2"          # appended to pw.x (scf and nscf)
modules = []               # phase environment, local and slurm
setup = []                 # raw shell lines (e.g. "source /etc/profile.d/lmod.sh", "module purge")

[benchmark.yambo]
modules = []
setup = []

[slurm]
partition = ""
account = ""
qos = ""                   # empty = omitted
time = "02:00:00"
# time_qe = "10:00:00"
# time_init = "01:00:00"
# time_nodes = { 1 = "04:00:00" }
gpus_per_node = 0          # 0 = no --gres
modules = []               # common to every job
setup = []
sbatch = []                # extra #SBATCH options, written as they are
launcher = "srun"          # or "mpirun"
template = ""              # optional own job script with placeholders

[executables]              # yambo, p2y, pw
```

Tasks and threads are read only from `[benchmark]` (not `nprocs`/`thrs`).

## Behaviour

Start-up checks (both launchers), all before any step runs:
- `[benchmark.parallel]`: `"*"` resolved for every node count, exact division, each role
  within `[benchmark.limits]` of `tests.toml`; clear error otherwise (e.g.
  `gw.qp = 32 > 16 (limit of GrCo/small)`).
- Executables per phase, in the phase shell (`setup` + `module load` + `command -v`):
  QE (`pw.x`, launcher), init (`p2y`, `yambo`), benchmark (`yambo`). The global executable
  check of the regular tests is skipped. `yambo -h` version detection runs in the Yambo
  phase shell.
- `save_dir`: must be initialized and match the Yambo major version (Y5: `ns.db1` +
  `ndb.gops`; Y6: `ns.electrons` + `ndb.RL_shells`); exit with a clear error otherwise.

Phases:
1. QE (only without `save_dir`): `pw.x <options> -input scf.in`, then nscf.
2. Init (only without `save_dir`): p2y on the QE `.save`, then yambo init.
3. Benchmark: SAVE symlinked read-only (`save_dir` or phase 2 result); the Yambo input
   (Y5 or Y6 dialect) is patched with `[benchmark.parallel]` via `load_parallel_names` +
   `patch_input`; the step writes only through `-J`/`-C`.

Each step runs in a child shell `bash -c '<setup>; module load <modules>; <cmd>'` (no
automatic purge: the user adds `module purge` to `setup` if needed). Empty lists = current
environment.

### local

- One point per launch: `mpirun -np tasks_per_node`, `OMP_NUM_THREADS = threads`, cores
  bound by default (reuse `launcher.py`).
- After phase 2 the tester prints the SAVE path and suggests setting `save_dir`.
- QE and Yambo in the same shell unless `[benchmark.qe/yambo]` give phase environments.

### slurm

- Job chain submitted at once (`sbatch --parsable`):
  1. QE job (`[benchmark.qe]` shape) → 2. init job (1 node, `afterok:1`) →
  3. one benchmark job per node count (`afterok:2`). Without `save_dir` only jobs 3.
- Each job runs yambo-tester on a job-local config in `<run>/qe`, `<run>/init`,
  `<run>/nodes_NNN`, rechecks its phase executables on the compute node; the login-node
  check is only a warning.
- `--dry-run` writes and prints the jobs without `sbatch`.
- Job script: packaged template or `[slurm].template`; `#SBATCH` lines for nodes, tasks,
  cpus-per-task, partition/account/qos/time (empty dropped), `--gres=gpu:N`, `sbatch`
  extras; common `modules`/`setup`, then the phase ones.

## Validation and output

- QE: `JOB DONE.` + total energy, Fermi energy, total magnetization vs a trimmed pw.x
  output reference (new reference kind; tolerance documented in
  `docs/validation-rules.md`).
- p2y/init: as in `data/workflow_templates.toml`.
- GW: QP energies (`o-*.qp`), Y5 and Y6 references. Timings are never compared; a failed
  reference marks the timing row as `FAILED`.
- Each run writes `benchmark.toml`: timers from `parse_report`, nodes, tasks, threads,
  resolved parallel strategy, Yambo version/revision/hash, reference status.
- `yambo-tester --collect <run>` (by hand, no SLURM job): reads every `benchmark.toml`,
  prints nodes/tasks/threads/times/speedup/efficiency/status, writes `summary.csv`.

## GrCo benchmarks

Source: `/scratch/nspallan/benchmark-scripts/yambo/grco` (QE 7.5, 75 Ry, nspin 2,
pseudopotentials `pseudo/{H,C,Co}.upf` shared in `benchmarks/GrCo/PSEUDO`).

| Variant | QE | Yambo (Y5) | Default nodes | Y5 reference |
| --- | --- | --- | --- | --- |
| tiny | `scf_7k.in`, `nscf_7k.in` with nbnd 500 | small input, `BndsRnXp`/`GbndRnge` 1–500, `NGsBlkXp= 6 Ry` | to decide | first Y5.3.0 run on Corvina |
| small | `scf_7k.in`, `nscf_7k.in` (6x6x1, nbnd 2000) | `yambo_grco-gw-small.in` | to decide | MaX `grco-small-ppa`, Leonardo DCGP, v5.3.0 (`o-OUTPUT.qp`) |
| large | `scf_61k.in`, `nscf_61k.in` (24x24x1, nbnd 2000) | `yambo_grco-gw-large.in` | `[20, 40, 80]` | MaX `grco-large-ppa`, Leonardo Booster, v5.3.0 (`o-OUTPUT.qp`) |

- medium: postponed.
- Y6 inputs: translate the Y5 ones (`X_PPA`, `PPA_*`, `HFlXC_CPU`, `GW_CPU`, ...); Y6
  references from the first run.
- MaX references downloaded in
  `/scratch/nspallan/tmp/agents/yambo-tester-grco-bench-refs/download/`; their input
  echo matches the local Yambo inputs (differences only in printed defaults,
  `CUTwsGvec` with a box cutoff, runlevel order). 16 QP rows (8 states × 2 spins).
- Cost: small nscf 9h29m on 16 cores (Corvina, 2 threads/rank), small GW Y5.3 CPU ~1.8 h
  with 1000 bands: `save_dir` is the usual path after the first run.

## Postponed

- More QE options (per-step `options_nscf`).
- Local phase environments beyond `modules`/`setup` (none planned).
- Yambo 6 references of GrCo: waiting for a Yambo 6 fix of the QP basis widened for degeneracy
  in PPA but not in V_xc (`QPN_driver.F`: "have different bases"); the Y6 inputs keep the Y5 QP states.
- Medium GrCo variant.

## Order of work

1. Benchmark tree, `set = "benchmark"` discovery, `-i --benchmark` config writer.
2. Parallel strategy: `"*"` resolution, limits check, patching (tests).
3. Phase shells and per-phase executable checks; SAVE checks and symlink (tests).
4. Local launcher: QE, init, benchmark phases; `benchmark.toml`.
5. QE energy reference kind (tests).
6. SLURM job chain, `--dry-run` (tests with mocked `sbatch --parsable`).
7. `--collect` + `summary.csv`.
8. GrCo tiny/small/large data and references; README section.

## Verification

- `pytest` for every step above.
- Corvina, local: `GrCo/tiny` from QE (Y5.3.0 module + QE 7.5 HDF5 module, 8 tasks),
  then again with `save_dir`; `GrCo/small` with `save_dir` against the MaX reference.
- `launcher = "slurm"` with `--dry-run` on Corvina (no `sbatch` there); a real submission
  on a SLURM cluster.
