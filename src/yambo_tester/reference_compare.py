# Copyright (c) 2026 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.

import re
from dataclasses import dataclass
from pathlib import Path

import netCDF4 as nc
import numpy as np

from yambo_tester.check_algorithms import (
    DEFAULT_ALGORITHM,
    PAIR_ALGORITHMS,
    parse_check_spec,
    plan_checks,
    relative,
    run_checks,
)


TOO_LARGE = 10e99
STDOUT_REFERENCE = "STDOUT"
NETCDF_MAGIC_HEADERS = (b"CDF", b"\x89HDF\r\n\x1a\n")
DEFAULT_MAX_MISMATCH_REPORTS = 20


@dataclass(frozen=True)
class MismatchDetail:
    flat_index: int
    reference: object
    output: object
    abs_diff: float
    rel_diff: float
    row_index: int | None = None
    column: int | None = None
    variable: str | None = None
    index: tuple[int, ...] | None = None


@dataclass(frozen=True)
class ComparisonResult:
    passed: bool
    total_elements: int
    mismatch_count: int
    mismatches: tuple[MismatchDetail, ...]
    max_reported: int

    @property
    def omitted_count(self):
        return max(self.mismatch_count - len(self.mismatches), 0)


@dataclass(frozen=True)
class NetcdfVariableData:
    name: str
    data: np.ndarray
    original_shape: tuple[int, ...]

    @property
    def shape(self):
        return self.data.shape

    def __array__(self, dtype=None):
        return np.asarray(self.data, dtype=dtype)

    def __getitem__(self, item):
        return self.data[item]


def reference_basename(reference_key):
    """
    Return the filename portion used for reference type classification.
    """
    if reference_key == STDOUT_REFERENCE:
        return STDOUT_REFERENCE
    return Path(reference_key).name


def resolve_reference_path(workflow_root, reference_key):
    """
    Return the filesystem path for a tests.toml reference key.

    ``STDOUT`` is not a reference file. Explicit relative keys such as
    ``REFERENCE/Y6/o-file`` are resolved from the workflow root. Legacy bare
    keys continue to resolve through ``REFERENCE/<key>``.
    """
    if reference_key == STDOUT_REFERENCE:
        return None

    key_path = Path(reference_key)
    if len(key_path.parts) == 1:
        return Path(workflow_root).joinpath("REFERENCE", key_path)
    return Path(workflow_root).joinpath(key_path)


def is_report_reference(reference_key):
    return reference_basename(reference_key).startswith("r-")


def is_text_output_reference(reference_key):
    basename = reference_basename(reference_key)
    return basename.startswith("o-") and not is_database_reference(reference_key)


def is_database_reference(reference_key):
    basename = reference_basename(reference_key)
    return ".ndb." in basename or ".ns." in basename


def is_netcdf_database_path(path):
    basename = Path(path).name
    return (
        basename.endswith(".nc")
        or basename.startswith(("ndb.", "ns."))
        or ".ndb." in basename
        or ".ns." in basename
    )


def has_netcdf_magic(path):
    try:
        with Path(path).open("rb") as data_file:
            header = data_file.read(8)
    except FileNotFoundError:
        raise
    except OSError:
        return False
    return any(header.startswith(magic) for magic in NETCDF_MAGIC_HEADERS)


def looks_like_netcdf_output(path):
    path = Path(path)
    return is_netcdf_database_path(path) or (path.exists() and has_netcdf_magic(path))


def parse_variable_list(values):
    variables = []
    for value in values or []:
        # commas inside brackets separate the indexes of a slice, not variables
        variables.extend(part.strip() for part in re.split(r",(?![^\[]*\])", value) if part.strip())
    if not variables:
        raise ValueError("at least one NetCDF variable must be provided with -v/--variable/--variables")
    return variables


def split_variable(variable):
    """Split ``NAME[1, :, ::10]`` into the name and its indexes (Python syntax); None without a slice."""
    match = re.fullmatch(r"([^\[\]]+)\[([^\[\]]*)\]", variable.strip())
    if match is None:
        if "[" in variable or "]" in variable:
            raise ValueError(f"wrong slice: {variable}")
        return variable, None
    try:
        indexes = tuple(_parse_index(token) for token in match[2].split(","))
    except ValueError as exc:
        raise ValueError(f"wrong slice: {variable}") from exc
    return match[1].strip(), indexes


def _parse_index(token):
    parts = [part.strip() for part in token.split(":")]
    if len(parts) == 1:
        return int(parts[0])
    if len(parts) > 3:
        raise ValueError(token)
    return slice(*(int(part) if part else None for part in parts))


