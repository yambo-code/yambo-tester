# Copyright (c) 2025 Nicola Spallanzani
# Riccardo Reho
# Licensed under the MIT License. See LICENSE file for details.
"""Benchmark definitions, settings, parallel strategy, timers and collection.

A benchmark is a directory ``benchmarks/<system>/<variant>`` whose ``tests.toml`` has
``set = "benchmark"``. Running it is done by ``bench_runner``; see
docs/ai-dev/benchmark-redesign_plan.md and the README.
"""

import csv  # summary.csv
import json  # TOML value rendering (strings, numbers, lists)
import re  # input patching and time parsing
import tomllib  # packaged data and benchmark metadata
import importlib.resources  # packaged data files
from pathlib import Path  # filesystem paths

from .versioning import normalize_yambo_version  # version helpers

_UNITS = {"d": 86400.0, "h": 3600.0, "m": 60.0, "s": 1.0}  # seconds per Yambo time unit
BENCHMARK_SET = "benchmark"  # set value that marks a benchmark tests.toml
PHASES = ("qe", "init", "bench")  # execution phases, in order
STAR = "*"  # parallel role taking the remaining MPI tasks

# Defaults of the config.toml tables; tests.toml [benchmark] / [benchmark.qe] override them, config.toml wins.
BENCH_DEFAULTS = {"launcher": "local", "save_dir": "", "nodes": [1], "tasks_per_node": 1, "threads": 1, "bind": True}
QE_DEFAULTS = {"nodes": 1, "tasks_per_node": 0, "threads": 0, "options": "", "modules": [], "setup": []}
YAMBO_ENV_DEFAULTS = {"modules": [], "setup": []}
SLURM_DEFAULTS = {"partition": "", "account": "", "qos": "", "time": "02:00:00", "time_qe": "", "time_init": "",
                  "time_nodes": {}, "gpus_per_node": 0, "modules": [], "setup": [], "sbatch": [],
                  "launcher": "srun", "template": ""}
LAUNCHERS = ("local", "slurm")
SUMMARY_COLUMNS = ["Time-Profile", "Dipoles", "Xo", "X", "Self Energy", "Other"]  # timing columns (seconds)


# ----------------------------------------------------------------------------- definitions

def benchmarks_root():
    """Directory of the packaged benchmarks."""
    return Path(str(importlib.resources.files("yambo_tester") / "benchmarks"))


def list_benchmarks(root=None):
    """Names "<system>/<variant>" of every benchmark under root (tests.toml with set = "benchmark")."""
    root = Path(root) if root else benchmarks_root()
    names = []
    for tests_toml in sorted(root.glob("*/*/tests.toml")):
        with open(tests_toml, "rb") as f:
            if tomllib.load(f).get("set") == BENCHMARK_SET:
                names.append(f"{tests_toml.parent.parent.name}/{tests_toml.parent.name}")
    return names


def load_benchmark(name, root=None):
    """Return (directory, tests.toml content) of benchmark `name`; clear error if unknown."""
    root = Path(root) if root else benchmarks_root()
    path = root / str(name)
    tests_toml = path / "tests.toml"
    known = ", ".join(list_benchmarks(root)) or "none"
    if not str(name).count("/") == 1 or not tests_toml.is_file():
        raise ValueError(f"Unknown benchmark '{name}'. Available benchmarks: {known}.")
    with open(tests_toml, "rb") as f:
        definition = tomllib.load(f)
    if definition.get("set") != BENCHMARK_SET:
        raise ValueError(f"{tests_toml} is not a benchmark (set = \"{BENCHMARK_SET}\" missing). Available: {known}.")
    return path, definition


def _positive_int(value, label):
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{label} must be a positive integer, not {value!r}.")
    return value


