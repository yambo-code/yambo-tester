import importlib.resources
import sys
import tomllib

import pytest

from yambo_tester.cli import main, set_cl_args
from yambo_tester.selection import (
    expand_workflow_requirements, normalize_runlevels, selected_step_names, workflow_set_tests, workflow_sets,
)


def test_normalize_runlevels_accepts_repeated_and_csv_values():
    assert normalize_runlevels(["QP", "bse,optics", " "]) == {"qp", "bse", "optics"}


def test_selected_step_names_returns_all_steps_without_filter():
    steps = {
        "01_init": {"runlevel": "init", "dependencies": []},
        "02_qp": {"runlevel": "qp", "dependencies": ["01_init"]},
    }

    assert selected_step_names(steps, []) == {"01_init", "02_qp"}


def test_selected_step_names_includes_transitive_dependencies():
    steps = {
        "01_init": {"runlevel": "init", "dependencies": []},
        "02_qp": {"runlevel": "qp", "dependencies": ["01_init"]},
        "03_bse": {"runlevel": "bse", "dependencies": ["02_qp"]},
        "04_optics": {"runlevel": "optics", "dependencies": ["01_init"]},
    }

    assert selected_step_names(steps, ["bse"]) == {"01_init", "02_qp", "03_bse"}


def test_selected_step_names_rejects_unknown_dependencies():
    steps = {
        "02_qp": {"runlevel": "qp", "dependencies": ["missing"]},
    }

    with pytest.raises(ValueError, match="unknown dependency"):
        selected_step_names(steps, ["qp"])


def test_set_cl_args_collects_repeated_runlevels(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["yambo-tester", "--runlevel", "qp", "--runlevel", "bse"])
    config = {"parameters": {}}

    updated = set_cl_args(config)

    assert updated["parameters"]["runlevels"] == ["qp", "bse"]


def _requires(table):
    return lambda name, workflow_type: table.get((name, workflow_type))


def test_expand_workflow_requirements_puts_required_workflow_first():
    tests = {"He": ["GW", "DFT"], "Si_bulk": ["GW"]}
    requires = _requires({("He", "GW"): "DFT"})

    assert expand_workflow_requirements(tests, requires) == [
        ("He", "DFT"), ("He", "GW"), ("Si_bulk", "GW"),
    ]


def test_expand_workflow_requirements_adds_missing_required_workflow_once():
    tests = {"He": ["GW", "GW-OPTICS"]}
    requires = _requires({("He", "GW"): "DFT", ("He", "GW-OPTICS"): "DFT"})

    assert expand_workflow_requirements(tests, requires) == [
        ("He", "DFT"), ("He", "GW"), ("He", "GW-OPTICS"),
    ]


def test_expand_workflow_requirements_rejects_cycles():
    requires = _requires({("He", "GW"): "DFT", ("He", "DFT"): "GW"})

    with pytest.raises(ValueError, match="cycle"):
        expand_workflow_requirements({"He": ["GW"]}, requires)


def _write_workflow(root, name, text):
    path = root / name / "tests.toml"
    path.parent.mkdir(parents=True)
    path.write_text(text)


@pytest.fixture
def set_tests_dir(tmp_path):
    _write_workflow(tmp_path, "A/DFT", '[yambo_versions]\nsupported = ["5", "6"]\n')
    _write_workflow(tmp_path, "A/GW", 'requires = "DFT"\nset = "small"\n[yambo_versions]\nsupported = ["5", "6"]\n')
    _write_workflow(tmp_path, "A/RT", 'requires = "DFT"\nset = "small"\n[yambo_versions]\nsupported = ["5"]\n')
    _write_workflow(tmp_path, "B/OPTICS", 'set = "medium"\n')
    _write_workflow(tmp_path, "C/GW", 'set = "large"\n')
    _write_workflow(tmp_path, "C/NEW", '[yambo_versions]\nsupported = ["5", "6"]\n')  # no set: not stable
    return tmp_path


def test_workflow_set_tests_are_cumulative(set_tests_dir):
    assert workflow_set_tests(set_tests_dir, "small") == {"A": ["GW", "RT"]}
    assert workflow_set_tests(set_tests_dir, "medium") == {"A": ["GW", "RT"], "B": ["OPTICS"]}
    assert workflow_set_tests(set_tests_dir, "large") == {"A": ["GW", "RT"], "B": ["OPTICS"], "C": ["GW"]}


def test_workflow_set_tests_leave_out_unsupported_versions(set_tests_dir):
    assert workflow_set_tests(set_tests_dir, "small", "6") == {"A": ["GW"]}
    assert workflow_set_tests(set_tests_dir, "small", "5") == {"A": ["GW", "RT"]}


def test_workflow_set_reads_version_overlay(tmp_path):
    _write_workflow(tmp_path, "A/GW", 'set = "large"\n[versions."5"]\nset = "small"\n')

    assert workflow_set_tests(tmp_path, "small", "5") == {"A": ["GW"]}
    assert workflow_set_tests(tmp_path, "small", "6") == {}


def test_workflow_sets_reject_unknown_values(tmp_path):
    _write_workflow(tmp_path, "A/GW", 'set = "tiny"\n')

    with pytest.raises(ValueError, match="unknown set 'tiny'"):
        workflow_sets(tmp_path)
    with pytest.raises(ValueError, match="Unknown test set"):
        workflow_set_tests(tmp_path, "huge")


def test_set_cl_args_test_set_flags_are_exclusive(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["yambo-tester", "--medium"])
    assert set_cl_args({"parameters": {}})["parameters"]["test_set"] == "medium"

    monkeypatch.setattr(sys, "argv", ["yambo-tester", "--small", "--large"])
    with pytest.raises(SystemExit):
        set_cl_args({"parameters": {}})


def test_list_sets_prints_each_set(set_tests_dir, tmp_path, monkeypatch, capsys):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "config.toml").write_text(f'[parameters]\ntests_dir = "{set_tests_dir}"\n')
    monkeypatch.chdir(run_dir)
    monkeypatch.setattr(sys, "argv", ["yambo-tester", "--list-sets"])

    main()

    assert capsys.readouterr().out.splitlines() == [
        "small:", "  A/GW", "  A/RT", "medium:", "  B/OPTICS", "large:", "  C/GW",
    ]


@pytest.mark.parametrize("flags, expected", [
    ([], {"A": ["GW", "RT"]}),
    (["--small"], {"A": ["GW", "RT"]}),
    (["--medium"], {"A": ["GW", "RT"], "B": ["OPTICS"]}),
    (["--large"], {"A": ["GW", "RT"], "B": ["OPTICS"], "C": ["GW"]}),
])
def test_init_writes_the_requested_test_set(set_tests_dir, tmp_path, monkeypatch, flags, expected):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.chdir(run_dir)
    monkeypatch.setattr(sys, "argv", ["yambo-tester", "-i", "--tests", str(set_tests_dir), *flags])

    main()

    with (run_dir / "config.toml").open("rb") as f:
        config = tomllib.load(f)
    if flags in ([], ["--small"]):  # unchanged behavior: the packaged template, small set of the package
        template = importlib.resources.files("yambo_tester.data") / "config.toml"
        assert (run_dir / "config.toml").read_text() == template.read_text()
    else:
        assert config["tests"] == expected
        assert f"# The {flags[0][2:]} test set" in (run_dir / "config.toml").read_text()
        assert "parameters" in config and "executables" in config  # rest of the template kept