def read_variable(dataset, variable, path):
    """Numeric values of a NetCDF variable, or of the slice of it that ``variable`` selects."""
    name, indexes = split_variable(variable)
    if name not in dataset.variables:
        available = ", ".join(dataset.variables.keys())
        detail = f" Available variables: {available}" if available else ""
        raise ValueError(f"variable not found in {path}: {name}.{detail}")
    data = np.asarray(dataset.variables[name][:])
    if not np.issubdtype(data.dtype, np.number):
        raise TypeError(f"variable is not numeric: {name}")
    if indexes is None:
        return data
    try:
        selected = np.asarray(data[indexes])
    except (IndexError, ValueError) as exc:
        raise ValueError(f"slice {variable} does not fit the variable, of shape {data.shape}: {exc}") from exc
    if not selected.size:
        raise ValueError(f"slice {variable} selects no value of the variable, of shape {data.shape}")
    return selected


def _safe_magnitude(data):
    values = np.asarray(data)
    if np.iscomplexobj(values):
        return np.abs(values.astype(np.complex128, copy=False))
    return np.abs(values.astype(np.float64, copy=False))


def assert_finite_output(data, label):
    values = np.asarray(data)
    if not np.all(np.isfinite(values)):
        raise AssertionError(f"{label}: NaN or infinite number!")

    magnitude = _safe_magnitude(values)
    if np.any(magnitude >= TOO_LARGE):
        raise AssertionError(f"{label}: too large number!")


def _relative_difference(abs_diff, reference):
    ref_abs = abs(reference)
    if ref_abs == 0:
        return 0.0 if abs_diff == 0 else float("inf")
    return float(abs_diff / ref_abs)


def compare_significant_values(
    out_data,
    ref_data,
    tol,
    *,
    max_reported=DEFAULT_MAX_MISMATCH_REPORTS,
    row_indices=None,
    column=None,
    variable=None,
    original_shape=None,
):
    if max_reported < 0:
        raise ValueError(f"maximum mismatch report count must be non-negative: {max_reported}")

    ref_values = np.asarray(ref_data)
    out_values = np.asarray(out_data)
    if ref_values.shape != out_values.shape:
        raise ValueError(
            "comparison arrays have different shapes: "
            f"reference has {ref_values.shape}, output has {out_values.shape}"
        )

    ref_flat = ref_values.ravel()
    out_flat = out_values.ravel()
    mismatch_indices = np.flatnonzero(~relative(out_flat, ref_flat, tol).ok)
    mismatch_count = int(mismatch_indices.shape[0])

    details = []
    rows = None if row_indices is None else np.asarray(row_indices).ravel()
    for flat_index in mismatch_indices[:max_reported]:
        ref_value = ref_flat[flat_index].item()
        out_value = out_flat[flat_index].item()
        abs_diff = float(abs(out_value - ref_value))
        row_index = None if rows is None else int(rows[flat_index])
        multi_index = None
        if original_shape is not None:
            multi_index = tuple(int(i) for i in np.unravel_index(int(flat_index), original_shape))
        details.append(MismatchDetail(
            flat_index=int(flat_index),
            row_index=row_index,
            column=column,
            variable=variable,
            index=multi_index,
            reference=ref_value,
            output=out_value,
            abs_diff=abs_diff,
            rel_diff=_relative_difference(abs_diff, ref_value),
        ))

    return ComparisonResult(
        passed=mismatch_count == 0,
        total_elements=int(ref_flat.shape[0]),
        mismatch_count=mismatch_count,
        mismatches=tuple(details),
        max_reported=max_reported,
    )


def _format_value(value):
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.12g}"
    return str(value)


def _format_diff(value):
    if np.isinf(value):
        return "inf"
    if np.isnan(value):
        return "nan"
    return f"{value:.6g}"


class ComparisonFailure(AssertionError):
    """Failed comparison: the message has the full diagnostics, ``summary`` is one line."""

    def __init__(self, message, summary):
        super().__init__(message)
        self.summary = summary


def _check_summary(result, count, text):
    """One line about a failed check, e.g. "column 4 (absolute): 12 of 28 values beyond 0.001"."""
    where = f"{_column_label(result.check, text)} ({result.check.algorithm})"
    if not count and result.outcome.message:  # failure of the data as a whole
        return f"{where}: {result.outcome.message}"
    if result.check.algorithm == "exact":  # no tolerance
        return f"{where}: {count} of {result.ref.size} values differ"
    return f"{where}: {count} of {result.ref.size} values beyond {result.tolerance_label}"


