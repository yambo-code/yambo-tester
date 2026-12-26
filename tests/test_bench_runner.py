"""Benchmark mode end to end with fake pw.x / p2y / yambo / mpirun scripts (no real codes)."""

import logging  # main logger of the runs
import tomllib  # results and benchmark.toml
from pathlib import Path  # paths

import pytest  # test framework

from yambo_tester import bench_runner, benchmark  # modules under test

FAKE_PW = """#!/bin/bash
mkdir -p out/grco.save
echo "!    total energy              =     -10.00000000 Ry"
echo "     the Fermi energy is     1.5000 ev"
echo "     total magnetization       =     2.00 Bohr mag/cell"
echo "     JOB DONE."
echo "$@" > pw_args_$$
"""
FAKE_P2Y = """#!/bin/bash
mkdir -p SAVE && touch SAVE/ns.db1
echo "== P2Y completed =="
"""
FAKE_YAMBO = r"""#!/bin/bash
if [ "$1" == "-h" ]; then echo " Version : 5.3.0 Revision 23931 Hash 89a5070b8" >&2; exit 0; fi
input=""; out=""
while [ $# -gt 0 ]; do case $1 in -F) input=$2; shift;; -J) out=${2%%,*}; shift;; esac; shift; done
mkdir -p "$out"
if [ -z "$input" ]; then
  touch SAVE/ndb.gops
  printf "Game Over & Game summary\n" > "$out/r-${out}_setup"
else
  cp "$input" "$out/input_used"
  printf "[Time-Profile]: 01m-40s\n\n Clock: global\n Dipoles : 10.0s P1 [MAX]\n Xo (procedure) : 50.0s P1\n X (procedure) : 5.0s P1\n HF : 5.0s P1\n GW(ppa) : 20.0s P1\n\n Game Over & Game summary\n" > "$out/r-${out}_gw0"
  printf "# K Band Eo E-Eo Sc Spin\n 1 38 -1.5 -0.3 1.0 1\n 1 39 -1.0 0.2 2.0 1\n" > "o-${out}.qp"
fi
"""
FAKE_MPIRUN = """#!/bin/bash
shift 2
exec "$@"
"""

TESTS_TOML = """set = "benchmark"
[benchmark]
nodes = [1, 2]
tasks_per_node = 4
threads = 1
[benchmark.parallel]
dip = { k = 1, c = "*", v = 1 }
gw = { q = 1, qp = 1, b = "*" }
[benchmark.limits]
gw = { b = 100 }
[benchmark.qe]
options = "-nk 2"

[00_scf]
exe = "pw"
phase = "qe"
input = "INPUTS/QE/scf.in"
input_flag = "-input"
[00_scf.reference]
STDOUT = ["JOB DONE."]
"REFERENCE/QE/o-00_scf.etot" = { path = "o-00_scf.etot", tolerance = 1e-6 }

[02_p2y]
exe = "p2y"
phase = "init"
input_dir = "out/grco.save"
dependencies = ["00_scf"]
[02_p2y.reference]
STDOUT = ["== P2Y completed =="]

[03_init]
exe = "yambo"
phase = "init"
output = "03_init"
dependencies = ["02_p2y"]
[03_init.reference]
"REFERENCE/Y5/r-03_init_setup" = ["Game Over & Game summary"]

[04_gw]
exe = "yambo"
phase = "bench"
input = "INPUTS/Y5/04_gw"
output = "04_gw"
dependencies = ["03_init"]
[04_gw.reference]
"REFERENCE/Y5/o-04_gw.qp" = { path = "o-04_gw.qp", tolerance = 0.01 }
"REFERENCE/Y5/r-04_gw" = ["Game Over & Game summary"]
"""


