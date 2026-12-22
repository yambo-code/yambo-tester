# Copyright (c) 2026 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.

import argparse
from pathlib import Path

import netCDF4 as nc
import numpy as np

from yambo_tester.reference_compare import parse_variable_list, read_variable, split_variable


MAX_VALUES_PER_VARIABLE = 100


def positive_int(value):
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed



def parse_variables(values):
    return parse_variable_list(values)


def format_numeric_value(value):
    return str(value)


def dump_variables(input_file, variables, output_file, limit=MAX_VALUES_PER_VARIABLE):
    input_path = Path(input_file)
    output_path = Path(output_file)

    if not input_path.exists():
        raise FileNotFoundError(f"input NetCDF file does not exist: {input_path}")

    with nc.Dataset(input_path) as dataset:
        # read everything first: a mistake must not leave a partial reference
        selected = []
        for variable in variables:
            data = read_variable(dataset, variable, input_path).ravel()
            sliced = split_variable(variable)[1] is not None
            selected.append(data if sliced else data[:limit])  # a slice is always written in full

    with output_path.open("w", encoding="utf-8") as output:
        for data in selected:
            for value in data:
                output.write(f"{format_numeric_value(value)}\n")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="tester-dump",
        description="Dump selected NetCDF variables to a minimal numeric text reference.",
    )
    parser.add_argument(
        "-i",
        "--input",
        required=True,
        help="Input NetCDF file.",
    )
    parser.add_argument(
        "-v",
        "--variable",
        action="append",
        dest="variables",
        required=True,
        help="Variable to dump. Repeat the option for multiple variables; comma-separated names are also "
        "accepted. A slice in Python syntax selects part of it: NAME[0, :, ::10].",
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Output text reference file to create or overwrite.",
    )
    parser.add_argument(
        "--max-values",
        type=positive_int,
        default=MAX_VALUES_PER_VARIABLE,
        help="Maximum number of flattened values to dump per variable; slices are always complete. Default: 100.",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        variables = parse_variables(args.variables)
        dump_variables(args.input, variables, args.output, limit=args.max_values)
    except (FileNotFoundError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