def format_comparison_diagnostics(label, result, tolerance):
    lines = [
        f"{label}: Difference larger than {tolerance}!",
        f"Comparison failed: {result.mismatch_count} of {result.total_elements} values differ beyond tolerance.",
    ]
    if result.omitted_count:
        lines.append(
            f"Showing the first {len(result.mismatches)} mismatches; "
            f"{result.omitted_count} additional mismatches were omitted."
        )

    for mismatch in result.mismatches:
        lines.append("")
        lines.append(f"Index {mismatch.flat_index}:")
        lines.append(f"  flat_index = {mismatch.flat_index}")
        if mismatch.row_index is not None:
            lines.append(f"  row_index  = {mismatch.row_index}")
        if mismatch.column is not None:
            lines.append(f"  column     = {mismatch.column}")
        if mismatch.variable is not None:
            lines.append(f"  variable   = {mismatch.variable}")
        if mismatch.index is not None:
            lines.append(f"  index      = {mismatch.index}")
        lines.append(f"  reference = {_format_value(mismatch.reference)}")
        lines.append(f"  output    = {_format_value(mismatch.output)}")
        lines.append(f"  abs_diff  = {_format_diff(mismatch.abs_diff)}")
        lines.append(f"  rel_diff  = {_format_diff(mismatch.rel_diff)}")

    return "\n".join(lines)


def assert_close_significant(out_data, ref_data, tol, label, **kwargs):
    result = compare_significant_values(out_data, ref_data, tol, **kwargs)
    if not result.passed:
        raise AssertionError(format_comparison_diagnostics(label, result, tol))


def _count_data_rows(path):
    rows = 0
    with Path(path).open(encoding="utf-8") as data_file:
        for line in data_file:
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                rows += 1
    return rows


def load_text_output_data(path):
    data = np.genfromtxt(str(path), ndmin=2)
    data_rows = _count_data_rows(path)
    if data_rows > 1 and data.shape[0] == 1 and data.shape[1] == data_rows:
        return data.T
    return data


def printed_resolution(path):
    """Rounding error of the values of a Yambo text file: half a unit of the last printed digit.

    Yambo prints at least four significant digits, which bounds the result to 5e-4 of the value.
    """
    rows = []
    with open(path, encoding="utf-8", errors="replace") as stream:
        for line in stream:
            tokens = line.split("#", 1)[0].split()
            if tokens:
                rows.append([_half_unit(token) for token in tokens])
    return {column + 1: np.array(values) for column, values in enumerate(zip(*rows))}


def _half_unit(token):
    mantissa, _, exponent = token.upper().replace("D", "E").partition("E")
    if "." not in mantissa:
        return 0.0
    try:
        half_unit = 0.5 * 10.0 ** (int(exponent or 0) - len(mantissa.split(".", 1)[1]))
        return min(half_unit, 5e-4 * abs(float(f"{mantissa}E{exponent or 0}")))
    except ValueError:
        return 0.0


def _column_label(check, text):
    if text:
        return ("column " if len(check.keys) == 1 else "columns ") + ", ".join(str(key) for key in check.keys)
    return "variable " + ", ".join(check.keys)


def _table_mismatches(result, indices, text, shapes, row_offsets):
    """Describe the elements ``indices`` (flat, in the array the algorithm worked on)."""
    check = result.check
    out, ref = result.out.ravel(), result.ref.ravel()
    details = []
    for flat_index in map(int, indices):
        element = np.unravel_index(flat_index, result.ref.shape)
        row = int(element[0])
        key = check.keys[element[1]] if len(element) > 1 else check.keys[0]
        multi_index = None
        if not text:
            shape = shapes[key]
            if check.algorithm in PAIR_ALGORITHMS:  # the last dimension holds the two parts
                shape = shape[:-1]
            multi_index = tuple(int(i) for i in np.unravel_index(row, shape))
            row = row_offsets[key] + row * (2 if check.algorithm in PAIR_ALGORITHMS else 1)
        abs_diff = float(abs(out[flat_index] - ref[flat_index]))
        details.append(MismatchDetail(
            flat_index=flat_index,
            row_index=row,
            column=key if text else None,
            variable=None if text else key,
            index=multi_index,
            reference=ref[flat_index].item(),
            output=out[flat_index].item(),
            abs_diff=abs_diff,
            rel_diff=_relative_difference(abs_diff, ref[flat_index]),
        ))
    return tuple(details)


