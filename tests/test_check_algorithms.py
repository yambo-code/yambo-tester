import numpy as np
import pytest
from netCDF4 import Dataset

from yambo_tester.check_algorithms import ALGORITHMS, parse_check_spec, plan_checks, run_checks
from yambo_tester.reference_compare import (
    compare_reference_column_to_netcdf_variables,
    compare_tables,
    compare_text_columns,
    compare_text_output,
    printed_resolution,
)


def passes(out, ref, reference, text=True):
    spec = parse_check_spec(reference, 0.1)
    return all(result.passed for result in run_checks(out, ref, spec, text=text))


def one(values, column=1):
    return {column: np.asarray(values, dtype=float)}


# --- relative

def test_relative_has_no_fixed_absolute_threshold():
    ref = one([1e-9, 2e-9, 3e-9])

    assert passes(one([1.05e-9, 2e-9, 3e-9]), ref, {})
    assert not passes(one([1e-9, 4e-9, 3e-9]), ref, {})


def test_relative_ignores_values_far_below_the_maximum_only_when_both_are_small():
    ref = one([100.0, 1e-5])

    assert passes(one([100.0, 3e-5]), ref, {})
    assert not passes(one([100.0, 1.0]), ref, {})


def test_relative_noise_floor_is_explicit():
    ref, out = one([1e-11, -2e-11]), one([5e-11, 3e-11])

    assert not passes(out, ref, {})
    assert passes(out, ref, {"noise_floor": 1e-9})
    assert not passes(one([1e-8, 0.0]), ref, {"noise_floor": 1e-9})


def test_relative_zero_reference_needs_zero_output():
    assert passes(one([0.0, 0.0]), one([0.0, 0.0]), {})
    assert not passes(one([0.0, 1e-12]), one([0.0, 0.0]), {})


# --- exact

def test_exact_rejects_an_index_off_by_one():
    ref = one([10, 11, 12])
    reference = {"algorithm": "exact"}

    assert passes(ref, ref, reference)
    assert not passes(one([10, 11, 13]), ref, reference)
    assert passes(one([10, 11, 13]), ref, {})  # a relative tolerance does not see it


def test_exact_needs_integer_references():
    with pytest.raises(ValueError, match="integer"):
        passes(one([1.5]), one([1.5]), {"algorithm": "exact"})


# --- absolute

def test_absolute_does_not_depend_on_the_size_of_the_value():
    ref = one([0.0001, -12.5])
    reference = {"algorithm": "absolute", "tolerance": 0.001}

    assert passes(one([0.0009, -12.5005]), ref, reference)
    assert not passes(one([0.0001, -12.498]), ref, reference)


def test_absolute_needs_an_explicit_tolerance():
    with pytest.raises(ValueError, match="explicit tolerance"):
        parse_check_spec({"algorithm": "absolute"}, 0.1)


# --- complex

ENERGY = np.linspace(0.0, 10.0, 1001)


def resonance(center=5.0, width=0.1, height=1.0):
    values = height / (center - ENERGY - 1j * width)
    return {1: ENERGY, 2: values.imag, 3: values.real}


CURVE = {"algorithm": "complex", "tolerance": 0.05}


def test_complex_accepts_noise_where_one_part_crosses_zero():
    ref = resonance()
    out = resonance(center=5.001)  # Re changes sign: any relative error is possible there

    assert not passes(out, ref, {"tolerance": 0.05})
    assert passes(out, ref, CURVE)


@pytest.mark.parametrize("changed", [{"center": 5.05}, {"height": 1.1}, {"width": 0.12}])
def test_complex_rejects_shifted_and_rescaled_peaks(changed):
    assert not passes(resonance(**changed), resonance(), CURVE)


def test_complex_rejects_a_wrong_tail():
    out = resonance()
    out[3][:100] *= 1.2  # 1/50 of the peak

    assert not passes(out, resonance(), CURVE)


def test_complex_rejects_a_changed_axis():
    out = resonance()
    out[1] = out[1] + 0.005

    assert not passes(out, resonance(), CURVE)


def test_complex_offset_uncovers_a_small_response():
    ref = resonance(height=0.01)
    ref[3] = ref[3] + 1.0
    out = {**ref, 2: ref[2] * 1.4}  # 40% error on a response of 0.1 on top of 1

    assert passes(out, ref, CURVE)
    assert not passes(out, ref, {**CURVE, "offset": {"3": 1.0}})


