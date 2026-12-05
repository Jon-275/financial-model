"""Price the independently reviewed 2027 Missouri signed-gain witnesses."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from unittest import TestCase

from risk_engine import missouri_signed_quote as signed
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.owned_brokerage import BrokerageAmounts, BrokerageOwnership
import test_risk_shared_missouri_owned_quote as shared


class MissouriSignedQuoteTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the same published federal schedules as the private shared model."""
        fixture = shared.SharedMissouriOwnedQuoteTests()
        fixture.setUpClass()
        cls.single_year = NativeAnnualModel(fixture.single(45_000, 46_000)).periods[0].year_tax
        cls.joint_year = NativeAnnualModel(fixture.source).periods[0].year_tax

    def holding(self, **updates: object) -> signed.LongTermHolding:
        """Confirm a single fictional ordinary long-term taxable security."""
        return replace(signed.LongTermHolding(
            holding_id='Fictional holding',
            method='single_lot', oldest_acquisition=date(2025, 12, 31), newest_acquisition=date(2025, 12, 31),
            documented_basis=True, regular_long_term=True, taxable_account=True,
            average_basis_eligible=False, average_basis_elected=False,
            no_wash_sale_adjustments=True, no_substantially_identical_replacements=True,
            no_substantially_identical_acquisition_rights=True,
        ), **updates)

    def case(self, incomes: tuple[str, ...], positions: tuple[tuple[str, str], ...], *, first: int = 1,
             holding: signed.LongTermHolding | None = None) -> signed.SignedGainCase:
        """Use exact opening amounts and only the approved 2027 nonpayroll facts."""
        accounts = tuple(BrokerageAmounts(D(value), D(basis)) for value, basis in positions)
        ownership = BrokerageOwnership(accounts, first, len(accounts))
        return signed.SignedGainCase(
            filing='Single' if len(accounts) == 1 else 'MFJ', year=2027,
            owners=tuple(signed.SignedGainOwner(
                age=62, ordinary_income=D(income), holding=(holding or self.holding()) if account.value else None,
            ) for income, account in zip(incomes, accounts, strict=True)),
            ownership=ownership, opening_pool=ownership.pool, retired_full_year_residents=True,
            standard_deduction=True, no_blindness_adjustments=True, no_other_tax_facts=True,
        )

    def test_single_quotes_at_seven_named_points(self) -> None:
        """Check the reportable amounts and margins using the approved exact values."""
        cases = (
            ('45000', '46000', '10000', '7500', '5263.13', '3152', '1111.125', '1315.7825', '0', '.005'),
            ('66400', '66400', '10000', '7500', '7943.23', '5830.371125', '2112.85688356875', '1985.8075', '0',
             '.00199143125'),
            ('67650', '67650', '10000', '7500', '8352.34', '6183.21275', '2169.1193501125', '2088.085', '0',
             '.0078998875'),
            ('50500', '46650', '10000', '14000', '1250', '3752', '1339.075', '-500', '0', '8.925'),
            ('45000', '50500', '10000', '14000', '9266.36', '2792', '974.355', '-3000', '706.544', '.005'),
            ('45000', '51300', '10000.005', '14000.007', '10000', '2792', '974.355', '-3000', '1000', '-66.355'),
            ('45000', '51300', '10000.005', '14000.007', '10000.005', '2792', '974.355', '-3000', '1000.002', '-66.35'),
        )
        for income, bills, value, basis, draw, federal, state, capital, carry, margin in cases:
            with self.subTest(income=income, draw=draw):
                policy = signed.MissouriSignedGainPolicy(self.case((income,), ((value, basis),)), self.single_year)
                quote = policy.quote(D(draw))
                self.assertEqual((quote.federal_tax, quote.state_tax, quote.federal_capital_line, quote.loss_carry),
                                 (D(federal), D(state), D(capital), D(carry)))
                self.assertEqual(D(income) + D(draw) - D(bills) - quote.federal_tax - quote.state_tax, D(margin))
                if D(draw) == D(value):
                    self.assertEqual(quote.sales[0].basis_removed, D(basis))

    def test_adjacent_cents_show_the_federal_and_missouri_policy_switches(self) -> None:
        """Witness band changes and the nonmonotonic state deduction cliff without a search."""
        gain = (('10000', '7500'),)
        top = signed.MissouriSignedGainPolicy(self.case(('66400',), gain), self.single_year)
        self.assertEqual(tuple(top.quote(D(draw)).federal_gain_tax for draw in ('5000', '5000.01')),
                         (D(0), D('.000375')))
        alternative = signed.MissouriSignedGainPolicy(self.case(('67650',), gain), self.single_year)
        self.assertEqual(tuple(alternative.quote(D(draw)).federal_gain_tax for draw in ('5571.42', '5571.43')),
                         (D('208.9281'), D('208.928625')))
        self.assertEqual(tuple(alternative.quote(D(draw)).federal_method for draw in ('5571.42', '5571.43')),
                         ('ordinary', 'preferential'))
        loss = (('10000', '14000'),)
        cliff = signed.MissouriSignedGainPolicy(self.case(('50500',), loss), self.single_year)
        margins = []
        for draw in map(D, ('1249.99', '1250', '1250.01')):
            quote = cliff.quote(draw)
            margins.append(D(50500) + draw - D(46650) - quote.federal_tax - quote.state_tax)
        self.assertEqual(margins, [D('-8.720064616'), D('8.925'), D('8.93566236')])
        cap = signed.MissouriSignedGainPolicy(self.case(('45000',), loss), self.single_year)
        self.assertEqual(tuple((cap.quote(D(draw)).federal_capital_line, cap.quote(D(draw)).loss_carry)
                               for draw in ('7499.99', '7500', '7500.01')),
                         ((D('-2999.996'), D(0)), (D(-3000), D(0)), (D(-3000), D('.004'))))

    def test_joint_priority_changes_exact_sales_but_not_the_witness_tax(self) -> None:
        """Use Missouri AGI after owner gain exclusions and preserve each actual sale."""
        positions = (('6004.005', '4503.00375'), ('6000.005', '4800.004'))
        for first, expected in (
            (1, (('6004.005', '4503.00375'), ('583.975', '467.18'))),
            (2, (('587.975', '440.98125'), ('6000.005', '4800.004'))),
        ):
            with self.subTest(first=first):
                policy = signed.MissouriSignedGainPolicy(self.case(('45000', '15000'), positions, first=first),
                                                        self.joint_year)
                quote = policy.quote(D('6587.98'))
                self.assertEqual(tuple((sale.proceeds, sale.basis_removed) for sale in quote.sales),
                                 tuple(tuple(map(D, pair)) for pair in expected))
                self.assertEqual(quote.state_agi_by_owner, (D(45000), D(15000)))
                self.assertEqual((quote.federal_tax, quote.state_tax), (D(2704), D('883.9746')))
                self.assertEqual(D('6587.98') - D(3000) - quote.federal_tax - quote.state_tax, D('.0054'))

    def test_refuses_unconfirmed_holding_facts_and_ineligible_ratios(self) -> None:
        """Do not infer tax lot eligibility or allow fractional cents outside the legal endpoints."""
        valid = (('10000', '7500'),)
        for updates, reason in (
            ({'regular_long_term': False}, 'regular long-term'),
            ({'documented_basis': False}, 'documented.*basis'),
            ({'newest_acquisition': date(2026, 1, 1), 'oldest_acquisition': date(2026, 1, 1)}, 'more than one year'),
            ({'method': 'average_basis', 'average_basis_eligible': True}, 'average-basis election'),
            ({'no_wash_sale_adjustments': False}, 'wash-sale'),
            ({'no_substantially_identical_replacements': False}, 'replacements'),
            ({'no_substantially_identical_acquisition_rights': False}, 'rights to acquire'),
        ):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, reason):
                case = self.case(('45000',), valid, holding=self.holding(**updates))
                signed.MissouriSignedGainPolicy(case, self.single_year)
        election = self.holding(method='average_basis', oldest_acquisition=date(2024, 1, 1),
                                average_basis_eligible=True, average_basis_elected=True)
        self.assertEqual(signed.MissouriSignedGainPolicy(self.case(('45000',), valid, holding=election),
                                                       self.single_year).quote(D(1)).federal_capital_line, D('.25'))
        for positions, incomes, year, reason in (
            ((('3', '2'),), ('45000',), self.single_year, 'terminating'),
            ((('10', '11'), ('10', '8')), ('45000', '15000'), self.joint_year, 'Joint.*loss'),
        ):
            with self.subTest(positions=positions), self.assertRaisesRegex(ValueError, reason):
                signed.MissouriSignedGainPolicy(self.case(incomes, positions), year)
        case = self.case(('45000',), valid)
        with self.assertRaisesRegex(ValueError, 'Reconcile.*opening'):
            signed.MissouriSignedGainPolicy(replace(case, opening_pool=BrokerageAmounts(D(10001), D(7500))),
                                            self.single_year)
        with self.assertRaisesRegex(ValueError, 'whole cent.*exhaustion'):
            signed.MissouriSignedGainPolicy(case, self.single_year).quote(D('1250.005'))

    def test_refuses_missing_positions_ages_other_tax_facts_and_changed_policy(self) -> None:
        """Keep owner attestations and the published federal envelope attached to the quote."""
        case = self.case(('45000',), (('10000', '7500'),))
        for updated, year, reason in (
            (replace(case, no_other_tax_facts=False), self.single_year, 'no other tax facts'),
            (replace(case, no_blindness_adjustments=False), self.single_year, 'deduction for blindness'),
            (replace(case, owners=(replace(case.owners[0], age=65),)), self.single_year, 'under age 65'),
            (replace(case, owners=(replace(case.owners[0], holding=None),)), self.single_year, 'taxable holding'),
            (case, replace(self.single_year, _amt_exemption=92_999), 'published 2027'),
            (case, replace(self.single_year, _amt_phaseout=515_951), 'published 2027'),
            (case, replace(self.single_year, _niit_threshold=199_999), 'published 2027'),
            (case, replace(self.single_year, loss_limit=2999), 'published 2027'),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                signed.MissouriSignedGainPolicy(updated, year)

    def test_quote_basis_matches_an_independent_rational_sale_at_fractional_offsets(self) -> None:
        """Keep the approved fractional sale and its exact cost independent of Decimal precision."""
        from decimal import localcontext
        from fractions import Fraction

        case = self.case(('45000', '15000'), (('6004.005', '4503.00375'), ('6000.005', '4800.004')))
        with localcontext() as context:
            context.prec = 5
            policy = signed.MissouriSignedGainPolicy(case, self.joint_year)
            requests = ('6004', '6004.005', '6004.01', '6587.97', '6587.98', '12004', '12004.01')
            for requested in map(D, requests):
                quote = policy.quote(requested)
                self.assertEqual(sum(Fraction(sale.proceeds) for sale in quote.sales), Fraction(requested))
                for sale, position in zip(quote.sales, case.ownership.accounts, strict=True):
                    self.assertEqual(Fraction(sale.basis_removed),
                                     Fraction(sale.proceeds) * Fraction(position.basis) / Fraction(position.value))

    def test_refuses_a_terminating_basis_that_the_shared_sale_cannot_price_exactly(self) -> None:
        """Check actual partial-sale rounding before allowing any quote on the domain."""
        from fractions import Fraction

        case = self.case(('45000',), ((str(2**64), str(2**64 - 1)),))
        request = D('1234567.89')
        ordinary_sale = case.ownership.propose(request)[0]
        exact = Fraction(request) * Fraction(2**64 - 1, 2**64)
        self.assertNotEqual(Fraction(ordinary_sale.basis_removed), exact)
        with self.assertRaisesRegex(ValueError, 'basis precision.*every legal withdrawal'):
            signed.MissouriSignedGainPolicy(case, self.single_year)

    def test_bounds_all_draws_before_pricing_a_candidate(self) -> None:
        """Check AMT around both approved maxima and refuse a nonpositive ordinary tax base."""
        for year, cap, incomes, positions in (
            (self.single_year, D(93000), ('90500',), (('10000', '7500'),)),
            (self.joint_year, D(144700), ('127200', '15000'), (('10000', '7500'), ('0', '0'))),
        ):
            for delta in map(D, ('-.01', '0', '.01')):
                case = self.case((str(D(incomes[0]) + delta), *incomes[1:]), positions)
                with self.subTest(filing=case.filing, delta=delta):
                    if delta > 0:
                        with self.assertRaisesRegex(ValueError, 'AMT exemption'):
                            signed.MissouriSignedGainPolicy(case, year)
                    else:
                        quote = signed.MissouriSignedGainPolicy(case, year).quote(D(10000))
                        self.assertEqual(sum(quote.federal_agi_by_owner), cap + delta)
        case = self.case(('19600',), (('10000', '14000'),))
        with self.assertRaisesRegex(ValueError, 'positive.*ordinary'):
            signed.MissouriSignedGainPolicy(case, self.single_year)
