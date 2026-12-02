# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.
"""Core binding of a step to the CPUs reserved for its workflow (parallel mode).

See docs/ai-dev/parallel-workflows_plan.md. Flags checked on Corvina with
`--report-bindings` and `taskset -cp` inside the ranks:

- Open MPI 5, 1 thread: `--map-by pe-list=<cpus>:ordered --bind-to core` binds rank i to the
  i-th CPU. With threads (`:PE=<thrs>`) `ordered` leaves one core per rank, so every rank is
  bound to the whole slot instead (`--map-by pe-list=<cpus>:PE=<thrs> --bind-to core`).
- Open MPI 4.1 / HPC-X, 1 thread: `--cpu-list <cpus> --bind-to cpu-list:ordered`. With
  threads `PE` conflicts with the binding policy, so every rank is bound to the whole slot
  (`--cpu-list <cpus> --bind-to cpu-list`).
- Other MPI, or no MPI: the command runs under `taskset -c <cpus>`, which confines the
  launcher and every rank to the slot.
- `srun`, or a wrapper script used as `mpi_launcher`: no flags; the caller warns that
  concurrent workflows may share cores. A launcher named like an MPI launcher (`mpirun`,
  `mpiexec`, ...) is never taken for a wrapper, even when it is a script: HPC-X's `mpirun`
  is a bash script.
"""

import re  # version parsing
import subprocess  # <launcher> --version
from functools import lru_cache  # one detection per launcher
from pathlib import Path  # launcher name

from .resources import format_cpu_list  # "0-3,8" style lists

OPENMPI5 = "openmpi5"  # Open MPI >= 5 (PRRTE)
OPENMPI4 = "openmpi4"  # Open MPI 4.x, including NVIDIA HPC-X
SRUN = "srun"  # SLURM: binding left to SLURM
WRAPPER = "wrapper"  # user script: it sets its own flags
UNKNOWN = "unknown"  # other MPI: taskset fallback
NO_BINDING_FLAVOURS = (SRUN, WRAPPER)  # never add binding flags
LAUNCHER_NAMES = ("mpirun", "mpiexec", "orterun", "prterun")  # real launchers, even as scripts


def is_script(path):
    """True if `path` is a text script (starts with "#!"), e.g. an mpirun wrapper."""
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"#!"
    except OSError:  # missing or unreadable: not a script we can recognise
        return False


def flavour_from_version(text):
    """MPI flavour from the output of `mpirun --version`."""
    match = re.search(r"\(Open MPI\)\s+(\d+)\.", text)  # "mpirun (Open MPI) 5.0.8"
    if match:
        return OPENMPI5 if int(match.group(1)) >= 5 else OPENMPI4
    return UNKNOWN


@lru_cache(maxsize=None)
def detect_mpi_flavour(launcher):
    """Flavour of an MPI launcher path: name, script check, then `<launcher> --version`."""
    name = Path(str(launcher)).name
    if name == "srun":
        return SRUN
    if name not in LAUNCHER_NAMES and is_script(launcher):  # e.g. mpirun_cores adding its own --map-by
        return WRAPPER
    try:
        result = subprocess.run([str(launcher), "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN
    return flavour_from_version(result.stdout + result.stderr)


def binding_args(flavour, cpus, thrs=1):
    """Return (prefix, mpi_args) that bind a step to `cpus`.

    `prefix` goes before the whole command (taskset); `mpi_args` go after `<launcher> -np N`.
    `flavour` is None when the step runs without an MPI launcher.
    """
    cpu_list = format_cpu_list(cpus)  # e.g. "4-5"
    pe_list = ",".join(str(cpu) for cpu in sorted(cpus))  # Open MPI 5 wants explicit ids
    threaded = int(thrs) > 1
    if flavour == OPENMPI5:
        if threaded:
            return [], ["--map-by", f"pe-list={pe_list}:PE={int(thrs)}", "--bind-to", "core"]
        return [], ["--map-by", f"pe-list={pe_list}:ordered", "--bind-to", "core"]
    if flavour == OPENMPI4:
        return [], ["--cpu-list", pe_list, "--bind-to", "cpu-list" if threaded else "cpu-list:ordered"]
    if flavour in NO_BINDING_FLAVOURS:
        return [], []
    return ["taskset", "-c", cpu_list], []  # unknown MPI or no MPI
