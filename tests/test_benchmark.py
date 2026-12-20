from pathlib import Path  # fixture paths

import pytest  # test framework

from yambo_tester.benchmark import load_parallel_names, parse_report, patch_input, time_in_seconds  # kept helpers

FIXTURE = Path(__file__).parent / "data" / "r-grco_small_ppa_y5_trimmed"  # trimmed MaX grco-small-ppa report (LUMI-C, 2 nodes)


def test_parallel_names_per_version_and_override():
    assert load_parallel_names("5") == {"dip": "DIP", "chi": "X_and_IO", "fock": "SX", "gw": "SE"}  # Y5 names
    assert load_parallel_names("6.0.1")["chi"] == "PPA" and load_parallel_names("6")["fock"] == "HFlXC"  # Y6, full version string
    assert load_parallel_names("6", {"6": {"chi": "EM1D"}})["chi"] == "EM1D"  # per-version override
    assert load_parallel_names("5", {"6": {"chi": "EM1D"}})["chi"] == "X_and_IO"  # override of another version ignored


def test_patch_input_replaces_and_appends(tmp_path):
    inp = tmp_path / "01_gw"  # yambo input
    inp.write_text('gw0\nse_cpu= "1 1 1"   # old\nSE_ROLEs= ""\nBndsRnXp\n  1 | 100 |\n%\n')  # existing lines
    patch_input(inp, {"SE_CPU": "1 1 8", "SE_ROLEs": "q qp b", "DIP_CPU": "1 8 1"})  # patch
    text = inp.read_text().splitlines()  # result
    assert text[1] == 'SE_CPU= "1 1 8"' and text[2] == 'SE_ROLEs= "q qp b"'  # replaced in place
    assert text[3:6] == ["BndsRnXp", "  1 | 100 |", "%"] and text[-1] == 'DIP_CPU= "1 8 1"'  # rest kept, missing appended


def test_time_in_seconds():
    assert time_in_seconds("0.0004s") == pytest.approx(0.0004)  # seconds
    assert time_in_seconds("22m-10s") == 1330.0 and time_in_seconds("01h-41m") == 6060.0  # composite
    assert time_in_seconds("12.5") == 12.5  # bare number


def test_parse_report_on_max_fixture():
    rep = parse_report(FIXTURE)  # trimmed Y5.4 report
    assert rep["resources"] == {"tasks": 16, "threads": 16, "nodes": 2}  # header
    s = rep["summary"]  # MaX columns
    assert s["Time-Profile"] == 6060.0 and s["Xo"] == 5100.0 and s["X"] == pytest.approx(4.0023)  # 01h-41m, 01h-25m
    assert s["Self Energy"] == pytest.approx(3.2498 + 926.0) and s["Dipoles"] == pytest.approx(16.926)  # HF + GW(ppa)
    assert s["Other"] == pytest.approx(9.8219)  # matches MaX result.dat (2 nodes row)
    assert rep["timing"]["Xo (REDUX)"] == 1330.0 and rep["timing"]["io_QP_and_GF"] == pytest.approx(0.0195)  # 22m-10s, no [MAX]


def test_parse_report_on_y6_fixture():
    rep = parse_report(FIXTURE.parent / "r-hbn2d_ppa_y6_trimmed")  # trimmed Y6 report (hBN_2D 04_ppa)
    assert rep["resources"] == {"tasks": 2, "nodes": 1} and rep["missing"] == []  # Y6 header labels, all columns found
    s = rep["summary"]  # MaX columns
    assert s["X"] == pytest.approx(0.0030) and s["Xo"] == pytest.approx(1.7983)  # PPA matrix, Xo
    assert s["Self Energy"] == pytest.approx(0.1595 + 3.0702)  # Fock + Plasmon-Pole


def test_parse_report_lists_missing_columns(tmp_path):
    r_file = tmp_path / "r-x"  # minimal report
    r_file.write_text("[Time-Profile]: 10s\n\n Clock: global\n Dipoles : 1.0s P1 [MAX]\n\n")  # no Xo/X/SE timers
    assert parse_report(r_file)["missing"] == ["Xo", "X", "Self Energy"]  # never a silent 0


def test_resolve_parallel_star_and_errors():
    from yambo_tester.benchmark import resolve_parallel
    plan = resolve_parallel({"chi": {"q": 1, "k": 2, "c": "*"}, "gw": {"qp": 4, "b": 2}}, 8)
    assert plan == {"chi": {"q": 1, "k": 2, "c": 4}, "gw": {"qp": 4, "b": 2}}  # "*" = remaining tasks
    with pytest.raises(ValueError, match="not a multiple"):
        resolve_parallel({"chi": {"k": 3, "c": "*"}}, 8)
    with pytest.raises(ValueError, match="multiply to 4"):
        resolve_parallel({"gw": {"qp": 2, "b": 2}}, 8)
    with pytest.raises(ValueError, match="at most one"):
        resolve_parallel({"gw": {"qp": "*", "b": "*"}}, 8)


def test_check_parallel_every_node_count_and_limits():
    from yambo_tester.benchmark import check_parallel
    settings = {"bench": {"launcher": "slurm", "nodes": [1, 4], "tasks_per_node": 4},
                "parallel": {"gw": {"q": 1, "qp": "*", "b": 1}}, "limits": {"gw": {"qp": 8, "b": 0}}}
    with pytest.raises(ValueError, match=r"4 node\(s\), 16 tasks: gw.qp = 16 > 8 \(limit of X\)"):
        check_parallel(settings, "X")
    settings["bench"]["launcher"] = "local"  # one point: tasks_per_node MPI tasks
    assert check_parallel(settings, "X") == {1: {"gw": {"q": 1, "qp": 4, "b": 1}}}


def test_parallel_lines_names_per_version():
    from yambo_tester.benchmark import parallel_lines
    plan = {"chi": {"q": 1, "c": 8}, "gw": {"qp": 2, "b": 4}}
    assert parallel_lines(plan, "5") == {"X_and_IO_CPU": "1 8", "X_and_IO_ROLEs": "q c", "SE_CPU": "2 4", "SE_ROLEs": "qp b"}
    assert parallel_lines(plan, "6")["PPA_CPU"] == "1 8" and parallel_lines(plan, "6")["GW_ROLEs"] == "qp b"


def test_pw_quantities():
    from yambo_tester.benchmark import pw_quantities
    text = ("     total magnetization       =     5.70 Bohr mag/cell\n"
            "!    total energy              =   -1249.41814020 Ry\n"
            "     the Fermi energy is     2.6672 ev\n     total magnetization       =     5.72 Bohr mag/cell\n")
    assert pw_quantities(text) == {"etot": -1249.4181402, "efermi": 2.6672, "magn": 5.72}  # last values


def test_packaged_benchmarks_and_config_text(tmp_path):
    import tomllib
    from yambo_tester.benchmark import benchmark_config_text, benchmark_settings, check_parallel, list_benchmarks, load_benchmark
    assert {"GrCo/tiny", "GrCo/small", "GrCo/large"} <= set(list_benchmarks())
    with pytest.raises(ValueError, match="Available benchmarks: .*GrCo/small"):
        load_benchmark("GrCo/nope")
    for name in list_benchmarks():
        config = tomllib.loads(benchmark_config_text(name))  # -i --benchmark output parses
        assert "tests" not in config and config["benchmark"]["name"] == name
        _, definition = load_benchmark(name)
        config["benchmark"]["launcher"] = "slurm"
        check_parallel(benchmark_settings(config, definition), name)  # defaults respect the limits