def test_a_part_of_a_complex_number_can_also_be_checked_by_itself():
    ref = {1: ENERGY, 2: np.full(1001, 0.01), 3: np.full(1001, 4.0)}
    out = {**ref, 2: ref[2] * 1.5}  # invisible on the scale of the modulus
    both = {**CURVE, "columns": {"complex": [[2, 3]], "relative": [2]}}

    assert passes(out, ref, CURVE)
    assert not passes(out, ref, both)


# --- signal

TIME = np.linspace(0.0, 20.0, 201)


def oscillation(amplitude=1e-9, frequency=3.0, noise=1e-15):
    return {1: TIME, 2: amplitude * np.sin(frequency * TIME), 3: noise * np.cos(TIME), 4: noise * np.sin(TIME)}


SIGNAL = {"algorithm": "signal", "tolerance": 0.01}


def test_signal_accepts_noise_on_components_that_vanish_by_symmetry():
    assert passes(oscillation(noise=-3e-15), oscillation(), SIGNAL)


@pytest.mark.parametrize("changed", [{"amplitude": 1.05e-9}, {"frequency": 3.05}, {"noise": 1e-10}])
def test_signal_rejects_changes_of_a_tiny_signal(changed):
    assert not passes(oscillation(**changed), oscillation(), SIGNAL)


def test_signal_rejects_a_long_error_that_never_exceeds_the_largest_value():
    ref = {1: TIME, 2: np.where(TIME < 1.0, 1.0, 0.0)}
    out = {1: TIME, 2: np.where(TIME < 1.0, 1.0, 0.009)}  # below 1% everywhere, 4% in norm

    spec = parse_check_spec(SIGNAL)
    result = run_checks(out, ref, spec)[-1]
    assert result.outcome.ok.all()
    assert not result.passed
    with pytest.raises(AssertionError, match="norm of the error"):
        compare_tables(out, ref, spec, "long error")


# --- magnitude

def test_magnitude_ignores_the_phase_but_not_the_modulus():
    values = np.array([0.6, 0.8j, 0.3 + 0.4j])
    rotated = values * np.exp(0.7j)
    table = lambda z: {"c": np.column_stack([z.real, z.imag]).ravel()}  # noqa: E731
    reference = {"algorithm": "magnitude", "tolerance": 1e-3}

    assert passes(table(rotated), table(values), reference, text=False)
    assert not passes(table(rotated * [1, 1, 1.01]), table(values), reference, text=False)
    assert not passes(table(rotated), table(values), {**reference, "algorithm": "complex"}, text=False)


# --- zero

def test_zero_checks_that_a_quantity_vanishes():
    reference = {"algorithm": "zero", "tolerance": 1e-8}

    assert passes(one([3e-10, -5e-9]), one([1e-18, 0.0]), reference)
    assert not passes(one([3e-10, 2e-8]), one([1e-18, 0.0]), reference)
    assert not passes(one([3e-10, np.nan]), one([1e-18, 0.0]), reference)


def test_zero_rejects_a_reference_that_does_not_vanish():
    with pytest.raises(ValueError, match="below the tolerance"):
        passes(one([0.0]), one([1.0]), {"algorithm": "zero", "tolerance": 1e-8})


# --- cascade

TABLE = {
    1: np.array([1.0, 1.0, 1.0, 2.0]),  # index
    2: np.array([3.0, 4.0, 5.0, 3.0]),  # index
    3: np.array([-1.0, -1.00001, 2.0, -1.0]),  # key: the first two rows are degenerate
    4: np.array([0.10, 0.20, 0.30, 0.40]),
}
CASCADE = {
    "columns": {"exact": [1, 2], "absolute": [3, 4]},
    "tolerance": {"absolute": 0.001},
    "cascade": {"group_sum": {"by": [1, 3]}},
}


def test_group_sum_accepts_values_mixed_inside_a_group_and_reports_them():
    out = {**TABLE, 4: np.array([0.13, 0.17, 0.30, 0.40])}

    assert not passes(out, TABLE, {key: CASCADE[key] for key in ("columns", "tolerance")})
    messages = compare_tables(out, TABLE, parse_check_spec(CASCADE), "ref")
    assert len(messages) == 1
    assert "2 value(s) accepted by group_sum" in messages[0]


