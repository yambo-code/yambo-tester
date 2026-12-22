# Copyright (c) 2026 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.
"""Algorithms used to check output values against reference values.

Every algorithm is named after its method, never after the data it is used for: the choice for
each reference file is made in ``tests.toml`` (see docs/validation-rules.md).

A table is a mapping from a column key to a one-dimensional array. Keys are 1-based column numbers
for text files and variable names for databases.
"""

from dataclasses import dataclass, field, replace

import numpy as np


SIGNIFICANCE_THRESHOLD = 1e-3  # values below this fraction of the maximum are not compared one by one
AXIS_TOLERANCE = 1e-5  # abscissa of a curve, relative to its largest value (single precision)
GROUP_WIDTH = 1e-3  # group_sum: key values closer than this belong to the same group
INTEGER_ROUNDING = 1e-3  # exact: text files print integers as real numbers

DEFAULT_ALGORITHM = "relative"
PAIR_ALGORITHMS = {"complex", "magnitude"}  # work on (part, part) pairs of columns
CURVE_ALGORITHMS = {"complex", "signal"}  # column 1 of a text file is the abscissa


@dataclass(frozen=True)
class Outcome:
    """Element-by-element result of one algorithm."""

    ok: np.ndarray  # True where the output is accepted
    compared: np.ndarray  # False where the value is too small to be compared
    message: str = ""  # failure of the data as a whole (e.g. the norm of the error)


def _significant(ref, out, noise_floor):
    """True where a value is worth comparing; NaN references are always compared (and fail)."""
    ref_abs, out_abs = np.abs(ref), np.abs(out)
    largest = np.max(ref_abs[np.isfinite(ref_abs)], initial=0.0)
    threshold = max(largest * SIGNIFICANCE_THRESHOLD, noise_floor)
    return (ref_abs >= threshold) | (out_abs >= threshold) | ~np.isfinite(ref_abs)


def relative(out, ref, tolerance, noise_floor=0.0, resolution=0.0):
    """|out - ref| <= tolerance * |ref| for every significant value."""
    compared = _significant(ref, out, noise_floor)
    ok = np.abs(out - ref) <= tolerance * np.abs(ref) + resolution
    return Outcome(ok | ~compared, compared)


def exact(out, ref, tolerance=None, noise_floor=0.0, resolution=0.0):
    """Same integer."""
    if np.any(np.abs(ref - np.rint(ref)) > INTEGER_ROUNDING):
        raise ValueError("algorithm 'exact' needs integer reference values")
    ok = np.abs(out - ref) <= INTEGER_ROUNDING
    return Outcome(ok, np.ones(ref.shape, dtype=bool))


def absolute(out, ref, tolerance, noise_floor=0.0, resolution=0.0):
    """|out - ref| <= tolerance, in the units of the file."""
    return Outcome(np.abs(out - ref) <= tolerance + resolution, np.ones(ref.shape, dtype=bool))


def zero(out, ref, tolerance, noise_floor=0.0, resolution=0.0):
    """|out| <= tolerance: a quantity that must vanish. Its reference must vanish as well."""
    if np.any(np.abs(ref) > tolerance):
        raise ValueError(f"algorithm 'zero' needs reference values below the tolerance {tolerance}")
    return Outcome(np.abs(out) <= tolerance, np.ones(ref.shape, dtype=bool))


def signal(out, ref, tolerance, noise_floor=0.0, resolution=0.0):
    """Curves of one vector quantity, arrays of shape (rows, components).

    Both the norm of the error over the whole curve and the largest error must stay within
    tolerance, relative to the norm and to the largest length of the reference vector. A component
    that vanishes by symmetry is therefore measured on the scale of the vector.
    """
    diff = np.abs(out - ref)
    length = np.sqrt(np.sum(ref**2, axis=1))
    ok = diff <= tolerance * np.max(length, initial=0.0)
    norm, error = np.sqrt(np.sum(ref**2)), np.sqrt(np.sum(diff**2))
    message = ""
    if not error <= tolerance * norm:
        message = f"norm of the error {error:.6g} is larger than {tolerance} of the reference norm {norm:.6g}"
    return Outcome(ok, np.ones(ref.shape, dtype=bool), message)


