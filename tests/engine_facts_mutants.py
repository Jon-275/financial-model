"""The seeded VBA mutants of the facts port, what each must end as, and the review run that checks it.

A mutant is one wrong port a reviewer could miss: one text of one engine module replaced by
another. ``SEEDED`` lists them all. Every pull request runs the ones in ``PINNED`` on the
households of ``HOUSEHOLDS`` (``test_engine_facts_export``); each must fail by the fields
named, in exactly the households named. The mutants of confirmed payroll in ``PAYROLL_PINNED``
are run the same way on the payroll households (``PAYROLL_HOUSEHOLDS``), and the ones in
``PAYROLL_STOPPING`` must stop the households named (``test_engine_payroll_facts``). The
review run takes every mutant:

    python tests/engine_facts_mutants.py OUT_DIR [--lock DIR] [LABEL ...]   # run, resuming OUT_DIR/results.jsonl
    python tests/engine_facts_mutants.py --check OUT_DIR                    # print the counts; exit 1 on a problem

What must hold, for every mutant (``problems``):

1. A mutant named in ``EQUIVALENT`` or ``GAPS`` passes the facts parity on every household
   of the whole fixture. An equivalent one cannot be caught by any fixture; a gap is a
   wrong port the fixture lets through, named with the input that would catch it.
2. A mutant named in ``REFUSED`` stops a household with a run-time error.
3. A mutant named in ``MISKEYED`` writes values under other keys: some expected values are
   missing, others are extra, and some differ.
4. Every other mutant fails by field: every expected value is compared, none is missing or
   extra, and at least one differs.

So a gap that a new household closes, and a mutant that starts to pass, each fail the
check by label until the lists say so. The run has two stages, and the second is run only
for a mutant the first lets through: the households of ``HOUSEHOLDS`` first (a mutant caught
by some of the fixture is caught by all of it), then the whole fixture. ``REFUSAL_MUTANTS``
are the wrong ports of a refusal; ``test_vba_refuses_what_python_refuses_with_the_same_reason``
runs them. The same run is the test ``MutantReviewInLibreOffice`` with
``ENGINE_FACTS_ALL_MUTANTS=1``. All data is fictional.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import warnings
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from shutil import copyfile, copytree
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import engine_fixture as fixture
import engine_parity as parity
from parity_fields import FACT_FIELDS

if TYPE_CHECKING:
    from risk_engine.plan_inputs import PlanInputs

ALL_MUTANTS = 'ENGINE_FACTS_ALL_MUTANTS'
F, P, Y = 'EngineFacts', 'EnginePlan', 'EnginePolicy'


@dataclass(frozen=True)
class Mutant:
    """One seeded change: ``text`` occurs once in ``module`` and is replaced by ``replacement``."""

    label: str
    kind: str
    module: str
    text: str
    replacement: str

    def apply(self, sources: Mapping[str, str]) -> dict[str, str]:
        """The module sources with this change made; a text that does not occur exactly once is refused."""
        found = sources[self.module].count(self.text)
        if found != 1 or self.text == self.replacement:
            raise ValueError(f'{self.label}: its text occurs {found} times in {self.module}, not once, or changes nothing.')
        return {**sources, self.module: sources[self.module].replace(self.text, self.replacement)}


SEEDED: tuple[Mutant, ...] = (
    Mutant('prior_tax_index_same_year', 'year-off-by-one', F,
           'mPriorTaxIndex(stepAt) = mTaxIndex(stepAt - 1)',
           'mPriorTaxIndex(stepAt) = mTaxIndex(stepAt)'),
    Mutant('published_year_gt', 'year-off-by-one', F,
           'If mCell(P_YEAR) >= FIRST_PUBLISHED_YEAR Then',
           'If mCell(P_YEAR) > FIRST_PUBLISHED_YEAR Then'),
    Mutant('policy_aca_band_year_gt', 'year-off-by-one', Y,
           'If calendarYear >= FIRST_PUBLISHED_YEAR Then first = 221',
           'If calendarYear > FIRST_PUBLISHED_YEAR Then first = 221'),
    Mutant('guideline_year_lt', 'year-off-by-one', F,
           'If mYearOf(k) <= EnginePlan_Law(214, COLUMN_A) Then',
           'If mYearOf(k) < EnginePlan_Law(214, COLUMN_A) Then'),
    Mutant('projected_single_step', 'year-off-by-one', F,
           '(EnginePlan_Whole(Entered(8)) + (stepAt - 2) > ',
           '(EnginePlan_Whole(Entered(8)) + (stepAt - 1) > '),
    Mutant('older_single_step', 'year-off-by-one', F,
           '(EnginePlan_Whole(Entered(8)) + stepAt - 2 > ',
           '(EnginePlan_Whole(Entered(8)) + stepAt - 1 > '),
    Mutant('fixed_end_year_lt', 'year-off-by-one', F,
           'If mYearOf(k) < Entered(39) Then',
           'If mYearOf(k) <= Entered(39) Then'),
    Mutant('wage_growth_k_minus_1', 'year-off-by-one', F,
           'EngineFacts_Compound(1 + Entered(13), k)',
           'EngineFacts_Compound(1 + Entered(13), k - 1)'),
    Mutant('opening_index_one_short', 'year-off-by-one', F,
           'openingIndex = EngineFacts_Compound(1 + baseRate, openingYear - BASE_YEAR)',
           'openingIndex = EngineFacts_Compound(1 + baseRate, MaxOf(0, openingYear - BASE_YEAR - 1))'),
    Mutant('whole_int_for_fix', 'fix-int', P,
           'w = Fix(x)',
           'w = Int(x)'),
    Mutant('whole_keeps_negative_zero', 'negative-zero', P,
           '    If w = 0 Then w = 0\n',
           ''),
    Mutant('spouse_partA_row', 'spouse-swap', F,
           'partner = Premium(k, spouse, 109, 111, 103, 107)',
           'partner = Premium(k, spouse, 108, 111, 103, 107)'),
    Mutant('spouse_quote_row', 'spouse-swap', F,
           'partner = Premium(k, spouse, 109, 111, 103, 107)',
           'partner = Premium(k, spouse, 109, 111, 103, 106)'),
    Mutant('spouse_enrol_age', 'spouse-swap', F,
           'If mSpouseAge(k) >= Entered(105) Then spouse = 1',
           'If mSpouseAge(k) >= Entered(104) Then spouse = 1'),
    Mutant('spouse_exchange_flag', 'spouse-swap', F,
           'If Entered(117) = 1 Then',
           'If Entered(116) = 1 Then'),
    Mutant('spouse_choice_4', 'spouse-swap', F,
           'ElseIf Entered(103) = 4 Then',
           'ElseIf Entered(102) = 4 Then'),
    Mutant('spouse_surcharge_partA', 'spouse-swap', F,
           'mCell(H_SPOUSE_MEDICARE) * Entered(109)',
           'mCell(H_SPOUSE_MEDICARE) * Entered(108)'),
    Mutant('spouse_first_ira_year', 'spouse-swap', F,
           'mOpening(OPENING_FIRST_IRA_YEAR_SPOUSE) = EnginePlan_Whole(Entered(92))',
           'mOpening(OPENING_FIRST_IRA_YEAR_SPOUSE) = EnginePlan_Whole(Entered(29))'),
    Mutant('spouse_catchup_age', 'spouse-swap', F,
           '        If spouseAge >= 50 Then',
           '        If age >= 50 Then'),
    Mutant('spouse_out_of_pocket', 'spouse-swap', F,
           '(Entered(114) + Entered(115)) * index',
           '(Entered(114) + Entered(114)) * index'),
    Mutant('rule_wage_growth_dropped', 'rules-flag', F,
           'If EnginePlan_Rule(RULE_REAL_WAGE_GROWTH) Then',
           'If False Then'),
    Mutant('rule_dated_history_dropped', 'rules-flag', F,
           'If EnginePlan_Rule(RULE_DATED_HISTORY) Then',
           'If True Then'),
    Mutant('rule_index_off_by_one', 'rules-flag', P,
           'mRule(r) = EngineInputs_Flag(b, r, 1)',
           'mRule(r) = EngineInputs_Flag(b, ((r + 2) Mod 4) + 1, 1)'),
    Mutant('compound_pow', 'compound', F,
           '    For k = 1 To times\n        result = result * factor\n    Next k\n',
           '    If times > 0 Then result = factor ^ times\n'),
    Mutant('compound_reversed_commute', 'compound', F,
           'result = result * factor',
           'result = factor * result'),
    Mutant('compound_pairwise', 'compound', F,
           '    For k = 1 To times\n        result = result * factor\n    Next k\n',
           '    For k = 1 To times \\ 2\n'
           '        result = result * (factor * factor)\n'
           '    Next k\n    If times Mod 2 = 1 Then result = result * factor\n'),
    Mutant('wages_regrouped', 'mult-order', F,
           'wages = Entered(12) * mWageIndex(k) * EngineFacts_Compound(1 + Entered(13), k)',
           'wages = Entered(12) * (mWageIndex(k) * EngineFacts_Compound(1 + Entered(13), k))'),
    Mutant('running_cpi_always', 'compound', F,
           '        If constant Then\n            cpi = EngineFacts_Compound(1 + rate, stepAt)',
           '        If False Then\n            cpi = EngineFacts_Compound(1 + rate, stepAt)'),
    Mutant('tax_index_no_entered_shortcut', 'compound', F,
           'If rate = baseRate Then mTaxIndex(stepAt) = EngineFacts_Compound',
           'If False Then mTaxIndex(stepAt) = EngineFacts_Compound'),
    Mutant('medical_rate_regrouped', 'division-regroup', F,
           'medicalRate = (1 + medical) * (1 + rate) / (1 + baseRate) - 1',
           'medicalRate = (1 + medical) * ((1 + rate) / (1 + baseRate)) - 1'),
    Mutant('medical_sum_order', 'sum-order', F,
           '        medical = medical + mCell(H_OWN)\n        medical = medical + mCell(H_PARTNER)\n',
           '        medical = medical + mCell(H_PARTNER)\n        medical = medical + mCell(H_OWN)\n'),
    Mutant('medical_sum_care_first', 'sum-order', F,
           '        medical = 0\n        medical = medical + mCell(H_OWN)\n',
           '        medical = 0\n'
           '        medical = medical + mCell(H_CARE)\n        medical = medical + mCell(H_OWN)\n'),
    Mutant('sumproduct_reversed', 'sum-order', F,
           'For c = 1 To EnginePlan_AssetTotal()',
           'For c = EnginePlan_AssetTotal() To 1 Step -1'),
    Mutant('cash_income_order', 'sum-order', F,
           'cashIncome = mCell(P_WAGES) - mCell(P_DEFERRAL) - mCell(P_HSA) + mCell(P_SOCIAL_SECURITY) + _',
           'cashIncome = mCell(P_SOCIAL_SECURITY) + mCell(P_WAGES) - mCell(P_DEFERRAL) - mCell(P_HSA) + _'),
    Mutant('qualified_order', 'sum-order', F,
           'qualified = mCell(H_DENTAL) + mCell(H_PARTNER_DENTAL) + mCell(H_CARE) * Entered(124)',
           'qualified = mCell(H_DENTAL) + (mCell(H_PARTNER_DENTAL) + mCell(H_CARE) * Entered(124))'),
    Mutant('choice4_other', 'code-table', F,
           '        ElseIf choice = 4 Then\n            Coverage = CODE_COVERAGE_MARKETPLACE',
           '        ElseIf choice = 4 Then\n            Coverage = CODE_COVERAGE_OTHER'),
    Mutant('choice0_not_covered', 'code-table', F,
           '            Coverage = CODE_COVERAGE_NONE',
           '            Coverage = CODE_COVERAGE_NOT_COVERED'),
    Mutant('phase_bridge_as_premedicare', 'code-table', F,
           '        Phase = CODE_PHASE_BRIDGE',
           '        Phase = CODE_PHASE_PRE_MEDICARE'),
    Mutant('legacy_has130_ignored', 'present-flag', F,
           '        If EnginePlan_Has(130) Then\n            legacy =',
           '        If False Then\n            legacy ='),
    Mutant('fee_has131_ignored', 'present-flag', F,
           'If EnginePlan_Has(131) Then fee = Entered(131)',
           ''),
    Mutant('medical_has132_ignored', 'present-flag', F,
           'If EnginePlan_Has(132) Then',
           'If False Then'),
    Mutant('law254_present_ignored', 'present-flag', F,
           'If EnginePlan_LawHas(254, COLUMN_B) Then',
           'If True Then'),
    Mutant('opening_year_has130_ignored', 'present-flag', F,
           '    If EnginePlan_Has(130) Then\n        openingYear',
           '    If False Then\n        openingYear'),
    Mutant('fixed_cell_regrouped', 'division-regroup', F,
           'fixed = Entered(38) * Entered(40) / MonthsInYear()',
           'fixed = Entered(38) * (Entered(40) / MonthsInYear())'),
    Mutant('fixed_fact_regrouped', 'division-regroup', F,
           'fixed = Entered(38) * fixedFactor\n',
           'fixed = Entered(38) * fixedFactor: If mCell(P_YEAR) = Entered(39) Then fixed = Entered(38) * '
           'Entered(40) / MonthsInYear()\n'),
    Mutant('roth_limit_factor_regrouped', 'division-regroup', F,
           'limit = EnginePlan_Law(254, COLUMN_B) * factor',
           'limit = EnginePlan_Law(254, COLUMN_B) * mCell(P_TAX_INDEX) / (1 + mDatingRate(k))'),
    Mutant('policy_factor_regrouped', 'division-regroup', Y,
           'factor = taxIndex / (1 + inflation)',
           'factor = taxIndex * (1 / (1 + inflation))'),
    Mutant('fixed_factor_long', 'long-for-double', F,
           '    Dim fixedFactor As Double',
           '    Dim fixedFactor As Long'),
    Mutant('share_long', 'long-for-double', F,
           '    Dim share As Double',
           '    Dim share As Long'),
    Mutant('medical_rate_single', 'long-for-double', F,
           '    Dim medicalRate As Double',
           '    Dim medicalRate As Single'),
    Mutant('opening_year_long_ok', 'long-for-double', F,
           '    Dim openingYear As Double',
           '    Dim openingYear As Long'),
    Mutant('state_loss_wrong_group', 'wrong-base', F,
           'mOpening(OPENING_STATE_LOSS) = Entered(128)',
           'mOpening(ASSUME_YEARS) = Entered(128)'),
    Mutant('assume_years_wrong_group', 'wrong-base', F,
           'mAssume(ASSUME_YEARS) = mYearTotal',
           'mAssume(OPENING_YEAR + 12) = mYearTotal'),
    Mutant('loss_limit_wrong_group', 'wrong-base', Y,
           'mPolicy(k, POLICY_LOSS_LIMIT) = Literal(190)',
           'mPolicy(k, FACT_STEP) = Literal(190)'),
    Mutant('deferral_max_args_swapped', 'negative-zero', F,
           'deferral = MinOf(MaxOf(0, wages), Entered(32) * cpi)',
           'deferral = MinOf(MaxOf(wages, 0), Entered(32) * cpi)'),
    Mutant('flexible_max_args_swapped', 'negative-zero', F,
           'flexible = MaxOf(0, core - fixed)',
           'flexible = MaxOf(core - fixed, 0)'),
    Mutant('oop_plus_zero_dropped', 'negative-zero', F,
           '(Entered(114) + 0) * index',
           'Entered(114) * index'),
    Mutant('actual_plus_zero_dropped', 'negative-zero', F,
           '    Else\n        actual = actual + 0\n',
           '    Else\n        actual = actual\n'),
    Mutant('limit_plus_zero_dropped', 'negative-zero', F,
           '        mFact(k, FACT_SAVINGS_CAPACITY_PRIMARY) = limit + 0',
           '        mFact(k, FACT_SAVINGS_CAPACITY_PRIMARY) = limit'),
    Mutant('budget_plus_zero_dropped', 'negative-zero', F,
           'mCell(H_BUDGET) = (budgetAmount + 0) + careCost',
           'mCell(H_BUDGET) = budgetAmount + careCost'),
    Mutant('min_tie_swapped', 'negative-zero', F,
           'MinOf(MaxOf(0, wages - deferral), Entered(34) * cpi)',
           'MinOf(Entered(34) * cpi, MaxOf(0, wages - deferral))'),
    Mutant('spouse_wages_sign', 'negative-zero', F,
           'mCell(P_SPOUSE_WAGES) = wages - primary',
           'mCell(P_SPOUSE_WAGES) = -(primary - wages)'),
    Mutant('survivor_ge', 'boundary', F,
           'survivor = (age > Entered(54))',
           'survivor = (age >= Entered(54))'),
    Mutant('phase_60_le', 'boundary', F,
           '    ElseIf age < 60 Then',
           '    ElseIf age <= 60 Then'),
    Mutant('care_window_le', 'boundary', F,
           'If mAge(k) < start + Entered(60) Then',
           'If mAge(k) <= start + Entered(60) Then'),
    Mutant('never_enrolled_le', 'boundary', F,
           '        If Entered(104) < NEVER_ENROLLED Then',
           '        If Entered(104) <= NEVER_ENROLLED Then'),
    Mutant('divisor_row_off', 'boundary', F,
           'EnginePlan_Count(98 + place), COLUMN_B',
           'EnginePlan_Count(99 + place), COLUMN_B'),
    Mutant('rmd_age_min_tie', 'boundary', F,
           'Divisor(MinOf(ownerAge, 120) - 72)',
           'Divisor(MinOf(ownerAge, 119) - 72)'),
    Mutant('sepp_lt_le', 'boundary', F,
           'If seppOwnerAge < 60 Then',
           'If seppOwnerAge <= 60 Then'),
    Mutant('benefit_max_ge', 'boundary', F,
           'If indexes(k) > best Then best = indexes(k)',
           'If indexes(k) >= best Then best = indexes(k)'),
    Mutant('benefit_from_claim_plus1', 'year-off-by-one', F,
           'If firstClaim < stepAt Then fromStep = EnginePlan_Count(firstClaim)',
           'If firstClaim < stepAt Then fromStep = EnginePlan_Count(firstClaim + 1)'),
    Mutant('dating_rate_first_dropped', 'other', F,
           '        If openingYear = BASE_YEAR Then datingRate = rates(1)',
           ''),
    Mutant('irmaa_lookback_swap', 'other', F,
           'mOpening(OPENING_IRMAA_LOOKBACK_PRIOR_YEAR) = Entered(122)',
           'mOpening(OPENING_IRMAA_LOOKBACK_PRIOR_YEAR) = Entered(123)'),
    Mutant('roth_kind_regular', 'other', F,
           'If kind = 1 Then regular = basis',
           'If kind = 2 Then regular = basis'),
    Mutant('survivor_budget_share', 'other', F,
           'mix = PersonBudget(mAge(k)) * Entered(57)',
           'mix = PersonBudget(mAge(k)) * Entered(56)'),
    Mutant('seniors_spouse_dropped', 'spouse-swap', Y,
           '        If spouseAge >= 65 Then seniors = seniors + 1',
           ''),
    Mutant('law_rate_step_order', 'other', Y,
           'mLawCell(place) = rate - prior',
           'mLawCell(place) = -(prior - rate)'),
    Mutant('surcharge_times_12_regroup', 'mult-order', Y,
           '(EnginePlan_Law(r, COLUMN_C) + EnginePlan_Law(r, COLUMN_D)) * 12',
           'EnginePlan_Law(r, COLUMN_C) * 12 + EnginePlan_Law(r, COLUMN_D) * 12'),
    Mutant('one_off_last_match', 'other', P,
           '            EnginePlan_OneOff = mOneOffAmount(r)\n            Exit Function\n',
           '            EnginePlan_OneOff = mOneOffAmount(r)\n'),
    Mutant('istext_text_compare', 'other', P,
           'StrComp(mPlanText(k), content, BINARY_COMPARE)',
           'StrComp(mPlanText(k), content, 1)'),
    Mutant('older_single_uncovered', 'other', F,
           '    If Not covered Then\n        OlderSingle = False',
           '    If Not covered Then\n        OlderSingle = True'),
    Mutant('max_tie_second', 'negative-zero', F,
           'If b > a Then MaxOf = b',
           'If b >= a Then MaxOf = b'),
    Mutant('dental_spouse_row', 'spouse-swap', F,
           'mCell(H_DENTAL) = Entered(112) * index',
           'mCell(H_DENTAL) = Entered(113) * index'),
    Mutant('legacy_spouse_dropped', 'spouse-swap', F,
           'If age >= 65 Then legacy = 1 + OneIf(hasSpouse And spouseAge >= 65)',
           'If age >= 65 Then legacy = 1'),
    Mutant('medical_care_first', 'sum-order', F,
           '        medical = 0\n'
           '        medical = medical + mCell(H_OWN)\n'
           '        medical = medical + mCell(H_PARTNER)\n'
           '        medical = medical + mCell(H_DENTAL)\n'
           '        medical = medical + mCell(H_PARTNER_DENTAL)\n'
           '        medical = medical + mCell(H_OUT_OF_POCKET)\n        medical = medical + mCell(H_CARE)\n',
           '        medical = 0\n'
           '        medical = medical + mCell(H_CARE)\n'
           '        medical = medical + mCell(H_OWN)\n'
           '        medical = medical + mCell(H_PARTNER)\n'
           '        medical = medical + mCell(H_DENTAL)\n'
           '        medical = medical + mCell(H_PARTNER_DENTAL)\n'
           '        medical = medical + mCell(H_OUT_OF_POCKET)\n'),
    Mutant('compound_one_short', 'compound', F,
           '    For k = 1 To times\n        result = result * factor',
           '    For k = 2 To times\n        result = result * factor'),
    Mutant('sepp_window_end_le', 'boundary', F,
           'sepp = (ownerAge < MaxOf(60, seppOwnerAge + 5))',
           'sepp = (ownerAge <= MaxOf(60, seppOwnerAge + 5))'),
    Mutant('sepp_five_years_short', 'boundary', F,
           'sepp = (ownerAge < MaxOf(60, seppOwnerAge + 5))',
           'sepp = (ownerAge < MaxOf(60, seppOwnerAge + 4))'),
    Mutant('sepp_floor_60_dropped', 'boundary', F,
           'sepp = (ownerAge < MaxOf(60, seppOwnerAge + 5))',
           'sepp = (ownerAge < seppOwnerAge + 5)'),
    Mutant('published_switch_ignored', 'unpublished', Y,
           '    If Literal(219) = 1 Then\n',
           '    If True Then\n'),
    Mutant('floors_old_column', 'unpublished', Y,
           '    c = COLUMN_C\n    If published Then c = COLUMN_E\n',
           '    c = COLUMN_E\n'),
    Mutant('old_row_171', 'unpublished', Y,
           'Indexed(171, 232, published, factor)',
           'Indexed(172, 232, published, factor)'),
    Mutant('old_row_172', 'unpublished', Y,
           'Indexed(172, 234, published, factor)',
           'Indexed(171, 234, published, factor)'),
    Mutant('old_row_23', 'unpublished', Y,
           'Indexed(23, 231, published, factor)',
           'Indexed(24, 231, published, factor)'),
    Mutant('old_row_24', 'unpublished', Y,
           'Indexed(24, 233, published, factor)',
           'Indexed(23, 233, published, factor)'),
    Mutant('old_row_174', 'unpublished', Y,
           'Indexed(174, 236, published, factor)',
           'Indexed(175, 236, published, factor)'),
    Mutant('old_row_175', 'unpublished', Y,
           'Indexed(175, 238, published, factor)',
           'Indexed(174, 238, published, factor)'),
    Mutant('old_row_80', 'unpublished', Y,
           'Indexed(80, 235, published, factor)',
           'Indexed(81, 235, published, factor)'),
    Mutant('old_row_81', 'unpublished', Y,
           'Indexed(81, 237, published, factor)',
           'Indexed(80, 237, published, factor)'),
    Mutant('old_row_85', 'unpublished', Y,
           'Indexed(85, 239, published, factor)',
           'Indexed(84, 239, published, factor)'),
    Mutant('old_row_51', 'unpublished', Y,
           'Indexed(51, 240, published, factor)',
           'Indexed(50, 240, published, factor)'),
    Mutant('aca_bands_before_2027_row', 'dead-arm', Y,
           '    first = 204\n',
           '    first = 205\n'),
    Mutant('roth_rows_before_2027', 'dead-arm', F,
           '            startRow = 256\n            If singleFiler Then startRow = 258\n',
           '            startRow = 257\n            If singleFiler Then startRow = 259\n'),
    # Confirmed payroll (K-3p): one at least for each amount AnnualPay.from_quote computes.
    Mutant('payroll_direct_hsa_kept', 'payroll', F,
           'ordinary = federal - EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_DIRECT_HSA)',
           'ordinary = federal'),
    Mutant('payroll_additional_medicare_dropped', 'payroll', F,
           'EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_MEDICARE) _\n        '
           '+ EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_ADDITIONAL_MEDICARE)',
           'EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_MEDICARE)'),
    Mutant('payroll_sdi_dropped_from_cash', 'payroll', F,
           '+ payroll + sdi)',
           '+ payroll)'),
    Mutant('payroll_addback_in_every_state', 'payroll', F,
           'If california Then mPay(k, PAY_CALIFORNIA_ADDBACK)',
           'If True Then mPay(k, PAY_CALIFORNIA_ADDBACK)'),
    Mutant('payroll_spouse_roth_as_primary', 'payroll', F,
           'mPay(k, PAY_WORKPLACE_ROTH_PRIMARY + owner - 1) = ',
           'mPay(k, PAY_WORKPLACE_ROTH_PRIMARY) = '),
    Mutant('payroll_spouse_fixed_as_primary', 'payroll', F,
           'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY + owner - 1) = _',
           'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY) = _'),
    Mutant('payroll_fixed_flag_never_set', 'payroll', F,
           'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT) = OneIf(hasFixed)',
           'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT) = 0'),
    Mutant('payroll_cents_as_dollars', 'payroll', F,
           'Dollars = cents / 100',
           'Dollars = cents'),
    Mutant('payroll_match_as_deferral', 'payroll', F,
           'match = match + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_MATCH)',
           'traditional = traditional + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_MATCH)'),
    Mutant('payroll_hsa_primary_only', 'payroll', F,
           'hsa = hsa + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT)',
           'hsa = hsa + OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT)'),
    Mutant('payroll_federal_wages_primary_only', 'payroll', F,
           'federal = federal + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES)',
           'federal = federal + OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES)'),
    Mutant('payroll_state_wages_primary_only', 'payroll', F,
           'stateWages = stateWages + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)',
           'stateWages = stateWages + OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)'),
    Mutant('payroll_deferral_primary_only', 'payroll', F,
           'traditional = traditional + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_TRADITIONAL)',
           'traditional = traditional + OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_TRADITIONAL)'),
    # Payroll changes that break a check or read a blank: the household stops (``REFUSED``).
    Mutant('payroll_wage_from_double', 'payroll', F,
           '    c = MaxOf(0, Int(size * 100) - 1)\n    Do While size >= (2 * c + 1) / 200',
           '    c = Int(size * 100 + 0.5)\n    Do While False'),
    Mutant('payroll_spouse_columns_as_primary', 'payroll', F,
           'If owner = 2 Then OwnerColumn = primaryColumn + PAYROLL_OWNER_COLUMNS',
           'If owner = 3 Then OwnerColumn = primaryColumn + PAYROLL_OWNER_COLUMNS'),
    Mutant('payroll_blank_state_wages_read', 'payroll', F,
           '            If EnginePlan_PayrollHas(r, OwnerColumn(owner, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)) Then\n'
           '                stateWages = stateWages + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)\n'
           '            End If\n',
           '            stateWages = stateWages + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES)\n'),
)
BY_LABEL = {mutant.label: mutant for mutant in SEEDED}

# Mutants no fixture can catch, by reason: the facts are the same doubles either way.
EQUIVALENT: dict[str, str] = {
    'compound_reversed_commute': 'IEEE multiplication commutes',
    'running_cpi_always': 'the design makes a running product and compound equal off the entered rate',
    'medical_sum_order': 'the first two adds from zero are exact, so the two premiums add alike in either order',
    'phase_bridge_as_premedicare': 'no fact reads a phase other than Working',
    'phase_60_le': 'no fact reads a phase other than Working',
    'choice0_not_covered': 'no fact reads either code; only Marketplace and COBRA are read',
    'opening_year_long_ok': 'the opening year is whole',
    'assume_years_wrong_group': 'each group is its own array, and the two constants have the same value',
    'loss_limit_wrong_group': 'each group is its own array, and the two constants have the same value',
    'never_enrolled_le': 'no plan reaches age 126',
    'benefit_max_ge': 'a tie keeps the same value',
    'one_off_last_match': 'the exporter refuses duplicate years',
}
# Mutants the whole fixture lets through: gaps a wrong port could pass, each with what would catch it.
GAPS: dict[str, str] = {
    'flexible_max_args_swapped': 'no year has core spending of negative zero',
    'oop_plus_zero_dropped': 'no negative zero reaches the out-of-pocket sum',
    'actual_plus_zero_dropped': 'no negative zero reaches the Marketplace premium sum',
    'limit_plus_zero_dropped': 'no negative zero reaches the savings capacity',
    'budget_plus_zero_dropped': 'no negative zero reaches the simple healthcare budget',
    'istext_text_compare': 'no text input differs only in case',
    'older_single_uncovered': 'no older-layout plan reaches that arm',
    'aca_bands_before_2027_row': 'no plan year comes before 2027, so the earlier premium bands (row 204) are never read',
    'roth_rows_before_2027': 'no plan year comes before 2027, so the earlier Roth phase-out rows (256 to 259) are never read',
}
# Mutants that stop a household with a run-time error instead of moving a value. (``divisor_row_off`` moves
# values in the first-stage households, so it is caught by field; on the whole fixture it also stops the
# household that reads the last divisor, whose next row is blank.)
REFUSED: dict[str, str] = {
    'law254_present_ignored': 'the constructed law has no direct Roth contribution table, so its cell is refused',
    'payroll_wage_from_double': 'a wage on a half-cent bound no longer matches its receipt',
    'payroll_spouse_columns_as_primary': "the spouse's age is read from the primary's cell",
    'payroll_blank_state_wages_read': "a spouse's blank California wages are read as a number",
}

# Mutants that write values under other keys, so the comparison counts values missing and extra.
MISKEYED: dict[str, str] = {
    'opening_year_has130_ignored': 'the plan starts in another year, so its year facts are keyed to other years',
}

OTHER, CARE = fixture.OTHER_LAW, fixture.CARE_AND_FIXED
KS_SURVIVOR, LATE_OPEN = 'x-ks-joint-survivor-health', 'x-tx-single-late-open'
# The households every pull request runs the pinned mutants on. texas-example is the control: only
# compound_one_short moves it.
HOUSEHOLDS = ('texas-example', fixture.ABSENT_ROWS, fixture.SIGNED_ZERO, KS_SURVIVOR, fixture.LATE_MARKETPLACE,
              'older-joint-survivor', LATE_OPEN, 'x-fl-joint-hsa-limit-aca', 'older-single-profile', CARE, OTHER,
              fixture.SEPP_AT_60, fixture.SEPP_FROM_57, fixture.UNPUBLISHED_SINGLE, fixture.UNPUBLISHED_JOINT,
              fixture.UNEVEN_MIX)
# A price index compounded one year short moves the indexes of every household.
SHORT_INDEX = 'compound_one_short'
# The pinned mutants: for each household of ``HOUSEHOLDS`` the mutant moves, fields it must move there.
# The households a mutant moves are exactly those named, so each named household is required: one
# removed from the fixture, or changed so it no longer takes the arm, fails the test. At least one
# mutant for each rule class of the K-3 design: a year off by one, Int for Fix, negative zero, a
# swapped spouse row, a dropped Rules flag, a present flag ignored, a division regrouped, a Long where
# a Double is needed, a constant of the wrong group, a sum in another order and a wrong code.
PINNED: dict[str, dict[str, list[str]]] = {
    'whole_int_for_fix': {fixture.SIGNED_ZERO: ['Opening!first_ira_year_primary', 'Opening!first_ira_year_spouse']},
    'whole_keeps_negative_zero': {fixture.SIGNED_ZERO: ['Opening!first_ira_year_primary']},
    'max_tie_second': {fixture.SIGNED_ZERO: ['Year!deferral']},
    'dental_spouse_row': {name: ['Year!medical', 'Year!qualified_medical']
                          for name in (KS_SURVIVOR, 'older-joint-survivor', 'older-single-profile', CARE)},
    'legacy_spouse_dropped': {fixture.ABSENT_ROWS: ['Year!legacy_irmaa_count']},
    'guideline_year_lt': {fixture.LATE_MARKETPLACE: ['Year!aca_guideline']},
    'older_single_step': {'older-joint-survivor': ['Year!irmaa_single']},
    'projected_single_step': {KS_SURVIVOR: ['Year!irmaa_single'], CARE: ['Year!irmaa_single']},
    'fixed_end_year_lt': {LATE_OPEN: ['Year!core_spending', 'Year!flexible_base'],
                          CARE: ['Year!core_spending', 'Year!flexible_base']},
    'opening_index_one_short': {LATE_OPEN: ['Year!tax_index', 'Policy!federal_deduction']},
    'spouse_exchange_flag': {'x-fl-joint-hsa-limit-aca': ['Year!aca_actual', 'Year!aca_benchmark', 'Year!aca_guideline']},
    'spouse_partA_row': {KS_SURVIVOR: ['Year!medical'], CARE: ['Year!medical']},
    'spouse_enrol_age': {'older-joint-survivor': ['Year!medical', 'Year!medicare_count', 'Year!qualified_medical']},
    'rule_dated_history_dropped': {'older-single-profile': ['Year!irmaa_single']},
    'medical_has132_ignored': {LATE_OPEN: ['Year!medical', 'Year!medical_index', 'Year!qualified_medical']},
    'fixed_cell_regrouped': {CARE: ['Year!core_spending', 'Year!flexible_base']},
    'fixed_fact_regrouped': {CARE: ['Year!fixed_spending', 'Year!flexible_base']},
    'fixed_factor_long': {LATE_OPEN: ['Year!fixed_spending', 'Year!flexible_base'],
                          CARE: ['Year!fixed_spending', 'Year!flexible_base']},
    'state_loss_wrong_group': {fixture.SIGNED_ZERO: ['Opening!state_loss']},
    'medical_care_first': {CARE: ['Year!medical']},
    'qualified_order': {CARE: ['Year!qualified_medical']},
    'choice4_other': {fixture.LATE_MARKETPLACE: ['Year!aca_actual', 'Year!aca_benchmark']},
    # The early-withdrawal window: the age test at exactly 60, and the five years past the age of 60.
    'sepp_lt_le': {fixture.SEPP_AT_60: ['Year!sepp_window']},
    'sepp_five_years_short': {fixture.SEPP_FROM_57: ['Year!sepp_window']},
    # The asset mix summed from the last asset.
    'sumproduct_reversed': {fixture.UNEVEN_MIX: [
        'Assume!returns_working_taxable', 'Assume!returns_retired_hsa', 'Assume!yields_working_qualified',
        'Assume!yields_retired_interest', 'Year!baseline_taxable', 'Year!baseline_hsa']},
    # The constructed law: a surcharge tier times 12 regrouped, and a rate step written -(prior - rate).
    'surcharge_times_12_regroup': {OTHER: ['Law!E91', 'Law!E92', 'Law!E94']},
    'law_rate_step_order': {OTHER: ['Law!D10']},
    # The unpublished tables: an older row of each filing status, and the floors' older column.
    'old_row_171': {fixture.UNPUBLISHED_SINGLE: ['Policy!federal_deduction']},
    'old_row_23': {fixture.UNPUBLISHED_JOINT: ['Policy!federal_deduction']},
    'floors_old_column': {fixture.UNPUBLISHED_SINGLE: ['Policy!ordinary_floor_2', 'Policy!gains_floor_2'],
                          fixture.UNPUBLISHED_JOINT: ['Policy!ordinary_floor_2', 'Policy!gains_floor_2']},
}

# Confirmed payroll (K-3p). The payroll households are not among ``HOUSEHOLDS``: a price index one
# year short moves their projected wages, so they stop with a refusal instead of comparing. Every
# pull request runs the payroll mutants below on the payroll households alone; the review run takes
# a payroll mutant past ``HOUSEHOLDS``, where it passes, to the whole fixture.
PAY_CA, PAY_KS, PAY_FIXED, PAY_CA_JOINT = PAYROLL_HOUSEHOLDS = fixture.PAYROLL
# The pinned payroll mutants: for each payroll household the mutant moves, fields it must move there.
PAYROLL_PINNED: dict[str, dict[str, list[str]]] = {
    'payroll_direct_hsa_kept': {PAY_CA: ['Pay!california_addback', 'Pay!federal_income']},
    'payroll_additional_medicare_dropped': {name: ['Pay!federal_payroll_tax', 'Pay!pre_tax_cash']
                                            for name in (PAY_CA, PAY_KS, PAY_CA_JOINT)},
    'payroll_sdi_dropped_from_cash': {PAY_CA: ['Pay!pre_tax_cash'], PAY_CA_JOINT: ['Pay!pre_tax_cash']},
    'payroll_addback_in_every_state': {PAY_KS: ['Pay!california_addback'], PAY_FIXED: ['Pay!california_addback']},
    'payroll_spouse_roth_as_primary': {name: ['Pay!workplace_roth_primary', 'Pay!workplace_roth_spouse']
                                       for name in (PAY_KS, PAY_CA_JOINT)},
    'payroll_spouse_fixed_as_primary': {PAY_FIXED: ['Pay!fixed_employer_cents_by_owner_primary',
                                                    'Pay!fixed_employer_cents_by_owner_spouse']},
    'payroll_fixed_flag_never_set': {PAY_FIXED: ['Pay!fixed_employer_cents_by_owner_present']},
    'payroll_cents_as_dollars': {name: ['Pay!federal_compensation', 'Pay!pre_tax_cash',
                                        *(['Pay!sdi'] if name in (PAY_CA, PAY_CA_JOINT) else [])]
                                 for name in PAYROLL_HOUSEHOLDS},
    'payroll_match_as_deferral': {name: ['Pay!employer_match', 'Pay!traditional_deferral']
                                  for name in (PAY_CA, PAY_KS, PAY_CA_JOINT)},
    'payroll_hsa_primary_only': {PAY_KS: ['Pay!hsa_deposit']},
    'payroll_federal_wages_primary_only': {name: ['Pay!federal_compensation', 'Pay!federal_income']
                                           for name in (PAY_KS, PAY_FIXED, PAY_CA_JOINT)},
    # The spouse's California wages, which only the Californian couple has.
    'payroll_state_wages_primary_only': {PAY_CA_JOINT: ['Pay!california_addback']},
    'payroll_deferral_primary_only': {name: ['Pay!traditional_deferral'] for name in (PAY_KS, PAY_FIXED, PAY_CA_JOINT)},
}
# The payroll mutants that stop a household (three of ``REFUSED``, and the short price index): the
# households each stops, with the reason; test_engine_payroll_facts runs them. The wages of the first
# year are not indexed, so the household with one working year does not stop on a short index.
WAGES_REASON = 'Payroll must match the projected wages for each earner.'
AGES_REASON = 'Payroll must match the confirmed year-end ages for each active owner.'
PAYROLL_STOPPING: dict[str, dict[str, str]] = {
    'payroll_wage_from_double': {PAY_FIXED: WAGES_REASON},
    'payroll_spouse_columns_as_primary': {PAY_KS: AGES_REASON, PAY_FIXED: AGES_REASON, PAY_CA_JOINT: AGES_REASON},
    'payroll_blank_state_wages_read': {PAY_CA_JOINT: 'A payroll amount that must be a number is not one.'},
    SHORT_INDEX: {PAY_CA: WAGES_REASON, PAY_KS: WAGES_REASON, PAY_CA_JOINT: WAGES_REASON},
}

# Wrong ports of a refusal: each changes the answers to exactly the refusal cases named.
REFUSAL_MUTANTS: tuple[tuple[Mutant, tuple[str, ...]], ...] = (
    (Mutant('entered_rate_check_dropped', 'refusal', F,
            '    If Not IsFiniteNumber(baseRate) Then Refuse "The entered inflation rate must be finite and greater than '
            '-100%."\n    If baseRate <= -1 Then Refuse "The entered inflation rate must be finite and greater than -100%."\n',
            ''),
     ('entered-rate-minus-100-percent-on-samples', 'entered-rate-minus-200-percent-on-samples',
      'entered-rate-plus-infinity-on-samples', 'entered-rate-nan-on-samples', 'entered-rate-minus-100-percent',
      'entered-rate-minus-infinity')),
    (Mutant('path_rate_finite_test_dropped', 'refusal', F,
            '        If Not IsFiniteNumber(rates(k)) Then Refuse "Each inflation rate must be finite and greater than '
            '-100%."\n', ''),
     ('rate-plus-infinity', 'rate-nan')),
    (Mutant('owner_negative_index', 'refusal', F,
            '    If owner = 1 Then\n        ownerAge = age\n    ElseIf owner = 2 Then\n',
            '    If owner = 1 Or owner = -1 Then\n        ownerAge = age\n    ElseIf owner = 2 Or owner = 0 Then\n'),
     ('owner-0', 'owner-minus-1')),
    (Mutant('owner_truncated', 'refusal', F,
            '    owner = Entered(97)\n', '    owner = EnginePlan_Whole(Entered(97))\n'),
     ('owner-1.5',)),
)


@dataclass(frozen=True)
class Run:
    """How one mutant ended on one fixture.

    ``field``: every value compared and some differ. ``keys``: some values missing or extra.
    ``refusal``: a household stopped with a run-time error. ``passes``: every value and every
    refusal answer equal. ``answers``: every value equal and a refusal case answered
    differently. Anything else is the run's own status.
    """

    label: str
    stage: str
    status: str
    households: dict[str, list[str]] = field(default_factory=dict)
    differing: int = 0
    detail: str = ''
    seconds: float = 0.0


def sub_fixture(source: Path, folder: Path, names: Sequence[str]) -> int:
    """Copy some households of an exported facts fixture, and its refusal cases, into a new folder.

    Returns how many expected values the copied households hold.
    """
    folder.mkdir(parents=True)
    copyfile(source / 'manifest.txt', folder / 'manifest.txt')
    (folder / 'households.txt').write_text(''.join(f'{name}\n' for name in names), encoding='ascii')
    total = 0
    for name in names:
        (folder / name).mkdir()
        for file in ('inputs.txt', 'identity.txt', 'expected_facts.txt'):
            copyfile(source / name / file, folder / name / file)
        total += len(fixture.read_ledger(folder / name / 'expected_facts.txt', FACT_FIELDS)[0])
    if (source / fixture.REFUSALS).is_dir():
        copytree(source / fixture.REFUSALS, folder / fixture.REFUSALS,
                 ignore=lambda _, files: [file for file in files if file == 'actual.txt'])
    return total


def run_mutant(profile: Path, folder: Path, total: int, mutant: Mutant | None, stage: str) -> Run:
    """Install the modules with one change (or none), run the facts on a fixture and say how it ended."""
    sources = parity.loader_sources()
    parity.install_profile(profile, sources if mutant is None else mutant.apply(sources))
    label = 'baseline' if mutant is None else mutant.label
    outcome, report = parity.run_facts(profile, folder, total=total)
    if report is None:
        stopped = outcome.status == 'failed' and 'households stopped with an error' in outcome.detail
        return Run(label, stage, 'refusal' if stopped else outcome.status, detail=outcome.detail,
                   seconds=round(outcome.seconds, 1))
    moved = {name: sorted(one.by_field) for name, one in report.households.items() if one.by_field}
    complete = (report.count('compared'), report.count('missing'), report.count('extra')) == (total, 0, 0)
    status = ('answers' if report.refusals else 'passes') if report.values_pass else (
        'field' if complete and moved else 'keys')
    return Run(label, stage, status, moved, report.count('differing'), report.summary(), round(outcome.seconds, 1))


class Lock:
    """A directory made before each LibreOffice start and removed after it.

    For a machine where only one LibreOffice may run: every process that starts one makes the
    same directory first and waits while it exists. With no directory this does nothing.
    """

    def __init__(self, folder: Path | None, pause: float = 15.0) -> None:
        self.folder, self.pause = folder, pause

    def __enter__(self) -> 'Lock':
        """Wait for the directory to be free and for no LibreOffice to be running, then make it."""
        while self.folder is not None:
            try:
                self.folder.mkdir()
            except FileExistsError:
                time.sleep(self.pause)
                continue
            if subprocess.run(['pgrep', '-x', 'soffice.bin'], capture_output=True, check=False).returncode != 0:
                break
            self.folder.rmdir()
            time.sleep(self.pause)
        return self

    def __exit__(self, *_: object) -> None:
        """Remove the directory."""
        if self.folder is not None:
            self.folder.rmdir()


def final(runs: Iterable[Run]) -> dict[str, Run]:
    """Each label's last word: its run on the whole fixture when it has one, else its first-stage run."""
    found: dict[str, Run] = {}
    for run in runs:
        if run.stage == 'whole' or run.label not in found:
            found[run.label] = run
    return found


