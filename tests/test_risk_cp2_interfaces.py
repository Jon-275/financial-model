"""Hold the interfaces the v1.8.0 engine units build against: names, fields and signatures.

Several units are built at the same time against these shapes. A unit that needs a different
shape changes this file in the same change, where the other units' owners see it.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import fields, is_dataclass
from unittest import TestCase

import ledger_fields
from risk_engine import (
    allocation, annual, facts, ledger, market, plan_inputs, quote, quote_local, schedule, schedule_rules,
    state_schedules,
)

DATACLASSES: dict[type, str] = {
    plan_inputs.RiskSettings: 'stress_years guardrail return_basis stress_returns pairs seed volatility '
                              'vary_inflation inflation_sd persistence inflation_lower inflation_upper',
    plan_inputs.Conventions: 'real_wage_growth benefit_floor retained_basis',
    plan_inputs.PlanInputs: 'values one_offs allocation law risk state_policy conventions digest',
    facts.Assumptions: 'returns_working returns_retired yields_working yields_retired years',
    facts.OpeningFacts: 'year taxable basis traditional hsa roth regular conversions seasoned first_ira_year '
                        'federal_loss state_loss irmaa_lookback tax_payable',
    facts.PlanFacts: 'assumptions opening years',
    # Frozen for the VBA port, in this order, with the functions below.
    facts.YearFacts: 'year step household age spouse_age owner_age working filing_status survivor has_spouse cpi '
                     'tax_index medical_index baseline wages primary_wages spouse_wages deferral hsa_contribution '
                     'match social_security other_income exempt cash_income core_spending fixed_spending '
                     'flexible_base one_off medical qualified_medical long_term_care medicare_count '
                     'surcharge_qualifies legacy_irmaa_count irmaa_single aca roth_target savings_capacity '
                     'roth_phaseout savings_share rmd_divisor sepp_window dating_rate',
    market.PathSpec: 'code returns inflation end_age medical_floor flexible',
    ledger_fields.Field: 'name sheet column v170_column index header unit type written_by',
    schedule.Schedule: 'rule measure knots pieces inclusive period anchors',
    schedule.Rule: 'name area measure kind owner',
    schedule.Change: 'distance rule jump owner',
    schedule.Trace: 'side changes quadratic',
    allocation.AllocationFacts: 'taxable traditional roth mandatory headroom opening_traditional '
                                'requested_conversion order broker_low broker_high traditional_high capacity',
    allocation.Exhaustion: 'draw account kind',
    quote.QuoteFacts: 'tax income cash allocation marketplace conversion ownership missouri_quote',
    quote.Quote: 'draw convert taxable_draw traditional_draw roth_draw conversion realized_gain sales tax '
                 'premium_credit cash state_income exact_tax_due interest dividends basis_sold',
    quote_local.LocalQuote: 'value piece distance changes quadratic',
}

SIGNATURES: dict[Callable[..., object], str] = {
    plan_inputs.load_plan_inputs: '(path, *, overrides=None)',
    facts.compound: '(base, n)',
    facts.assumptions: '(inputs)',
    facts.plan_facts: '(inputs, inflation=None, *, end_age=None)',
    facts.input_rows: '(inputs)',
    facts.law_cells: '(inputs)',
    annual.AnnualModel.from_facts: '(inputs, facts, *, confirmed_payroll=None)',
    market.path_specs: '(inputs, base, *, pairs)',
    market.run_path: '(inputs, spec, planned_openings)',
    ledger_fields.load: '(path=REGISTRY)',
    ledger_fields.problems: '(fields)',
    ledger_fields.emit: '(fields)',
    ledger_fields.stale: '(path=REGISTRY, generated=GENERATED)',
    schedule.Schedule.value_at: '(self, x)',
    schedule.Schedule.jumps: '(self)',
    schedule.Trace.nearest: '(self)',
    schedule.add: '(a, b)',
    schedule.sub: '(a, b)',
    schedule.scale: '(k, a)',
    schedule.mul: '(a, b)',
    schedule.max2: '(tr, rule, a, b)',
    schedule.min2: '(tr, rule, a, b)',
    schedule.lookup: '(tr, sch, x)',
    schedule.ratio_lookup: '(tr, sch, num, den)',
    schedule.first_root_after: '(v, s, q, after)',
    allocation.allocation_facts: '(cash)',
    allocation.plain_draws: '(a, draw, convert)',
    allocation.schedules: '(a)',
    allocation.local_draws: '(tr, a, d, convert)',
    allocation.exhaustion: '(a, access=())',
    allocation.roth_layer_schedules: '(a, access)',
    quote.quote_facts: '(tax, income, cash)',
    quote.quote: '(facts, draw, convert)',
    quote.quote_cash: '(facts, draw, convert)',
    quote.post: '(winner, lower, status)',
    quote_local.local_quote: '(facts, pos, convert, side=1)',
    state_schedules.state_local: '(tr, facts, measures)',
}


def shape(function: Callable[..., object]) -> str:
    """Return a function's parameters without annotations, with defaults by name or value."""
    parts, keyword_only = [], False
    for parameter in inspect.signature(function).parameters.values():
        if parameter.kind is parameter.KEYWORD_ONLY and not keyword_only:
            parts.append('*')
            keyword_only = True
        default = parameter.default
        if default is parameter.empty:
            parts.append(parameter.name)
        else:
            named = {id(ledger_fields.REGISTRY): 'REGISTRY', id(ledger_fields.GENERATED): 'GENERATED'}
            parts.append(f'{parameter.name}={named.get(id(default), repr(default))}')
    return f'({", ".join(parts)})'