ALGORITHMS = {
    "relative": relative,
    "exact": exact,
    "absolute": absolute,
    "complex": relative,  # same criterion, on complex numbers
    "signal": signal,
    "magnitude": relative,  # same criterion, on the moduli of complex numbers
    "zero": zero,
}
OWN_UNITS = {"absolute", "zero"}  # tolerance in the units of the file: never the global one
CASCADES = {"group_sum"}


@dataclass(frozen=True)
class Proportional:
    """Error of ``columns`` accepted on top of the tolerance: factor * |to|, from the reference.

    ``to`` is one column, or two columns whose difference is taken.
    """

    columns: tuple
    to: tuple
    factor: float

    def error(self, table):
        values = [np.asarray(table[key], dtype=np.float64) for key in self.to]
        return self.factor * np.abs(values[0] - values[1] if len(values) == 2 else values[0])


@dataclass(frozen=True)
class CheckSpec:
    """How one reference file is checked (keys of a tests.toml reference table)."""

    algorithm: str = DEFAULT_ALGORITHM
    tolerance: object = None  # number, or {algorithm: number}
    columns: dict = field(default_factory=dict)  # {algorithm: columns}
    noise_floor: float = 0.0
    offset: dict = field(default_factory=dict)  # {column: value subtracted before the comparison}
    cascade: dict = field(default_factory=dict)  # {name: options}
    skip_columns: frozenset = frozenset()
    sort_by: tuple = ()  # rows are a set: order them by these columns first
    proportional: tuple = ()  # Proportional: parts of the tolerance of ``absolute``

    def tolerance_for(self, algorithm):
        if isinstance(self.tolerance, dict):
            value = self.tolerance.get(algorithm)
        else:
            value = self.tolerance
        if value is None and algorithm != "exact":
            raise ValueError(f"algorithm '{algorithm}' needs a tolerance")
        return value



def _known(names, known, label):
    unknown = sorted(set(names) - set(known))
    if unknown:
        raise ValueError(f"unknown {label} '{unknown[0]}'; known: {', '.join(sorted(known))}")


def _column_key(key):
    return int(key) if isinstance(key, str) and key.isdigit() else key


def _parse_proportional(entries):
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError("proportional must be a list of tables: [{ columns = [...], to = column, factor = number }]")
    parsed, seen = [], set()
    for entry in entries:
        _known(entry, {"columns", "to", "factor"}, "option of proportional")
        if set(entry) != {"columns", "to", "factor"} or not entry["columns"]:
            raise ValueError("proportional needs 'columns', 'to' and 'factor'")
        to = tuple(entry["to"]) if isinstance(entry["to"], list) else (entry["to"],)
        if len(to) not in (1, 2):
            raise ValueError("proportional: 'to' is one column, or two columns whose difference is taken")
        if not entry["factor"] > 0:
            raise ValueError("proportional: 'factor' must be positive")
        repeated = seen & set(entry["columns"])
        if repeated:
            raise ValueError(f"proportional: column {min(map(str, repeated))} is listed twice")
        seen |= set(entry["columns"])
        parsed.append(Proportional(tuple(entry["columns"]), to, float(entry["factor"])))
    return tuple(parsed)


