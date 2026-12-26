# Adding New Tests

This guide describes how to add a new test to `yambo-tester`. A test is made of
small files committed to the repository, plus a compressed tarball containing the
large `SAVE` databases used at runtime.

## Test Layout

Tests are organized by system name and workflow type:

```text
<system>/
  <workflow>/
    INPUTS/
      Y6/
    REFERENCE/
      Y6/
    SAVE/
    tests.toml
```

For example:

```text
Al_bulk/
  GW-OPTICS/
    INPUTS/
      Y6/
    REFERENCE/
      Y6/
    SAVE/
    tests.toml
```

Workflow names follow the physics of their steps:

- `DFT`: the conversion step (`p2y`/`a2y`) and `01_init`.
- `GW`: quasi-particle calculations only.
- `GW-OPTICS`: optics built on top of GW, e.g. BSE on GW energies
  (`C6H3Cl3/GW-OPTICS`, `Al_bulk/GW-OPTICS`).
- `OPTICS`: optics that does not use GW, e.g. IP/RPA/TDDFT spectra or BSE
  on Kohn-Sham energies (`H2/OPTICS`). Other non-GW workflows take the name
  of their method, such as `RT`, `PL` or `ELPH`.

The directory is copied to the scratch area before running. The tarball is then
extracted in the scratch test directory, so the extracted data must match the
same layout and provide the runtime `SAVE/` directory expected by Yambo.

Use only one `SAVE/` directory for new tests. Some imported legacy tests contain
both `SAVE/` and `SAVE_converted/`; when `SAVE_converted/` exists, the runner
renames the original `SAVE/` to `oldSAVE/` and uses `SAVE_converted/` as the
runtime `SAVE/`. This is retained for compatibility with imported tests and
should not be used for new tests. New tests should provide `SAVE/` databases for
the current supported Yambo version.

## Input And Reference Files

Put Yambo input files in versioned directories such as `INPUTS/Y6/` and, when Yambo 5 behavior differs, `INPUTS/Y5/`. The path used in `tests.toml` is relative to the workflow directory and is passed to Yambo with `-F`.

Put reference files in versioned directories such as `REFERENCE/Y6/` and `REFERENCE/Y5/`. Reference keys in `tests.toml` should be explicit workflow-relative paths such as `REFERENCE/Y6/o-02_QP.qp`; legacy bare keys still resolve through `REFERENCE/<key>`. The validator classifies references by the basename and currently understands these reference types:

- `r-*`: report files. The generated report is checked for the successful-run
  marker `Game Over & Game summary`.
- `o-*`: text output files. Numerical columns are compared against the reference.
- `o-*.ndb.*`: text references for NetCDF database variables. The generated
  database is read with `netCDF4`, and only the variables listed in `tests.toml`
  are compared.

Large runtime databases should not be committed directly. Keep only small
placeholder files in the repository if needed, and put the real `SAVE/` content
in the test tarball.

### Preparing NetCDF Text References

Use `tester-dump` to create small textual references from selected NetCDF
variables instead of committing large `ndb.*` or `ns.*` database files. The
command is installed with `yambo-tester` and writes the numeric stream expected
by database reference validation.

The preferred syntax repeats `-v` once per variable:

```bash
tester-dump -i 02_QP/ndb.QP -v QP_Z -o REFERENCE/Y6/o-02_QP.ndb.QP
tester-dump -i 02_QP/ndb.QP -v QP_E -v QP_Z -o REFERENCE/Y6/o-02_QP.ndb.QP
```

Comma-separated variables are also accepted:

```bash
tester-dump -i 02_QP/ndb.QP -v QP_E,QP_Z -o REFERENCE/o-02_QP.ndb.QP
```

Variables are written in the order requested on the command line. Each variable
is flattened in the natural order returned by `netCDF4`; if it contains more
than 100 elements, only the first 100 flattened values are written. A slice is
written in full, with the same syntax used in `variables`:

```bash
tester-dump -i SAVE/ns.kb_pp_pwscf_fragment_1 -v "PP_KB_K1[:, :, ::74]" -o REFERENCE/Y5/o-00_p2y.ns.kb_pp_pwscf_fragment_1
```

The output
file contains only numeric values, one value per line, with no headers, comments,
variable names, or blank lines.

