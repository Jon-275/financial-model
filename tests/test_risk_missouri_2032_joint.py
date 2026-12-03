"""Verify the first guarded Joint fiscal continuation after 2031."""

from dataclasses import replace
from decimal import Decimal
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_2032_joint import Medicare2032OwnerCost, Missouri2032JointFacts, settle_missouri_2032_joint
from missouri_market_path import MissouriMarketCase, MissouriMarketPath, MissouriMarketResult, MissouriMarketYear, price_missouri_market_path
from risk_engine.missouri_tax_forecast import Missouri2032JointPolicy, MissouriForecastCalendar
from missouri_age65_binding import read_shared_age65_layout
from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from missouri_market_path import prepare_missouri_market_case
import test_risk_missouri_aged_horizon as dated_examples
from xlsx_values import write_values


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')


def prepare_case(source: Path) -> MissouriMarketCase:
    """Reuse the dated Joint worksheet case without introducing a sampled trial."""
    examples = dated_examples.MissouriAgedHorizonTests
    examples.setUpClass()
    baseline, aged = examples.ex, examples.cases
    approved = prepare_missouri_age65_draw_certificate(
        source, aged.policy.prior, baseline.joint_2027, baseline.joint_2028,
        access_2028=Decimal(60_000), expected_layout=read_shared_age65_layout(source),
    )
    return prepare_missouri_market_case(
        source, approved, aged.policy, aged.joint_2029, examples.joint_years, access_2029=Decimal(55_000),
    )


def expected_history(case: MissouriMarketCase) -> MissouriMarketResult:
    """Reprice the original 2027–2031 base without any return or inflation shock."""
    rows = tuple(MissouriMarketYear(year, Decimal(0), Decimal(0)) for year in range(2027, 2032))
    return price_missouri_market_path(case, MissouriMarketPath(case.identity, rows))


def expectations(
    case: MissouriMarketCase, *, living: Decimal = Decimal('50000'),
) -> tuple[MissouriMarketResult, Missouri2032JointPolicy, Missouri2032JointFacts]:
    """Return an explicitly forecast 2032 policy and two separate owner medical facts."""
    earlier = expected_history(case)
    magi = Decimal(str(earlier.years[3].settlement.funding.quote.federal.agi))
    basis = Missouri2032JointPolicy(
        state_chart=case._periods[-1].policy.state_chart, federal_source_year=2027, federal_index=Decimal('1.12'),
    )
    facts = Missouri2032JointFacts(
        case_identity=case.identity, filing='Joint', traditional_owner=case.traditional_owner, year_end_ages=(68, 69),
        full_year_missouri_resident=True, standard_deduction=True, no_new_income_or_required_distributions=True,
        prior_return_year=2030, prior_filing='Joint', prior_magi=magi,
        living_spending=living, requested_access=Decimal('58000'),
        medicare=tuple(Medicare2032OwnerCost(
            owner_number=owner, cash_year=2032, coverage_months=12, evidence_id=f'fictional-2032-owner-{owner}',
            premium=Decimal('2400'), irmaa=Decimal(0), other_healthcare=Decimal(str(other)),
        ) for owner, other in ((1, 900), (2, 1200))),
    )
    return earlier, basis, facts


