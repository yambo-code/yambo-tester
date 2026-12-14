# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.
"""CPU core pool for running workflows in parallel (docs/ai-dev/parallel-workflows_plan.md).

The pool holds one logical CPU per physical core (the first hyperthread), so a slot of N
cores never puts two ranks on the same core. It is built once by the parent process and
used only there, so it needs no locking.
"""

import os  # affinity of this process
import time  # load sampling interval
from pathlib import Path  # /proc and /sys paths

PROC_ROOT = Path("/proc")  # process and CPU statistics
SYS_CPU_ROOT = Path("/sys/devices/system/cpu")  # CPU topology


def parse_cpu_list(text):
    """Parse a Linux CPU list such as "0-3,8,10-11" into a sorted list of CPU ids."""
    cpus = set()  # unique ids
    for part in str(text).replace(" ", "").split(","):  # comma-separated items
        if not part:  # empty item, e.g. trailing comma
            continue
        if "-" in part:  # range
            first, last = (int(value) for value in part.split("-", 1))  # bounds
            if last < first:  # reversed range
                raise ValueError(f"Invalid CPU range '{part}' in '{text}'.")
            cpus.update(range(first, last + 1))  # inclusive range
        else:
            cpus.add(int(part))  # single CPU
    return sorted(cpus)


def format_cpu_list(cpus):
    """Format CPU ids as a compact Linux CPU list, e.g. [0, 1, 2, 5] -> "0-2,5"."""
    ids = sorted(set(cpus))  # ordered unique ids
    parts = []  # output items
    start = previous = None  # current range
    for cpu in ids + [None]:  # sentinel closes the last range
        if cpu is not None and previous is not None and cpu == previous + 1:  # range continues
            previous = cpu
            continue
        if start is not None:  # close the open range
            parts.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = cpu  # open a new range
    return ",".join(parts)


def available_cpus():
    """CPUs this process may run on (its affinity mask)."""
    return sorted(os.sched_getaffinity(0))


def read_cpu_topology(cpus, sys_root=SYS_CPU_ROOT):
    """Map each CPU to its (package, core) pair; CPUs without topology files are their own core."""
    topology = {}  # cpu -> (package, core)
    for cpu in cpus:
        base = Path(sys_root) / f"cpu{cpu}" / "topology"  # topology of this CPU
        try:
            package = int((base / "physical_package_id").read_text())  # socket
            core = int((base / "core_id").read_text())  # core within the socket
        except (OSError, ValueError):  # no topology: treat as a separate core
            package, core = 0, -1 - cpu  # unique fake core id
        topology[cpu] = (package, core)
    return topology


def physical_cores(cpus, topology):
    """Return {first CPU of each physical core: all CPUs of that core} for the given CPUs."""
    groups = {}  # (package, core) -> CPUs
    for cpu in sorted(cpus):
        groups.setdefault(topology[cpu], []).append(cpu)  # hyperthread siblings together
    return {siblings[0]: siblings for siblings in groups.values()}  # first sibling represents the core


def read_cpu_times(proc_root=PROC_ROOT):
    """Return {cpu: (busy, total)} jiffies from /proc/stat."""
    times = {}  # per-CPU counters
    for line in (Path(proc_root) / "stat").read_text().splitlines():
        fields = line.split()  # cpuN user nice system idle iowait irq softirq steal ...
        if not fields or not fields[0].startswith("cpu") or fields[0] == "cpu":  # per-CPU lines only
            continue
        values = [int(value) for value in fields[1:9]]  # user..steal
        idle = values[3] + values[4]  # idle + iowait
        total = sum(values)  # all time
        times[int(fields[0][3:])] = (total - idle, total)
    return times


def cpu_load(before, after):
    """Percent load of each CPU between two read_cpu_times() samples."""
    load = {}  # cpu -> percent
    for cpu, (busy, total) in after.items():
        busy0, total0 = before.get(cpu, (busy, total))  # CPU missing in the first sample: no load
        elapsed = total - total0  # jiffies in the window
        load[cpu] = 100.0 * (busy - busy0) / elapsed if elapsed > 0 else 0.0
    return load