def compare_tables(out_table, ref_table, spec, label, *, text=True, max_mismatches=DEFAULT_MAX_MISMATCH_REPORTS,
                   shapes=None, row_offsets=None, resolution=None):
    """
    Check an output table with the algorithms of ``spec``.

    Raise ComparisonFailure (an AssertionError) with the diagnostics of every failed check. Return the messages about the
    values that failed their check but were accepted by a cascade.
    """
    if max_mismatches < 0:
        raise ValueError(f"maximum mismatch report count must be non-negative: {max_mismatches}")

    failures, summaries, accepted = [], [], []
    for result in run_checks(out_table, ref_table, spec, text=text, resolution=resolution):
        where = f"{label} [{_column_label(result.check, text)}, algorithm {result.check.algorithm}]"
        if np.any(result.accepted):
            indices = np.flatnonzero(result.accepted)
            details = _table_mismatches(result, indices[:max_mismatches], text, shapes, row_offsets)
            values = "; ".join(
                f"row {d.row_index}: {_format_value(d.reference)} -> {_format_value(d.output)}" for d in details
            )
            accepted.append(f"{where}: {len(indices)} value(s) accepted by {result.cascade}: {values}")
        if result.passed:
            continue
        indices = np.flatnonzero(result.failed)
        comparison = ComparisonResult(
            passed=False,
            total_elements=int(result.ref.size),
            mismatch_count=len(indices),
            mismatches=_table_mismatches(result, indices[:max_mismatches], text, shapes, row_offsets),
            max_reported=max_mismatches,
        )
        report = format_comparison_diagnostics(where, comparison, result.tolerance_label)
        skipped = int(np.count_nonzero(~result.outcome.compared))
        if skipped:
            report += f"\n{skipped} value(s) too small to be compared."
        if result.outcome.message:
            report += f"\n{result.outcome.message}"
        failures.append(report)
        summaries.append(_check_summary(result, len(indices), text))
    if failures:
        more = f"; and {len(summaries) - 3} more" if len(summaries) > 3 else ""
        raise ComparisonFailure("\n\n".join(failures), "; ".join(summaries[:3]) + more)
    return accepted


def text_table(data):
    """Columns of a text file by 1-based number."""
    return {column + 1: data[:, column] for column in range(data.shape[1])}


def compare_text_output(out_file, ref_file, ref, spec, max_mismatches=DEFAULT_MAX_MISMATCH_REPORTS):
    ref_data = load_text_output_data(ref_file)
    out_data = load_text_output_data(out_file)

    if ref_data.shape != out_data.shape:
        raise ValueError(
            "text files have different shapes: "
            f"reference has {ref_data.shape}, output has {out_data.shape}"
        )

    out_table = text_table(out_data)
    for column, values in out_table.items():
        if column not in spec.skip_columns:
            assert_finite_output(values, f"{out_file} column {column}")
    return compare_tables(out_table, text_table(ref_data), spec, ref, max_mismatches=max_mismatches,
                          resolution=printed_resolution(ref_file))


def _validate_column_number(column, label):
    if column < 1:
        raise ValueError(f"{label} column must be a 1-based positive integer: {column}")


def selected_column(data, column, label):
    _validate_column_number(column, label)
    index = column - 1
    if index >= data.shape[1]:
        raise IndexError(f"{label} column {column} does not exist; file has {data.shape[1]} column(s)")
    return data[:, index]


def compare_text_columns(
    reference_file,
    output_file,
    reference_column,
    output_column,
    tolerance,
    max_mismatches=DEFAULT_MAX_MISMATCH_REPORTS,
    algorithm=DEFAULT_ALGORITHM,
):
    """Compare one column, or with ``complex``/``magnitude`` the pair that starts at that column."""
    reference_path = Path(reference_file)
    output_path = Path(output_file)

    if not reference_path.exists():
        raise FileNotFoundError(f"reference file does not exist: {reference_path}")
    if not output_path.exists():
        raise FileNotFoundError(f"output file does not exist: {output_path}")

    ref_data = load_text_output_data(reference_path)
    out_data = load_text_output_data(output_path)
    ref_column = selected_column(ref_data, reference_column, "reference")
    out_column = selected_column(out_data, output_column, "output")

    if ref_column.shape != out_column.shape:
        raise ValueError(
            "selected columns have different row counts: "
            f"reference has {ref_column.shape[0]} row(s), output has {out_column.shape[0]} row(s)"
        )

    assert_finite_output(out_column, str(output_path))
    keys = [output_column]
    ref_table, out_table = {output_column: ref_column}, {output_column: out_column}
    if algorithm in PAIR_ALGORITHMS:
        keys.append(output_column + 1)
        ref_table[output_column + 1] = selected_column(ref_data, reference_column + 1, "reference")
        out_table[output_column + 1] = selected_column(out_data, output_column + 1, "output")
        assert_finite_output(out_table[output_column + 1], str(output_path))
    spec = parse_check_spec({"columns": {algorithm: keys}, "tolerance": tolerance})
    compare_tables(out_table, ref_table, spec, str(output_path), max_mismatches=max_mismatches)


