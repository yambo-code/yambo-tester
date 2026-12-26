# Riccardo Reho
import re
import tomllib
from pathlib import Path

from yambo_tester.template_expansion import expand_workflow_templates, workflow_uses_templates
from yambo_tester.check_algorithms import parse_check_spec, plan_checks, prepare
from yambo_tester.config import load_config
from yambo_tester.reference_compare import (
    is_database_reference,
    is_text_output_reference,
    load_text_output_data,
    resolve_reference_path,
    text_table,
    split_variable,
)
from yambo_tester.selection import TEST_SETS, workflow_set_tests
from yambo_tester.versioning import WORKFLOW_METADATA_KEYS


DFT_URL = "https://media.yambo-code.eu/robots/databases/y6"
TESTS_URL = "https://media.yambo-code.eu/robots/databases/tests"
RELEASE_URL_PREFIX = "https://github.com/yambo-code/yambo-tester-databases/releases/download/db-"


def is_dft_source(url):
    """Yambo 6 database repository or a release of the yambo-tester-databases GitHub repository."""
    return url == DFT_URL or url.startswith(RELEASE_URL_PREFIX)


def workflow_files():
    return sorted(Path("src/yambo_tester/tests").glob("*/*/tests.toml"))


def load_workflow_file(path):
    with path.open("rb") as f:
        config = tomllib.load(f)
    if workflow_uses_templates(config):
        return expand_workflow_templates(config, workflow_file=path)
    return config


def is_dft_workflow(path):
    """DFT workflows: <system>/DFT, or <system>/DFT-<workflow> for a DFT used by one workflow."""
    return path.parent.name == "DFT" or path.parent.name.startswith("DFT-")


# A newly imported system starts with Yambo 5 only and gains Yambo 6 once its Y6 references exist
# (ADDING_TESTS.md, "Order Of Work And Reference Policy").
IMPORT_SUPPORT = (["5"], ["5", "6"])


def test_imported_workflows_declare_version_support_and_tarball_url():
    assert workflow_files()
    for path in workflow_files():
        config = load_workflow_file(path)

        if "requires" in config:  # starts from the SAVE of a sibling workflow: no tarball of its own
            assert "tarball_url" not in config and "sha256" not in config, path
            assert config["yambo_versions"]["supported"] in IMPORT_SUPPORT, path
            continue

        # DFT workflows and workflows written for Yambo 6 (e.g. Si_bulk/GW, hBN_2D/GW) run on both
        # majors from the Yambo 6 repository or a databases release; legacy imported workflows are
        # Yambo 5 only.
        if is_dft_workflow(path) or is_dft_source(config["tarball_url"]):
            assert config["yambo_versions"]["supported"] in IMPORT_SUPPORT, path
            assert is_dft_source(config["tarball_url"]), path
            if is_dft_workflow(path):  # every DFT tarball is a databases release asset
                assert config["tarball_url"].startswith(RELEASE_URL_PREFIX), path
        else:
            assert config["yambo_versions"]["supported"] == ["5"], path
            assert config["tarball_url"] == TESTS_URL, path


def test_required_workflows_exist_and_have_no_requirement_themselves():
    for path in workflow_files():
        config = load_workflow_file(path)
        if "requires" not in config:
            continue
        required = path.parent.parent / config["requires"] / "tests.toml"
        assert required.exists(), path
        assert "requires" not in load_workflow_file(required), path


def test_packaged_default_config_is_the_small_set():
    with Path("src/yambo_tester/data/config.toml").open("rb") as f:
        config = tomllib.load(f)

    assert config["tests"] == workflow_set_tests(Path("src/yambo_tester/tests"), "small")


