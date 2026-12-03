"""Reconcile the retained 2033 Joint IRA using the original fictional source."""

from dataclasses import replace
from decimal import Decimal as D
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_2032_joint import Missouri2032JointFacts
from missouri_2033_joint import Missouri2033JointFacts, settle_missouri_2033_joint
from missouri_market_path import MissouriMarketCase
from missouri_retirement_medical import MissouriRetirementMedical
from risk_engine.missouri_tax_forecast import Missouri2032JointPolicy, Missouri2033JointPolicy, MissouriForecastCalendar
from test_risk_missouri_2032_joint import expectations, prepare_case
from xlsx_values import write_values


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')


def medical(year: int) -> tuple[MissouriRetirementMedical, MissouriRetirementMedical]:
    """Supply reviewed fictional owner records for the requested Medicare year."""
    return tuple(MissouriRetirementMedical(
        owner_number=owner, year=year, coverage_months=12, evidence_id=f'fictional-{year}-{owner}',
        premium=D('3000'), irmaa=D(0), other_healthcare=D('300'),
    ) for owner in (1, 2))


def dated(lookback: D, living: D) -> Missouri2033JointFacts:
    """Confirm both owner records and the original applicant's owned IRA."""
    return Missouri2033JointFacts(
        year_end_ages=(69, 70), traditional_owner=2, ira_owner_birth_year=1963, regular_owned_ira=True,
        full_year_missouri_resident=True, standard_deduction=True, no_other_income_or_transfers=True,
        prior_magi=lookback, prior_return_year=2031, prior_filing='Joint',
        living_spending=living, requested_access=D('65000'), medicare=medical(2033),
    )


