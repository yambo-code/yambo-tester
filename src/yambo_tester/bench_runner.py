# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.
"""Run a benchmark: QE, init and benchmark phases, locally or as a SLURM job chain.

Every step runs in a child shell of its phase: the phase `setup` lines, `module load` of its
`modules`, then the command (`bash -c '...; exec <cmd>'`). Executables and the MPI launcher are
therefore looked up in that shell, before any step runs. See docs/ai-dev/benchmark-redesign_plan.md.
"""

import os  # environment of the steps
import shlex  # shell quoting
import shutil  # run directory copy
import subprocess  # child shells, sbatch
import sys  # path of the running yambo-tester
import tomllib  # results and config files
from datetime import datetime  # run directory names
from pathlib import Path  # paths
import importlib.resources  # packaged job template

import toml  # TOML writer (results.toml, benchmark.toml, job config)

from .benchmark import (PHASES, benchmark_settings, check_parallel, load_benchmark, parallel_lines,
                        parse_report, patch_input, scaling_points, write_pw_outputs)
from .config import parse_yambo_info  # yambo -h banner
from .launcher import NO_BINDING_FLAVOURS, binding_args, flavour_from_version, is_script, LAUNCHER_NAMES, SRUN, WRAPPER
from .log import setup_test_logger  # tester.log of the run directory
from .resources import build_core_list  # free cores for binding
from .report import ResultCollector, log_result, write_failures  # failures of the reference checks
from .runner import order_steps, run_pytest, step_arguments, stdout_filename
from .selection import STEP_SKIP_REASON, STEP_SKIP_RETURNCODE
from .variants import load_variant, rewrite_input  # development-branch input dialects
from .versioning import resolve_yambo_version, workflow_steps_for_version, workflow_supports_version

YAMBO_EXECUTABLES = ("yambo", "p2y")  # looked up in yambo_bin when it is set
SAVE_MARKERS = {"5": ("ns.db1", "ndb.gops"), "6": ("ns.electrons", "ndb.RL_shells")}  # p2y + init databases
DFT_DIR = "dft"  # QE and init directory of a SLURM run


class BenchmarkError(RuntimeError):
    """A problem found before or while running a benchmark, with a message for the user."""


# ----------------------------------------------------------------------------- phase shells

def phase_env(settings, phase):
    """{"modules": [...], "setup": [...]} of a phase: [benchmark.qe] for QE, [benchmark.yambo] otherwise."""
    table = settings["qe"] if phase == "qe" else settings["yambo"]
    return {"modules": list(table.get("modules", [])), "setup": list(table.get("setup", []))}


def shell_script(env, command, env_log=None):
    """Script of a child shell: setup lines, module loads, then `command` (a list, exec'ed) or raw text.

    With `env_log`, the stderr of the setup and module lines goes to that file, so that the
    stderr of the command holds only its own messages.
    """
    lines = list(env.get("setup", [])) + [f"module load {m}" for m in env.get("modules", [])]
    if env_log and lines:
        lines = [f"exec 3>&2 2>>{shlex.quote(str(env_log))}"] + lines + ["exec 2>&3 3>&-"]
    lines.append("exec " + shlex.join([str(c) for c in command]) if isinstance(command, list) else command)
    return "\n".join(lines) + "\n"


def run_in_shell(env, command, cwd=None, environ=None):
    """Run `command` in a child shell of the phase environment; return CompletedProcess (text)."""
    return subprocess.run(["bash", "-c", shell_script(env, command)], cwd=cwd, env=environ,
                          capture_output=True, text=True)


def executable_name(key, value, yambo_bin):
    """Name or path of an executable: yambo/p2y bare names go into yambo_bin when it is set."""
    if yambo_bin and key in YAMBO_EXECUTABLES and len(Path(str(value)).parts) == 1:
        return str(Path(yambo_bin) / str(value))
    return str(value)


