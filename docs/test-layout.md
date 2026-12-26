# Test Layout Notes

Imported tests live under `src/yambo_tester/tests/` and intentionally resemble the legacy `yambo-tests/TESTS/MAIN/` layout:

```text
<system>/
  <workflow>/
    INPUTS/
      Y5/
      Y6/
    REFERENCE/
      Y5/
      Y6/
    SAVE/
    SAVE_converted/
    tests.toml
    optional extra data directories
```

Examples currently include `Al_bulk/GW-OPTICS`, `Al_bulk/ELPH`, and `PA_chain/GW-OPTICS`.

## Runtime Flow

1. `cli.py` loads configuration, applies CLI overrides, validates parameters, orders the selected tests with `selection.expand_workflow_requirements()` (required workflows first, added when missing), then loops over them.
2. `runner.setup_rundir()` copies the imported fixture tree to scratch, then either downloads or reuses the test tarball and extracts SAVE data, or, for a workflow with `requires`, copies the SAVE of the required workflow; it returns the run directory.
3. `runner.run_test()` sorts workflow steps by their `input` field when present, runs each Yambo-related executable, and writes `results.toml`.
4. `runner.run_pytest()` invokes pytest with `--rundir=<run_dir>`; its output goes to `pytest.log`.
5. `src/yambo_tester/tests/test_reference.py` reads `results.toml` plus `tests.toml` and validates runs and references.
6. `report.py` collects the results: `failures.log` in the run directory, one line per failure and the final summary on screen.

## `tests.toml`

Each workflow step is a TOML table such as:

```toml
[03_qp_cohsex]
exe = "yambo"
input = "INPUTS/Y6/03_QP_COHSEX"
output = "03_QP_COHSEX"
runlevel = "qp"
dependencies = ["01_init"]

[03_qp_cohsex.reference]
"REFERENCE/Y6/o-03_QP_COHSEX.ndb.QP" = ["03_QP_COHSEX/ndb.QP", "QP_Z"]
"REFERENCE/Y6/o-03_QP_COHSEX.qp" = ["o-03_QP_COHSEX.qp"]
"REFERENCE/Y6/o-example.qp" = { path = "o-example.qp", skip_columns = [5], tolerance = 0.11, whitelist = false }
"REFERENCE/Y6/r-03_QP_COHSEX_em1s_HF_and_locXC_gw0_cohsex" = ["Game Over & Game summary"]

[03_qp_cohsex.versions."5".reference]
"REFERENCE/Y5/r-03_QP_COHSEX_em1s_HF_and_locXC_gw0_cohsex" = ["Game Over & Game summary"]
```

Important fields:

- `exe`: key into the executable registry, for example `yambo`, `ypp`,
  project keys such as `rt`/`rt_pp` or `elph`/`elph_pp` (mapped to `yambo_rt`/`ypp_rt`,
  `yambo_ph`/`ypp_ph` in `[executables]`), or a custom key declared there.
- `input`: input file passed with `-F`; also used for step ordering.
- `output`: output directory/name passed with `-J` and `-C`.
- `input_dir`: input directory passed with `-I`, used by conversion tools such as `p2y`.
- `runlevel`: primary Yambo runlevel represented by the step.
- `dependencies`: prerequisite step table names used for runlevel-based
  selection.
- `flags`: optional suffix appended to the `-J` target.
- `nprocs`: optional per-step MPI-rank override; otherwise the global configured `nprocs` is used.
- `actions`: optional pre-run actions such as simple `mkdir` or `cp` steps.
- `skip`: optional reason (non-empty string) to skip the step, usually for one
  Yambo version: set it in the base step and clear it with `skip = ""` in a
  version overlay. The runner records the step, and the steps that depend on
  it, with return code `-9995` and `skip_reason = "step-skip"`; pytest reports
  them as skipped. Such a step may have no `reference` table for that version.
  Example: the BSE steps of H2/OPTICS, since Yambo 6 main has no BSE.
- `reference`: maps explicit workflow-relative reference paths such as `REFERENCE/Y6/o-file` to generated output paths and, for NetCDF databases, selected variables. Legacy bare keys still resolve through `REFERENCE/<key>`.
- `versions`: optional per-Yambo-major shallow overlays for a step.

Reference entries support two forms:

- Legacy list form: `["path/to/output", "optional_variable"]`.
- Metadata table form: `{ path = "output", variables = ["var"], skip_columns = [5], tolerance = 0.11, whitelist = true }`.
- The algorithm of each check is selected with `algorithm` and `columns` (`docs/validation-rules.md`).

Bare output filenames resolve relative to the step `output` directory. `skip_columns` values are 1-based, matching Yambo text headers.

Conversion-tool steps may omit `input` and `output`. A `STDOUT` reference key
checks that the expected string is present in the captured command stdout or,
if present, the step's `l_<exe>` log file. For example,
`STDOUT = ["== P2Y completed =="]`. Report references whose keys start with
`r-` still check report completeness; a non-empty string value additionally
checks that the string is present in the resolved report file, so avoid empty
placeholder strings in imported fixtures.

