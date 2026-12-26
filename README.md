# yambo-tester

**A Python-based testing framework for validating Yambo simulations using the official Yambo test suite.**

## Overview

**yambo-tester** is a Python program designed to automate and simplify the validation of the open-source **Yambo** code for Many-Body Perturbation Theory and excited-state calculations.
Yambo is available on its official website: <https://www.yambo-code.eu/> and its source code can be found on GitHub: <https://github.com/yambo-code/yambo>.

The current version of yambo-tester relies on a curated subset of tests taken directly from the official Yambo test suite, available at
<https://github.com/yambo-code/yambo-tests>. Additional tests will be gradually integrated over time to provide broader coverage.

Users can execute **all available tests** or select a **specific subset**, making yambo-tester particularly suitable for **automated CI workflows** where fast, selective validation is required. Depending on how Yambo has been compiled on the system, tests can run in **serial** or **parallel** using OpenMP and MPI.

## Installation

yambo-tester can be obtained by cloning the official repository:

```bash
git clone https://github.com/yambo-code/yambo-tester.git
cd yambo-tester
```

It is strongly recommended to install the package inside a dedicated Python environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

The package can then be installed using:

```bash
pip install -e .
```

In case of issues with the installation of the netcdf4 module, it is recommended to follow this procedure: after creating the virtual environment, install the netcdf4 module with the following command, then install yambo-tester:

```
pip install --only-binary=:all: netCDF4
```

Note: yambo-tester is not yet published on PyPI, but it will become available once the first release is finalized.

## Usage

The simplest way to run **yambo-tester** is:

```bash
yambo-tester
```