def resolve_in_shell(env, names):
    """{key: absolute path or None} of `names` ({key: name}) as seen by a phase shell."""
    probe = "\n".join(f"printf '%s\\t%s\\n' {shlex.quote(k)} \"$(command -v {shlex.quote(v)})\""
                      for k, v in names.items())
    result = run_in_shell(env, probe)
    found = {k: None for k in names}
    for line in result.stdout.splitlines():
        key, _, path = line.partition("\t")
        if key in found and path.strip():
            found[key] = path.strip()
    return found, result.stderr.strip()


def launcher_flavour(env, launcher):
    """MPI flavour of the launcher in the phase shell (same rules as launcher.detect_mpi_flavour)."""
    name = Path(str(launcher)).name
    if name == "srun":
        return SRUN
    if name not in LAUNCHER_NAMES and is_script(launcher):
        return WRAPPER
    result = run_in_shell(env, [launcher, "--version"])
    return flavour_from_version(result.stdout + result.stderr)


# ----------------------------------------------------------------------------- checks

def phases_of(steps):
    """{phase: [step names]} of the benchmark steps; unknown phases are an error."""
    by_phase = {p: [] for p in PHASES}
    for name, run in steps.items():
        phase = run.get("phase")
        if phase not in by_phase:
            raise BenchmarkError(f"Step {name}: phase must be one of {', '.join(PHASES)}, not {phase!r}.")
        by_phase[phase].append(name)
    return by_phase


def check_save(save_dir, major):
    """Error unless save_dir is a SAVE initialized for Yambo `major` (p2y + init databases)."""
    save = Path(save_dir).expanduser()
    if not save.is_dir():
        raise BenchmarkError(f"save_dir {save} is not a directory.")
    markers = SAVE_MARKERS[major]
    missing = [m for m in markers if not (save / m).exists()]
    if missing:
        other = [v for v, files in SAVE_MARKERS.items() if v != major and all((save / f).exists() for f in files)]
        hint = f" It looks like a Yambo {other[0]} SAVE." if other else " Run p2y and the yambo init first."
        raise BenchmarkError(f"save_dir {save} is not an initialized Yambo {major} SAVE: "
                             f"missing {', '.join(missing)}.{hint}")
    return save.resolve()


def phase_checks(config, settings, steps_by_exe, phases, launcher, logger, strict=True):
    """Resolve the executables and the launcher of each phase in its shell; error if any is missing.

    `steps_by_exe` is {phase: {exe keys}}. Returns {phase: {key: path, "launcher": path}}.
    """
    executables = dict(config.get("executables", {}))
    executables.setdefault("pw", "pw.x")
    yambo_bin = config["parameters"].get("yambo_bin", "")
    resolved, problems = {}, []
    for phase in phases:
        keys = sorted(steps_by_exe.get(phase, set()))
        unknown = [k for k in keys if k not in executables]
        if unknown:
            problems.append(f"{phase}: no [executables] entry for {', '.join(unknown)}")
            continue
        names = {k: executable_name(k, executables[k], yambo_bin) for k in keys}
        names["launcher"] = str(launcher)
        env = phase_env(settings, phase)
        found, stderr = resolve_in_shell(env, names)
        missing = [f"{k} ({names[k]})" for k, v in found.items() if v is None]
        if missing:
            where = f" after setup {env['setup']} and modules {env['modules']}" if env["setup"] or env["modules"] else \
                " in the current environment"
            problems.append(f"{phase}: not found{where}: {', '.join(missing)}")
            if stderr:
                logger.debug(f"[{phase}] shell stderr:\n{stderr}")  # module messages: log file only
        resolved[phase] = found
        for k, v in found.items():
            if v:
                logger.info(f"[{phase}] {k}: {v}")
    if problems:
        message = "Executables missing:\n  " + "\n  ".join(problems)
        if strict:
            raise BenchmarkError(message)
        logger.warning(f"{message}\nOnly a warning here: every job checks again on its compute node.")
    return resolved