def problems(runs: Iterable[Run], labels: Sequence[str] | None = None) -> list[str]:
    """What the review run contradicts in the lists of this module; an empty list when nothing does."""
    ended = final(runs)
    named = [*EQUIVALENT, *GAPS, *REFUSED, *MISKEYED]
    found = [f'{name}: named in more than one list' for name, times in sorted(Counter(named).items()) if times > 1]
    found += [f'{name}: named in a list and not seeded'
              for name in sorted({*named, *PINNED, *PAYROLL_PINNED, *PAYROLL_STOPPING} - set(BY_LABEL))]
    baseline = ended.get('baseline')
    if baseline is None or (baseline.stage, baseline.status) != ('whole', 'passes'):
        found.append('baseline: the modules as written must pass on the whole fixture')
    for label in (BY_LABEL if labels is None else labels):
        run = ended.get(label)
        want = ('passes' if label in EQUIVALENT or label in GAPS else 'refusal' if label in REFUSED
                else 'keys' if label in MISKEYED else 'field')
        if run is None:
            found.append(f'{label}: not run')
        elif run.status != want or (want == 'passes' and run.stage != 'whole'):
            found.append(f'{label}: must end as {want} and ended as {run.status} on the {run.stage} fixture '
                         f'({run.detail or "no detail"})')
    return found