class InterfaceTests(TestCase):
    """The shared shapes exist, import together and keep their names."""

    def test_each_record_keeps_its_fields_in_order(self) -> None:
        """Every shared record is a dataclass with exactly the agreed fields."""
        for record, names in DATACLASSES.items():
            with self.subTest(record=record.__name__):
                self.assertTrue(is_dataclass(record))
                self.assertEqual([field.name for field in fields(record)], names.split())

    def test_year_facts_carry_every_period_field_that_is_not_a_tax_quote(self) -> None:
        """A year's facts hold each ``Period`` field but the sheet and the tax quote's, plus seven more."""
        period = {field.name for field in fields(annual.Period)}
        year = {field.name for field in fields(facts.YearFacts)}
        self.assertEqual(period - year, {'sheet', 'year_tax', 'payroll', 'sdi'})
        self.assertEqual(year - period, {'year', 'step', 'household', 'spouse_wages', 'long_term_care',
                                         'medical_index', 'fixed_spending'})

    def test_each_function_keeps_its_parameters(self) -> None:
        """Every shared function has exactly the agreed parameter names, order and defaults."""
        for function, expected in SIGNATURES.items():
            with self.subTest(function=function.__qualname__):
                self.assertEqual(shape(function), expected)
                self.assertTrue(inspect.getdoc(function), 'a shared function says what it does')

    def test_the_shared_names_and_constants_are_fixed(self) -> None:
        """Step and measure names, kinds and registry vocabularies are the agreed ones."""
        self.assertEqual(len(quote_local.STEPS), 12)
        # H2 adds ``retained_share``: brokerage income is that of what a sale leaves invested.
        self.assertEqual(len(quote_local.MEASURES), 21)
        self.assertEqual(len(set(quote_local.MEASURES)), 21)
        self.assertEqual(quote_local.MEASURES[-1], 'retained_share')
        self.assertEqual((schedule.BIG, schedule.T0, schedule.JUMP), (2.0 ** 900, 1e-6, 1e-6))
        self.assertEqual(allocation.EXHAUSTION_KINDS, ('brokerage', 'traditional', 'roth', 'roth_layer', 'capacity'))
        self.assertEqual(ledger_fields.SHEETS, ('Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access', 'Checks'))
        self.assertEqual(schedule_rules.RULES, schedule_rules.FEDERAL_RULES + state_schedules.STATE_RULES)
        self.assertTrue(issubclass(schedule.NeedsReview, ValueError))
        self.assertIsInstance(ledger.BY_NAME, dict)
        self.assertIsInstance(ledger.COLUMNS, dict)
