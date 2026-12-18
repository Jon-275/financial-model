"""Hold the devloop task file's acceptance commands to test modules that exist.

A task's acceptance command names `unittest` modules. A module that is not in
`tests/` yet is allowed only when it is listed below as the planned deliverable
of a later unit, under the tasks that will build it.
"""

from __future__ import annotations

import json
import shlex
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / ".devloop" / "tasks.json"

# Modules a later unit's design names as its own new test module, by the
# tasks whose acceptance may name them before they exist.
PLANNED: dict[str, frozenset[str]] = {
    "test_risk_seeded_cases": frozenset({"cp2-h3-2"}),
    "test_risk_conversion_grid": frozenset({"cp2-p6"}),
    "test_nightly_parity_workflow": frozenset({"ops-nightly-parity"}),
    "test_excel_digits_record": frozenset({"measure-excel-17-digit"}),
    "test_engine_quote_parity": frozenset({"cp3-k4"}),
    "test_engine_funding_parity": frozenset({"cp3-k5"}),
    "test_engine_base_plan_parity": frozenset({"cp3-k6"}),
    "test_engine_market_parity": frozenset({"cp3-k7"}),
    "test_engine_conversion_parity": frozenset({"cp3-k8"}),
    "test_engine_cutover": frozenset({"cp3-k9"}),
    "test_cp4_gate": frozenset({"cp4-l0", "cp4-l1a1", "cp4-l1a2", "cp4-l1b", "cp4-l2a", "cp4-l2b"}),
    "test_ordered_inputs": frozenset({"cp4-l1a1", "cp4-l1a2", "cp4-l1b"}),
    "test_new_inputs_inactive": frozenset({"cp4-l1a2", "cp4-l1b"}),
    "test_new_fields_inactive": frozenset({"cp4-l2a", "cp4-l2b"}),
    "test_social_security": frozenset({"cp5-h1-1", "cp5-h1-2", "cp5-h1-3", "cp5-h1-4", "cp5-h1-5"}),
    "test_risk_senior_deduction": frozenset({"cp5-m1"}),
    "test_m1_end_state": frozenset({"cp5-m1"}),
    "test_combined_households": frozenset({"cp5-m1"}),
    "test_docs_worked_year": frozenset({"cp6-d1"}),
    "test_docs_figures": frozenset({"cp6-d1", "cp6-u4", "cp6-gate"}),
    "test_cp6_scope": frozenset(
        {"cp6-d1", "cp6-d2", "cp6-u1", "cp6-u2", "cp6-u3", "cp6-u4", "cp6-d2b", "cp6-gate"}
    ),
    "test_vba_declarations": frozenset({"cp6-d2", "cp6-d2b"}),
    "test_engine_step_names": frozenset({"cp6-d2", "cp6-d2b"}),
    "test_plan_inputs_layout": frozenset({"cp6-u1"}),
    "test_summary_assumptions": frozenset({"cp6-u2"}),
    "test_sheet_layers": frozenset({"cp6-u3"}),
}


def acceptance_modules(command: str) -> list[str]:
    """Return the module names that follow `-m unittest` in an acceptance command."""
    words = shlex.split(command)
    for index in range(len(words) - 1):
        if words[index] == "-m" and words[index + 1] == "unittest":
            return [word for word in words[index + 2 :] if not word.startswith("-")]
    raise ValueError(f"no `-m unittest` in {command!r}")


def module_exists(name: str) -> bool:
    """Say whether `name` is a test module in `tests/`, so a tools module cannot pass as one."""
    return (ROOT / "tests" / f"{name}.py").is_file()


class AcceptanceModuleTests(unittest.TestCase):
    """Each acceptance module exists or is a later unit's planned module."""

    def test_every_named_module_exists_or_is_planned(self) -> None:
        """Name every acceptance module that is neither in the tree nor planned for its task."""
        tasks = json.loads(TASKS.read_text(encoding="utf-8"))["tasks"]
        unknown: list[str] = []
        for task in tasks:
            for name in acceptance_modules(task["acceptance"]):
                if module_exists(name):
                    continue
                if task["id"] not in PLANNED.get(name, frozenset()):
                    unknown.append(f"{task['id']}: {name}")
        self.assertEqual(unknown, [], "acceptance names a module that is neither built nor planned")

    def test_the_parser_reads_the_modules(self) -> None:
        """Read the modules after `-m unittest` and skip options such as `-v`."""
        command = "PYTHONPATH=tools:tests python -m unittest test_a -v test_b"
        self.assertEqual(acceptance_modules(command), ["test_a", "test_b"])

    def test_a_tools_module_is_not_a_test_module(self) -> None:
        """Count only `tests/` modules, so a tools module such as `engine_fields` cannot pass."""
        self.assertTrue((ROOT / "tools" / "engine_fields.py").is_file())
        self.assertFalse(module_exists("engine_fields"))
        self.assertTrue(module_exists("test_devloop_tasks"))


if __name__ == "__main__":
    unittest.main()