def _open_netcdf_dataset(path):
    try:
        return nc.Dataset(str(path))
    except OSError as exc:
        raise OSError(f"cannot open NetCDF file: {path}") from exc


def load_netcdf_variable_data(output_file, variables):
    output_path = Path(output_file)
    if not output_path.exists():
        raise FileNotFoundError(f"output NetCDF file does not exist: {output_path}")
    if not variables:
        raise ValueError("at least one NetCDF variable must be provided with -v/--variable/--variables")

    with _open_netcdf_dataset(output_path) as dataset:
        variable_data = []
        for variable in variables:
            raw_data = read_variable(dataset, variable, output_path)
            variable_data.append(NetcdfVariableData(variable, raw_data.ravel(), raw_data.shape))
        return variable_data


def _reference_row_counts(rows, variable_data):
    """Rows of the reference that belong to each variable.

    A slice is always compared in full. The other variables share the remaining rows equally: the
    reference may hold only the first values of each.
    """
    sliced = [split_variable(variable.name)[1] is not None for variable in variable_data]
    fixed = sum(variable.shape[0] for variable, is_slice in zip(variable_data, sliced) if is_slice)
    whole = sliced.count(False)
    left = rows - fixed
    if whole and left > 0 and left % whole == 0:
        return [variable.shape[0] if is_slice else left // whole for variable, is_slice in zip(variable_data, sliced)]
    if not whole and left == 0:
        return [variable.shape[0] for variable in variable_data]
    if fixed:
        raise ValueError(f"reference has {rows} row(s), the slices select {fixed} value(s) "
                         f"and there are {whole} other variable(s)")
    raise ValueError(
        "reference row count is not divisible by the number of NetCDF variables: "
        f"{rows} row(s), {whole} variable(s)"
    )


def compare_reference_column_to_netcdf_variables(
    reference_file,
    output_file,
    variables,
    reference_column,
    tolerance,
    label=None,
    max_mismatches=DEFAULT_MAX_MISMATCH_REPORTS,
    spec=None,
):
    """``spec`` selects the algorithms; without it the default one is used with ``tolerance``."""
    reference_path = Path(reference_file)
    output_path = Path(output_file)

    if not reference_path.exists():
        raise FileNotFoundError(f"reference file does not exist: {reference_path}")

    ref_data = load_text_output_data(reference_path)
    ref_column = selected_column(ref_data, reference_column, "reference")
    variable_data = load_netcdf_variable_data(output_path, variables)

    row_counts = _reference_row_counts(ref_column.shape[0], variable_data)
    out_table, ref_table, shapes, row_offsets = {}, {}, {}, {}
    start = 0
    for index, variable_info in enumerate(variable_data):
        expected = ref_column[start:start + row_counts[index]]
        if variable_info.shape[0] < expected.shape[0]:
            raise ValueError(
                f"NetCDF variable {variables[index]} has {variable_info.shape[0]} value(s), "
                f"reference expects {expected.shape[0]}"
            )
        actual = variable_info[:expected.shape[0]]
        assert_finite_output(actual, f"{output_path} variable {variable_info.name}")
        out_table[variable_info.name] = actual
        ref_table[variable_info.name] = expected
        shapes[variable_info.name] = variable_info.original_shape
        row_offsets[variable_info.name] = start
        start += row_counts[index]

    spec = spec or parse_check_spec({"tolerance": tolerance})
    for check in plan_checks(spec, ref_table, text=False):
        shape = shapes[check.keys[0]]
        if check.algorithm in PAIR_ALGORITHMS and shape[-1:] != (2,):
            raise ValueError(
                f"algorithm '{check.algorithm}' needs a variable whose last dimension is 2, "
                f"{check.keys[0]} has shape {shape}"
            )
    return compare_tables(
        out_table, ref_table, spec, label or str(output_path), text=False,
        max_mismatches=max_mismatches, shapes=shapes, row_offsets=row_offsets,
    )