def detect_yambo(settings, phase, yambo_path):
    """`yambo -h` in the phase shell: parsed version info ({} if it cannot be read)."""
    result = run_in_shell(phase_env(settings, phase), [yambo_path, "-h"])
    return parse_yambo_info(result.stderr + result.stdout)


# ----------------------------------------------------------------------------- run directory

def prepare_run_dir(bench_dir, run_dir):
    """Copy the benchmark files (and the shared <system>/PSEUDO) into run_dir."""
    run_dir = Path(run_dir)
    shutil.copytree(bench_dir, run_dir, dirs_exist_ok=True)
    pseudo = Path(bench_dir).parent / "PSEUDO"
    if pseudo.is_dir():
        shutil.copytree(pseudo, run_dir / "PSEUDO", dirs_exist_ok=True)
    return run_dir


def link_save(run_dir, save):
    """run_dir/SAVE -> save (benchmark steps write only through -J/-C)."""
    link = Path(run_dir) / "SAVE"
    if link.is_symlink() or link.exists():
        if link.is_symlink() and link.resolve() == Path(save).resolve():
            return link
        raise BenchmarkError(f"{link} already exists.")
    link.symlink_to(Path(save).resolve(), target_is_directory=True)
    return link


def load_results(run_dir):
    path = Path(run_dir) / "results.toml"
    if path.exists():
        with open(path, "rb") as f:
            return tomllib.load(f)
    return {}


def skipped(run_dir, run, message):
    return {"returncode": STEP_SKIP_RETURNCODE, "cmd": "", "stdout": None, "stderr": None, "run_dir": str(run_dir),
            "skip_reason": STEP_SKIP_REASON, "skip_message": message, "runlevel": run.get("runlevel", "")}


# ----------------------------------------------------------------------------- execution

def launcher_command(launcher, flavour, ntasks, threads, cpus=None):
    """[launcher, -np/-n, N, binding flags...] and the taskset prefix, if any."""
    prefix, mpi_args = [], []
    if cpus:
        prefix, mpi_args = binding_args(flavour, cpus, threads)
    np_flag = "-n" if Path(str(launcher)).name == "srun" else "-np"
    return prefix + [str(launcher), np_flag, str(ntasks)] + mpi_args


def run_steps(ctx, run_dir, steps, phases, logger, local_logger):
    """Run the steps of `phases` in run_dir; keep earlier results of the other phases. Return results."""
    previous = load_results(run_dir)
    results = {"tollerance": ctx["tollerance"], "yambo_version": ctx["yambo_version"],
               "yambo_variant": ctx["variant"], "yambo_build": ctx["yambo_build"],
               "missing_references_skip": True}
    failed = None
    rules = load_variant(ctx["variant"], ctx["yambo_version"])
    for name, run in order_steps(steps):
        phase = run["phase"]
        if phase not in phases:
            results[name] = previous.get(name) or skipped(run_dir, run, ctx["skip_messages"].get(phase, "not run here"))
            continue
        if failed:
            results[name] = skipped(run_dir, run, f"earlier step {failed} failed")
            local_logger.warning(f"{name} skipped: earlier step {failed} failed")
            continue
        if phase == "bench" and run.get("input") and str(run["exe"]).startswith("yambo"):
            path = Path(run_dir) / run["input"]  # scratch copy of the input
            if rules:
                rewrite_input(path, rules)  # variant runlevels
            patch_input(path, ctx["parallel_lines"])  # [benchmark.parallel] of this run
        if run["exe"] == "pw" and ctx["settings"]["qe"].get("options"):
            run = dict(run, options=ctx["settings"]["qe"]["options"])  # [benchmark.qe] options, e.g. -nk 2
        shape = ctx["shape"][phase]
        exe = ctx["executables"][phase][run["exe"]]
        cmd = launcher_command(ctx["executables"][phase]["launcher"], ctx["flavours"].get(phase),
                               shape["ntasks"], shape["threads"], ctx["cpus"].get(phase))
        cmd += [exe] + step_arguments(run)
        environ = dict(os.environ, OMP_NUM_THREADS=str(shape["threads"]))
        logger.info(f"[{ctx['name']}] Launching {name} ({phase}): {shlex.join(cmd)}")
        local_logger.info(shlex.join(cmd))
        stdout_file = Path(run_dir) / stdout_filename(name)
        with open(stdout_file, "w") as out:  # written while the step runs: `tail -f` works on long steps
            script = shell_script(ctx["env"][phase], cmd, env_log=Path(run_dir) / f"{name}.env.log")
            process = subprocess.run(["bash", "-c", script], cwd=run_dir,
                                     env=environ, stdout=out, stderr=subprocess.PIPE, text=True)
        process.stdout = stdout_file.read_text(errors="replace")
        if process.stderr:
            local_logger.error(process.stderr)
        if run["exe"] == "pw":
            write_pw_outputs(process.stdout, run_dir, name)
        results[name] = {"returncode": process.returncode, "cmd": shlex.join(cmd), "stdout": process.stdout,
                         "stdout_file": stdout_file.name, "stderr": process.stderr, "run_dir": str(run_dir),
                         "runlevel": run.get("runlevel", "")}
        if process.returncode != 0:
            failed = name
            logger.error(f"[{ctx['name']}] {name} failed (return code {process.returncode}); see {run_dir}")
    with open(Path(run_dir) / "results.toml", "w") as f:
        toml.dump(results, f)
    return results