## SAVE Tarball

The tarball name is derived from the test name and workflow type:

- Use `<system>_<workflow>.tar.gz` when the names differ, for example
  `Al_bulk_GW-OPTICS.tar.gz`.
- Use `<system>.tar.gz` when the names are the same (no current workflow does
  this; new workflows should use a type name such as `GW-OPTICS`).

Create the archive from a directory that contains the test runtime data with the
same workflow layout expected after extraction. The runner extracts the archive
inside the scratch `<system>/` directory, so for a workflow named `GW-OPTICS`
under `Al_bulk`, the archive must provide:

```text
GW-OPTICS/
  SAVE/
```

or any other runtime directories needed by that workflow. After extraction, the
runner copies the committed fixture into:

```text
<scratch>/<timestamp_label>/<system>/<workflow>/
```

and extracts the tarball into:

```text
<scratch>/<timestamp_label>/<system>/
```

A typical local command is:

```bash
cd Al_bulk
tar -czf ../Al_bulk_GW-OPTICS.tar.gz GW-OPTICS/SAVE
```

### Conversion-Workflow Tarball

A `DFT` workflow that runs a conversion step (`p2y` or `a2y`) does not ship a
`SAVE/` directory: its tarball `<system>_DFT.tar.gz` holds the raw DFT output
the conversion step reads, and the step builds `SAVE/` at runtime. For
example:

```text
DFT/DB/0D_H2_o_DS2_WFK.nc     # H2_DFT.tar.gz, read by a2y (input = "DB/0D_H2_o_DS2_WFK.nc")
DFT/si.save/...               # Si_bulk_DFT.tar.gz, read by p2y (input_dir = "si.save")
```