@pytest.fixture
def bench_env(tmp_path, monkeypatch):
    """Fake benchmark tree, fake executables on PATH, a config and a logger."""
    root = tmp_path / "benchmarks"
    wf = root / "Sys" / "tiny"
    (wf / "INPUTS" / "QE").mkdir(parents=True)
    (wf / "INPUTS" / "Y5").mkdir(parents=True)
    (wf / "REFERENCE" / "QE").mkdir(parents=True)
    (wf / "tests.toml").write_text(TESTS_TOML)
    (wf / "INPUTS" / "QE" / "scf.in").write_text("&control\n/\n")
    (wf / "INPUTS" / "Y5" / "04_gw").write_text('gw0\nSE_CPU= "1 1 1"\n')
    (wf / "REFERENCE" / "QE" / "o-00_scf.etot").write_text("1 -10.0\n")
    (root / "Sys" / "PSEUDO").mkdir()
    (root / "Sys" / "PSEUDO" / "X.upf").write_text("pseudo")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, text in (("pw.x", FAKE_PW), ("p2y", FAKE_P2Y), ("yambo", FAKE_YAMBO), ("mpirun", FAKE_MPIRUN)):
        (bindir / name).write_text(text)
        (bindir / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{Path('/usr/bin')}:{Path('/bin')}")
    monkeypatch.setattr(benchmark, "benchmarks_root", lambda: root)
    monkeypatch.setattr(bench_runner, "validate", lambda ctx, run_dir, logger, local_logger, verbose=False: "PASSED")
    config = {"parameters": {"label": "t", "scratch_dir": str(tmp_path / "scratch"), "mpi_launcher": "mpirun",
                             "tollerance": 0.1, "yambo_version": "", "yambo_variant": ""},
              "executables": {"yambo": "yambo", "p2y": "p2y", "pw": "pw.x"},
              "benchmark": {"name": "Sys/tiny", "bind": False}}
    return {"root": root, "config": config, "logger": logging.getLogger("bench-test"), "tmp": tmp_path}


def test_local_run_from_qe(bench_env):
    data = bench_runner.run_local(bench_env["config"], bench_env["logger"])
    run_dir = Path(data["run_dir"])
    with open(run_dir / "results.toml", "rb") as f:
        results = tomllib.load(f)
    assert [results[s]["returncode"] for s in ("00_scf", "02_p2y", "03_init", "04_gw")] == [0, 0, 0, 0]
    assert "-nk 2 -input INPUTS/QE/scf.in" in results["00_scf"]["cmd"]  # [benchmark.qe] options
    assert results["missing_references_skip"] is True and results["yambo_version"] == "5"
    assert (run_dir / "o-00_scf.etot").read_text().splitlines()[-1] == "1 -10.0"  # pw quantities
    assert (run_dir / "PSEUDO" / "X.upf").exists()  # shared pseudopotentials copied
    used = (run_dir / "04_gw" / "input_used").read_text()  # patched input seen by yambo
    assert 'SE_CPU= "1 1 4"' in used and 'DIP_CPU= "1 4 1"' in used and 'SE_ROLEs= "q qp b"' in used
    assert data["tasks"] == 4 and data["timing"]["Time-Profile"] == 100.0 and data["timing"]["Xo"] == 50.0
    assert data["missing_references"] == ["REFERENCE/Y5/o-04_gw.qp"]  # still to be produced
    assert (run_dir / "benchmark.toml").exists()


def test_local_run_with_save_dir(bench_env):
    save = bench_env["tmp"] / "SAVE"
    save.mkdir()
    (save / "ns.db1").touch()
    (save / "ndb.gops").touch()
    bench_env["config"]["benchmark"]["save_dir"] = str(save)
    data = bench_runner.run_local(bench_env["config"], bench_env["logger"])
    run_dir = Path(data["run_dir"])
    with open(run_dir / "results.toml", "rb") as f:
        results = tomllib.load(f)
    assert results["00_scf"]["returncode"] == results["03_init"]["returncode"] != 0  # skipped
    assert "save_dir" in results["00_scf"]["skip_message"] and results["04_gw"]["returncode"] == 0
    assert (run_dir / "SAVE").is_symlink() and (run_dir / "SAVE").resolve() == save.resolve()


def test_save_dir_checks(tmp_path):
    save = tmp_path / "SAVE"
    save.mkdir()
    (save / "ns.electrons").touch()
    (save / "ndb.RL_shells").touch()
    assert bench_runner.check_save(save, "6") == save.resolve()
    with pytest.raises(bench_runner.BenchmarkError, match="Yambo 6 SAVE"):  # wrong version, named
        bench_runner.check_save(save, "5")
    (save / "ndb.RL_shells").unlink()
    with pytest.raises(bench_runner.BenchmarkError, match="missing ndb.RL_shells"):  # not initialized
        bench_runner.check_save(save, "6")


def test_missing_executable_stops_before_running(bench_env):
    bench_env["config"]["executables"]["pw"] = "no-such-pw.x"
    with pytest.raises(bench_runner.BenchmarkError, match="qe: not found.*no-such-pw.x"):
        bench_runner.run_local(bench_env["config"], bench_env["logger"])
    assert not (bench_env["tmp"] / "scratch").exists()  # nothing started


def test_phase_setup_runs_in_child_shell(bench_env):
    marker = bench_env["tmp"] / "setup_ran"
    bench_env["config"]["benchmark"]["qe"] = {"setup": [f"touch {marker}", "export FAKE_QE=1"]}
    bench_env["config"]["benchmark"]["qe"]["setup"].append("echo module noise >&2")
    data = bench_runner.run_local(bench_env["config"], bench_env["logger"])
    assert marker.exists()
    run_dir = Path(data["run_dir"])
    assert "module noise" in (run_dir / "00_scf.env.log").read_text()  # setup stderr kept apart
    with open(run_dir / "results.toml", "rb") as f:
        assert "module noise" not in tomllib.load(f)["00_scf"]["stderr"]


def test_limits_stop_the_run(bench_env):
    bench_env["config"]["benchmark"]["tasks_per_node"] = 200  # gw.b = 200 > 100
    with pytest.raises(ValueError, match=r"gw.b = 200 > 100"):
        bench_runner.run_local(bench_env["config"], bench_env["logger"])


def test_slurm_dry_run_writes_job_chain(bench_env, capsys):
    cfg = bench_env["config"]
    cfg["benchmark"]["launcher"] = "slurm"
    cfg["slurm"] = {"partition": "p", "account": "", "time": "01:00:00", "time_nodes": {"2": "00:30:00"},
                    "sbatch": ["--exclusive"], "gpus_per_node": 2, "launcher": "mpirun", "modules": ["py"]}
    root, jobs, ids = bench_runner.submit(cfg, bench_env["logger"], dry_run=True)
    names = [job.name for job, _ in jobs]
    assert names == ["job_qe.sh", "job_init.sh", "job_bench_n1.sh", "job_bench_n2.sh"]
    assert [dep for _, dep in jobs] == [None, 0, 1, 1]  # QE -> init -> benchmarks
    out = capsys.readouterr().out
    assert "--dependency=afterok:<id of job_init.sh>" in out and "--dependency=afterok:<id of job_qe.sh>" in out
    n2 = (root / "nodes_002" / "job_bench_n2.sh").read_text()
    for expected in ("#SBATCH --nodes=2", "#SBATCH --ntasks-per-node=4", "#SBATCH --time=00:30:00",
                     "#SBATCH --gres=gpu:2", "#SBATCH --exclusive", "module load py", "--bench-job bench:2"):
        assert expected in n2
    assert "--account" not in n2  # empty option dropped
    with open(root / "config.toml", "rb") as f:
        frozen = tomllib.load(f)
    assert frozen["parameters"]["yambo_version"] == "5"  # detected at submission


def test_slurm_jobs_run_the_phases(bench_env, monkeypatch):
    cfg = bench_env["config"]
    cfg["benchmark"]["launcher"] = "slurm"
    cfg["slurm"] = {"launcher": "mpirun"}
    root, jobs, _ = bench_runner.submit(cfg, bench_env["logger"], dry_run=True)
    monkeypatch.chdir(root)
    for job in ("qe", "init", "bench:2"):
        assert bench_runner.run_job(job, bench_env["logger"]) == 0
    with open(root / "nodes_002" / "benchmark.toml", "rb") as f:
        data = tomllib.load(f)
    assert data["nodes"] == 2 and data["tasks"] == 8  # 2 nodes x 4 tasks
    assert (root / "nodes_002" / "SAVE").resolve() == (root / "dft" / "SAVE").resolve()
    with open(root / "dft" / "results.toml", "rb") as f:
        results = tomllib.load(f)
    assert results["00_scf"]["returncode"] == 0 and results["03_init"]["returncode"] == 0  # QE kept by the init job
    benchmark.collect(root, out=lambda *_: None)
    assert (root / "summary.csv").read_text().splitlines()[1].startswith("Sys/tiny,2,8,1,100.000")
