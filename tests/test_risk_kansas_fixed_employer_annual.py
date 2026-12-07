"""Compare dated Kansas savings through the same annual ledger at two prices."""

from dataclasses import replace
from decimal import localcontext
from unittest import TestCase

from contribution_policy import quote_workplace

from legacy_risk_fixture import legacy_risk_fixture
from risk_engine.kansas_savings_annual import KansasDatedSavingsModel, KansasOwnerElection
from risk_engine.native_annual import price_path
from risk_engine.scenario import Scenario, load_scenario
from state_policy import KANSAS_PLANNING_POLICY


SINGLE = (KansasOwnerElection(63, 9_888_000, 600_000, 200_000),)
JOINT = (
    KansasOwnerElection(63, 9_270_000, 600_000, 200_000),
    KansasOwnerElection(61, 6_180_000, 300_000, 120_000),
)
RETURNS = ((0., .05, 0., 0.), (0., 0., 0., 0.))


class KansasFixedEmployerAnnualTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the published federal chart from the approved workbook."""
        cls.source = load_scenario(legacy_risk_fixture(use_override=False))

    def scenario(self, owners: tuple[KansasOwnerElection, ...]) -> Scenario:
        """Start at the frozen Kansas working and retired years."""
        single = len(owners) == 1
        payroll_wages = [owner.nominal_gross_wages_cents / 100 for owner in owners]
        years = []
        for offset, old in enumerate(self.source.years[:2], start=1):
            working = offset == 1
            wages = payroll_wages if working else [0.] * len(owners)
            projection = {
                **old.projection, 'A': offset, 'B': 2026 + offset, 'C': 62 + offset,
                'D': 0 if single else 60 + offset, 'E': 'Working' if working else 'Retired',
                'F': 'Single' if single else 'MFJ', 'G': 1.02**offset, 'H': 1.02**offset,
                'I': sum(wages), 'J': 0, 'K': 0, 'L': 0, 'N': 0, 'O': 0, 'AG': 0,
                'AW': 35_000, 'AX': 0, 'AY': 0, 'BT': wages[0], 'BU': 0 if single else wages[1],
            }
            health = {**old.health, **dict.fromkeys('KLMNOP', 0)}
            years.append(replace(old, year=2026 + offset, projection=projection, health=health))
        opening = {**self.source.opening_projection, **dict.fromkeys(('AG', 'AK', 'BC', 'BD', 'BG', 'BW', 'BY'), 0),
                   'B': 2026, 'BE': 50_000}
        opening_roth = {cell: 0 for cell in self.source.opening_roth}
        inputs = {**self.source.inputs, **dict.fromkeys((27, 31, 34, 35, 44, 46, 47, 63, 64, 65, 66, 68, 98,
                                                        101, 116, 117, 127, 128), 0),
                  8: 62, 9: 0 if single else 60, 10: 64, 14: .02, 45: 70, 53: 64, 54: 999, 67: 73,
                  32: sum(owner.opening_employee_cents for owner in owners) / 100,
                  33: sum(owner.opening_employer_cents for owner in owners) / 100,
                  130: 2026, 132: .02, 136: 'KS', 137: 'Single' if single else 'Joint'}
        return replace(self.source, state_policy=KANSAS_PLANNING_POLICY, years=tuple(years),
                       inputs=inputs, opening_projection=opening, opening_roth=opening_roth)

    def model(self, owners: tuple[KansasOwnerElection, ...], **confirmed: bool) -> KansasDatedSavingsModel:
        """Bind the confirmed owner, 2027 and Kansas facts for these private fixtures."""
        profile = 'Single' if len(owners) == 1 else 'MFJ'
        facts = {'full_year_residence': True, 'standard_deduction': True, 'matching_capital_basis': True} | confirmed
        return KansasDatedSavingsModel(self.scenario(owners), year=2027, filing_status=profile, owners=owners, **facts)

    def test_base_and_selected_path_reconcile_wages_each_tax_and_year_end_deposits(self) -> None:
        """Reprice confirmed opening-dollar targets on each path without changing nominal wages."""
        for owners, inflation, employee, employer, ordinary, fica, fed, kansas, close in (
            (SINGLE, .02, 6_120, 2_040, 92_760, 7_564.32, 11_296.70, 4_376.321, 60_660),
            (SINGLE, .04, 6_240, 2_080, 92_640, 7_564.32, 11_270.30, 4_369.625, 60_820),
            (JOINT, .02, 9_180, 3_264, 145_320, 11_819.25, 13_749.40, 6_452.008, 64_944),
            (JOINT, .04, 9_360, 3_328, 145_140, 11_819.25, 13_709.80, 6_441.964, 65_188),
        ):
            with self.subTest(filing=len(owners), inflation=inflation):
                base = self.model(owners)
                model = base if inflation == .02 else price_path(base, (inflation, inflation))
                working, retired = model.run(RETURNS, audit=True).years
                assert working.audit is not None and retired.audit is not None
                projection = working.audit['Projection']
                state_taxable = ordinary - (12_765 if len(owners) == 1 else 26_560)
                for column, expected in {'J': employee, 'L': employer, 'AK': ordinary, 'AR': fica, 'AS': state_taxable,
                                         'AT': kansas, 'AV': fed + kansas + fica, 'BE': close, 'W': 0}.items():
                    self.assertAlmostEqual(projection[column], expected, places=6, msg=column)
                self.assertAlmostEqual(working.audit['Cash_Flow']['AB'], ordinary, places=6)
                retirement = retired.audit['Projection']
                self.assertAlmostEqual(retirement['BE'], close - retirement['W'] - retirement['AA'], places=6)
                self.assertNotIn('L', retired.audit['Projection'])
                pay = model._payroll_for_period(model.periods[0])
                assert pay is not None
                expected = (204_000, 122_400) if inflation == .02 else (208_000, 124_800)
                self.assertEqual(pay.fixed_employer_cents_by_owner, expected[:len(owners)])

    def test_binds_each_owner_and_refuses_unsupported_facts(self) -> None:
        """Refuse stale payroll identity and unconfirmed Kansas classifications."""
        original = self.scenario(JOINT)
        facts = dict(year=2027, filing_status='MFJ', full_year_residence=True, standard_deduction=True,
                     matching_capital_basis=True)
        for changed, reason in (
            ((JOINT[0], replace(JOINT[1], year_end_age=62)), 'owner ages'),
            ((JOINT[0], replace(JOINT[1], nominal_gross_wages_cents=6_180_001)), 'nominal wages'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, reason):
                KansasDatedSavingsModel(original, owners=changed, **facts)
        for field in ('full_year_residence', 'standard_deduction', 'matching_capital_basis'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'Confirm Kansas'):
                self.model(JOINT, **{field: False})
        wrong_state = replace(original, state_policy=self.source.state_policy)
        with self.assertRaisesRegex(ValueError, 'Kansas planning policy'):
            KansasDatedSavingsModel(wrong_state, owners=JOINT, **facts)
        unsupported = replace(original, inputs={**original.inputs, 34: 100})
        with self.assertRaisesRegex(ValueError, 'outside this Kansas savings scope'):
            KansasDatedSavingsModel(unsupported, owners=JOINT, **facts)

    def test_prices_elections_to_cents_independently_of_the_caller(self) -> None:
        """Preserve confirmed cents even under a caller's lower decimal precision."""
        owner = replace(SINGLE[0], opening_employee_cents=601_234, opening_employer_cents=201_234)
        with localcontext() as caller:
            caller.prec = 4
            quote = quote_workplace(2027, owner.workplace_at_price(1.025))
            self.assertEqual(quote.employee_traditional_cents, 616_265)
            self.assertEqual(quote.fixed_employer_traditional_cents, 206_265)
            model = self.model((owner,))
            pay = model._payroll_for_period(model.periods[0])
            assert pay is not None
            self.assertEqual(pay.traditional_deferral, 6_132.59)
            self.assertEqual(pay.fixed_employer_cents_by_owner, (205_259,))

    def test_refuses_a_projection_phase_from_a_different_retirement_age(self) -> None:
        """Bind the working year and the first retired year to the active plan."""
        original = self.scenario(SINGLE)
        working, retired = original.years
        stale_age = replace(retired, projection=retired.projection | {'C': 65})
        cases = (
            ('earlier retirement', replace(original, inputs=original.inputs | {10: 63})),
            ('later retirement', replace(original, inputs=original.inputs | {10: 65})),
            ('stale age', replace(original, years=(working, stale_age))),
        )
        for name, source in cases:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'active retirement age'):
                KansasDatedSavingsModel(source, year=2027, filing_status='Single', owners=SINGLE,
                                       full_year_residence=True, standard_deduction=True,
                                       matching_capital_basis=True)

    def test_selected_price_respects_the_fixed_deposit_limit_without_clipping_employer(self) -> None:
        """Keep an unaccepted employee election in cash and withhold a newly ineligible path."""
        owner = replace(SINGLE[0], opening_employer_cents=7_300_000)
        base = self.model((owner,))
        working = base.run(RETURNS, audit=True).years[0]
        assert working.audit is not None
        self.assertEqual(working.audit['Projection']['J'], 540)
        self.assertEqual(working.audit['Projection']['L'], 74_460)
        self.assertEqual(working.audit['Cash_Flow']['AB'], 98_340)
        with self.assertRaisesRegex(ValueError, 'Confirmed fixed employer deposit exceeds'):
            price_path(base, (.04, .04)).run(RETURNS)

    def test_prices_deposit_cents_at_spreadsheet_precision(self) -> None:
        """Agree at a half-cent and preserve amounts below it that the sheet can distinguish."""
        owner = replace(SINGLE[0], opening_employee_cents=100, opening_employer_cents=100)
        for price, expected in ((1.0049, 100), (1.005, 101), (1.0050000000000001, 101), (1.0200000000001, 102)):
            with self.subTest(price=price):
                result = quote_workplace(2027, owner.workplace_at_price(price))
                self.assertEqual(result.employee_traditional_cents, expected)
                self.assertEqual(result.fixed_employer_traditional_cents, expected)
        for price in (1.0200000000002, 1.0777835929938603):
            with self.subTest(price=price), self.assertRaisesRegex(ValueError, 'whole-basis-point'):
                owner.workplace_at_price(price)

    def test_refuses_retired_payroll_left_in_the_base_and_trial_sources(self) -> None:
        """Withhold a retirement year that would reuse stale payroll or employer cash."""
        original = self.scenario(SINGLE)
        active, retired = original.years
        for carried_values in ({'L': 2500}, {'I': 10_000, 'J': 1000, 'BT': 10_000}):
            with self.subTest(carried_values=carried_values):
                source = replace(original, years=(active, replace(retired, projection=retired.projection | carried_values)))
                base = KansasDatedSavingsModel(source, year=2027, filing_status='Single', owners=SINGLE,
                                               full_year_residence=True, standard_deduction=True,
                                               matching_capital_basis=True)
                for model in (base, price_path(base, (.04, .04))):
                    with self.assertRaisesRegex(ValueError, 'Remove payroll amounts from retired year 2028'):
                        model.run(RETURNS)