def test_internal_default_tests_are_the_small_set(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text("[parameters]\n")  # local config without [tests]
    monkeypatch.chdir(tmp_path)

    config = load_config()

    tests_dir = Path(__file__).resolve().parent.parent / "src/yambo_tester/tests"
    assert config["tests"] == workflow_set_tests(tests_dir, "small")


def test_workflow_sets_are_known_and_not_on_required_workflows():
    required = set()
    for path in workflow_files():
        with path.open("rb") as f:
            config = tomllib.load(f)
        if "requires" in config:
            required.add(path.parent.parent / config["requires"])
    for path in workflow_files():
        with path.open("rb") as f:
            config = tomllib.load(f)
        if "set" in config:
            assert config["set"] in TEST_SETS, path
            # a required workflow runs with its dependents: its own set would be redundant
            assert path.parent not in required, path


def test_imported_reference_keys_are_explicit_relative_paths():
    for path in workflow_files():
        config = load_workflow_file(path)

        for step_name, step in config.items():
            if step_name in WORKFLOW_METADATA_KEYS:
                continue
            references = [step.get("reference", {})]
            references.extend(
                overlay.get("reference", {})
                for overlay in step.get("versions", {}).values()
            )
            for reference in references:
                for key in reference:
                    assert key == "STDOUT" or key.startswith("REFERENCE/"), (path, step_name, key)


def test_imported_fixture_inputs_and_references_are_versioned_by_support():
    for path in workflow_files():
        config = load_workflow_file(path)
        supported = set(config["yambo_versions"]["supported"])
        workflow = path.parent

        if (workflow / "INPUTS").exists():
            assert (workflow / "INPUTS" / "Y5").is_dir(), path
            assert not any(p.is_file() for p in (workflow / "INPUTS").iterdir()), path
            if "6" in supported:
                assert (workflow / "INPUTS" / "Y6").is_dir(), path
            else:
                assert not (workflow / "INPUTS" / "Y6").exists(), path

        if (workflow / "REFERENCE").exists():
            assert (workflow / "REFERENCE" / "Y5").is_dir(), path
            assert not any(p.is_file() for p in (workflow / "REFERENCE").iterdir()), path
            if "6" in supported:
                assert (workflow / "REFERENCE" / "Y6").is_dir(), path
            else:
                assert not (workflow / "REFERENCE" / "Y6").exists(), path


def test_dft_workflows_use_yambo6_tarballs_and_yambo5_step_overlays():
    for path in workflow_files():
        if not is_dft_workflow(path):
            continue
        config = load_workflow_file(path)

        assert is_dft_source(config.get("versions", {}).get("5", {}).get("tarball_url", DFT_URL)), path
        for step_name, step in config.items():
            if step_name in WORKFLOW_METADATA_KEYS:
                continue
            if "reference" in step:
                assert all(key == "STDOUT" or key.startswith("REFERENCE/Y6/") for key in step["reference"]), (path, step_name)
            if "reference" in step.get("versions", {}).get("5", {}):
                assert all(
                    key == "STDOUT" or key.startswith("REFERENCE/Y5/")
                    for key in step["versions"]["5"]["reference"]
                ), (path, step_name)


def test_step_child_tables_are_grouped_with_their_step():
    table_re = re.compile(r"^\[([^\]]+)\]$", re.MULTILINE)
    metadata_tables = {"yambo_versions", "versions"}

    for path in workflow_files():
        text = path.read_text()
        headers = [(match.group(1), match.start()) for match in table_re.finditer(text)]
        config = load_workflow_file(path)
        step_names = [name for name in config if name not in WORKFLOW_METADATA_KEYS]

        step_header_positions = {name: pos for name, pos in headers if name in step_names}
        assert set(step_header_positions) == set(step_names), path

        for index, step_name in enumerate(step_names):
            start = step_header_positions[step_name]
            next_positions = [
                step_header_positions[name]
                for name in step_names[index + 1:]
                if step_header_positions[name] > start
            ]
            end = min(next_positions) if next_positions else len(text)

            for header, pos in headers:
                if header in metadata_tables or header.startswith("versions."):
                    continue
                if header.startswith(f"{step_name}."):
                    assert start < pos < end, (path, step_name, header)


def numeric_references():
    """Yield (workflow directory, key, table) for every text and database reference of the package."""
    files = workflow_files() + sorted(Path("src/yambo_tester/benchmarks").glob("*/*/tests.toml"))
    for path in files:
        config = load_workflow_file(path)
        for step_name, step in config.items():
            if step_name in WORKFLOW_METADATA_KEYS:
                continue
            for table in [step, *step.get("versions", {}).values()]:
                for key, reference in table.get("reference", {}).items():
                    if is_text_output_reference(key) or is_database_reference(key):
                        yield path.parent, key, reference


def test_check_algorithms_of_every_reference_are_valid():
    for workflow, key, reference in numeric_references():
        path = resolve_reference_path(workflow, key)
        if not path.exists():  # benchmark references may be still to be produced
            continue
        label = f"{workflow}/{key}"
        options = reference if isinstance(reference, dict) else {}
        data = load_text_output_data(path)
        try:
            spec = parse_check_spec(options, 0.1)
            if is_database_reference(key):
                variables = options.get("variables", reference[1:] if isinstance(reference, list) else [])
                if any(split_variable(name)[1] is not None for name in variables):
                    # the rows of each slice are known only from the output: check the names
                    plan_checks(spec, dict.fromkeys(variables), text=False)
                    continue
                rows = data.shape[0] // len(variables)
                table = {name: data[i * rows:(i + 1) * rows, 0] for i, name in enumerate(variables)}
            else:
                table = text_table(data)
            for check in plan_checks(spec, table, is_text_output_reference(key)):
                prepare(check, table, spec.offset)
        except ValueError as exc:
            raise AssertionError(f"{label}: {exc}") from exc