def parse_check_spec(reference, default_tolerance=None):
    """Build a CheckSpec from a tests.toml reference table; every mistake raises ValueError.

    ``default_tolerance`` is the global relative tolerance. It is not used for ``absolute`` and
    ``zero``, whose tolerance has the units of the file and must be explicit.
    """
    algorithm = reference.get("algorithm", DEFAULT_ALGORITHM)
    columns = reference.get("columns", {})
    if not isinstance(columns, dict):
        raise ValueError("columns must be a table: { algorithm = [columns] }")
    _known([algorithm, *columns], ALGORITHMS, "algorithm")

    tolerance = reference.get("tolerance", reference.get("tollerance"))
    if isinstance(tolerance, dict):
        _known(tolerance, ALGORITHMS, "algorithm in tolerance")
        given = dict(tolerance)
    elif tolerance is not None:
        given = {name: tolerance for name in ALGORITHMS}
    else:
        given = {}
    if default_tolerance is not None:
        for name in set(ALGORITHMS) - OWN_UNITS - {"exact"}:
            given.setdefault(name, float(default_tolerance))
    for name in sorted(OWN_UNITS & {algorithm, *columns}):
        if name not in given:
            raise ValueError(f"algorithm '{name}' needs an explicit tolerance, in the units of the file")

    cascade = reference.get("cascade", {})
    if not isinstance(cascade, dict):
        raise ValueError("cascade must be a table: { name = { options } }")
    _known(cascade, CASCADES, "cascade")
    for name, options in cascade.items():
        _known(options, {"by", "within"}, f"option of cascade {name}")
        if not options.get("by"):
            raise ValueError(f"cascade '{name}' needs the key columns in 'by'")

    return CheckSpec(
        algorithm=algorithm,
        tolerance={name: float(value) for name, value in given.items()},
        columns=dict(columns),
        noise_floor=float(reference.get("noise_floor", 0.0)),
        offset={_column_key(key): float(value) for key, value in reference.get("offset", {}).items()},
        cascade=dict(cascade),
        skip_columns=frozenset(int(column) for column in reference.get("skip_columns", [])),
        sort_by=tuple(reference.get("sort_by", [])),
        proportional=_parse_proportional(reference.get("proportional", [])),
    )


@dataclass(frozen=True)
class Check:
    """One application of an algorithm: ``keys`` are the columns it works on."""

    algorithm: str
    keys: tuple
    axis: bool = False


def _groups(algorithm, columns, interleaved):
    """Split the columns given to an algorithm into the sets it works on."""
    columns = list(columns)
    nested = [isinstance(item, (list, tuple)) for item in columns]
    if any(nested) and not all(nested):
        raise ValueError(f"algorithm '{algorithm}': mix of columns and groups of columns: {columns}")
    if algorithm in PAIR_ALGORITHMS and not interleaved:
        if not any(nested):
            if len(columns) % 2:
                raise ValueError(f"algorithm '{algorithm}' needs pairs of columns, got {columns}")
            columns = [columns[i:i + 2] for i in range(0, len(columns), 2)]
        if any(len(pair) != 2 for pair in columns):
            raise ValueError(f"algorithm '{algorithm}' needs pairs of columns, got {columns}")
        return [tuple(pair) for pair in columns]
    if algorithm == "signal":
        return [tuple(group) for group in columns] if any(nested) else ([tuple(columns)] if columns else [])
    if any(nested):
        raise ValueError(f"algorithm '{algorithm}' works on single columns, got {columns}")
    return [(column,) for column in columns]