Executable discovery happens through the registry in `config.toml`, with
`yambo`, `p2y`, and `a2y` required at startup and optional tools checked only
when they are explicitly registered in `[executables]` or via `--exe KEY=VALUE`.

The packaged keyword inventory used by `--list-executables` and
`--list-runlevels` lives in `src/yambo_tester/data/workflow_keywords.toml` and
is kept in sync with the imported workflow `tests.toml` files.

`SAVE/` and `SAVE_converted/` may be empty in the source tree. They are populated from private tarballs during setup.

## Yambo Versions

The effective Yambo major version is resolved by `--yambo-version`/`-y` first,
then by auto-detecting `yambo -h`, then by the Yambo 6 default.
The resolved major version is written to `results.toml`, and validation uses it
to apply version-specific metadata.

Workflow files own supported-version and tarball-source metadata. DFT
workflow tarballs are release assets of the `yambo-code/yambo-tester-databases`
GitHub repository, used for both Yambo 5 and Yambo 6 execution; their
`tarball_url` is the download path of the release (the file name is appended at
run time):

```toml
sha256 = "..."
tarball_url = "https://github.com/yambo-code/yambo-tester-databases/releases/download/db-2026.12"

[yambo_versions]
supported = ["5", "6"]
```

Non-DFT Yambo 5-only workflows use the legacy test repository:

```toml
sha256 = "..."
tarball_url = "https://media.yambo-code.eu/robots/databases/tests"

[yambo_versions]
supported = ["5"]
```

If the selected version is not supported, all steps in that workflow are
recorded as intentionally skipped and pytest reports them as skipped. Tarball
URLs are resolved in this order: CLI `--download_link`, config
`[parameters].download_link`, then the resolved workflow metadata.

Top-level `[versions."<major>"]` overlays replace workflow metadata only. Step
overlays live under `[step_name.versions."<major>"]` and replace only the
top-level fields they declare. In particular, a version-specific `reference`
table replaces the base `reference` table for that version:

Keep each step table, its base `reference` table, and its step-level version
overlays adjacent in `tests.toml`; this keeps all behavior for a step readable
in one block.

```toml
[00_p2y.reference]
"STDOUT" = ["== P2Y completed =="]

[00_p2y.versions."6".reference]
"STDOUT" = ["Game Over"]
```

Current imported DFT workflows declare support for Yambo 5 and 6, use the
Yambo 6 tarball repository for both versions, and keep Yambo 5 step-level
compatibility differences under `versions."5"` overlays. Non-DFT workflows
currently declare Yambo 5 support only and use the legacy tests repository. To
add a future major version, extend normalization support in
`src/yambo_tester/versioning.py`, then add compact workflow or step overlays
only where behavior differs.

## Runlevel Selection

`yambo-tester --runlevel <name>` runs all steps whose `runlevel` matches
`<name>`, plus the transitive closure of their `dependencies`. Steps outside
that selected set are still written to `results.toml` with an intentional skip
marker so pytest reports them as skipped instead of failing on missing outputs.

With no selected runlevel, every workflow step runs as before.


Reference type detection is based on `Path(reference_key).name`, so
`REFERENCE/Y6/o-file`, `REFERENCE/Y5/r-file`, and legacy `o-file` keys are
classified by their basename.

## Test Sets

`set = "small" | "medium" | "large"` is workflow metadata
(`WORKFLOW_METADATA_KEYS`, version overlay allowed). `--small`, `--medium`
and `--large` replace `[tests]` with the workflows of that set and the smaller
ones (`workflow_set_tests()` in `src/yambo_tester/selection.py`), keeping
only the workflows that support the detected Yambo major version. Required
workflows are added by `requires` and carry no `set`; a standalone DFT
workflow (Iron_With-SOC/DFT) has its own. A workflow without
`set` is not stable. The packaged `[tests]` table is the small set;
`-i --medium` and `-i --large` write the template with that set in `[tests]`
(`set_tests_table()` in `src/yambo_tester/config.py`, every Yambo version).

Sets at their introduction (2026-12-02, times at 1x1 with Yambo 5.3.0):

- small (~4.5 min serial): AlAs/GW, Al_bulk/ELPH, Al_bulk/GW-OPTICS,
  H2/OPTICS, H2/RT, H2/SC, He/GW, PA_chain/GW, PA_chain/GW-OPTICS, hBN/GW.
- medium (+~17 min): Al111/OPTICS, Al_bulk/GW, C6H3Cl3/GW-OPTICS, CH4 (five
  variants), H_chain/OPTICS-2.05, H_chain/OPTICS-2.5, Iron_With-SOC/DFT, SiH4/OPTICS,
  hBN/GW-OPTICS (Si_bulk/DFT was here until it became the DFT of Si_bulk/GW,
  2026-12-03).
- large (+~30 min): Iron_Without-SOC/GW, Nickel/GW, Si_bulk/GW, hBN_2D/GW.
- not stable: Al_bulk/ELPH (taken out of the small set on 2026-12-09: kept, but run only
  when listed in `[tests]`). Si_bulk/GW-RUNTIME was removed on 2026-12-03,
  GrCo/GW_bench on 2026-12-20 (benchmarks move to their own tree, see
  `docs/ai-dev/benchmark-redesign_plan.md`).