def read_pinned_processes(all_cpus, proc_root=PROC_ROOT):
    """Return {pid: (cpu time in jiffies, CPUs)} for processes bound to a subset of all_cpus."""
    full = set(all_cpus)  # unrestricted affinity
    pinned = {}  # pid -> (cpu time, cpus)
    for entry in Path(proc_root).iterdir():
        if not entry.name.isdigit():  # processes only
            continue
        try:
            if not (entry / "cmdline").read_bytes():  # kernel thread (irq/N, ksoftirqd/N, ...): per-CPU by design
                continue
            status = (entry / "status").read_text()  # Cpus_allowed_list line
            stat = (entry / "stat").read_text()  # utime and stime
        except OSError:  # process ended or not readable
            continue
        allowed = None
        for line in status.splitlines():
            if line.startswith("Cpus_allowed_list:"):
                allowed = set(parse_cpu_list(line.split(":", 1)[1].strip()))
                break
        if allowed is None or not (allowed & full) or full <= allowed:  # unbound, or outside our CPUs
            continue
        fields = stat.rsplit(")", 1)[1].split()  # after the command name, which may contain spaces
        pinned[int(entry.name)] = (int(fields[11]) + int(fields[12]), allowed & full)  # utime + stime
    return pinned


def detect_busy_cpus(cpus, threshold=50.0, interval=1.0, proc_root=PROC_ROOT, sleep=time.sleep):
    """CPUs that are busy now: load above `threshold` percent over `interval` seconds, or bound
    to a process (of any user) that used CPU time in that interval."""
    times0 = read_cpu_times(proc_root)  # first load sample
    pinned0 = read_pinned_processes(cpus, proc_root)  # bound processes
    sleep(interval)  # sampling window
    times1 = read_cpu_times(proc_root)  # second load sample
    pinned1 = read_pinned_processes(cpus, proc_root)
    busy = {cpu for cpu, load in cpu_load(times0, times1).items() if load > threshold}  # loaded CPUs
    for pid, (jiffies, allowed) in pinned1.items():
        if pid in pinned0 and jiffies > pinned0[pid][0]:  # bound and running in the window
            busy |= allowed  # its whole affinity set is taken
    return busy & set(cpus)


def build_core_list(spec="auto", threshold=50.0, interval=1.0, proc_root=PROC_ROOT,
                    sys_root=SYS_CPU_ROOT, allowed=None, sleep=time.sleep):
    """Return the pool CPUs, one per free physical core, for `cores` = "auto" or a CPU list.

    An explicit list is restricted to the CPUs this process may use; "auto" also drops every
    physical core with a busy hyperthread.
    """
    allowed = sorted(allowed if allowed is not None else available_cpus())  # affinity of yambo-tester
    spec = str(spec).strip()
    if spec.lower() == "auto":
        cpus = allowed  # start from every usable CPU
    else:
        requested = parse_cpu_list(spec)  # explicit list
        outside = sorted(set(requested) - set(allowed))
        if outside:
            raise ValueError(f"cores = '{spec}': CPUs {format_cpu_list(outside)} are not available to this process.")
        cpus = requested
    cores = physical_cores(cpus, read_cpu_topology(cpus, sys_root))  # first sibling -> siblings
    if spec.lower() == "auto":
        busy = detect_busy_cpus(allowed, threshold, interval, proc_root, sleep)
        cores = {first: siblings for first, siblings in cores.items() if not busy & set(siblings)}
    return sorted(cores)


class CorePool:
    """Disjoint core sets for concurrent workflows."""

    def __init__(self, cpus, topology=None):
        self.cpus = sorted(cpus)  # every pool CPU
        self.topology = topology or {cpu: (0, cpu) for cpu in self.cpus}  # package of each CPU
        self.free = set(self.cpus)  # not reserved

    def __len__(self):
        return len(self.cpus)

    def acquire(self, n):
        """Reserve `n` CPUs, preferring consecutive ones on one socket; None if not enough are free."""
        if n <= 0 or n > len(self.free):
            return None
        by_package = {}  # package -> free CPUs
        for cpu in sorted(self.free):
            by_package.setdefault(self.topology[cpu][0], []).append(cpu)
        chosen = None
        for free in by_package.values():  # consecutive run on one socket
            for start in range(len(free) - n + 1):
                block = free[start:start + n]
                if block[-1] - block[0] == n - 1:
                    chosen = block
                    break
            if chosen:
                break
        if chosen is None:  # any n CPUs on one socket
            chosen = next((free[:n] for free in by_package.values() if len(free) >= n), None)
        if chosen is None:  # spread over sockets
            chosen = sorted(self.free)[:n]
        self.free -= set(chosen)
        return chosen

    def release(self, cpus):
        """Give reserved CPUs back to the pool."""
        unknown = set(cpus) - set(self.cpus)
        if unknown:
            raise ValueError(f"CPUs {format_cpu_list(unknown)} are not in the pool.")
        self.free |= set(cpus)