def missing_references(run_dir, steps, phases):
    """Reference files of the steps of `phases` not present in run_dir (still to be produced)."""
    missing = []
    for name, run in steps.items():
        if run["phase"] in phases:
            missing += [ref for ref in run.get("reference", {}) if ref != "STDOUT"
                        and not Path(ref).name.startswith("r-") and not (Path(run_dir) / ref).exists()]
    return missing


def write_benchmark_toml(ctx, run_dir, steps, nodes, status, missing):
    """benchmark.toml: timers of the benchmark step report plus run metadata."""
    bench_steps = [n for n, r in steps.items() if r["phase"] == "bench"]
    data = {"name": ctx["name"], "launcher": ctx["launcher"], "nodes": nodes,
            "tasks": ctx["shape"]["bench"]["ntasks"], "threads": ctx["shape"]["bench"]["threads"],
            "yambo_version": ctx["yambo_version"], "yambo_variant": ctx["variant"],
            "yambo_build": ctx["yambo_build"], "status": status, "missing_references": missing,
            "run_dir": str(run_dir), "date": datetime.now().isoformat(timespec="seconds"),
            "parallel": ctx["resolved"]}
    reports = []
    for name in bench_steps:
        out_dir = Path(run_dir) / str(steps[name].get("output", ""))
        reports += sorted(out_dir.glob("r-*"))
    if reports:
        report = parse_report(reports[0])
        data["report"] = str(reports[0])
        data["timing"] = report["summary"]
        data["timers"] = report["timing"]
        if report["missing"]:
            data["missing_timers"] = report["missing"]
    with open(Path(run_dir) / "benchmark.toml", "w") as f:
        toml.dump(data, f)
    return data


def validate(ctx, run_dir, logger, local_logger, verbose=False):
    """Reference checks with pytest (missing reference files are skipped); "PASSED" or "FAILED"."""
    collector = ResultCollector(run_dir)
    code = run_pytest({"name": ctx["system"], "type": ctx["variant_name"], "run_dir": Path(run_dir)},
                      local_logger, verbose=verbose, collector=collector)
    result = collector.result(code)
    result["skips"] = {}  # the phases not run here: already known
    log_result(logger, ctx["name"], result, runs=False)  # run_steps has reported the failed steps
    failures = write_failures(ctx["name"], result, run_dir)
    if failures:
        logger.error(f"[{ctx['name']}] Failure details: {failures}")
    return "PASSED" if int(code) == 0 else "FAILED"