def benchmark_settings(config, definition):
    """Merge defaults, tests.toml and config.toml into the settings of one benchmark run.

    Returns {"bench": ..., "parallel": ..., "limits": ..., "qe": ..., "yambo": ..., "slurm": ...}.
    """
    user = dict(config.get("benchmark", {}))
    meta = dict(definition.get("benchmark", {}))
    bench = dict(BENCH_DEFAULTS)
    bench.update({k: meta[k] for k in ("nodes", "tasks_per_node", "threads") if k in meta})
    bench.update({k: v for k, v in user.items() if not isinstance(v, dict)})
    parallel = user.get("parallel", meta.get("parallel", {}))
    qe = {**QE_DEFAULTS, **meta.get("qe", {}), **user.get("qe", {})}
    yambo = {**YAMBO_ENV_DEFAULTS, **user.get("yambo", {})}
    slurm = {**SLURM_DEFAULTS, **config.get("slurm", {})}

    if bench["launcher"] not in LAUNCHERS:
        raise ValueError(f"[benchmark] launcher must be one of {', '.join(LAUNCHERS)}, not {bench['launcher']!r}.")
    nodes = bench["nodes"] if isinstance(bench["nodes"], list) else [bench["nodes"]]
    bench["nodes"] = [_positive_int(n, "[benchmark] nodes") for n in nodes] or [1]
    for key in ("tasks_per_node", "threads"):
        _positive_int(bench[key], f"[benchmark] {key}")
    _positive_int(qe["nodes"], "[benchmark.qe] nodes")
    for key in ("tasks_per_node", "threads"):  # 0 = as [benchmark]
        qe[key] = qe[key] or bench[key]
        _positive_int(qe[key], f"[benchmark.qe] {key}")
    for table in (qe, yambo, slurm):
        for key in ("modules", "setup", "sbatch"):
            if key in table and isinstance(table[key], str):
                table[key] = [table[key]] if table[key] else []
    return {"bench": bench, "parallel": parallel, "limits": meta.get("limits", {}),
            "names": meta.get("names", {}), "qe": qe, "yambo": yambo, "slurm": slurm}


def scaling_points(settings):
    """Node counts of this run: the [benchmark] nodes list with slurm, a single point (1) locally."""
    bench = settings["bench"]
    return list(bench["nodes"]) if bench["launcher"] == "slurm" else [1]


# ----------------------------------------------------------------------------- parallel strategy