@pytest.mark.parametrize("values", [
    [0.13, 0.20, 0.30, 0.40],  # the sum changes
    [0.1015, 0.20, 0.30, 0.40],  # by less than twice the tolerance: not diluted in the mean
    [0.10, 0.20, 0.35, 0.40],  # a group of one row
    [0.10, 0.20, 0.35, 0.35],  # same sum, but in different groups
])
def test_group_sum_rejects_everything_else(values):
    assert not passes({**TABLE, 4: np.array(values)}, TABLE, CASCADE)


def test_proportional_adds_a_part_of_a_reference_column_to_the_tolerance():
    ref = {1: np.array([10.0, 0.0]), 2: np.array([2.0, 0.0]), 3: np.array([5.0, 5.0])}
    reference = {"algorithm": "absolute", "tolerance": 0.001,
                 "proportional": [{"columns": [1, 2], "to": 2, "factor": 0.005}]}

    def changed(column, row, error):
        out = {key: values.copy() for key, values in ref.items()}
        out[column][row] += error
        return passes(out, ref, reference)

    assert changed(2, 0, 0.0109) and not changed(2, 0, 0.0111)  # 0.001 + 0.005 * 2
    assert changed(1, 0, 0.0109) and not changed(1, 0, 0.0111)  # measured on column 2
    assert changed(1, 1, 0.0009) and not changed(1, 1, 0.0011)  # column 2 is zero there
    assert not changed(3, 0, 0.002)  # not listed


def test_proportional_can_use_the_difference_of_two_columns():
    ref = {1: np.array([-5.0]), 2: np.array([-7.0])}
    reference = {"algorithm": "absolute", "tolerance": 0.001,
                 "proportional": [{"columns": [1], "to": [1, 2], "factor": 0.005}]}

    assert passes({**ref, 1: np.array([-5.0109])}, ref, reference)
    assert not passes({**ref, 1: np.array([-5.0111])}, ref, reference)


def test_group_sum_does_not_multiply_the_proportional_part():
    reference = {**CASCADE, "proportional": [{"columns": [4], "to": 4, "factor": 0.01}]}

    assert passes({**TABLE, 4: np.array([0.13, 0.17, 0.30, 0.40])}, TABLE, reference)
    assert not passes({**TABLE, 4: np.array([0.1325, 0.17, 0.30, 0.40])}, TABLE, reference)


def test_group_sum_needs_matching_keys():
    out = {**TABLE, 3: np.array([-1.0, -1.1, 2.0, -1.0]), 4: np.array([0.13, 0.17, 0.30, 0.40])}

    results = run_checks(out, TABLE, parse_check_spec(CASCADE))
    assert not any(result.accepted.any() for result in results)


# --- row order

def test_sort_by_compares_tables_whose_row_order_has_no_meaning():
    order = [1, 0, 2, 3]
    out = {key: values[order] for key, values in TABLE.items()}
    reference = {"columns": {"exact": [1, 2]}, "sort_by": [1, 2]}

    assert not passes(out, TABLE, {"columns": {"exact": [1, 2]}})
    assert passes(out, TABLE, reference)
    out[4] = TABLE[4]  # right rows, wrong values
    assert not passes(out, TABLE, reference)


# --- specification errors

@pytest.mark.parametrize("reference, message", [
    ({"algorithm": "best"}, "unknown algorithm 'best'"),
    ({"columns": {"best": [1]}}, "unknown algorithm 'best'"),
    ({"columns": [1]}, "columns must be a table"),
    ({"tolerance": {"best": 1}}, "unknown algorithm in tolerance"),
    ({"cascade": {"retry": {}}}, "unknown cascade"),
    ({"cascade": {"group_sum": {}}}, "needs the key columns"),
    ({"columns": {"exact": [9]}}, "does not exist"),
    ({"columns": {"exact": [2], "relative": [2]}}, "assigned twice"),
    ({"columns": {"relative": [2, 2]}}, "assigned twice"),
    ({"columns": {"exact": [2]}, "skip_columns": [2]}, "both skipped and assigned"),
    ({"columns": {"complex": [1, 2, 3]}}, "pairs of columns"),
    ({"offset": {"9": 1.0}}, "does not exist"),
    ({"algorithm": "zero"}, "'zero' needs an explicit tolerance"),
    ({"proportional": {"columns": [4]}}, "must be a list of tables"),
    ({"proportional": [{"columns": [4], "to": 4}]}, "needs 'columns', 'to' and 'factor'"),
    ({"proportional": [{"columns": [4], "to": [1, 2, 3], "factor": 0.1}]}, "one column, or two"),
    ({"proportional": [{"columns": [4], "to": 9, "factor": 0.1}]}, "does not exist"),
    ({"proportional": [{"columns": [4], "to": 4, "factor": 0.1}]}, "not checked with algorithm 'absolute'"),
])
def test_specification_errors_are_never_silent(reference, message):
    with pytest.raises(ValueError, match=message):
        plan_checks(parse_check_spec(reference, 0.1), TABLE, text=True)


