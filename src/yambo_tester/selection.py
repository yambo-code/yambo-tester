# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.

import tomllib
from pathlib import Path

from .versioning import resolve_workflow_metadata, workflow_supports_version

SLOT_EXCEEDED_RETURNCODE = -9994  # parallel mode: step needs more cores than its workflow slot
STEP_SKIP_RETURNCODE = -9995
DEPENDENCY_FAILED_RETURNCODE = -9996
UNSUPPORTED_VERSION_RETURNCODE = -9997
RUNLEVEL_FILTER_RETURNCODE = -9998
MISSING_EXECUTABLE_RETURNCODE = -9999
UNSUPPORTED_VERSION_REASON = "unsupported-yambo-version"
RUNLEVEL_FILTER_REASON = "runlevel-filter"
MISSING_EXECUTABLE_REASON = "missing-executable"
DEPENDENCY_FAILED_REASON = "required-workflow-failed"
STEP_SKIP_REASON = "step-skip"
SLOT_EXCEEDED_REASON = "parallel-slot-exceeded"


def step_skip_message(step_name, step, skipped):
    """
    Return why a step is skipped by tests.toml, or an empty string when it runs.

    ``skip`` holds the reason as a non-empty string (usually for one Yambo version:
    set it in the base step and clear it with ``skip = ""`` in a version overlay).
    A step that depends on a skipped step is skipped too. ``skipped`` maps the
    already skipped step names to their messages.
    """
    reason = step.get("skip", "")
    if reason:
        return str(reason)
    for dependency in step_dependencies(step_name, step):
        if dependency in skipped:
            return f"depends on skipped step {dependency}"
    return ""


def normalize_runlevels(runlevels):
    """
    Return a normalized set of requested runlevels.

    Accepts values from both config files and argparse: strings, repeated option
    lists, comma-separated strings, or empty values.
    """
    if not runlevels:
        return set()
    if isinstance(runlevels, str):
        values = [runlevels]
    else:
        values = runlevels

    normalized = set()
    for value in values:
        if not value:
            continue
        for item in str(value).split(","):
            item = item.strip().lower()
            if item:
                normalized.add(item)
    return normalized


def step_dependencies(step_name, step):
    dependencies = step.get("dependencies", [])
    if isinstance(dependencies, str):
        return [dependencies]
    if not isinstance(dependencies, list):
        raise TypeError(f"{step_name}: dependencies must be a list of step names.")
    return dependencies


def validate_dependencies(steps):
    step_names = set(steps)
    for name, step in steps.items():
        for dependency in step_dependencies(name, step):
            if dependency not in step_names:
                raise ValueError(f"{name}: unknown dependency '{dependency}'.")


def selected_step_names(steps, runlevels):
    """
    Return the workflow step names selected by runlevel plus dependencies.

    If no runlevel is requested, every step is selected after dependency
    validation. Runlevel matching is case-insensitive.
    """
    selected_runlevels = normalize_runlevels(runlevels)
    validate_dependencies(steps)
    if not selected_runlevels:
        return set(steps)

    selected = {
        name for name, step in steps.items()
        if str(step.get("runlevel", "")).strip().lower() in selected_runlevels
    }
    stack = list(selected)
    while stack:
        name = stack.pop()
        for dependency in step_dependencies(name, steps[name]):
            if dependency not in selected:
                selected.add(dependency)
                stack.append(dependency)
    return selected


def expand_workflow_requirements(tests, requires_of):
    """
    Return the selected workflows in run order, with required workflows first.

    ``tests`` maps a system name to its list of workflow types, as in the
    ``[tests]`` table. ``requires_of(name, type)`` returns the workflow type the
    workflow requires (its ``requires`` metadata) or ``None``. A required
    workflow belongs to the same system; it is added when not selected and is
    placed before every workflow that needs it. Duplicates are removed.

    :return: list of ``(name, type)`` pairs in run order.
    """
    ordered, done, visiting = [], set(), set()

    def visit(name, workflow_type, chain):
        key = (name, workflow_type)
        if key in done:
            return
        if key in visiting:
            cycle = " -> ".join(f"{n}/{t}" for n, t in chain + [key])
            raise ValueError(f"Workflow requirement cycle: {cycle}.")
        visiting.add(key)
        required = requires_of(name, workflow_type)
        if required:
            if not isinstance(required, str):
                raise TypeError(f"{name}/{workflow_type}: requires must be a workflow type string.")
            visit(name, required, chain + [key])
        visiting.discard(key)
        done.add(key)
        ordered.append(key)

    for name, workflow_types in tests.items():
        for workflow_type in workflow_types:
            visit(name, workflow_type, [])
    return ordered


# Test sets (`set` key in tests.toml), from the smallest. They are cumulative: --medium runs
# the small and the medium workflows, --large every stable one. A workflow without `set` is not
# stable and runs only when listed in [tests].
TEST_SETS = ("small", "medium", "large")


def workflow_sets(tests_dir, yambo_version=None):
    """
    Return ``{(system, type): set}`` for the workflows of ``tests_dir`` with a ``set`` key.

    With ``yambo_version`` the ``set`` is read after the version overlay and the workflows
    that do not support that version are left out; without it every workflow is kept.
    """
    found = {}
    for path in sorted(Path(str(tests_dir)).glob("*/*/tests.toml")):
        with open(path, "rb") as f:
            workflow_config = tomllib.load(f)
        if yambo_version is None:
            test_set = workflow_config.get("set")
        else:
            if not workflow_supports_version(workflow_config, yambo_version):
                continue
            test_set = resolve_workflow_metadata(workflow_config, yambo_version).get("set")
        if not test_set:
            continue
        if test_set not in TEST_SETS:
            raise ValueError(f"{path}: unknown set {test_set!r} (expected one of {', '.join(TEST_SETS)}).")
        found[(path.parent.parent.name, path.parent.name)] = test_set
    return found


def workflow_set_tests(tests_dir, test_set, yambo_version=None):
    """
    Return a ``[tests]``-like table ``{system: [types]}`` of the workflows in ``test_set``
    and in the smaller sets, sorted by system and type. Required workflows (``requires``)
    are not listed: they are added at run time.
    """
    if test_set not in TEST_SETS:
        raise ValueError(f"Unknown test set {test_set!r} (expected one of {', '.join(TEST_SETS)}).")
    levels = TEST_SETS[:TEST_SETS.index(test_set) + 1]
    tests = {}
    for (system, workflow_type), level in workflow_sets(tests_dir, yambo_version).items():
        if level in levels:
            tests.setdefault(system, []).append(workflow_type)
    return {system: sorted(types) for system, types in sorted(tests.items())}