def resolve_parallel(parallel, ntasks):
    """Return {block: {role: tasks}} with "*" replaced by the remaining tasks; ValueError if impossible."""
    resolved = {}
    for block, roles in parallel.items():
        stars = [role for role, value in roles.items() if value == STAR]
        if len(stars) > 1:
            raise ValueError(f"[benchmark.parallel] {block}: at most one \"*\" role, found {', '.join(stars)}.")
        product = 1
        for role, value in roles.items():
            if value != STAR:
                _positive_int(value, f"[benchmark.parallel] {block}.{role}")
                product *= value
        if stars:
            if ntasks % product:
                raise ValueError(f"[benchmark.parallel] {block}: {ntasks} MPI tasks are not a multiple of "
                                 f"the fixed roles ({product}).")
            values = {role: (ntasks // product if value == STAR else value) for role, value in roles.items()}
        else:
            if product != ntasks:
                raise ValueError(f"[benchmark.parallel] {block}: roles multiply to {product}, not to the "
                                 f"{ntasks} MPI tasks (use \"*\" for one role).")
            values = dict(roles)
        resolved[block] = values
    return resolved


def limit_violations(resolved, limits, label=""):
    """Messages for every role above its [benchmark.limits] value (0 = no limit)."""
    messages = []
    for block, roles in resolved.items():
        for role, value in roles.items():
            limit = limits.get(block, {}).get(role, 0)
            if limit and value > limit:
                messages.append(f"{block}.{role} = {value} > {limit}{f' (limit of {label})' if label else ''}")
    return messages


def check_parallel(settings, label=""):
    """Resolve the strategy for every scaling point; ValueError listing every problem."""
    bench, problems, plans = settings["bench"], [], {}
    for nodes in scaling_points(settings):
        ntasks = nodes * bench["tasks_per_node"]
        try:
            plans[nodes] = resolve_parallel(settings["parallel"], ntasks)
        except ValueError as e:
            problems.append(f"{nodes} node(s), {ntasks} tasks: {e}")
            continue
        problems += [f"{nodes} node(s), {ntasks} tasks: {m}" for m in
                     limit_violations(plans[nodes], settings["limits"], label)]
    if problems:
        raise ValueError("Parallel strategy not valid:\n  " + "\n  ".join(problems))
    return plans


def load_parallel_names(major, overrides=None):
    """Return the generic block -> Yambo variable prefix map for a major version."""
    with (importlib.resources.files("yambo_tester.data") / "parallel_names.toml").open("rb") as f:  # packaged map
        names = dict(tomllib.load(f)[normalize_yambo_version(major)])  # table of this version
    names.update((overrides or {}).get(normalize_yambo_version(major), {}))  # [benchmark.names."<major>"] wins
    return names  # e.g. {"chi": "PPA", ...}


def parallel_lines(resolved, major, overrides=None):
    """{"<NAME>_CPU": "1 1 8", "<NAME>_ROLEs": "q g b", ...} for a resolved strategy."""
    names = load_parallel_names(major, overrides)
    lines = {}
    for block, roles in resolved.items():
        if block not in names:
            raise ValueError(f"Unknown [benchmark.parallel] block '{block}' (known: {', '.join(names)}).")
        lines[f"{names[block]}_CPU"] = " ".join(str(v) for v in roles.values())
        lines[f"{names[block]}_ROLEs"] = " ".join(roles)
    return lines


def patch_input(path, lines):
    """Replace existing NAME= lines of a Yambo input, append missing ones, keep the rest."""
    text = Path(path).read_text().splitlines()  # input lines
    for var, value in lines.items():  # each parallel variable
        new = f'{var}= "{value}"'  # Yambo string syntax
        pattern = re.compile(rf"^\s*{re.escape(var)}\s*=", re.IGNORECASE)  # existing assignment (Yambo is case-insensitive)
        hits = [i for i, line in enumerate(text) if pattern.match(line)]  # matching line indices
        for i in hits:  # replace every occurrence
            text[i] = new  # overwrite
        if not hits:  # variable missing
            text.append(new)  # append at the end
    Path(path).write_text("\n".join(text) + "\n")  # save


# ----------------------------------------------------------------------------- config.toml writer (-i --benchmark)

def _toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(v)}" for k, v in value.items()) + " }" if value else "{}"
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(value)