def test_every_column_is_checked_once_unless_skipped():
    spec = parse_check_spec({"columns": {"exact": [1]}, "skip_columns": [3]}, 0.1)

    assert [(check.algorithm, check.keys) for check in plan_checks(spec, TABLE, text=True)] == [
        ("exact", (1,)), ("relative", (2,)), ("relative", (4,)),
    ]


def test_algorithms_reject_nan_references():
    for name in ("relative", "absolute", "signal"):
        assert not passes({1: TIME, 2: TIME}, {1: TIME, 2: TIME * np.nan},
                          {"columns": {"relative": [1]} if name != "relative" else {}, "algorithm": name, "tolerance": 1})


def test_registry_has_only_method_names():
    assert set(ALGORITHMS) == {"relative", "exact", "absolute", "complex", "signal", "magnitude", "zero"}


# --- files

def test_text_diagnostics_report_every_failed_column(tmp_path):
    (tmp_path / "ref").write_text("1 1.0 5.0\n2 2.0 6.0\n")
    (tmp_path / "out").write_text("1 1.5 5.0\n2 2.0 9.0\n")

    with pytest.raises(AssertionError) as error:
        compare_text_output(tmp_path / "out", tmp_path / "ref", "o-x", parse_check_spec({}, 0.1))
    assert "[column 2, algorithm relative]" in str(error.value)
    assert "[column 3, algorithm relative]" in str(error.value)


def test_database_mixes_algorithms_by_variable(tmp_path):
    with Dataset(tmp_path / "ndb.x", "w") as data:
        data.createDimension("n", 2)
        data.createDimension("c", 2)
        data.createVariable("E", "f8", ("n", "c"))[:] = [[1.0, 0.0], [2.0, 0.0]]
        data.createVariable("Z", "f8", ("n", "c"))[:] = [[0.8, 1e-5], [0.7, 2e-5]]
        data.createDimension("m", 3)
        data.createVariable("flat", "f8", ("m",))[:] = [1.0, 2.0, 3.0]
    (tmp_path / "ref").write_text("1.00001\n0\n2\n0\n0.8\n3e-5\n0.7\n1e-5\n")
    reference = {
        "columns": {"absolute": ["E"], "complex": ["Z"]},
        "tolerance": {"absolute": 1e-4, "complex": 1e-3},
    }

    compare_reference_column_to_netcdf_variables(
        tmp_path / "ref", tmp_path / "ndb.x", ["E", "Z"], 1, None, spec=parse_check_spec(reference))
    reference["tolerance"]["absolute"] = 1e-6
    with pytest.raises(AssertionError, match=r"variable E, algorithm absolute"):
        compare_reference_column_to_netcdf_variables(
            tmp_path / "ref", tmp_path / "ndb.x", ["E", "Z"], 1, None, spec=parse_check_spec(reference))
    (tmp_path / "ref").write_text("1\n2\n")
    with pytest.raises(ValueError, match="last dimension is 2"):
        compare_reference_column_to_netcdf_variables(
            tmp_path / "ref", tmp_path / "ndb.x", ["flat"], 1, None, spec=parse_check_spec({"algorithm": "complex"}, 0.1))


@pytest.fixture
def database(tmp_path):
    with Dataset(tmp_path / "ndb.x", "w") as data:
        data.createDimension("row", 2)
        data.createDimension("point", 200)
        data.createVariable("curves", "f8", ("row", "point"))[:] = np.arange(400.0).reshape(2, 200) + 1
        data.createDimension("state", 3)
        data.createDimension("part", 2)
        data.createVariable("pairs", "f8", ("state", "part"))[:] = [[1, 10], [2, 20], [3, 30]]
    return tmp_path / "ndb.x"


