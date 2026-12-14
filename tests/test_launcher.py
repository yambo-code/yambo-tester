import pytest  # test framework

from yambo_tester import launcher  # module under test
from yambo_tester.launcher import (
    OPENMPI4,
    OPENMPI5,
    SRUN,
    UNKNOWN,
    WRAPPER,
    binding_args,
    detect_mpi_flavour,
    flavour_from_version,
)
from yambo_tester.runner import build_run_command


@pytest.fixture(autouse=True)
def clear_cache():
    detect_mpi_flavour.cache_clear()
    yield
    detect_mpi_flavour.cache_clear()


def test_flavour_from_version_strings():
    assert flavour_from_version("mpirun (Open MPI) 5.0.8\n\nReport bugs to ...") == OPENMPI5
    assert flavour_from_version("mpirun (Open MPI) 4.1.7rc1\n") == OPENMPI4  # HPC-X
    assert flavour_from_version("HYDRA build details:\n    Version: 4.2.0\n") == UNKNOWN  # MPICH


def test_detect_srun_and_wrapper_without_running_them(tmp_path):
    wrapper = tmp_path / "mpirun_cores"
    wrapper.write_text('#!/bin/bash\nexec mpirun --map-by pe-list=0,1:ordered "$@"\n')
    assert detect_mpi_flavour("/usr/bin/srun") == SRUN
    assert detect_mpi_flavour(str(wrapper)) == WRAPPER


def test_script_named_mpirun_is_a_real_launcher(monkeypatch, tmp_path):  # HPC-X mpirun is a bash script
    monkeypatch.setattr(launcher.subprocess, "run",
                        lambda cmd, **kwargs: type("R", (), {"stdout": "mpirun (Open MPI) 4.1.7rc1\n", "stderr": ""})())
    script = tmp_path / "mpirun"
    script.write_text("#!/bin/bash\nexec real-mpirun \"$@\"\n")
    assert detect_mpi_flavour(str(script)) == OPENMPI4


def test_detect_runs_version(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return type("R", (), {"stdout": "mpirun (Open MPI) 5.0.8\n", "stderr": ""})()

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    binary = tmp_path / "mpirun"
    binary.write_bytes(b"\x7fELF")
    assert detect_mpi_flavour(str(binary)) == OPENMPI5
    assert detect_mpi_flavour(str(binary)) == OPENMPI5  # cached
    assert calls == [[str(binary), "--version"]]


@pytest.mark.parametrize("flavour, thrs, expected", [
    (OPENMPI5, 1, ([], ["--map-by", "pe-list=4,5:ordered", "--bind-to", "core"])),
    (OPENMPI5, 2, ([], ["--map-by", "pe-list=4,5:PE=2", "--bind-to", "core"])),
    (OPENMPI4, 1, ([], ["--cpu-list", "4,5", "--bind-to", "cpu-list:ordered"])),
    (OPENMPI4, 2, ([], ["--cpu-list", "4,5", "--bind-to", "cpu-list"])),
    (UNKNOWN, 1, (["taskset", "-c", "4-5"], [])),
    (None, 1, (["taskset", "-c", "4-5"], [])),  # no MPI launcher
    (SRUN, 1, ([], [])),
    (WRAPPER, 1, ([], [])),
])
def test_binding_args(flavour, thrs, expected):
    assert binding_args(flavour, [5, 4], thrs) == expected


def parameters(**extra):
    base = {"mpi": True, "mpi_launcher": "/opt/mpi/bin/mpirun", "nprocs": 2, "thrs": 1, "omp": False,
            "executables": {"yambo": "/opt/yambo/bin/yambo"}}
    base.update(extra)
    return base


RUN = {"exe": "yambo", "input": "INPUTS/Y5/02_hf", "output": "02_hf"}
TAIL = ["/opt/yambo/bin/yambo", "-F", "INPUTS/Y5/02_hf", "-J", "02_hf", "-C", "02_hf"]


def test_build_run_command_unchanged_without_cpus():
    assert build_run_command(RUN, parameters()) == ["/opt/mpi/bin/mpirun", "-np", "2"] + TAIL


def test_build_run_command_binds_to_slot(monkeypatch):
    monkeypatch.setattr("yambo_tester.runner.detect_mpi_flavour", lambda launcher: OPENMPI5)
    assert build_run_command(RUN, parameters(), cpus=[4, 5]) == [
        "/opt/mpi/bin/mpirun", "-np", "2", "--map-by", "pe-list=4,5:ordered", "--bind-to", "core"] + TAIL
    threaded = build_run_command(RUN, parameters(thrs=2, omp=True), cpus=[4, 5, 6, 7])
    assert threaded[3:7] == ["--map-by", "pe-list=4,5,6,7:PE=2", "--bind-to", "core"]


def test_build_run_command_without_mpi_uses_taskset():
    assert build_run_command(RUN, parameters(mpi=False), cpus=[3]) == ["taskset", "-c", "3"] + TAIL


def test_build_run_command_bind_false(monkeypatch):
    monkeypatch.setattr("yambo_tester.runner.detect_mpi_flavour", lambda launcher: OPENMPI5)
    assert build_run_command(RUN, parameters(bind=False), cpus=[4, 5]) == ["/opt/mpi/bin/mpirun", "-np", "2"] + TAIL