@skipUnless(_SOURCES, 'Use the reviewed fictional source and dated donor facts')
class Missouri2032JointTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Prepare the existing spouse-owned Joint case from untouched source bytes."""
        cls.source = Path(str(_SOURCES)) / 'zero-source.xlsx'
        cls.case = prepare_case(cls.source)
        cls.history, cls.policy, cls.facts = expectations(cls.case)

    def changed_source(
        self, folder: Path, values: dict[str, int | float | str],
    ) -> tuple[Path, MissouriMarketCase]:
        """Reauthorize each changed fictional source with the earlier dated proof."""
        source = folder / 'changed-source.xlsx'
        write_values(self.source, source, {input_order.SHEET: values})
        return source, prepare_case(source)

    def test_first_new_age_carries_actual_2031_owner_cash_and_two_obligations(self) -> None:
        """Count both known costs once and preserve the first age-69 cash shortfall."""
        result = settle_missouri_2032_joint(self.source, self.case, self.policy, self.facts)
        annual = result.annual
        self.assertEqual(result.history, self.history)
        self.assertEqual(annual.opening, self.history.years[-1].closing)
        self.assertEqual((annual.opening.year, tuple(owner.age for owner in annual.next_opening.owners)),
                         (2032, (68, 69)))
        self.assertEqual(result.healthcare_by_owner, (Decimal('3300'), Decimal('3600')))
        self.assertEqual(annual.bills_due_cents, 5_690_000)
        self.assertEqual(annual.funding.owner_draw_cents, (0, 4_060_333))
        self.assertEqual(annual.next_opening.owners[1].balance, 0)
        self.assertEqual(annual.opening.cash, Decimal('.005'))
        self.assertEqual(annual.next_opening.bills_payable, Decimal('16296.665'))
        self.assertEqual(annual.funding.quote.enhanced_senior_deduction, 0)

    def test_explicit_forecast_reprices_real_federal_and_state_cash(self) -> None:
        """Use an independently hand-priced ordinary interest-free Joint withdrawal above the aged deduction."""
        with TemporaryDirectory() as folder:
            source, case = self.changed_source(Path(folder), {input_order.ENTRIES['E26']: 250_000})
            history, policy, facts = expectations(case)
            result = settle_missouri_2032_joint(source, case, policy, replace(facts, requested_access=Decimal('62000')))
        annual = result.annual
        quote = annual.funding.quote
        draw = Decimal(annual.funding.owner_draw_cents[1]).scaleb(-2)

        def quoted_amounts(proposal: Decimal) -> tuple[Decimal, Decimal]:
            """Calculate the first federal tier and nominal top Missouri tier in this witness."""
            federal_tax = (proposal - Decimal(40992)) * Decimal('.10')
            state_taxable = proposal - Decimal(40992) - federal_tax * Decimal('.15')
            return federal_tax, Decimal(271) + (state_taxable - Decimal(9737)) * Decimal('.047')

        federal, state = quoted_amounts(draw)
        previous = draw - Decimal('.01')
        self.assertEqual(result.history, history)
        self.assertEqual(draw, Decimal('59407.45'))
        self.assertAlmostEqual(float(federal), quote.federal.federal_ordinary, delta=1e-9)
        self.assertAlmostEqual(float(state), quote.missouri.tax.total_tax, delta=1e-9)
        previous_tax = sum(quoted_amounts(previous))
        self.assertLess(previous + annual.opening.cash - Decimal(56900) - previous_tax, 0)
        self.assertEqual(quote.federal_payroll_tax, 0)
        self.assertEqual(quote.enhanced_senior_deduction, 0)
        self.assertEqual(annual.next_opening.tax_payable + annual.next_opening.bills_payable, 0)
        self.assertAlmostEqual(float(annual.next_opening.cash), float(draw + annual.opening.cash - Decimal(56900)
                                                                   - federal - state), delta=1e-10)
        inferred = annual.opening.owners[1].balance - draw
        self.assertEqual(annual.next_opening.owners[1].balance, inferred)

    def test_existing_unpaid_bills_are_not_lost_or_counted_twice(self) -> None:
        """Use a depleted real prior owner balance rather than the proposed 2032 cap."""
        with TemporaryDirectory() as folder:
            source, case = self.changed_source(Path(folder), {input_order.ENTRIES['E26']: 130_000})
            history, policy, facts = expectations(case)
            annual = settle_missouri_2032_joint(source, case, policy, facts).annual
        self.assertEqual(annual.opening, history.years[-1].closing)
        self.assertGreater(annual.opening.bills_payable, 0)
        self.assertEqual(annual.funding.owner_draw_cents, (0, 0))
        self.assertEqual(annual.next_opening.bills_payable, annual.opening.bills_payable + Decimal('56900'))
        self.assertEqual(annual.next_opening.tax_payable, annual.opening.tax_payable)

    def test_future_expense_enters_only_the_matching_new_cash_year(self) -> None:
        """A literal future expense leaves the prior close intact and is added once in 2032."""
        with TemporaryDirectory() as folder:
            source, case = self.changed_source(Path(folder), {
                input_order.ENTRIES['A82']: '2032 household repair',
                input_order.ENTRIES['B82']: 2032, input_order.ENTRIES['C82']: 125.55,
            })
            _, policy, facts = expectations(case)
            checked = settle_missouri_2032_joint(source, case, policy, facts)
        self.assertEqual(checked.annual.opening, self.history.years[-1].closing)
        self.assertEqual(checked.dated_expenses, Decimal('125.55'))
        self.assertEqual(checked.annual.bills_due_cents, 5_702_555)
        self.assertEqual(checked.annual.next_opening.bills_payable, Decimal('16422.215'))

    def test_rejects_changed_source_date_owner_and_medical_lookback(self) -> None:
        """A new cost cannot authorize another scenario, owner, or prior return."""
        examples = (
            (replace(self.facts, case_identity=replace(self.facts.case_identity, source_sha256='a' * 64)), 'source calendar'),
            (replace(self.facts, traditional_owner=1), 'traditional owner'),
            (replace(self.facts, prior_magi=self.facts.prior_magi + Decimal('.01')), '2030 Joint MAGI'),
        )
        for facts, reason in examples:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                settle_missouri_2032_joint(self.source, self.case, self.policy, facts)
        with self.assertRaisesRegex(ValueError, '2030'):
            replace(self.facts, prior_return_year=2031)
        with self.assertRaisesRegex(ValueError, '2032'):
            replace(self.facts.medicare[0], cash_year=2031)
        with self.assertRaisesRegex(ValueError, 'whole'):
            replace(self.facts.medicare[0], irmaa=Decimal('.0001'))
        with self.assertRaisesRegex(ValueError, 'twelve months'):
            replace(self.facts.medicare[0], coverage_months=11)
        opening = self.case.opening
        hostile = replace(self.case, opening=replace(opening, owners=(
            opening.owners[0], replace(opening.owners[1], balance=opening.owners[1].balance + Decimal('.01')),
        )))
        with self.assertRaisesRegex(ValueError, 'approved opening balance'):
            settle_missouri_2032_joint(self.source, hostile, self.policy, self.facts)
        with TemporaryDirectory() as folder:
            stale = Path(folder) / self.source.name
            write_values(self.source, stale, {input_order.SHEET: {input_order.ENTRIES['E37']: 33_001}})
            with self.assertRaisesRegex(ValueError, 'source calendar'):
                settle_missouri_2032_joint(stale, self.case, self.policy, self.facts)

    def test_prior_calendar_and_unknown_future_policy_remain_closed(self) -> None:
        """Keep special 2032 authority outside legacy annual calendar admission."""
        with self.assertRaisesRegex(ValueError, '2027'):
            replace(self.policy, federal_source_year=2028)
        with self.assertRaisesRegex(ValueError, '1.20'):
            replace(self.policy, federal_index=Decimal('1.2001'))
        with self.assertRaisesRegex(ValueError, 'forecast calendar'):
            MissouriForecastCalendar(state_chart=self.policy.state_chart, forecast_years=(self.policy,))
        with self.assertRaisesRegex(ValueError, 'nondecreasing'):
            settle_missouri_2032_joint(self.source, self.case, replace(self.policy, federal_index=Decimal('1.09')),
                                       self.facts)
        with self.assertRaisesRegex(ValueError, 'cash or obligation width'):
            settle_missouri_2032_joint(self.source, self.case, self.policy,
                                       replace(self.facts, living_spending=Decimal('72000')))
        lower, upper = (
            settle_missouri_2032_joint(
                self.source, self.case, replace(self.policy, federal_index=index), self.facts,
            ).annual for index in (Decimal('1.10'), Decimal('1.20'))
        )
        self.assertGreater(lower.funding.quote.federal.federal_ordinary, 0)
        self.assertEqual(upper.funding.quote.federal.federal_ordinary, 0)

    def test_refuses_a_source_that_reaches_its_distribution_age_in_2032(self) -> None:
        """A previously valid source does not authorize a new-year minimum distribution."""
        with TemporaryDirectory() as folder:
            source, case = self.changed_source(Path(folder), {input_order.ENTRIES['E67']: 69})
            _, policy, facts = expectations(case)
            with self.assertRaisesRegex(ValueError, 'before mandatory distributions'):
                settle_missouri_2032_joint(source, case, policy, facts)