# ----------------------------------------------------------------------------- set-up shared by local runs and jobs

def build_context(config, phases, launcher, nodes, logger, yambo_info=None, strict=True):
    """Load the benchmark, check everything needed by `phases`, return the run context."""
    par = config["parameters"]
    settings_name = config.get("benchmark", {}).get("name", "")
    if not settings_name:
        raise BenchmarkError("[benchmark] name is not set (e.g. \"GrCo/small\").")
    bench_dir, definition = load_benchmark(settings_name)
    settings = benchmark_settings(config, definition)
    plans = check_parallel(settings, settings_name) if "bench" in phases else {}
    steps_any = workflow_steps_for_version(definition, "5")  # exe keys and phases (same in every version)
    by_phase = phases_of(steps_any)
    exes = {p: {steps_any[n]["exe"] for n in names} for p, names in by_phase.items()}
    if "bench" in phases or "init" in phases:  # version detection needs yambo in a Yambo phase
        for p in ("init", "bench"):
            if p in phases:
                exes[p] = exes[p] | {"yambo"}
    executables = phase_checks(config, settings, exes, phases, launcher, logger, strict)

    info = yambo_info
    if info is None:  # yambo -h in the first Yambo phase that found yambo
        info = {}
        for p in ("bench", "init"):
            if p in phases and executables.get(p, {}).get("yambo"):
                info = detect_yambo(settings, p, executables[p]["yambo"])
                break
    if not info and not par.get("yambo_version"):
        raise BenchmarkError("Cannot read the Yambo version from yambo -h: set [parameters] yambo_version.")
    major = resolve_yambo_version(par.get("yambo_version"), info)
    variant = par.get("yambo_variant") or ""
    load_variant(variant, major)  # unknown or mismatched variant: clear error
    if not workflow_supports_version(definition, major):
        raise BenchmarkError(f"{settings_name} does not support Yambo {major}.")
    steps = workflow_steps_for_version(definition, major, variant)

    bench = settings["bench"]
    shape = {"qe": {"ntasks": settings["qe"]["nodes"] * settings["qe"]["tasks_per_node"] if launcher_is_slurm(config)
                    else settings["qe"]["tasks_per_node"], "threads": settings["qe"]["threads"]},
             "init": {"ntasks": bench["tasks_per_node"], "threads": bench["threads"]},
             "bench": {"ntasks": nodes * bench["tasks_per_node"], "threads": bench["threads"]}}
    resolved = plans.get(nodes, {})
    lines = parallel_lines(resolved, major, settings["names"]) if resolved else {}
    system, variant_name = settings_name.split("/")
    return {"name": settings_name, "system": system, "variant_name": variant_name, "bench_dir": bench_dir,
            "definition": definition, "settings": settings, "steps": steps, "phases": by_phase,
            "executables": executables, "env": {p: phase_env(settings, p) for p in PHASES},
            "shape": shape, "resolved": resolved, "parallel_lines": lines, "yambo_version": major,
            "variant": variant, "yambo_info": info,
            "yambo_build": f"{info.get('revision', '')} {info.get('hash', '')}".strip(),
            "tollerance": par.get("tollerance", 0.1), "launcher": bench["launcher"],
            "flavours": {}, "cpus": {}, "skip_messages": {}}


def launcher_is_slurm(config):
    return config.get("benchmark", {}).get("launcher", "local") == "slurm"


def save_from_config(ctx, config):
    save_dir = ctx["settings"]["bench"].get("save_dir", "")
    return check_save(save_dir, ctx["yambo_version"]) if save_dir else None


# ----------------------------------------------------------------------------- local launcher