This command uses all default parameters and runs the workflows of the `[tests]` table, which by default is the small test set (see [Test Sets](#test-sets)).

A complete list of command-line arguments can be displayed with:

```bash
yambo-tester -h
```

You can generate a template configuration file (`config.toml`) using:

```bash
yambo-tester -i
```

Its `[tests]` table is the small test set. `yambo-tester -i --medium` or
`yambo-tester -i --large` writes that set (with the smaller ones) in `[tests]`
instead, so it can be edited before the run; `-i --small` is the same as `-i`.
With `-i` nothing is run, and an existing `config.toml` is not overwritten.

To run only workflow steps for one or more Yambo runlevels, use the repeatable
`--runlevel` option:

```bash
yambo-tester --runlevel qp
yambo-tester --runlevel qp --runlevel bse
```

When a runlevel is selected, `yambo-tester` also runs the dependency steps
declared in each workflow's `tests.toml` and intentionally skips unrelated
steps during validation. The same selection can be configured with
`runlevels = ["qp", "bse"]` under `[parameters]` in `config.toml`.

A step can also be skipped by its workflow, for a feature that one Yambo version
lacks: `skip = "<reason>"` in the step table (cleared with `skip = ""` in a
version overlay) records the step, and every step that depends on it, as
skipped with that reason.

Conversion steps use dedicated runlevels, so use `--runlevel p2y` for
Quantum ESPRESSO conversion steps and `--runlevel a2y` for ABINIT conversion
steps.

Executable names are configured under `[executables]` in `config.toml`. The
same values can be overridden on the command line with repeated
`--exe KEY=VALUE` arguments, for example:

```bash
yambo-tester --exe yambo=/opt/yambo/bin/yambo --exe custom_tool=/opt/tools/custom_tool
```

### Yambo Version Selection

By default, `yambo-tester` detects the installed Yambo major version from
`yambo -h` and falls back to Yambo 6 metadata when detection is unavailable.
The resolved major version selects version-specific workflow metadata in each
`tests.toml`, including whether the workflow is supported and which
test-database repository contains its tarball.

You can override detection with `--yambo-version` or `-y`:

```bash
yambo-tester --yambo-version 6
yambo-tester -y 5
```

Tarball URLs are resolved in this order: `--download_link`, then
`download_link` in `config.toml`, then the workflow metadata from `tests.toml`
after applying any `[versions."<major>"]` overlay. Workflows that declare no
support for the selected major version are skipped cleanly.
Imported workflows keep version-specific fixtures under `INPUTS/Y5`,
`INPUTS/Y6`, `REFERENCE/Y5`, and `REFERENCE/Y6`. Reference keys in
`tests.toml` should be explicit paths such as `REFERENCE/Y6/o-example.qp`;
legacy bare reference keys still resolve through `REFERENCE/<key>` for
compatibility.

When testing a build
outside `PATH`, combine version detection or override with `--bin`:

```bash
yambo-tester --bin <YAMBO_BIN>
```

### Development-branch variants

Some Yambo development branches read a different input dialect than the
released major version. For example, the `develop` branch (negf/engine refactor) turns on the
self-energy with the `HF_lXC`, `gw` and `dyson` runlevels instead of
`self_energy` plus `SEApprox`. Select the dialect by name with `--variant`, or
with `yambo_variant` in `[parameters]`:

```bash
yambo-tester --bin <YAMBO_BIN> --variant develop
```

The variant is never guessed from the binary, because revision numbers and
hashes are not ordered across branches. Its effects are:

- the runlevel rules in `src/yambo_tester/data/variants.toml` rewrite the
  scratch copy of every yambo input, so the same `INPUTS/Y6` files serve both
  dialects;
- in `tests.toml`, a `[versions."<major>-<variant>"]` overlay (e.g.
  `versions."6-develop"`) is applied after `[versions."<major>"]`, at workflow
  and step level. Use it only where the results really differ, e.g. a
  `reference` table pointing to `REFERENCE/Y6-develop/...`;
- `results.toml` records `yambo_variant` and `yambo_build` (the
  `Revision Hash` line of `yambo -h`), so every run says which build it tested.

An unknown variant, or one that belongs to another major version, stops the
run before any test starts. To add a dialect, add a table to
`variants.toml`: `major`, then one `[<name>.runlevels.<runlevel>]` table per
runlevel line to replace. Each such table holds the selector variable `by`,
the runlevel lists per selector value, `default`, and `drop`.

### Parameter Hierarchy

When a parameter is not explicitly provided, **yambo-tester** resolves it using the following hierarchical system:

1. **Command-line arguments** (highest priority)
2. **User’s local `config.toml` file**
3. **Package-provided `config.toml`**
4. **Internal default values** (lowest priority)

In typical usage, the user should set parameters either on the command line or in a local configuration file.

### Executable Discovery

- Core executables are `yambo`, `p2y`, and `a2y`. If any of them cannot be found, execution stops with an error.
- `ypp` and the project executables are optional. Steps name a project executable by key: `<project>` for its yambo and `<project>_pp` for its ypp, e.g. `rt`/`rt_pp`, `sc`/`sc_pp`, `nl`/`nl_pp`, `elph`/`elph_pp`. Register the keys under `[executables]` (`rt = "yambo_rt"`, `rt_pp = "ypp_rt"`, `elph = "yambo_ph"`, `elph_pp = "ypp_ph"`, ...) or with `--exe KEY=VALUE`; otherwise, the corresponding workflow steps are skipped.
- If `yambo_bin` is set, executable lookup starts there; otherwise, executables are searched in the system `PATH`.
- Additional executables can be registered under `[executables]` or with `--exe KEY=VALUE`.
- To inspect the packaged workflow keyword inventory without running tests, use `yambo-tester --list-executables` or `yambo-tester --list-runlevels`.
- The listed values come from `src/yambo_tester/data/workflow_keywords.toml`, which is kept in sync with the imported `tests.toml` files.

### Workflow Dependencies

A workflow can start from the SAVE produced by another workflow of the same
system instead of downloading its own tarball. Most GW workflows declare this
in their `tests.toml`:

```toml
requires = "DFT"  # starts from the SAVE of <system>/DFT
```

- A workflow with `requires` has no `tarball_url` or `sha256`; nothing is
  downloaded for it, also with `--download_only`.
- The required workflow always runs first. If it is not listed in `[tests]`,
  it is added automatically and the log says so. With `--runlevel`, the
  required workflow is run in full, because its SAVE is needed.
- The required workflow's `SAVE` directory is copied (not linked) into the
  dependent run directory, so its steps can write into it without touching the
  required workflow. The copy includes the setup databases (`ndb.gops`,
  `ndb.kindx`, ...) written by the required workflow's `init` step, so a
  dependent workflow does not repeat `init` when the required one runs it.
- If the required workflow fails (any step with a non-zero return code, or no
  `SAVE`), every step of the dependent workflow is reported as skipped with
  reason `required-workflow-failed`; the failure itself is reported by the
  required workflow.

### Test Sets

Every stable workflow belongs to one of three test sets, chosen with a
`set` key in its `tests.toml`:

```toml
requires = "DFT"
set = "small"  # "small", "medium" or "large"
```

| Option | Runs | Meant for |
| --- | --- | --- |
| `--small` | the small set | standard CI on GitHub-hosted runners (a few minutes at 1 MPI task x 1 thread) |
| `--medium` | the small and medium sets | self-hosted CI (e.g. Corvina) |
| `--large` | all three sets: every stable workflow | full validation on self-hosted machines |

- The options are mutually exclusive and replace the `[tests]` table of
  `config.toml`; without them `[tests]` is used. The packaged `[tests]` table
  is the small set. With `-i` they choose the set written in the new
  `config.toml` instead (see [Usage](#usage)).
- Required workflows (`requires`, e.g. `<system>/DFT`) are added
  automatically, so they normally carry no `set`.
- Workflows that do not support the detected Yambo major version
  (`[yambo_versions] supported`) are left out of the set.
- A workflow without `set` is **not stable**: it runs only when you list it in
  `[tests]` yourself.
- `yambo-tester --list-sets` prints the workflows of each set.
- Some small-set workflows use project executables (`ypp`, `rt`/`rt_pp`,
  `sc`/`sc_pp`); register them under `[executables]` or
  their steps are skipped (see [Executable Discovery](#executable-discovery)).

### Parallel Execution

On a machine with many cores, `--parallel` runs independent workflows at the
same time, each on its own set of cores. It is off by default; without it the
workflows run one after the other as before.

```bash
yambo-tester --parallel --max-cores 8
```

Each workflow gets a fixed slot of `nprocs x thrs` cores (`thrs` only when Yambo
has OpenMP) and keeps it until it ends, so with `nprocs = 2`, `thrs = 1` and
8 cores four workflows run at once. Options come from the `[parallel]` table of
`config.toml`, and each can be overridden on the command line:

```toml
[parallel]          # used only with --parallel
max_cores = 0       # core budget for all running workflows; 0 = every core in `cores`
cores = "auto"      # "auto" or a CPU list such as "0-7" or "0-3,8-11"
busy_threshold = 50 # auto: a core loaded above this percent (over ~1 s) is busy
bind = true         # false: no binding flags (e.g. with a custom mpi_launcher wrapper)
```

| Option | Command line |
| --- | --- |
| enable | `--parallel` |
| `max_cores` | `--max-cores N` |
| `cores` | `--cores LIST` |
| `bind = false` | `--no-bind` |

- **Cores.** The pool holds one CPU per physical core (the first hyperthread).
  `cores = "auto"` drops the cores that are busy when the run starts: loaded
  above `busy_threshold`, or bound to a running process of any user. An
  explicit list must be within the CPUs `yambo-tester` may use. `max_cores`
  keeps the first cores of the pool. A slot larger than the pool stops the
  run before any workflow starts.
- **Binding.** Each step is pinned to the cores of its workflow, so concurrent
  `mpirun` calls do not land on the same cores. The flags follow the MPI found
  by `<mpi_launcher> --version`: Open MPI 5
  (`--map-by pe-list=<cpus>:ordered --bind-to core`), Open MPI 4.1 / HPC-X
  (`--cpu-list <cpus> --bind-to cpu-list:ordered`), otherwise
  `taskset -c <cpus>` before the command (also without MPI). With more than one
  thread per rank, every rank is bound to the whole slot. No flags are added
  for `srun`, for a wrapper script used as `mpi_launcher` (a script not named
  `mpirun`/`mpiexec`), or with `bind = false`; a warning says that concurrent
  workflows may then share cores.
- **Steps larger than the slot.** A step whose own `nprocs` (times `thrs`)
  exceeds the slot is skipped, with its dependent steps, and reported as
  skipped with reason `parallel-slot-exceeded`. For example a step with
  `nprocs = 4` is skipped with a 2-core slot.
- **Dependencies.** A workflow with `requires` starts when its required
  workflow has finished; independent workflows start in the usual run order as
  soon as a slot is free.
- **Downloads.** Missing tarballs are downloaded first, up to four at a time
  (also with `--download_only --parallel`). A failed download is removed from
  the cache.
- **Output.** Each workflow runs in its own process and writes its output to
  `<scratch>/<label>/<system>_<workflow>.console.log`. The screen shows one
  line when a workflow starts, and its failures, skipped steps and result when
  it ends, so workflows never interleave; the single steps are not shown. With
  `-v` the whole output of a workflow is printed as one block when it ends. The
  rest is as in a serial run (see [Screen Output and Failure Files](#screen-output-and-failure-files)),
  with the cores of each workflow in the summary table.

### Screen Output and Failure Files

The screen tells what is running, what failed and where the details are:

```text
INFO     | [3/47] AlAs/GW started
INFO     | [AlAs/GW] Launching 05_ff
INFO     | [AlAs/GW] Launching 06_ppa
ERROR    | [AlAs/GW] FAILED 06_ppa: exit code 139
ERROR    | [AlAs/GW] FAILED 05_ff, o-05_ff.qp: column 4 (absolute): 12 of 28 values beyond 0.001
INFO     | [3/47] AlAs/GW finished in 1.2 min: FAILED, 19 passed, 4 failed
```

- A step that ends with an error is reported at once; the reference checks run
  after the last step of the workflow, and each failed one takes one line.
- Failed checks that follow from a step that ended with an error (e.g. missing
  output files) have no line of their own, but they are counted.
- An error that stops a workflow, such as a failed download, gives it the status
  `ERROR`; the run goes on with the next workflow.

At the end come the paths of the failure files, if any, and a summary with the
number of tests of each workflow. Known failures (`whitelist`) count as skipped.
A workflow with no test executed has the status `SKIPPED`.

```text
ERROR    | Failure details:
  AlAs/GW  4 failed  <scratch>/<label>/AlAs/GW/failures.log
INFO     | Summary
Workflow   Time      Tests  Passed  Failed  Skipped  Status
---------  --------  -----  ------  ------  -------  ------------
Al111/DFT  0.3 min   9      9       0       0        OK
AlAs/GW    1.2 min   23     19      4       0        FAILED
...
---------  --------  -----  ------  ------  -------  ------------
Total      51.0 min  1372   1301    4       67       46 OK, 1 FAILED
```

The summary is printed also after Ctrl-C. `yambo-tester` exits with code 1 when
at least one workflow is `FAILED` or `ERROR`, and with 0 otherwise.

The details are in files. In the run directory of each workflow:

| File | Content |
| --- | --- |
| `failures.log` | only with failures, one section per step: command, exit code, stderr, and the values that differ in each failed check |
| `pytest.log` | full pytest output, with tracebacks and warnings |
| `tester.log` | commands, stderr and diagnostics of every step, known failures included |
| `results.toml`, `pytest-report.xml` | the same results for other programs |

`yambo_tester.log`, in the directory of the run, has all the messages of the
screen and the details left out of it (paths, tarballs). `-v` shows these details
and the full pytest output on screen too: with many failures it is very long.

### Scratch and Cache Directories

If the `scratch` and `cache` directories specified in the configuration do **not** already exist, they will be **automatically created** by `yambo-tester`.

### Benchmark mode

A benchmark is a directory `src/yambo_tester/benchmarks/<system>/<variant>` whose `tests.toml` has `set = "benchmark"`. Benchmarks are never selected as test workflows, and one benchmark runs per launch. `yambo-tester --list-benchmarks` lists them (today `GrCo/tiny`, `GrCo/small`, `GrCo/large`).

```bash
yambo-tester -i --benchmark GrCo/small   # config.toml for this benchmark (no [tests] table)
yambo-tester                             # run it: [benchmark] in config.toml selects the benchmark mode
yambo-tester --dry-run                   # launcher = "slurm": write and print the jobs, no sbatch
yambo-tester --collect <run root>        # scaling table + <run root>/summary.csv
```

The benchmark runs in three phases:

1. **qe**: `pw.x` scf and nscf (`[benchmark.qe]` options, e.g. `-nk 2`);
2. **init**: `p2y` and the Yambo initialization;
3. **bench**: the timed Yambo step, with the parallel strategy of `[benchmark.parallel]` written in the scratch copy of its input.

With `save_dir` (an initialized SAVE of this benchmark and Yambo version) the first two phases are skipped and the SAVE is linked. A local run from QE prints the path of the SAVE it built, ready to be used as `save_dir`.

`config.toml` sections written by `-i --benchmark`:

- `[parameters]`: `label`, `scratch_dir`, `yambo_bin`, `mpi_launcher` (local runs), `tollerance`, `yambo_version`, `yambo_variant`.
- `[executables]`: `yambo`, `p2y`, `pw`.
- `[benchmark]`: `name`, `launcher` (`"local"` or `"slurm"`), `save_dir`, `nodes` (slurm only), `tasks_per_node` (local: the MPI tasks of the run), `threads`, `bind` (local core binding).
- `[benchmark.parallel]`: generic block → role → MPI tasks. Blocks: `dip`, `chi`, `fock`, `gw` (Yambo 5: `DIP`, `X_and_IO`, `SX`, `SE`; Yambo 6: `DIP`, `PPA`, `HFlXC`, `GW`; map in `data/parallel_names.toml`). At most one role per block is `"*"`, the remaining tasks, so one line works for every node count:

  ```toml
  [benchmark.parallel]
  chi = { q = 1, g = 1, k = 1, c = "*", v = 1 }
  gw  = { g = 1, q = 1, qp = 2, b = "*" }
  ```

  The benchmark's `tests.toml` holds `[benchmark.limits]` (maximum tasks per role, 0 = no limit: k and q points, QP states, bands). Before anything runs, every node count is checked against them; `-i` writes them as comments.
- `[benchmark.qe]`: `nodes` (slurm), `tasks_per_node` and `threads` (0 = as `[benchmark]`), `options`, `modules`, `setup`.
- `[benchmark.yambo]`: `modules`, `setup` of the p2y, init and benchmark steps.
- `[slurm]`: `partition`, `account`, `qos` (empty: no line), `time` with optional `time_qe`, `time_init`, `time_nodes = { 1 = "04:00:00" }`, `gpus_per_node`, `modules` and `setup` common to every job, `sbatch` (extra `#SBATCH` options), `launcher` (`srun` or `mpirun`), `template` (own job script with the placeholders of `data/slurm_benchmark.sh`).

**Phase environments.** Each step runs in a child shell: the phase `setup` lines, `module load` of its `modules`, then the command. QE and Yambo can therefore use incompatible module stacks. Nothing is purged automatically: put `"module purge"` in `setup` if needed, and `"source /etc/profile.d/lmod.sh"` where `module` is not defined in non-interactive shells. Executables and the MPI launcher are looked up in the shell of their phase before any step runs; `yambo -h` (version) runs in the Yambo phase.

**Local** (`launcher = "local"`): one run with `tasks_per_node` MPI tasks and `threads` threads, ranks bound to free cores (`bind = false` to disable), in `<scratch_dir>/<date>_<label>/<system>_<variant>/`.

**SLURM** (`launcher = "slurm"`): `yambo-tester` writes and submits, in `<scratch_dir>/<date>_<label>/<system>_<variant>/`, a QE job and a p2y + init job (`dft/`, `afterok` on QE), then one job per node count (`nodes_NNN/`, `afterok` on init) that links `dft/SAVE`. With `save_dir` only the benchmark jobs are submitted. Each job runs `yambo-tester --bench-job <phase>` on the frozen `config.toml` of the run root and checks its executables again on the compute node.

**Validation and timings.** Reference checks are the usual pytest ones: QE `JOB DONE.` plus total energy, Fermi energy and magnetization (`o-<step>.etot`, `.efermi`, `.magn` written by the tester from the pw.x output), p2y and init, QP energies of the benchmark step. A reference file not produced yet is skipped and listed in `benchmark.toml` as `missing_references`. Every benchmark run writes `benchmark.toml` (Clock timers of the report, nodes, tasks, threads, resolved parallel strategy, Yambo build, reference status). `--collect` reads them all and prints time, Xo, X, Self Energy, speedup and efficiency; report labels for Yambo 5 and 6 are in `data/benchmark_timers.toml`.

### Documentation

- [Adding new tests](ADDING_TESTS.md): how to organize input and reference files, prepare the SAVE tarball, place it in the cache, and write `tests.toml`.
- [Platforms](docs/platforms.md): per-machine paths, module stacks of the Yambo builds, and the placeholders (`<VENV>`, `<WORK>`, `<YAMBO_BIN>`, ...) used in the docs.

Workflow steps may also use packaged reusable metadata templates with
`step_type`. A compact step such as:

```toml
[02_HF]
step_type = "HF"
```

is expanded in the scratch copy of `tests.toml` before execution. Local fields
in the workflow file override template defaults, so per-workflow values such as
`input_dir`, `nprocs`, references, and version overlays still belong in the
local `tests.toml`. Reusable templates are packaged in
`src/yambo_tester/data/workflow_templates.toml`; current DFT templates include `p2y`, `init`, `HF`, and `a2y`.

When preparing NetCDF database references for new tests, use the installed
`tester-dump` helper to dump selected variables to minimal numeric text files:

```bash
tester-dump -i file.nc -v var1 -v var2 -o reference.txt --max-values 250
```

The helper writes variables in the requested order and limits each variable to
the first 100 flattened values by default. Use `--max-values` to choose a
different per-variable limit, or a slice in Python syntax, such as
`-v "var1[0, :, ::10]"`, to select the values. See [Adding new tests](ADDING_TESTS.md) for the
full reference-preparation workflow.

For quick numeric checks, use the installed `tester` helper. It can compare a
text reference with either a text output file or selected variables from a
NetCDF output file:

```bash
tester -r reference.txt -o output.txt
tester -r reference.txt -o output.txt --ref-col 2 --out-col 3
tester -r reference.txt -o sample.nc -v EIGENVALUES
tester -r reference.txt -o sample.nc --variables ng_in_shell,E_of_shell
```

Column numbers are 1-based and default to the first column when omitted. For
NetCDF outputs, specify one or more variables with `-v`, `--variable`, or
`--variables`; repeat the option or use comma-separated names for multiple
variables. Variables are read in the requested order, multidimensional arrays
are flattened, and each variable is compared against the corresponding text
reference slice. The helper uses the same algorithms as the main workflow
reference validator: select one with `-a`/`--algorithm` (`relative` by default,
`exact`, `absolute`, `complex`, `signal`, `magnitude`, `zero`; see
[docs/validation-rules.md](docs/validation-rules.md)). With `complex` and
`magnitude` the pair of text columns starting at the selected one is compared.

Failed numerical comparisons report the total number of mismatching elements
and show bounded element-level details. Element indices are zero-based flat
indices; text comparisons also report zero-based row indices and the selected
1-based column, while NetCDF comparisons report the variable name and the
multidimensional index when the original variable shape is available. By
default the first 20 mismatches are printed; the total mismatch count is always
reported. Use `tester --max-mismatches N` to change the CLI detail limit.
The tolerance is relative, except with `--algorithm absolute` and `zero`, where it has the
units of the file. Relative tolerances are applied only to values above `1e-3`
of the largest reference value.

## Authors and Acknowledgments

**Nicola Spallanzani** is the main developer and current maintainer of yambo-tester.

Special acknowledgments:

- **Claudio Attaccalite**, whose earlier scripts inspired part of the initial design.
- The **Yambo developer team**, who maintain the official Yambo test suite from which many tests included in this project are derived.

## Contributing

Contributions are welcome!
Please refer to the guidelines in **CONTRIBUTING.md** before submitting pull requests.

## License

yambo-tester is distributed under the **MIT License**.
For details, see the **LICENSE** file included in this repository.

## TODO

The following features and improvements are planned for future releases of yambo-tester:

- [ ] Integration of additional tests from the official Yambo test suite and other validated sources, expanding the coverage of physical scenarios and computational workflows.
- [x] Support for auxiliary executables such as p2y and a2y, enabling full preparation and conversion workflows prior to Yambo runs.
- [x] Support for project-specific executables (e.g., `rt = "yambo_rt"`, `rt_pp = "ypp_rt"`).
- [x] Test sets for CI (`--small`, `--medium`, `--large`).
- [ ] Publishing the package on PyPI, allowing installation via pip install yambo-tester and integration into CI pipelines without local cloning.
- [x] Generation of a final test report suitable for upload to a web portal or dashboard, enabling remote monitoring of test outcomes.
- [x] Parallel execution of tests (`--parallel`, one process per workflow on disjoint cores)
- [x] Definition of keys in tests.toml files for specific selections of tests types
- [x] Add support for different Yambo versions
- [x] Add support for internal definition of OMP_NUM_THREADS variable