def benchmark_config_text(name, root=None):
    """Text of the config.toml written by `yambo-tester -i --benchmark <name>`."""
    _, definition = load_benchmark(name, root)
    settings = benchmark_settings({}, definition)
    bench, qe = settings["bench"], settings["qe"]
    nodes = definition.get("benchmark", {}).get("nodes", bench["nodes"])
    out = [f"# yambo-tester benchmark configuration, written by `yambo-tester -i --benchmark {name}`.",
           "# Run it with `yambo-tester` from this directory; edit the values first if needed.",
           "",
           "[parameters]",
           'label = "bench"',
           'scratch_dir = "scratch"',
           'yambo_bin = ""          # directory of yambo and p2y (empty: from PATH of the Yambo phase)',
           'mpi_launcher = "mpirun" # launcher of the local runs',
           "tollerance = 0.1        # default relative tolerance of the reference checks",
           'yambo_version = ""      # empty: detected from yambo -h',
           'yambo_variant = ""      # development-branch input dialect, e.g. "develop"',
           "",
           "[executables]",
           'yambo = "yambo"',
           'p2y = "p2y"',
           'pw = "pw.x"',
           "",
           "[benchmark]",
           f"name = {_toml_value(name)}",
           'launcher = "local"      # "local": one run on this machine; "slurm": one job per node count',
           'save_dir = ""           # initialized SAVE (p2y + init) of this benchmark: QE and init are skipped',
           f"{'nodes = ' + _toml_value(nodes):<24} # slurm only",
           f"{'tasks_per_node = ' + str(bench['tasks_per_node']):<24} # MPI tasks per node (local: MPI tasks of the run)",
           f"{'threads = ' + str(bench['threads']):<24} # OpenMP threads per MPI task",
           "bind = true              # local: bind MPI tasks to distinct cores",
           "",
           '[benchmark.parallel]     # block -> role -> MPI tasks; "*" = the remaining tasks (at most one per block)']
    limits = definition.get("benchmark", {}).get("limits", {})
    for block, roles in limits.items():
        text = ", ".join(f"{role} <= {value}" for role, value in roles.items() if value)
        if text:
            out.append(f"# limits of {name}: {block}: {text}")
    for block, roles in settings["parallel"].items():
        out.append(f"{block} = {_toml_value(roles)}")
    out += ["",
            "[benchmark.qe]           # QE phase (scf, nscf), skipped with save_dir",
            f"{'nodes = ' + str(qe['nodes']):<24} # slurm only",
            "tasks_per_node = 0       # 0 = as [benchmark]",
            "threads = 0              # 0 = as [benchmark]",
            f"{'options = ' + _toml_value(qe['options']):<24} # appended to pw.x (scf and nscf)",
            "modules = []             # loaded before each QE step (local and slurm)",
            "setup = []               # shell lines before the modules, e.g. \"source /etc/profile.d/lmod.sh\", \"module purge\"",
            "",
            "[benchmark.yambo]        # Yambo phases (p2y, init, benchmark)",
            "modules = []",
            "setup = []",
            "",
            "[slurm]                  # used with launcher = \"slurm\"",
            'partition = ""',
            'account = ""',
            'qos = ""                 # empty: no #SBATCH line',
            'time = "02:00:00"',
            '# time_qe = "10:00:00"   # QE job',
            '# time_init = "01:00:00" # p2y + init job',
            '# time_nodes = { 1 = "04:00:00" }',
            "gpus_per_node = 0        # 0: no --gres",
            "modules = []             # loaded in every job (e.g. the Python environment of yambo-tester)",
            "setup = []",
            "sbatch = []              # extra #SBATCH options, e.g. [\"--exclusive\", \"--mem=0\"]",
            'launcher = "srun"        # MPI launcher inside the jobs',
            'template = ""            # own job script (placeholders: see README)',
            ""]
    return "\n".join(out)


# ----------------------------------------------------------------------------- QE output

def pw_quantities(text):
    """Last total energy (Ry), Fermi energy (eV) and total magnetization (Bohr mag/cell) of a pw.x output."""
    found = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("!") and "total energy" in stripped:
            found["etot"] = float(stripped.split("=")[1].split()[0])
        elif "the Fermi energy is" in stripped:
            found["efermi"] = float(stripped.split("is")[1].split()[0])
        elif stripped.startswith("total magnetization") and "=" in stripped:
            found["magn"] = float(stripped.split("=")[1].split()[0])
    return found


def write_pw_outputs(text, run_dir, step):
    """Write o-<step>.etot / .efermi / .magn (one row "1 value") for the quantities found."""
    written = []
    for key, value in pw_quantities(text).items():
        path = Path(run_dir) / f"o-{step}.{key}"
        path.write_text(f"# {key} of {step}\n1 {value!r}\n")
        written.append(path)
    return written


# ----------------------------------------------------------------------------- timers

def time_in_seconds(value):
    """Convert Yambo times such as '0.0004s', '22m-10s', '01h-41m' to seconds."""
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", value)  # number+unit pairs
    if not parts:  # bare number
        return float(value)  # already seconds
    return sum(float(n) * _UNITS[u] for n, u in parts)  # total seconds


def load_timer_labels():
    """Return the packaged report-label table (resources and timing columns, Y5+Y6)."""
    with (importlib.resources.files("yambo_tester.data") / "benchmark_timers.toml").open("rb") as f:  # packaged table
        return tomllib.load(f)  # {"resources": {...}, "columns": {...}}