def local_binding(ctx, phases, logger):
    """Binding flags per phase: one free core per MPI task x threads, unless bind = false."""
    if not ctx["settings"]["bench"].get("bind", True):
        return
    try:
        pool = build_core_list("auto")
    except Exception as e:  # topology not readable: run without binding
        logger.warning(f"Core binding disabled: {e}")
        return
    for phase in phases:
        launcher = ctx["executables"][phase]["launcher"]
        flavour = launcher_flavour(ctx["env"][phase], launcher)
        ctx["flavours"][phase] = flavour
        need = ctx["shape"][phase]["ntasks"] * ctx["shape"][phase]["threads"]
        if flavour in NO_BINDING_FLAVOURS:
            continue
        if need > len(pool):
            logger.warning(f"[{phase}] {need} cores needed, {len(pool)} free cores: running without binding")
            continue
        ctx["cpus"][phase] = pool[:need]


def run_local(config, logger, verbose=False):
    """One local run: QE + init (unless save_dir) then the benchmark step, in one run directory."""
    par = config["parameters"]
    save_dir = config.get("benchmark", {}).get("save_dir", "")
    phases = ["bench"] if save_dir else list(PHASES)
    launcher = par.get("mpi_launcher") or "mpirun"
    ctx = build_context(config, phases, launcher, 1, logger)
    save = save_from_config(ctx, config)
    for phase in PHASES:
        if phase not in phases:
            ctx["skip_messages"][phase] = f"SAVE from save_dir {save}"
    local_binding(ctx, phases, logger)

    scratch = Path(par.get("scratch_dir") or "scratch").expanduser().resolve()
    run_dir = scratch / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{par.get('label') or 'bench'}" / \
        f"{ctx['system']}_{ctx['variant_name']}"
    run_dir.mkdir(parents=True)
    prepare_run_dir(ctx["bench_dir"], run_dir)
    if save:
        link_save(run_dir, save)
    logger.info(f"[{ctx['name']}] Local run in {run_dir}: {ctx['shape']['bench']['ntasks']} MPI tasks x "
                f"{ctx['shape']['bench']['threads']} threads, Yambo {ctx['yambo_version']}"
                f"{' (' + ctx['variant'] + ')' if ctx['variant'] else ''}")
    local_logger = setup_test_logger(run_dir)
    results = run_steps(ctx, run_dir, ctx["steps"], phases, logger, local_logger)
    status = validate(ctx, run_dir, logger, local_logger, verbose)
    missing = missing_references(run_dir, ctx["steps"], phases)
    data = write_benchmark_toml(ctx, run_dir, ctx["steps"], 1, status, missing)
    report_run(ctx, data, run_dir, logger)
    if not save and (run_dir / "SAVE").is_dir() and all(
            results[n]["returncode"] == 0 for n in ctx["phases"]["init"]):
        logger.info(f"[{ctx['name']}] SAVE ready: set save_dir = \"{run_dir / 'SAVE'}\" in [benchmark] "
                    "to skip QE and init next time")
    return data


def report_run(ctx, data, run_dir, logger):
    timing = data.get("timing")
    if timing:
        logger.info(f"[{ctx['name']}] nodes {data['nodes']}, tasks {data['tasks']}, threads {data['threads']}: "
                    f"Time-Profile {timing['Time-Profile']:.1f} s (Dipoles {timing['Dipoles']:.1f}, "
                    f"Xo {timing['Xo']:.1f}, X {timing['X']:.1f}, Self Energy {timing['Self Energy']:.1f}, "
                    f"Other {timing['Other']:.1f})")
    else:
        logger.warning(f"[{ctx['name']}] no timing: the benchmark step did not write a report")
    if data["missing_references"]:
        logger.warning(f"[{ctx['name']}] references not available yet: {', '.join(data['missing_references'])}")
    logger.info(f"[{ctx['name']}] references: {data['status']}; results in {run_dir}")


# ----------------------------------------------------------------------------- SLURM launcher

JOB_TEMPLATE = "slurm_benchmark.sh"


def job_time(slurm, phase, nodes=None):
    if phase == "qe":
        return slurm.get("time_qe") or slurm["time"]
    if phase == "init":
        return slurm.get("time_init") or slurm["time"]
    return dict((str(k), v) for k, v in slurm.get("time_nodes", {}).items()).get(str(nodes)) or slurm["time"]