class Missouri2033FactsTests(TestCase):
    def test_age_return_scope_and_owner_are_obligatory(self) -> None:
        """Require a verified cohort, dated lookback, and both actual Medicare owners."""
        good = dated(D('35046.15'), D('9000'))
        for updates, message in (
            ({'year_end_ages': (69, 75)}, 'ages'),
            ({'regular_owned_ira': False}, 'owned IRA'),
            ({'ira_owner_birth_year': 1964}, 'birth'),
            ({'prior_return_year': 2032}, '2031 Joint'),
            ({'no_other_income_or_transfers': False}, 'income'),
            ({'medicare': good.medicare[::-1]}, 'owner order'),
            ({'medicare': medical(2034)}, '2033 Medicare'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                replace(good, **updates)
        with self.assertRaisesRegex(ValueError, 'twelve months'):
            replace(good.medicare[0], coverage_months=11)
        with self.assertRaisesRegex(ValueError, 'whole-cent'):
            replace(good.medicare[0], irmaa=D('.001'))


@skipUnless(_SOURCES, 'Use the approved fictional Missouri source workbook')
class Missouri2033JointTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the actual guarded workbook inputs."""
        cls.source = Path(str(_SOURCES)) / 'zero-source.xlsx'
        cls.case = prepare_case(cls.source)

    def checked(
        self, source: Path, *, living32: str, living33: str,
    ) -> tuple[Path, MissouriMarketCase, Missouri2032JointPolicy, Missouri2032JointFacts,
               Missouri2033JointPolicy, Missouri2033JointFacts]:
        """Build independent fiscal facts and the actual modeled 2031 lookback."""
        case = self.case if source == self.source else prepare_case(source)
        history, policy32, facts32 = expectations(case, living=D(living32))
        magi = D(str(history.years[-1].settlement.funding.quote.federal.agi))
        policy33 = Missouri2033JointPolicy(state_chart=policy32.state_chart, federal_source_year=2027,
                                            federal_index=D('1.14'))
        return source, case, policy32, facts32, policy33, dated(magi, D(living33))

    def test_fixed_path_keeps_positive_owner_ira_separate_from_cash(self) -> None:
        """Reproduce the retained fixed cash witness from the actual prior owner close."""
        result = settle_missouri_2033_joint(*self.checked(self.source, living32='15000', living33='8000'))
        self.assertEqual(result.annual.opening.owners[1].balance, D('18703.33'))
        self.assertEqual(result.annual.opening.cash, D('.005'))
        self.assertEqual(result.annual.funding.owner_draw_cents, (0, 1460000))
        self.assertEqual(result.annual.funding.quote.federal.agi, 14600)
        self.assertEqual(result.closing.closing.owners[1].balance, D('4103.33'))
        self.assertEqual(result.closing.closing.cash, D('.005'))
        self.assertEqual(result.closing.closing.bills_payable + result.closing.closing.tax_payable, 0)
        self.assertEqual((result.required_distribution_age, result.required_distribution_year,
                          result.mandatory_draw), (75, 2038, D(0)))

    def test_reprices_federal_and_state_tax_at_the_first_funded_cent(self) -> None:
        """Compare the selected quote and its predecessor to independent tax arithmetic."""
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'changed-source.xlsx'
            write_values(self.source, source, {'Plan Inputs': {input_order.ENTRIES['E26']: 250000}})
            operands = self.checked(source, living32='10000', living33='50000')
            result = settle_missouri_2033_joint(*operands)
            self.assertGreater(result.closing.closing.owners[1].balance, 0)
            self.assertEqual(result.annual.current_tax_paid, result.annual.funding.quote.cash_tax_due)
            self.assertEqual(result.annual.funding.quote.enhanced_senior_deduction, 0)
            draw = D(result.annual.funding.owner_draw_cents[1]).scaleb(-2)
            quote = result.annual.funding.quote
            for candidate in (draw - D('.01'), draw):
                federal = (candidate - D('41724')) * D('.10')
                taxable_missouri = candidate - D('41724') - federal * D('.15')
                state = D('271') + (taxable_missouri - D('9737')) * D('.047')
                margin = candidate + result.annual.opening.cash - D('56600') - federal - state
                if candidate < draw:
                    self.assertLess(margin, 0)
                else:
                    self.assertGreaterEqual(margin, 0)
                    self.assertAlmostEqual(float(federal), quote.federal.federal_ordinary, places=8)
                    self.assertAlmostEqual(float(state), quote.missouri.tax.total_tax, places=8)

    def test_unsupported_source_and_lookback_are_withheld(self) -> None:
        """Reject earlier RMD, conflicting Medicare data and the wrong policy year."""
        operands = self.checked(self.source, living32='15000', living33='8000')
        facts = operands[-1]
        with self.assertRaisesRegex(ValueError, '2031 Joint MAGI'):
            settle_missouri_2033_joint(*operands[:-1], replace(facts, prior_magi=facts.prior_magi + D('.01')))
        first, second = facts.medicare
        with self.assertRaisesRegex(ValueError, 'verified zero IRMAA'):
            settle_missouri_2033_joint(*operands[:-1], replace(facts, medicare=(replace(first, irmaa=D('.01')), second)))
        with self.assertRaisesRegex(ValueError, 'forecast calendar'):
            MissouriForecastCalendar(state_chart=operands[-2].state_chart, forecast_years=(operands[-2],))
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'changed-source.xlsx'
            write_values(self.source, source, {'Plan Inputs': {input_order.ENTRIES['E67']: 70}})
            with self.assertRaisesRegex(ValueError, 'age-75'):
                settle_missouri_2033_joint(*self.checked(source, living32='15000', living33='8000'))

    def test_expenses_and_irmaa_chart_remain_bound_to_the_dated_source(self) -> None:
        """Add the 2033 expense once and withhold a changed Medicare threshold."""
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'expense.xlsx'
            write_values(self.source, source, {'Plan Inputs': {
                input_order.ENTRIES['A82']: '2033 household repair',
                input_order.ENTRIES['B82']: 2033, input_order.ENTRIES['C82']: 125.55,
            }})
            result = settle_missouri_2033_joint(*self.checked(source, living32='15000', living33='8000'))
            self.assertEqual(result.dated_expenses, D('125.55'))
            self.assertEqual(result.annual.bills_due_cents, 1_472_555)
            changed = Path(folder) / 'irmaa.xlsx'
            write_values(self.source, changed, {'Tax_Tables': {'B183': 109001}})
            with self.assertRaisesRegex(ValueError, 'reviewed Missouri zero-IRMAA schedule'):
                settle_missouri_2033_joint(*self.checked(changed, living32='15000', living33='8000'))

    def test_depleted_opening_cannot_enter_the_retained_ira_path(self) -> None:
        """Require a positive balance for the first retained year."""
        with self.assertRaisesRegex(ValueError, 'positive 2032 closing traditional IRA'):
            settle_missouri_2033_joint(*self.checked(self.source, living32='50000', living33='8000'))