def plan_checks(spec, keys, text):
    """Assign every column of a file to one check.

    ``text`` is False for databases, where a variable holds both parts of a complex number, one
    after the other.
    """
    keys = list(keys)
    checks, used, single = [], set(), set()
    for algorithm, columns in spec.columns.items():
        groups = _groups(algorithm, columns, interleaved=not text)
        listed = {key for group in groups for key in group}
        missing = sorted(map(str, listed - set(keys)))
        if missing:
            raise ValueError(f"column {missing[0]} of algorithm '{algorithm}' does not exist; available: {keys}")
        flat = [key for group in groups for key in group]
        # a part of a complex number may also be checked by itself, or belong to two numbers
        paired = text and algorithm in PAIR_ALGORITHMS
        repeated = set() if paired else (listed & single) | {key for key in flat if flat.count(key) > 1}
        if repeated:
            raise ValueError(f"column {sorted(map(str, repeated))[0]} is assigned twice")
        if listed & spec.skip_columns:
            raise ValueError(f"column {min(listed & spec.skip_columns)} is both skipped and assigned")
        used |= listed
        single |= set() if paired else listed
        checks.extend(Check(algorithm, group) for group in groups)

    options = [*spec.offset, *spec.sort_by, *(c for o in spec.cascade.values() for c in o["by"])]
    for column in [*options, *(c for part in spec.proportional for c in (*part.columns, *part.to))]:
        if column not in keys:
            raise ValueError(f"column {column} does not exist; available: {keys}")

    rest = [key for key in keys if key not in used and key not in spec.skip_columns]
    if text and 1 in rest and len(keys) > 1 and spec.algorithm in CURVE_ALGORITHMS:
        checks.insert(0, Check("absolute", (1,), axis=True))
        rest.remove(1)
    checks.extend(Check(spec.algorithm, group) for group in _groups(spec.algorithm, rest, interleaved=not text))
    absolute_keys = {key for check in checks if check.algorithm == "absolute" and not check.axis for key in check.keys}
    for part in spec.proportional:
        for column in part.columns:
            if column not in absolute_keys:
                raise ValueError(f"proportional: column {column} is not checked with algorithm 'absolute'")
    return checks


def _row_order(table, keys):
    return np.lexsort([np.rint(table[key]) for key in reversed(keys)])


def sort_rows(table, keys):
    """Order the rows of a table by the integer columns ``keys``, the first one varying slowest."""
    order = _row_order(table, keys)
    return {key: np.asarray(values)[order] for key, values in table.items()}


def _as_complex(columns, algorithm):
    if len(columns) == 2:
        first, second = columns
    else:  # database variable: consecutive parts
        values = columns[0]
        if values.shape[0] % 2:
            raise ValueError(f"algorithm '{algorithm}' needs an even number of values, got {values.shape[0]}")
        first, second = values[0::2], values[1::2]
    return first + 1j * second


def prepare(check, table, offset):
    """Return the array an algorithm works on."""
    columns = [np.asarray(table[key], dtype=np.float64) - offset.get(key, 0.0) for key in check.keys]
    if check.algorithm in PAIR_ALGORITHMS:
        values = _as_complex(columns, check.algorithm)
        return np.abs(values) if check.algorithm == "magnitude" else values
    if check.algorithm == "signal":
        return np.stack(columns, axis=1)
    return columns[0]


@dataclass(frozen=True)
class CheckOutcome:
    check: Check
    tolerance: object
    out: np.ndarray
    ref: np.ndarray
    outcome: Outcome
    accepted: np.ndarray  # failed values accepted by the cascade
    cascade: str = ""
    extra: np.ndarray | None = None  # accepted error on top of the tolerance, value by value
    extra_label: str = ""

    @property
    def tolerance_label(self):
        return f"{self.tolerance}{self.extra_label}"

    @property
    def failed(self):
        return ~self.outcome.ok & ~self.accepted

    @property
    def passed(self):
        return not np.any(self.failed) and not self.outcome.message


def _row_groups(table, keys, integer_keys, width):
    """Label the rows: same group when integer keys are equal and the other keys are chained within width."""
    rows = len(next(iter(table.values())))
    labels = np.zeros(rows, dtype=int)
    for key in keys:
        values = np.asarray(table[key], dtype=np.float64)
        limit = INTEGER_ROUNDING if key in integer_keys else width
        split = np.zeros(rows, dtype=int)
        next_label = 0
        for label in np.unique(labels):
            members = np.flatnonzero(labels == label)
            members = members[np.argsort(values[members], kind="stable")]
            steps = np.diff(values[members]) > limit
            split[members] = next_label + np.concatenate(([0], np.cumsum(steps)))
            next_label = split[members].max() + 1
        labels = split
    return labels


