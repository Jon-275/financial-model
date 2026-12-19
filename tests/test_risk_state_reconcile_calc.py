"""Hold stage S3 to the design's reconcile criterion: no ``annual.reconcile`` result moves, in Calc.

Invariant (design CP2 PR 3, section 3 step 3): any change in ``annual.reconcile``'s result on
any population is counted and named. ``reconcile`` reads a calculated workbook's own rows, so
it runs only on a plan with a workbook: the audit cases. Stage S3 moves the base plan of three
of them (``MOVED``, the audit cases among the households S3 moved in
``tests/golden/precision_moves/MOVES.json``); every other audit case's base plan is the same at
S2 and S3 by hex, so its receipt cannot move. For each moved case the workbook is calculated
in LibreOffice Calc, the engine runs at S3 (the stage S3 funding search put back,
``funding_s3.undone``: since stage S4 the engine as it is walks whole dollars) and at S2 (the
plain state classes put back as well, ``state_plain.undone``), both through
``precision_moves.ENGINE``, which since unit OR-1 also puts back v1.7.0's Oregon amounts that
the release workbook holds; every field of the two ``reconcile`` receipts is compared:
the fields that differ are pinned in ``CHANGES`` and printed. Two receipts move, each only in
``max_difference`` and by less than 1e-11 dollars; no year, count or status moves. The engine values that S3 moves
on the workbook's plan are counted too, so the check cannot pass on a plan S3 does not touch.

Needs LibreOffice Calc (``soffice`` or ``SOFFICE_BIN``), about a minute a case; skipped, and
counted as skipped, without it.
"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, skipUnless

import audit_cases
import precision_moves as moves
from native_capture_acceptance import prepare_trial_copy
from risk_engine.annual import reconcile
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import load_state_runtime_scenario

# The audit cases whose base plan stage S3 moves.
MOVED = ('edge/oregon', 'other/oregon', 'control/smaller')
# The reconcile receipt fields S3 moves, per case, as (S2, S3). Only the largest difference from the workbook moves,
# by float dust far under the cent tolerance; every year still reconciles and no count moves. Both sides are
# stage engines (cent requests), so the run shown is the run held and the largest difference of the shown
# run from the workbook (kept in the receipt until unit K-5) is the same figure and moves with it.
DUST = {'edge/oregon': (4.547473508864641e-13, 7.275957614183426e-12),
        'other/oregon': (5.002220859751105e-12, 7.275957614183426e-12)}
CHANGES: dict[str, dict[str, tuple[Any, Any]]] = {
    **{case: {'max_difference': dust, 'shown_max_difference_from_workbook': dust} for case, dust in DUST.items()},
    'control/smaller': {},
}
# Audited engine values S3 moves on each case's own workbook plan (base returns), counted as S2 to S3 by hex.
ENGINE_MOVES = {'edge/oregon': 13, 'other/oregon': 13, 'control/smaller': 9}


def household(case: str) -> str:
    """Name the household an audit case is recorded as."""
    return 'audit-' + case.replace('/', '-')


def run(file: Path, side: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Run a calculated workbook's base plan at S3 or S2; return its reconcile receipt and its audited values by hex."""
    model = NativeAnnualModel(load_state_runtime_scenario(file))
    with moves.ENGINE[side]():  # since OR-1 each stage engine also has v1.7.0's Oregon amounts, as the workbook
        plan = model.run(model.baseline_returns, audit=True)
        receipt = reconcile(model, plan)
    # Both sides are stage engines with the cent search put back, so the run shown is the cent run itself.
    assert (receipt['known_walk_values_differing'], receipt['known_walk_years_differing'],
            receipt['request_rule_ended_year']) == (0, 0, None), (side, receipt)
    values = {f'{position}:{sheet}:{column}': value.hex()
              for position, year in enumerate(plan.years) for sheet, cells in year.audit.items()
              for column, value in cells.items() if isinstance(value, float)}
    return json.loads(json.dumps(receipt)), values


@skipUnless(audit_cases.SOFFICE, 'LibreOffice Calc is not installed: 2 tests, the reconcile receipts of 3 audit cases')
class ReconcileTests(TestCase):
    """S3 moves a reconcile receipt of a plan it moves only as ``CHANGES`` names."""

    def test_the_moved_audit_cases_are_the_households_s3_moved(self) -> None:
        """Every audit case among the households S3 moved is in ``MOVED``, and no other."""
        moved = set(moves.summary()['stages']['S3']['households']['moved_by_plan'])
        cases = {case['id'] for case in audit_cases.load()['cases']}
        self.assertEqual({case for case in cases if household(case) in moved}, set(MOVED))

    def test_s3_moves_the_reconcile_receipts_as_named(self) -> None:
        """Each moved case, calculated in Calc: the receipts at S2 and S3 differ only as ``CHANGES`` names."""
        cases = {case['id']: case for case in audit_cases.load()['cases']}
        changes: dict[str, dict[str, tuple[Any, Any]]] = {}
        engine_moves: dict[str, int] = {}
        with TemporaryDirectory(prefix='state-reconcile-') as temporary:
            work = Path(temporary)
            clean = work / 'clean.xlsx'
            prepare_trial_copy(audit_cases.WORKBOOK, clean)
            for case in MOVED:
                file = audit_cases.calculate(cases[case], clean, work)
                (before, old), (after, new) = run(file, 'S2'), run(file, 'S3')
                changes[case] = {name: (before.get(name), value) for name, value in after.items()
                                 if before.get(name) != value}
                engine_moves[case] = sum(old.get(place) != value for place, value in new.items())
                print(f'\nreconcile {case}: S3 receipt {after}; fields moved from S2 {changes[case]}; '
                      f'audited engine values moved {engine_moves[case]} of {len(new)}')
        self.assertEqual(changes, CHANGES)
        self.assertEqual(engine_moves, ENGINE_MOVES)