def write_job(job_dir, slurm, job_name, nodes, ntasks_per_node, threads, time, cmd):
    """Write job_dir/job_<name>.sh from the packaged template (or [slurm] template)."""
    default = importlib.resources.files("yambo_tester.data") / JOB_TEMPLATE
    template = Path(slurm["template"]).expanduser().read_text() if slurm.get("template") else default.read_text()
    gpus = int(slurm.get("gpus_per_node") or 0)
    sbatch = [f"#SBATCH {opt}" for opt in slurm.get("sbatch", [])]
    if gpus:
        sbatch.insert(0, f"#SBATCH --gres=gpu:{gpus}")
    setup = list(slurm.get("setup", [])) + [f"module load {m}" for m in slurm.get("modules", [])]
    script = template.format(job_name=job_name, nodes=nodes, ntasks_per_node=ntasks_per_node, threads=threads,
                             partition=slurm.get("partition", ""), account=slurm.get("account", ""),
                             qos=slurm.get("qos", ""), time=time, sbatch="\n".join(sbatch),
                             setup="\n".join(setup), cmd=cmd)
    script = "\n".join(l for l in script.splitlines() if not (l.startswith("#SBATCH") and l.endswith("="))) + "\n"
    job = Path(job_dir) / f"job_{job_name}.sh"
    job.write_text(script)
    return job


def frozen_config(config, root, ctx):
    """config.toml of the jobs: absolute paths, detected Yambo version, run root."""
    data = {k: v for k, v in config.items() if k in ("parameters", "executables", "benchmark", "slurm")}
    par = dict(data.get("parameters", {}))
    keep = {k: par[k] for k in ("label", "mpi_launcher", "tollerance", "yambo_variant", "verbose") if k in par}
    for key in ("scratch_dir", "yambo_bin"):
        if par.get(key):
            keep[key] = str(Path(str(par[key])).expanduser().resolve())
    keep["yambo_version"] = ctx["yambo_version"]
    data["parameters"] = keep
    bench = dict(data.get("benchmark", {}))
    if bench.get("save_dir"):
        bench["save_dir"] = str(Path(bench["save_dir"]).expanduser().resolve())
    data["benchmark"] = bench
    (Path(root) / "config.toml").write_text(toml.dumps(data))
    return data


def submit(config, logger, dry_run=False):
    """Write and submit the job chain: QE -> init -> one benchmark job per node count."""
    par = config["parameters"]
    save_dir = config.get("benchmark", {}).get("save_dir", "")
    phases = ["bench"] if save_dir else list(PHASES)
    slurm_launcher = config.get("slurm", {}).get("launcher") or "srun"
    # login node: the same checks, but missing executables are only a warning (compute nodes may differ)
    ctx = build_context(config, phases, slurm_launcher, 1, logger, strict=False)
    if save_dir:
        save_from_config(ctx, config)
    settings = ctx["settings"]
    slurm, bench = settings["slurm"], settings["bench"]
    scratch = Path(par.get("scratch_dir") or "scratch").expanduser().resolve()
    root = scratch / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{par.get('label') or 'bench'}" / \
        f"{ctx['system']}_{ctx['variant_name']}"
    root.mkdir(parents=True)
    frozen_config(config, root, ctx)
    exe = shlex.quote(str(Path(sys.argv[0]).resolve()))
    jobs = []  # (job file, depends on index or None)

    def command(job_arg):
        return f"cd {shlex.quote(str(root))}\n{exe} --bench-job {job_arg}"

    if not save_dir:
        dft = root / DFT_DIR
        dft.mkdir()
        qe = settings["qe"]
        jobs.append((write_job(dft, slurm, "qe", qe["nodes"], qe["tasks_per_node"], qe["threads"],
                               job_time(slurm, "qe"), command("qe")), None))
        jobs.append((write_job(dft, slurm, "init", 1, bench["tasks_per_node"], bench["threads"],
                               job_time(slurm, "init"), command("init")), 0))
    for nodes in bench["nodes"]:
        job_dir = root / f"nodes_{nodes:03d}"
        job_dir.mkdir()
        jobs.append((write_job(job_dir, slurm, f"bench_n{nodes}", nodes, bench["tasks_per_node"], bench["threads"],
                               job_time(slurm, "bench", nodes), command(f"bench:{nodes}")),
                     None if save_dir else 1))
    ids = []
    for job, depends in jobs:
        args = ["sbatch", "--parsable"]
        if depends is not None:
            args.append(f"--dependency=afterok:{ids[depends]}")
        args.append(job.name)
        if dry_run:
            ids.append(f"<id of {job.name}>")
            print(f"### {job}\n{job.read_text()}### cd {job.parent} && {' '.join(args)}\n")
            continue
        result = subprocess.run(args, cwd=job.parent, capture_output=True, text=True)
        if result.returncode != 0:
            raise BenchmarkError(f"sbatch {job} failed: {result.stderr.strip()}")
        ids.append(result.stdout.strip().split(";")[0])
        logger.info(f"Submitted {job} as job {ids[-1]}")
    logger.info(f"[{ctx['name']}] run root {root}; when the jobs end: yambo-tester --collect {root}")
    return root, jobs, ids