`yambo-tester --list-sets` prints the current lists.

## Workflow Dependencies

A workflow may declare the workflow type of the same system whose SAVE it
starts from:

```toml
requires = "DFT"  # starts from the SAVE of <system>/DFT

[yambo_versions]
supported = ["5", "6"]

[02_hf]
exe = "yambo"
dependencies = []
```

- `requires` is workflow metadata (`WORKFLOW_METADATA_KEYS`); it can be
  overridden in a top-level `[versions."<major>"]` overlay.
- A `requires` workflow has no `sha256`/`tarball_url` and no conversion step;
  the required workflow keeps the `p2y`/`a2y` step and its references.
- Every `DFT` workflow runs `01_init` after its conversion step (except
  Iron_With-SOC, see its `tests.toml`), so the dependent workflows have none:
  their steps start from the copied SAVE, which already holds the init
  databases, and use `dependencies = []`.
- The DFT init of Al_bulk and PA_chain sets `MaxGvecs` (as their GW-OPTICS
  workflows), so their `GW` steps inherit the reduced G-vector set.
  Their Y5 GW references were regenerated for it; the Y6 ones still come from
  the full set and need a Yambo 6 run.
- `setup_rundir()` copies `<scratch>/<system>/<requires>/SAVE` into the run
  directory. If the required workflow has no `results.toml`, a step with a
  non-zero return code, or no `SAVE`, the dependent workflow is marked and
  `run_test()` records every step with return code `-9996` and
  `skip_reason = "required-workflow-failed"`; pytest reports them as skipped.
- The CLI runs required workflows before their dependents, adds missing ones,
  rejects cycles, and runs a required workflow in full even with `--runlevel`.
- `--download_only` skips workflows with `requires`.

Currently AlAs, Al_bulk, He, hBN, hBN_2D, Iron_Without-SOC, Nickel and
PA_chain `GW`, H2 `OPTICS`, `RT` and `SC`, and C6H3Cl3 `GW-OPTICS`, require `DFT`; H_chain `OPTICS-2.05` and `OPTICS-2.5` require `DFT-2.05` and `DFT-2.5`; Al111 and SiH4 `OPTICS` require `DFT`; each CH4 variant requires its `DFT-<variant>`; hBN `GW-OPTICS` requires `DFT-GW-OPTICS`; Si_bulk `GW` and Al_bulk and PA_chain `GW-OPTICS` require `DFT`.
Al_bulk/ELPH keeps its own SAVE tarball (it also needs the `ndb.elph_gkkp` phonon databases).

The procedure for importing a legacy system as a `DFT` workflow plus
`requires = "DFT"` workflows (DFT inputs, conversion tarball, Y5/Y6 reference
policy, Yambo 5 -> 6 renames) is in `ADDING_TESTS.md`, section "Importing A
Legacy System".

## Workflow Step Templates

Reusable step metadata lives in
`src/yambo_tester/data/workflow_templates.toml`. Each top-level table is a
`step_type` that a workflow step can reference:

```toml
[00_p2y]
step_type = "p2y"
input_dir = "Si.save"

[01_init]
step_type = "init"

[02_HF]
step_type = "HF"
```

The initial DFT template set is intentionally narrow: `p2y` for QE
conversion, `init` for initialization after the previous step, `HF` for
standard Hartree-Fock/local-XC checks, and `a2y` for ABINIT smoke conversion.
The conversion templates use matching runlevels: `p2y` and `a2y`. `p2y`
includes the common stdout marker; workflows that validate conversion
databases add those references locally. Workflows that need explicit init input
files keep those paths as local overrides on `step_type = "init"`.

`runner.setup_rundir()` copies the source workflow to scratch, reads the
scratch `tests.toml`, expands any templated steps, and rewrites only the
scratch file. Source fixtures may stay compact, while execution, debugging,
version overlays, runlevel selection, and validation continue to consume a
normal fully expanded `tests.toml`.

Supported placeholders are `{step}` for the local table name and
`{previous_step}` for the previous workflow step in TOML insertion order,
excluding workflow metadata tables. For the first step `{previous_step}` is
empty, and empty dependencies are dropped, so a first `init` step gets
`dependencies = []`. Placeholders are applied recursively in
strings, lists, dictionaries, reference keys, reference values, and
version-specific sections.

Expansion keeps top-level workflow metadata such as `sha256`, `tarball_url`,
`requires`, `yambo_versions`, and top-level `versions` unchanged. For each templated step,
template base fields are applied first, then local base overrides. Template and
local reference tables merge by reference key, with local keys winning. Version
sections are expanded similarly: template version fields are applied first, then
local version fields. Version-specific reference tables are written as complete
replacement tables for that version, so they should contain the references that
apply to that Yambo major version.

Unknown `step_type` values fail during setup with a clear `ValueError` naming
the missing template and workflow file. Fully expanded old-style steps remain
valid and are copied unchanged.