def _group_sum(outcome, labels):
    """Accept the failed values whose group has the reference sum.

    The error of the sum must satisfy the criterion of a single value (it is measured on the mean of
    the reference group), so an error on one value is not diluted by the size of the group.
    """
    accepted = np.zeros(outcome.ref.shape, dtype=bool)
    if outcome.check.algorithm not in {"relative", "absolute", "complex"} or outcome.check.axis:
        return accepted
    function = ALGORITHMS[outcome.check.algorithm]
    for label in np.unique(labels[~outcome.outcome.ok]):
        members = labels == label
        if np.count_nonzero(members) < 2:
            continue
        reference = np.atleast_1d(outcome.ref[members].mean())
        error = (outcome.out[members] - outcome.ref[members]).sum()
        tolerance = outcome.tolerance
        if outcome.extra is not None:  # the strictest member, for the same reason
            tolerance = tolerance + outcome.extra[members].min()
        if function(reference + error, reference, tolerance).ok.all():
            accepted |= members & ~outcome.outcome.ok
    return accepted


def run_checks(out_table, ref_table, spec, text=True, resolution=None):
    """Apply a CheckSpec to an output table and return one CheckOutcome per check.

    ``resolution`` holds, for each column, the rounding error of the printed reference values. The
    value-by-value algorithms add it to the accepted error: the reference cannot show a smaller
    difference. It matters for small tolerances and after an ``offset`` (1.005 - 1).
    """
    results = []
    checks = plan_checks(spec, ref_table, text)
    if spec.sort_by:
        if resolution:
            order = _row_order(ref_table, spec.sort_by)
            resolution = {key: values[order] for key, values in resolution.items()}
        out_table, ref_table = (sort_rows(table, spec.sort_by) for table in (out_table, ref_table))
    for check in checks:
        out, ref = (prepare(check, table, spec.offset) for table in (out_table, ref_table))
        if out.shape != ref.shape:
            raise ValueError(f"different shapes: reference has {ref.shape}, output has {out.shape}")
        if check.axis:
            tolerance = AXIS_TOLERANCE * float(np.max(np.abs(ref), initial=0.0))
        else:
            tolerance = spec.tolerance_for(check.algorithm)
        rounding = 0.0
        if resolution:  # of a complex number: both parts are rounded
            rounding = np.sqrt(sum(resolution[key] ** 2 for key in check.keys))
        extra, extra_label = None, ""
        for part in spec.proportional:
            if check.keys[0] in part.columns:
                extra = part.error(ref_table)
                if extra.shape != ref.shape:
                    raise ValueError(f"proportional: {part.to} has {extra.shape[0]} value(s), "
                                     f"{check.keys[0]} has {ref.shape[0]}")
                extra_label = f" + {part.factor} * |{' - '.join(map(str, part.to))}|"
        outcome = ALGORITHMS[check.algorithm](
            out, ref, tolerance if extra is None else tolerance + extra,
            noise_floor=spec.noise_floor, resolution=rounding,
        )
        accepted = np.zeros(outcome.ok.shape, dtype=bool)
        results.append(CheckOutcome(check, tolerance, out, ref, outcome, accepted,
                                    extra=extra, extra_label=extra_label))

    options = spec.cascade.get("group_sum")
    if options and text and not all(result.passed for result in results):
        keys = options["by"]
        key_checks = [result for result in results if set(result.check.keys) & set(keys)]
        checked = {key for result in key_checks for key in result.check.keys}
        # the groups are meaningful only when the keys themselves agree with the reference
        if set(keys) <= checked and all(result.passed for result in key_checks):
            integers = {key for result in key_checks if result.check.algorithm == "exact" for key in result.check.keys}
            labels = _row_groups(ref_table, keys, integers, options.get("within", GROUP_WIDTH))
            results = [
                replace(r, accepted=_group_sum(r, labels), cascade="group_sum")
                for r in results
            ]
    return results
