import pytest  # test framework

from yambo_tester.resources import (  # code under test
    CorePool,
    build_core_list,
    cpu_load,
    detect_busy_cpus,
    format_cpu_list,
    parse_cpu_list,
    physical_cores,
    read_cpu_times,
    read_cpu_topology,
)


def write_sys(root, layout):  # layout: {cpu: (package, core)}
    for cpu, (package, core) in layout.items():
        base = root / f"cpu{cpu}" / "topology"
        base.mkdir(parents=True)
        (base / "physical_package_id").write_text(f"{package}\n")
        (base / "core_id").write_text(f"{core}\n")


def stat_text(per_cpu):  # per_cpu: {cpu: (busy, idle)} jiffies
    lines = ["cpu  0 0 0 0 0 0 0 0 0 0"]
    for cpu, (busy, idle) in sorted(per_cpu.items()):
        lines.append(f"cpu{cpu} {busy} 0 0 {idle} 0 0 0 0 0 0")
    return "\n".join(lines) + "\n"


def write_process(proc, pid, allowed, jiffies, name="yambo", kernel=False):
    base = proc / str(pid)
    base.mkdir(exist_ok=True)
    (base / "cmdline").write_bytes(b"" if kernel else name.encode() + b"\0")  # kernel threads: empty
    (base / "status").write_text(f"Name:\t{name}\nCpus_allowed_list:\t{allowed}\n")
    fields = ["S"] + ["0"] * 10 + [str(jiffies), "0"] + ["0"] * 10  # state, ..., utime, stime, ...
    (base / "stat").write_text(f"{pid} ({name} x) " + " ".join(fields) + "\n")


# Two sockets x 2 cores x 2 hyperthreads, Linux numbering: cpu0-3 first threads, cpu4-7 siblings.
LAYOUT = {0: (0, 0), 1: (0, 1), 2: (1, 0), 3: (1, 1), 4: (0, 0), 5: (0, 1), 6: (1, 0), 7: (1, 1)}


def test_parse_and_format_cpu_lists():
    assert parse_cpu_list("0-3,8, 10-11,") == [0, 1, 2, 3, 8, 10, 11]
    assert parse_cpu_list("5") == [5]
    assert format_cpu_list([5, 0, 1, 2, 10, 11]) == "0-2,5,10-11"
    assert format_cpu_list([]) == ""
    with pytest.raises(ValueError):
        parse_cpu_list("4-2")


def test_physical_cores_keep_first_hyperthread(tmp_path):
    write_sys(tmp_path, LAYOUT)
    topology = read_cpu_topology(range(8), tmp_path)
    assert physical_cores(range(8), topology) == {0: [0, 4], 1: [1, 5], 2: [2, 6], 3: [3, 7]}


def test_missing_topology_makes_each_cpu_a_core(tmp_path):
    assert sorted(physical_cores([0, 1], read_cpu_topology([0, 1], tmp_path))) == [0, 1]


def test_cpu_load_from_two_samples(tmp_path):
    (tmp_path / "stat").write_text(stat_text({0: (100, 900), 1: (100, 900)}))
    before = read_cpu_times(tmp_path)
    (tmp_path / "stat").write_text(stat_text({0: (190, 910), 1: (105, 995)}))
    load = cpu_load(before, read_cpu_times(tmp_path))
    assert load[0] == pytest.approx(90.0)
    assert load[1] == pytest.approx(5.0)


def test_busy_cpus_from_load_and_running_pinned_processes(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "stat").write_text(stat_text({cpu: (0, 0) for cpu in range(8)}))
    write_process(proc, 100, "2", 50)  # pinned, running: busy even with low load
    write_process(proc, 200, "3", 70)  # pinned, sleeping: not busy
    write_process(proc, 300, "0-7", 10)  # unbound: only the load counts
    write_process(proc, 400, "4", 1, name="irq/42-nvidia", kernel=True)  # kernel thread: ignored

    def advance(_interval):  # second sample: cpu1 loaded, pid 100 used CPU time
        (proc / "stat").write_text(stat_text({cpu: ((80, 20) if cpu == 1 else (5, 95)) for cpu in range(8)}))
        write_process(proc, 100, "2", 60)
        write_process(proc, 300, "0-7", 500)
        write_process(proc, 400, "4", 9, name="irq/42-nvidia", kernel=True)

    assert detect_busy_cpus(range(8), threshold=50, proc_root=proc, sleep=advance) == {1, 2}


def test_auto_core_list_drops_cores_with_a_busy_sibling(tmp_path):
    proc, sys = tmp_path / "proc", tmp_path / "sys"
    proc.mkdir()
    write_sys(sys, LAYOUT)
    (proc / "stat").write_text(stat_text({cpu: (0, 0) for cpu in range(8)}))

    def advance(_interval):  # cpu5 (sibling of core cpu1) is busy
        (proc / "stat").write_text(stat_text({cpu: ((90, 10) if cpu == 5 else (0, 100)) for cpu in range(8)}))

    cores = build_core_list("auto", proc_root=proc, sys_root=sys, allowed=range(8), sleep=advance)
    assert cores == [0, 2, 3]


def test_explicit_core_list(tmp_path):
    write_sys(tmp_path, LAYOUT)
    assert build_core_list("0-1,4-5", sys_root=tmp_path, allowed=range(8)) == [0, 1]  # siblings collapse
    with pytest.raises(ValueError, match="not available"):
        build_core_list("0-9", sys_root=tmp_path, allowed=range(8))


def test_pool_acquire_prefers_one_socket_and_release():
    topology = {cpu: (0 if cpu < 4 else 1, cpu) for cpu in range(8)}
    pool = CorePool(range(8), topology)
    assert len(pool) == 8
    first = pool.acquire(3)
    assert first == [0, 1, 2]
    second = pool.acquire(2)  # only cpu3 left on socket 0: take socket 1
    assert second == [4, 5]
    assert pool.acquire(4) is None  # 3 free
    pool.release(first)
    assert pool.acquire(4) == [0, 1, 2, 3]
    with pytest.raises(ValueError):
        pool.release([42])


def test_pool_spreads_over_sockets_when_needed():
    pool = CorePool(range(4), {0: (0, 0), 1: (0, 1), 2: (1, 0), 3: (1, 1)})
    assert pool.acquire(3) == [0, 1, 2]
    assert pool.acquire(0) is None