Workflows with `requires = "DFT"` have no tarball at all; see
[Importing A Legacy System](#importing-a-legacy-system).

Place the tarball in the configured cache directory. The default cache directory
is `cache/`, and it can be changed in `config.toml` or on the command line:

```bash
yambo-tester --cache /path/to/cache
```

Compute the archive checksum and copy it into `tests.toml`:

```bash
sha256sum cache/Al_bulk_GW-OPTICS.tar.gz
```

`tests.toml` should also declare the default tarball source URL and supported
Yambo major versions. Version-specific workflow metadata can be overlaid with a
top-level `[versions."<major>"]` table:

```toml
sha256 = "0123456789abcdef..."
tarball_url = "https://github.com/yambo-code/yambo-tester-databases/releases/download/db-2026.12"

[yambo_versions]
supported = ["5", "6"]

[versions."5"]
tarball_url = "https://media.yambo-code.eu/robots/databases/tests"
```

New tarballs are published as assets of a release of the public
`yambo-code/yambo-tester-databases` GitHub repository, and `tarball_url` is the
download path of that release:

```toml
tarball_url = "https://github.com/yambo-code/yambo-tester-databases/releases/download/<tag>"
```

`yambo-tester` downloads `<tarball_url>/<System>_<Type>.tar.gz`. Never replace
an asset of an existing release with different content: publish a new release
(tags `db-<YYYY.MM>`, e.g. `db-2026.12`) and update `tarball_url` and `sha256`
only in the workflows that changed. For example:

```bash
gh release create db-2027.01 --repo yambo-code/yambo-tester-databases \
    --title "Test databases 2027.01" --notes "..." <System>_<Type>.tar.gz
```

Release `db-2026.12` holds the tarballs of every DFT workflow. Only legacy
Yambo 5 tarballs not yet migrated (e.g. `Al_bulk/ELPH`) are still served from
`https://media.yambo-code.eu/robots/databases/tests`.

At runtime, tarball URLs are resolved from CLI `--download_link`, then
`download_link` in `config.toml`, then the workflow metadata after applying the
selected Yambo-version overlay. Workflows that do not support the selected
major version are recorded as intentional skips.

## Writing `tests.toml`

Each workflow directory must contain a `tests.toml` file. It starts with
workflow metadata, followed by one table per run step.

```toml
sha256 = "0123456789abcdef..."
tarball_url = "https://github.com/yambo-code/yambo-tester-databases/releases/download/db-2026.12"
set = "medium"  # test set; leave it out while the workflow is not stable

[yambo_versions]
supported = ["5", "6"]

[01_init]
exe = "yambo"
input = "INPUTS/Y6/01_init"
output = "01_init"
runlevel = "init"
dependencies = []
[01_init.reference]
"REFERENCE/Y6/o-01_init.ndb.gops" = ["SAVE/ndb.RL_shells", "ng_in_shell", "E_of_shell"]
"REFERENCE/Y6/o-01_init.ndb.KPT_indexes_fragment_1" = ["SAVE/ndb.KPT_indexes_fragment_1", "Qindx"]
"REFERENCE/Y6/r-01_init_setup" = ["Game Over & Game summary"]

[02_qp]
exe = "yambo"
input = "INPUTS/Y6/02_QP"
output = "02_QP"
runlevel = "qp"
dependencies = ["01_init"]
[02_qp.reference]
"REFERENCE/Y6/o-02_QP.qp" = { path = "02_QP/o-02_QP.qp", skip_columns = [5] }
"REFERENCE/Y6/o-02_QP.ndb.QP" = { path = "02_QP/ndb.QP", variables = ["QP_Z"] }
"REFERENCE/Y6/r-02_QP_gw0_dyson" = ["Game Over & Game summary"]
```

Required step fields:

- `exe`: executable key from the configuration registry, such as `yambo`,
  `ypp`, a project key such as `elph` or `elph_pp`, or a custom key defined
  under `[executables]`. Project keys are `<project>` for the yambo executable
  and `<project>_pp` for its ypp (`rt`/`rt_pp`, `sc`/`sc_pp`, `nl`/`nl_pp`,
  `elph`/`elph_pp`); `config.toml` maps them to the binaries, e.g.
  `elph = "yambo_ph"`, `elph_pp = "ypp_ph"`.
- `runlevel`: primary Yambo runlevel covered by the step, such as `init`,
  `qp`, `bse`, `optics`, `lifetimes`, `gf`, `rim_cut`, or `ypp`.
- `dependencies`: list of prerequisite step table names needed when this step
  is selected by runlevel.
- `reference`: mapping from explicit reference keys such as `REFERENCE/Y6/o-file` to generated outputs.

Optional step fields:

- `input`: input file passed with `-F`; Yambo steps normally provide this, but
  conversion-tool steps may omit it.
- `output`: output name used with `-J` and `-C`; conversion-tool steps may omit
  it when the executable does not need those options.
- `input_dir`: input directory passed with `-I`, used by conversion tools such
  as `p2y`.
- `flags`: suffix appended to the `-J` output target after a comma.
- `nprocs`: per-step MPI rank count, overriding the global `nprocs`.
- `actions`: pre-run shell-style actions. The runner supports `mkdir [-p]`,
  `cp` (files, globs allowed) and `cp -r` (directories) directly, and runs other
  commands (e.g. `rm -fr`, `mv`) with `subprocess`.
- `versions`: per-Yambo-major step overlay. The overlay is shallow; if it
  declares `reference`, that table replaces the base step `reference` table for
  that major version.

Keep step-level child tables next to the owning step: write `[step.reference]`
and `[step.versions."5"...]` immediately after `[step]` before starting the next
step.

Reference entries can use the compact list syntax:

```toml
"REFERENCE/Y6/o-02_QP.qp" = ["02_QP/o-02_QP.qp"]
"REFERENCE/Y6/o-02_QP.ndb.QP" = ["02_QP/ndb.QP", "QP_Z"]
```

or the metadata table syntax:

```toml
"REFERENCE/Y6/o-02_QP.qp" = { path = "02_QP/o-02_QP.qp", skip_columns = [5], tolerance = 0.11 }
"REFERENCE/Y6/o-02_QP.ndb.QP" = { path = "02_QP/ndb.QP", variables = ["QP_Z"], whitelist = true }
```

Supported metadata:

- `path`: generated output path. A bare filename is resolved inside the step
  output directory; paths with directories are resolved from the workflow root.
- `variables`: NetCDF variables to compare for database references. A slice in Python syntax selects part
  of a variable: `"PP_KB_K1[:, :, ::74]"`. Without a slice the first values are compared, as many as the
  reference holds: check that they are significant (they may all be zero, or belong to a tail).
- `skip_columns`: 1-based text-output columns to skip. The first data column is
  column 1.
- `algorithm`: check algorithm of the file: `relative` (default), `exact`, `absolute`, `complex`,
  `signal`, `magnitude` or `zero`. Choose it from the type of data
  ([docs/validation-rules.md](docs/validation-rules.md), "Check Algorithms").
- `columns`: algorithm per column, or per variable for databases, e.g.
  `{ exact = [1, 2], absolute = [3, 4], complex = [[5, 6]] }`. Other columns use `algorithm`.
- `noise_floor`, `offset`, `sort_by`, `proportional`, `cascade`: options of the algorithms (same section).
- `tolerance`: per-reference comparison tolerance, a number or a table
  `{ absolute = 0.001, complex = 0.05 }`. For `absolute` and `zero` it is required and has the units of the file
  (1 meV is 0.001 in text files and 3.7e-5 in databases, in Hartree). `tollerance` is also accepted
  for compatibility with the existing configuration spelling.
- `whitelist`: mark a known noisy or accepted failure as an expected failure.

Reference key `STDOUT` is special: it checks that the expected string is present
in captured command stdout or, if present, the step's `l_<exe>` log file. Report
references whose keys start with `r-` always check for report completion; a
non-empty string value also checks that the string appears in the resolved
report file.

For version-specific step behavior, add a step-local overlay:

```toml
[00_p2y.reference]
"STDOUT" = ["== P2Y completed =="]

[00_p2y.versions."6".reference]
"STDOUT" = ["Game Over"]
```

## Running The New Test

Add the test to the `[tests]` table in your local `config.toml`:

```toml
[tests]
Al_bulk = ["GW-OPTICS"]
```

Then run with the tests directory and cache directory you want to use:

```bash
yambo-tester --tests src/yambo_tester/tests --cache cache
```

The runner copies the test to scratch, extracts the tarball from the cache,
executes the steps in `tests.toml`, writes `results.toml`, and validates the
generated files with pytest.

To run only a runlevel and its declared dependencies:

```bash
yambo-tester --runlevel qp
```

Steps whose `runlevel` does not match and are not dependencies are marked as
intentional skips in `results.toml`, so their references are skipped during
pytest validation.

## Importing A Legacy System

This is the procedure used to import a system of the legacy `yambo-tests`
suite (`TESTS/MAIN/<system>`) as new workflows. `H2/DFT` and `H2/OPTICS`
are the worked example (commits `c6b5961`, `20cef67`, `38728a0`, `4dc933c`).
Port the behaviour, not the legacy scripts.

### Sources

- DFT inputs, pseudopotentials and reference outputs: the legacy
  `<system>/DFT` directory (e.g. `H2/DFT/0D_H2.in`, `0D_H2.out_REFERENCE`).
- Yambo inputs and references: the legacy dependent workflow, e.g.
  `H2/OPTICS/INPUTS/` and `H2/OPTICS/REFERENCE/`. Its `01_init` input becomes
  the init input of the new `DFT` workflow (`H2/DFT/INPUTS/Y5/01_init`).

### Workflow Layout

- `<system>/DFT` runs the conversion step (`00_a2y` or `00_p2y`) followed by
  `01_init`, and owns the tarball (`sha256`, `tarball_url`).
- Each dependent workflow (`<system>/OPTICS`, `<system>/GW`, ...) sets
  `requires = "DFT"`, has no tarball and no init step, and its steps use
  `dependencies = []` (or only dependencies between its own steps). It starts
  from a copy of the DFT `SAVE/`, which already holds the init databases.
- Keep the DFT inputs in the `DFT` workflow so the tarball can be regenerated:
  - Abinit: `input/<name>.abi` (or the older `input/<name>.in` plus
    `scf.files`), `psp/`, and `output/` with the new output and the legacy
    reference outputs (`H2/DFT/output/0D_H2.abo`, `0D_H2.out_reference`,
    `0D_H2.log_reference`);
  - QE: `scf.in`, `nscf.in`, their outputs when available, and the
    pseudopotentials.
- Write the DFT output in HDF5: QE built with HDF5 (the `<prefix>.save`
  holds `wfc*.hdf5` and `charge-density.hdf5`, not `.dat`; check
  `ldd $(which pw.x)` for `libhdf5`), Abinit NetCDF-4 (`iomode 3`). The
  QE tarball keeps only `data-file-schema.xml`, the `.hdf5` files and the
  pseudopotentials of the `.save` folder.
- Check that the new DFT run reproduces the legacy one (total energy and
  eigenvalues) and say so in the `tests.toml` header comment.
- Names that depend on the legacy layout:
  - a legacy system folder that is itself a workflow (it has `INPUTS/`
    directly) becomes `<system>/DFT` plus `<system>/WORKFLOW`, a placeholder
    name to be replaced by a descriptive one (Al111 and SiH4 became
    `OPTICS`);
  - a legacy workflow with its own DFT folder (e.g.
    `Black-Phosphorus/RT/DFT`) becomes `<system>/DFT-<workflow>` plus
    `<system>/<workflow>` with `requires = "DFT-<workflow>"`. Several
    workflows of one system can then use different DFT runs without clashing
    with `<system>/DFT`. `DFT-*` workflows follow the same rules as `DFT`.

### Executables Of Legacy Workflows

The legacy driver picks the executable from a marker file in the workflow
folder (`libs/RUN_executables.pm`) and the ypp variant from the input
runlevels (`libs/RUN_get_runlevels.pm`). Use the matching executable key as
`exe` (the binary in brackets is what `config.toml` usually maps it to):

| Legacy marker | yambo steps | ypp steps |
| --- | --- | --- |
| none | `yambo` | `ypp` |
| `RT`, `PL` | `rt` (`yambo_rt`) | `rt_pp` (`ypp_rt`) |
| `SC`, `MAGNETIC` | `sc` (`yambo_sc`) | `sc_pp` (`ypp_sc`) |
| `NL` | `nl` (`yambo_nl`) | `nl_pp` (`ypp_nl`) |
| `ELPH` | `elph` (`yambo_ph`) | `elph_pp` (`ypp_ph`) |
| `QED` | `qed` (`yambo_qed`, not in Yambo 5.3.0) | — |

These project executables are optional: register them under `[executables]`
(e.g. `rt = "yambo_rt"`, `rt_pp = "ypp_rt"`) or the steps are skipped. Workflows that need
them declare `supported = ["5"]` until they are ported to Yambo 6.

### Porting A Legacy Abinit Input To Abinit 10

The legacy Abinit inputs (Abinit 7) need these changes for `a2y` (see
`H2/DFT/input/0D_H2.abi`; AlAs, hBN and Iron use the same WFK settings with
a `scf.files` file):

- Abinit 10 reads no `.files` file: set `pseudos`, `output_file` and
  `indata_prefix`/`outdata_prefix`/`tmpdata_prefix` in the `.abi`, and run
  from the workflow directory:

  ```bash
  mpirun -np 1 abinit input/0D_H2.abi
  ```

- write a NetCDF WFK (`iomode 3`) with KB form factors (`prtkbff 1`),
  `istwfk *1` and `symmorphi 0` in the WFK dataset;
- drop `kssform`/`nbandkss` (the KSS file is obsolete).

Then pack the WFK as described in
[Conversion-Workflow Tarball](#conversion-workflow-tarball), put it in the
cache directory, and write its `sha256` and `tarball_url` in `tests.toml`.
Publishing the tarball as a release asset of `yambo-code/yambo-tester-databases`
(see [Conversion-Workflow Tarball](#conversion-workflow-tarball)) is a manual
step.

### Order Of Work And Reference Policy

1. **Yambo 5 first** (`supported = ["5"]`). Generate references with a tagged
   release (Yambo 5.3.0) on 1 MPI task and 1 OpenMP thread. Copy text outputs
   (`o-*`, `r-*`) verbatim into `REFERENCE/Y5/`; dump NetCDF databases with
   `tester-dump`. Compare with the legacy references and record the agreement
   in the `tests.toml` header comment.
2. **Then Yambo 6.** Before creating Y6 references, check that Y6 and Y5
   results agree and write what was compared and how well in the header
   comment (e.g. `H2/OPTICS`: Im eps(Y6) / Im alpha(Y5) = 4pi/Omega within
   2e-3; `Nickel/GW`: Fock within 1e-5 eV). Then add `INPUTS/Y6` and
   `REFERENCE/Y6` and set `supported = ["5", "6"]`. Base step fields describe
   Yambo 6; `versions."5"` overlays carry the Y5 input and references.
3. **Missing features.** When a version lacks a feature (Yambo 6 main has no
   BSE), set `skip = "<reason>"` on the step and clear it with `skip = ""` in
   the overlay of the version that runs it (see the BSE steps of
   `H2/OPTICS`). Use `whitelist = true` only for reference mismatches that are
   understood and harmless, such as the a2y G-vector ordering below.

### Yambo 5 To Yambo 6 Renames

| Kind | Yambo 5 | Yambo 6 |
| --- | --- | --- |
| Database | `ns.db1` | `ns.electrons` (G-vectors in `ns.lattices`) |
| Database | `ndb.gops` | `ndb.RL_shells` |
| Database | `ndb.kindx` (`Qindx`, `Sindx`) | `ndb.KPT_indexes_fragment_1` (`Qindx`), `_fragment_2` (`Sindx`) |
| Database | `ndb.em1s_fragment_1` / `X_Q_1` | `ndb.static_dielectric_matrix` / `EM1S_X_at_Q_1` |
| HF output | `o-*.hf` | `o-*.Fock-V_xc_qp` |
| HF database | `ndb.QP` | `ndb.QP_Fock-V_xc` (variable `QP energies`) |
| Input variables | `*Xd` (e.g. `NGsBlkXd`) | `OPT_*` (e.g. `OPT_NGsBlk`) |
| Input variables | `*Xs` (e.g. `BndsRnXs`) | `EM1S_*` (e.g. `EM1S_BndsRn`) |
| Input variables | `Chimod` | `TDDFTKernel` |
| Runlevels | `chi`, `em1s` | `Dyson_response`, `X_static` |

Other Yambo 6 differences met so far:

- Yambo 6 ignores `MaxGvecs`: init keeps all G shells (H2: 532 shells in
  `ndb.RL_shells`, 95 in the Y5 `ndb.gops`).
- The Yambo 6 build used for the references (6.0.0 r23880) reads the
  `develop` input dialect (`HF_lXC`/`gw`/`dyson` runlevels): run it with
  `--variant develop` or `yambo_variant = "develop"` (see `README.md`).
- It has no BSE (`APP_BSE` is not compiled) and, for 0D systems, writes
  `eps`/`eel` spectra instead of the polarizability `alpha`.

### Known Pitfall: a2y G-Vector Ordering

`a2y` from Yambo 5.3, 5.4 and 6.0 orders the G-vectors differently inside
shells of equal |G|. Wave functions and k/q indexes agree once matched by
G-vector, but direct comparisons of a2y-derived data (WF coefficients,
umklapp indexes in `ndb.kindx`) fail across versions. Keep one reference per
Yambo major version, and whitelist the affected references when the release
that generated them differs from the one under test (AlAs/DFT: Y5 references
follow a2y 5.4). `p2y` is not affected.

### Final Checklist

- Put each new top-level workflow in a test set (`set = "small"`, `"medium"`
  or `"large"` in its `tests.toml`); a workflow without `set` is not stable
  and runs only when listed in `[tests]`. Required workflows (`DFT`,
  `DFT-<workflow>`) need no `set`. Choose by run time at 1 MPI task x 1
  thread and tarball size: `small` is for GitHub-hosted CI (short
  workflows, small tarballs); `medium` and `large` for self-hosted CI.
  If you add a workflow to `small`, update the `[tests]` table of
  `src/yambo_tester/data/config.toml` and the default in `config.py`
  (`pytest` checks they match the small set).
- Update the list of workflows that require `DFT` in
  `docs/test-layout.md` (Workflow Dependencies).
- Add a dated entry to `docs/ai-dev/imported-test-validation-progress.md`.
- Update `src/yambo_tester/data/workflow_keywords.toml` if new executables or
  runlevels appear.
- Run `pytest`.
- Run the new workflows with Yambo 5 and Yambo 6.

## Executable Registry

The main configuration file now stores executables under `[executables]`
instead of top-level `[parameters]` fields. Core executables are `yambo`,
`p2y`, and `a2y`. Optional executables such as `ypp` and project tools such
as `elph` (`yambo_ph`) are only checked when you register them explicitly in
`[executables]` or override them on the command line with `--exe KEY=VALUE`.
