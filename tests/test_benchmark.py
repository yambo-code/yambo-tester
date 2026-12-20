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