def counts(runs: Iterable[Run]) -> str:
    """One line with every count of a review run."""
    ended = {label: run for label, run in final(runs).items() if label in BY_LABEL}
    by = Counter(run.status for run in ended.values())
    passing = [label for label, run in ended.items() if run.status == 'passes']
    caught = by['field'] + by['keys'] + by['refusal']
    other = len(ended) - caught - by['passes']
    return (f'{len(ended)} of {len(SEEDED)} seeded mutants run: {by["field"]} fail by field, {by["keys"]} by values '
            f'under other keys and {by["refusal"]} by a refusal ({caught} caught); {by["passes"]} pass on the whole fixture, '
            f'{sum(label in EQUIVALENT for label in passing)} named equivalent and '
            f'{sum(label in GAPS for label in passing)} named gaps; {other} ended another way')


def review(out: Path, households: Mapping[str, PlanInputs] | None = None, *, labels: Sequence[str] = (),
           lock: Path | None = None, say: Callable[[str], None] = print) -> list[Run]:
    """Run the baseline and every mutant (or the labels given) in two stages; return every run.

    ``out`` holds the exported fixture, the first-stage copy, the LibreOffice profile and
    ``results.jsonl``. A label already in that file is not run again, so a stopped review
    resumes. ``households`` is the fixture set, loaded when not given.
    """
    out = fixture.fixture_folder(out)
    whole, pinned, profile, results = out / 'fixture', out / 'pinned', out / 'profile', out / 'results.jsonl'
    if not (whole / 'manifest.txt').exists():
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            fixture.export_facts(whole, fixture.fixture_households() if households is None else households)
    names = (whole / 'households.txt').read_text(encoding='ascii').splitlines()
    totals = {'whole': sum(len(fixture.read_ledger(whole / name / 'expected_facts.txt', FACT_FIELDS)[0]) for name in names)}
    if not pinned.exists():
        sub_fixture(whole, pinned, HOUSEHOLDS)
    totals['pinned'] = sum(len(fixture.read_ledger(pinned / name / 'expected_facts.txt', FACT_FIELDS)[0])
                           for name in HOUSEHOLDS)
    if not (profile / 'user').is_dir():
        with Lock(lock):
            created = parity.create_profile(profile)
        if created.status != 'done':
            raise RuntimeError(f'LibreOffice made no profile: {created.status} {created.detail}')
    runs = load(results)

    def one(mutant: Mutant | None, stage: str) -> Run:
        """Run one stage of one label, unless the results already hold it, and record it."""
        label = 'baseline' if mutant is None else mutant.label
        held = next((run for run in runs if (run.label, run.stage) == (label, stage)), None)
        if held is not None:
            return held
        with Lock(lock):
            run = run_mutant(profile, whole if stage == 'whole' else pinned, totals[stage], mutant, stage)
        runs.append(run)
        with results.open('a', encoding='ascii') as file:
            file.write(json.dumps(asdict(run)) + '\n')
        say(f'{label} on the {stage} fixture: {run.status}, {len(run.households)} households moved, {run.seconds} s')
        return run

    try:
        one(None, 'whole')
        for mutant in (SEEDED if not labels else [BY_LABEL[label] for label in labels]):
            if one(mutant, 'pinned').status == 'passes':
                one(mutant, 'whole')
    finally:
        parity.install_profile(profile, parity.loader_sources())
    return runs


def load(results: Path) -> list[Run]:
    """The runs a results file holds, in order; none when there is no file."""
    if not results.exists():
        return []
    return [Run(**json.loads(line)) for line in results.read_text(encoding='ascii').splitlines()]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the review, or check a finished one. Exit 0 only when every mutant ended as this module names it."""
    parser = ArgumentParser(description=(__doc__ or '').split('\n', maxsplit=1)[0])
    parser.add_argument('out', type=Path, help='a folder outside the repository for the fixture, profile and results.jsonl')
    parser.add_argument('labels', nargs='*', help='run only these mutants (default: all)')
    parser.add_argument('--check', action='store_true', help='run nothing; check and count the results the folder holds')
    parser.add_argument('--lock', type=Path, help='a directory made before each LibreOffice start and removed after it')
    options = parser.parse_args(argv)
    unknown = sorted(set(options.labels) - set(BY_LABEL))
    if unknown:
        parser.error(f'No such mutant: {", ".join(unknown)}.')
    runs = load(options.out / 'results.jsonl') if options.check else review(
        options.out, labels=options.labels, lock=options.lock)
    found = problems(runs, options.labels or None)
    print(counts(runs))
    for problem in found:
        print(problem)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