def run_job(job_arg, logger, verbose=False):
    """Inside a SLURM job (cwd = run root): run one phase, "qe", "init" or "bench:<nodes>"."""
    root = Path.cwd()
    with open(root / "config.toml", "rb") as f:
        config = tomllib.load(f)
    config.setdefault("executables", {})
    phase, _, nodes = job_arg.partition(":")
    if phase not in PHASES:
        raise BenchmarkError(f"--bench-job: unknown phase {phase!r}.")
    nodes = int(nodes or 1)
    launcher = config.get("slurm", {}).get("launcher") or "srun"
    ctx = build_context(config, [phase], launcher, nodes, logger,
                        yambo_info=None if phase != "qe" else {})  # QE job: Yambo version from the job config
    run_dir = root / (DFT_DIR if phase in ("qe", "init") else f"nodes_{nodes:03d}")
    run_dir.mkdir(exist_ok=True)
    prepare_run_dir(ctx["bench_dir"], run_dir)
    for other in PHASES:
        if other != phase:
            ctx["skip_messages"][other] = "run in another job"
    if phase == "bench":
        save = save_from_config(ctx, config) or check_save(root / DFT_DIR / "SAVE", ctx["yambo_version"])
        link_save(run_dir, save)
        for other in ("qe", "init"):
            ctx["skip_messages"][other] = f"SAVE from {save}"
    local_logger = setup_test_logger(run_dir)
    results = run_steps(ctx, run_dir, ctx["steps"], [phase], logger, local_logger)
    status = validate(ctx, run_dir, logger, local_logger, verbose)
    if phase == "bench":
        data = write_benchmark_toml(ctx, run_dir, ctx["steps"], nodes, status,
                                    missing_references(run_dir, ctx["steps"], [phase]))
        report_run(ctx, data, run_dir, logger)
    failed = [n for n in ctx["phases"][phase] if results[n]["returncode"] != 0]
    if failed or status != "PASSED":
        logger.error(f"[{ctx['name']}] phase {phase}: steps failed {failed}, references {status}")
        if failed:
            return 1  # afterok dependencies stop the next jobs
    return 0


def main(config, logger, verbose=False, dry_run=False, job=None):
    """Entry point of the benchmark mode (config.toml with [benchmark])."""
    if job:
        return run_job(job, logger, verbose)
    if launcher_is_slurm(config):
        submit(config, logger, dry_run)
        return 0
    data = run_local(config, logger, verbose)
    return 0 if data["status"] == "PASSED" else 1
