"""Rebuild Missouri dated and named donor workbooks on the exact protected source."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import input_order
from missouri_age65_binding import BINDING, RETIREMENT_LAYOUT, read_shared_age65_layout
from missouri_age65_followup_workbook import build_missouri_shared_aged_horizon_donor
from missouri_age65_intervals import prepare_missouri_age65_draw_certificate
from missouri_fixed_batch import MissouriFixedTrialControls, prepare_missouri_fixed_batch
from missouri_market_path import MissouriMarketCase, prepare_missouri_market_case
from missouri_market_trials import (
    MissouriMarketTrials, expected_missouri_market_trial, prepare_missouri_market_trials, verify_missouri_market_trial,
)
from missouri_reauthor import author_reusable_missouri_named_source
from missouri_reusable_trial import author_missouri_reusable_trial1
from missouri_trial1_proof import CONTEXT, NAMED, NAMED_LEDGER, RECEIPT
import test_risk_missouri_aged_horizon as dated
from test_risk_ordered_state_catalog_preflight import build
from test_risk_six_state_retirement_source import OPTION
from workbook_recalc import recalculate
from xlsx_read import Workbook
from xlsx_values import write_values


_STRESSES = (*range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
_CALC = environ.get('SOFFICE_BIN') or which('soffice')


def digest(path: Path) -> str:
    """Read the exact fixture hash before using its proof."""
    return sha256(path.read_bytes()).hexdigest()


def build_prepared_source(scratch: Path) -> Path:
    """Compile the strict shared workbook and enter its two fictional profiles."""
    source = build(scratch / 'compiled', OPTION)
    prepared = scratch / 'prepared.xlsx'
    inputs = {
        **dated.SINGLE_INPUTS, **dated.JOINT_INPUTS, 'B4': 3, 'B131': 0,
        **{f'{column}{row}': None for row in range(75, 83) for column in 'ABC'},
    }
    write_values(source, prepared, {input_order.SHEET: input_order.fixture_entries(inputs)})
    return prepared


def author_dated_and_named(
    common: Path, scratch: Path, profile: str,
) -> tuple[Path, Path, Path, MissouriMarketTrials]:
    """Authorize the authentic five-year fiscal facts and selected market source."""
    single = profile == 'Single'
    slot = 1 if single else 2
    nominal, aged, named = (scratch / f'{profile.lower()}-{name}.xlsx' for name in ('source', 'aged', 'named'))
    write_values(common, nominal, {input_order.SHEET: {'B4': slot}, 'Risk_Trials': {'B3': 1}})
    models = dated.MissouriAgedHorizonTests
    models.setUpClass()
    base, fiscal = models.ex, models.cases
    earlier = (base.single_2027, base.single_2028) if single else (base.joint_2027, base.joint_2028)
    facts29, later = fiscal.joint_2029, models.joint_years
    if single:
        facts29 = replace(facts29, year_end_ages=(66,), healthcare_by_owner=(Decimal('1499.99'),))
        later = tuple(replace(year, year_end_ages=(67 + index,), healthcare_by_owner=(Decimal(1600 + index * 200),),
                              access=Decimal(0)) for index, year in enumerate(later))
    access28 = Decimal(0 if single else 60000)
    access29 = Decimal(0 if single else 55000)
    build_missouri_shared_aged_horizon_donor(nominal, aged, fiscal.policy, *earlier, facts29, later,
                                            access_2028=access28, access_2029=access29, retirement=True)
    certificate = prepare_missouri_age65_draw_certificate(
        nominal, fiscal.policy.prior, *earlier, access_2028=access28, expected_layout=RETIREMENT_LAYOUT,
    )
    case = prepare_missouri_market_case(nominal, certificate, fiscal.policy, facts29, later, access_2029=access29)
    fixed = prepare_missouri_fixed_batch(
        nominal, aged, case, (1, 2), MissouriFixedTrialControls(2026, Decimal(1), False),
        approved_aged_sha256=sha256(aged.read_bytes()).hexdigest(),
    )
    request = prepare_missouri_market_trials(nominal, fixed, _STRESSES, confirm_gross_healthcare=True, retirement=True)
    author_reusable_missouri_named_source(nominal, aged, request, named)
    return nominal, aged, named, request


class MissouriRetirementSourceAuthorizationTests(TestCase):
    def test_builds_both_named_sources_and_rejects_substituted_donor(self) -> None:
        """Compile the protected layout and bind each fictional filing donor afresh."""
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            prepared = build_prepared_source(scratch)
            self.assertEqual(read_shared_age65_layout(prepared, retirement=True), RETIREMENT_LAYOUT)
            verified = []

            def author_from_snapshots(
                case: MissouriMarketCase, source: Path, donor: Path, proof: Path, *, named: bool,
            ) -> None:
                self.assertNotEqual(scratch, proof.parent)
                self.assertEqual((source.parent, donor.parent), (proof.parent, proof.parent))
                verified.append((digest(source), digest(donor)))
                author_missouri_reusable_trial1(case, source, donor, proof, named=named)

            with patch('missouri_reauthor.author_missouri_reusable_trial1', side_effect=author_from_snapshots):
                entries = [author_dated_and_named(prepared, scratch, profile) for profile in ('Single', 'Joint')]
            self.assertEqual(verified, [(digest(source), digest(donor)) for source, donor, *_ in entries])
            for slot, (common, aged, named, request) in enumerate(entries, 1):
                with self.subTest(slot=slot), Workbook(named) as workbook:
                    self.assertEqual(workbook[CONTEXT]['B2'].value, digest(common))
                    self.assertEqual(workbook[BINDING]['B2'].value, digest(common))
                    self.assertEqual(workbook[RECEIPT]['B3'].value, digest(aged))
                    self.assertEqual(workbook[RECEIPT]['B4'].value, NAMED)
                    self.assertEqual(workbook[CONTEXT]['B6'].value, slot)
                    self.assertEqual(workbook[CONTEXT]['B8'].value, 1000)
                    witnesses = [workbook[CONTEXT][f'I{row}'].formula or '' for row in range(3, 159)]
                    self.assertTrue(any("Asset_Allocation'!B6=0.075" in formula for formula in witnesses))
                    opposite = entries[2 - slot][1]
                    refused = scratch / 'refused.xlsx'
                    with self.assertRaisesRegex(ValueError, 'identical dated source and donor'):
                        author_reusable_missouri_named_source(common, opposite, request, refused)
                    self.assertFalse(refused.exists())

    @skipUnless(_CALC, 'Use LibreOffice Calc for the assembled trial check')
    def test_named_trials_match_the_independent_cash_results(self) -> None:
        """Recalculate both prepared filing paths and compare all five displayed years."""
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            prepared = build_prepared_source(scratch)
            saved = scratch / 'saved'
            saved.mkdir()
            trial = 2
            for profile in ('Single', 'Joint'):
                with self.subTest(profile=profile):
                    _, _, named, request = author_dated_and_named(prepared, scratch, profile)
                    selected = scratch / f'{profile.lower()}-selected.xlsx'
                    write_values(named, selected, {
                        'Risk_Trials': {'B3': trial},
                        'Risk_Settings': {'B30': 2026, 'B31': 1, 'B32': 0},
                    })
                    witness = expected_missouri_market_trial(request, trial)
                    result = verify_missouri_market_trial(request, witness).result
                    calculated = recalculate(selected, saved, scratch / f'calc-{profile}', str(_CALC), 300)
                    with Workbook(calculated) as book:
                        self.assertIs(book[CONTEXT]['B5'].value, True)
                        self.assertEqual(book['Market_Paths']['D3'].value, 6)
                        self.assertEqual(book['Market_Paths']['J3'].value, 'OK')
                        self.assertIs(book[RECEIPT]['B9'].value, True)
                        self.assertEqual(book[RECEIPT]['B10'].value, trial)
                        ledger = book[NAMED_LEDGER]
                        owner = request._fixed._case.traditional_owner - 1
                        for row, entry in enumerate(result.years, 9):
                            cash = entry.settlement
                            values = (
                                entry.rates.year, entry.rates.inflation, entry.rates.traditional_return,
                                cash.opening.owners[owner].balance,
                                Decimal(cash.funding.owner_draw_cents[owner]).scaleb(-2),
                                cash.funding.quote.cash_tax_due, cash.prior_bills_paid + cash.current_bills_paid,
                                entry.closing.owners[owner].balance, entry.closing.cash,
                                entry.closing.tax_payable, entry.closing.bills_payable, trial,
                            )
                            for column, expected in zip('ABCDEFGHIJKL', values, strict=True):
                                cell = f'{column}{row}'
                                actual = ledger[cell].value
                                self.assertIn(type(actual), (int, float), (profile, cell, actual))
                                self.assertLessEqual(abs(Decimal(str(actual)) - Decimal(str(expected))),
                                                     Decimal('1e-8'), (profile, cell, actual, expected))
