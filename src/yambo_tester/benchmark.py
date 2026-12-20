# Copyright (c) 2025 Nicola Spallanzani 
# Riccardo Reho
# Licensed under the MIT License. See LICENSE file for details.
"""Benchmark helpers kept for the benchmark-mode redesign: Yambo parallel names, input patching, report timers.

The former SLURM benchmark mode was removed; see docs/ai-dev/benchmark-redesign_plan.md.
"""

import re  # input patching and time parsing
import tomllib  # packaged data and workflow metadata
import importlib.resources  # packaged data files
from pathlib import Path  # filesystem paths
from .versioning import normalize_yambo_version  # version helpers

_UNITS = {"d": 86400.0, "h": 3600.0, "m": 60.0, "s": 1.0}  # seconds per Yambo time unit


def load_parallel_names(major, overrides=None):
    """Return the generic block -> Yambo variable prefix map for a major version."""
    with (importlib.resources.files("yambo_tester.data") / "parallel_names.toml").open("rb") as f:  # packaged map
        names = dict(tomllib.load(f)[normalize_yambo_version(major)])  # table of this version
    names.update((overrides or {}).get(normalize_yambo_version(major), {}))  # [benchmark.names."<major>"] wins
    return names  # e.g. {"chi": "PPA", ...}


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


def time_in_seconds(value):
    """Convert Yambo times such as '0.0004s', '22m-10s', '01h-41m' to seconds."""
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", value)  # number+unit pairs
    if not parts:  # bare number
        return float(value)  # already seconds
    return sum(float(n) * _UNITS[u] for n, u in parts)  # total seconds


def load_timer_labels():
    """Return the packaged report-label table (resources and result.dat columns, Y5+Y6)."""
    with (importlib.resources.files("yambo_tester.data") / "benchmark_timers.toml").open("rb") as f:  # packaged table
        return tomllib.load(f)  # {"resources": {...}, "columns": {...}}


def parse_report(r_file):
    """Return resources and Clock timers (seconds) from a Yambo r- report, plus MaX summary keys."""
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
    summary, missing = {"Time-Profile": timing.get("Time-Profile", 0.0)}, []  # MaX columns, columns without timers
    for column, names in table["columns"].items():  # result.dat column -> timer labels
        found = [timing[n] for n in names if n in timing]  # timers present in this report
        summary[column] = sum(found)  # summed MAX times
        if not found:  # no known label in this report
            missing.append(column)  # reported by collect
    summary["Other"] = summary["Time-Profile"] - sum(v for k, v in summary.items() if k != "Time-Profile")  # remainder
    return {"resources": res, "timing": timing, "summary": summary, "missing": missing}  # parsed report