def parse_report(r_file):
    """Return resources and Clock timers (seconds) from a Yambo r- report, plus summary columns."""
    table = load_timer_labels()  # labels for Y5 and Y6
    labels = {label: key for key, names in table["resources"].items() for label in names}  # header label -> key
    res, timing, in_clock = {}, {}, False  # outputs and section flag
    for line in Path(r_file).read_text(errors="replace").splitlines():  # report lines
        if not line.strip():  # blank line closes the Clock section
            in_clock = False  # leave section
        elif in_clock and ":" in line:  # "timer :  12.3s P1 ..."
            key, rest = line.rsplit(" : ", 1) if " : " in line else line.split(":", 1)  # timer name and values
            timing[key.strip()] = time_in_seconds(rest.split()[0])  # MAX column
        elif "Clock:" in line:  # Clock section header
            in_clock = True  # enter section
        elif "[Time-Profile]" in line:  # total wall time
            timing["Time-Profile"] = time_in_seconds(line.split(":", 1)[1])  # seconds
        else:  # header resources
            for label, key in labels.items():  # known labels
                if line.strip().startswith(label) and ":" in line:  # e.g. " MPI Cores :  16"
                    res[key] = int(line.split(":", 1)[1])  # integer value
    summary, missing = {"Time-Profile": timing.get("Time-Profile", 0.0)}, []  # summary columns, columns without timers
    for column, names in table["columns"].items():  # timing column -> timer labels
        found = [timing[n] for n in names if n in timing]  # timers present in this report
        summary[column] = sum(found)  # summed MAX times
        if not found:  # no known label in this report
            missing.append(column)  # reported as a warning
    summary["Other"] = summary["Time-Profile"] - sum(v for k, v in summary.items() if k != "Time-Profile")  # remainder
    return {"resources": res, "timing": timing, "summary": summary, "missing": missing}  # parsed report


# ----------------------------------------------------------------------------- collection

def collect(root, out=print):
    """Read every benchmark.toml under root, print the scaling table, write root/summary.csv."""
    rows = []
    for path in sorted(Path(root).rglob("benchmark.toml")):
        with open(path, "rb") as f:
            data = tomllib.load(f)
        if "timing" not in data:
            continue
        rows.append(data)
    if not rows:
        out(f"No benchmark.toml with timings under {root}.")
        return []
    rows.sort(key=lambda r: (r.get("name", ""), r["tasks"] * r["threads"], r["nodes"]))  # tasks = MPI tasks of the run
    base = {}
    table = []
    for r in rows:
        cores = r["tasks"] * r["threads"]
        time = r["timing"].get("Time-Profile", 0.0)
        b_cores, b_time = base.setdefault(r.get("name", ""), (cores, time))
        speedup = b_time / time if time else 0.0
        efficiency = speedup * b_cores / cores if cores else 0.0
        table.append({"name": r.get("name", ""), "nodes": r["nodes"], "tasks": r["tasks"], "threads": r["threads"],
                      **{c: r["timing"].get(c, 0.0) for c in SUMMARY_COLUMNS},
                      "speedup": speedup, "efficiency": efficiency, "status": r.get("status", ""),
                      "yambo": r.get("yambo_build", ""), "run_dir": r.get("run_dir", str(path.parent))})
    fields = list(table[0])
    with open(Path(root) / "summary.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in table:
            writer.writerow({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in row.items()})
    head = f"{'benchmark':<16} {'nodes':>5} {'tasks':>6} {'thr':>4} {'time[s]':>10} {'Xo':>9} {'X':>8} " \
           f"{'SE':>9} {'speedup':>8} {'eff':>6}  status"
    out(head)
    for row in table:
        out(f"{row['name']:<16} {row['nodes']:>5} {row['tasks']:>6} {row['threads']:>4} {row['Time-Profile']:>10.1f} "
            f"{row['Xo']:>9.1f} {row['X']:>8.1f} {row['Self Energy']:>9.1f} {row['speedup']:>8.2f} "
            f"{row['efficiency']:>6.2f}  {row['status']}")
    out(f"Written {Path(root) / 'summary.csv'}")
    return table