def write_reference(path, values):
    path.write_text("".join(f"{value}\n" for value in values))
    return path


def test_a_slice_selects_the_compared_values(tmp_path, database):
    def check(values, variables):
        compare_reference_column_to_netcdf_variables(
            write_reference(tmp_path / "ref", values), database, variables, 1, 1e-3)

    check([1, 101, 201, 301], ["curves[:, ::100]"])
    with pytest.raises(AssertionError, match=r"index      = \(1, 0\)"):  # beyond the first 100 values
        check([1, 101, 202, 301], ["curves[:, ::100]"])
    # slices are complete, the first values of the other variables share the rest
    check([10, 20, 30, 1, 2, 3, 4], ["pairs[:, 1]", "curves"])


@pytest.mark.parametrize("variable, message", [
    ("curves[0, :, :]", "does not fit"),
    ("curves[5, :]", "does not fit"),
    ("curves[0, 500:]", "selects no value"),
    ("curves[0, ::0]", "does not fit"),
    ("curves[a]", "wrong slice"),
    ("curves[0", "wrong slice"),
    ("curves[0, ::50]", "the slices select 4 value"),  # the reference must hold the whole slice
    ("other[0]", "variable not found"),
])
def test_wrong_slices_are_errors(tmp_path, database, variable, message):
    with pytest.raises(ValueError, match=message):
        compare_reference_column_to_netcdf_variables(
            write_reference(tmp_path / "ref", [1.0, 2.0]), database, [variable], 1, 1e-3)


def test_tester_compares_a_pair_of_text_columns(tmp_path):
    (tmp_path / "ref").write_text("1 1.0 0.001\n2 2.0 0.002\n")
    (tmp_path / "out").write_text("1 1.0 0.002\n2 2.0 0.001\n")

    compare_text_columns(tmp_path / "ref", tmp_path / "out", 2, 2, 0.01, algorithm="complex")
    with pytest.raises(AssertionError):
        compare_text_columns(tmp_path / "ref", tmp_path / "out", 3, 3, 0.01)


# --- resolution of the printed reference


def test_printed_resolution_is_half_a_unit_of_the_last_digit(tmp_path):
    path = tmp_path / "o.ref"
    path.write_text("# title\n 10.01  -.4671E-3  2  9.98797\n 1.0  0.000  3  -12.35\n")

    table = printed_resolution(path)

    np.testing.assert_allclose(table[1], [0.005, 5e-4])  # bounded to four significant digits
    np.testing.assert_allclose(table[2], [0.5e-7, 0.0])
    np.testing.assert_allclose(table[3], [0.0, 0.0])
    np.testing.assert_allclose(table[4], [0.5e-5, 0.005])


@pytest.mark.parametrize("printed, accepted", [("10.01", True), ("10.00700", False), ("10.02", False)])
def test_absolute_does_not_ask_for_more_digits_than_the_reference_has(tmp_path, printed, accepted):
    out, ref = tmp_path / "o.out", tmp_path / "o.ref"
    out.write_text("10.00550 1.0\n10.10000 1.0\n")
    ref.write_text(f"{printed} 1.0\n10.10000 1.0\n")
    spec = parse_check_spec({"columns": {"absolute": [1]}, "tolerance": {"absolute": 0.001}}, 0.1)

    if accepted:
        compare_text_output(out, ref, "o.ref", spec)
    else:
        with pytest.raises(AssertionError):
            compare_text_output(out, ref, "o.ref", spec)


@pytest.mark.parametrize("value, accepted", [(1.00536, True), (1.0065, False)])
def test_an_offset_does_not_turn_the_rounding_of_the_reference_into_an_error(tmp_path, value, accepted):
    out, ref = tmp_path / "o.out", tmp_path / "o.ref"
    out.write_text(f"1.0 0.1E-3 {value}\n2.0 0.1000 1.200\n")
    ref.write_text("1.0 0.1E-3 1.005\n2.0 0.1000 1.200\n")
    spec = parse_check_spec({"algorithm": "complex", "tolerance": 0.05, "offset": {"3": 1.0}}, 0.1)

    if accepted:
        compare_text_output(out, ref, "o.ref", spec)
    else:
        with pytest.raises(AssertionError):
            compare_text_output(out, ref, "o.ref", spec)
