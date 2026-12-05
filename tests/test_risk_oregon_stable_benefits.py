"""Reconcile the Oregon benefit lane through the shared ordered workbook."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from fixtures import COMMON
from oregon_native_market_fixtures import ordered_overrides
from test_risk_ordered_state_catalog_preflight import OPTION, SOFFICE, build, calculate
from test_risk_oregon_ordered_marketplace import edit_state_cell
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


def fixture(*, traditional: float = 12_000, social_security: float = 18_000,
            trial: int = 1) -> dict[str, dict]:
    """Use an ordinary one-year Single plan with an at-par taxable account."""
    edits = ordered_overrides('single', 1)
    edits['Inputs'].update({
        'E8': 61, 'E9': 59, 'E10': 62, 'E12': 0, 'E13': 0, 'E14': 0, 'E25': 2_000,
        'E26': traditional, 'E37': 29_000, 'E44': social_security, 'E45': 62,
        'E51': 2_000, 'E53': 62, 'E104': 126, 'E105': 126,
    })
    edits['Asset_Allocation'].update(COMMON['Asset_Allocation'])
    edits['State Details'].update(E12=0, E14=0)
    edits['Risk_Settings'].update(B31=0, B32=0)
    edits['Risk_Trials']['B3'] = trial
    return edits


def independent_settlement() -> tuple[Decimal, Decimal, Decimal]:
    """Derive the first funded cent using Oregon's 2026 LRO forecast basis."""
    # With $18,000 of benefits and no other income apart from this draw,
    # provisional income is at most $9,000 + $12,000, so federal tax is zero.
    # Gross benefits exceed Oregon's $7,500 retirement-income credit cap.
    rate = Decimal('.0675')
    deduction, bracket_floor, prior_tax, credit = map(Decimal, (2910, 4550, 216, 263))
    cash_gap = Decimal(29_000 - 18_000 - 2_000)
    offset = prior_tax - (deduction + bracket_floor) * rate - credit
    draw = ((cash_gap + offset) / (1 - rate)).quantize(Decimal('.01'), rounding=ROUND_CEILING)
    state_tax = draw * rate + offset
    assert draw - state_tax >= cash_gap > draw - state_tax - Decimal('.01') * (1 - rate)
    return draw, state_tax, draw - state_tax - cash_gap


def calculate_mismatched_benefit(source: Path, root: Path) -> Path:
    """Corrupt the protected trial mirror after writing the ordinary fixture."""
    directory = root / 'wrong-trial-benefit'
    directory.mkdir()
    ordinary, altered, saved = (directory / name for name in ('ordinary.xlsx', 'altered.xlsx', 'saved'))
    prepare_xlsx(source, ordinary, fixture())
    edit_state_cell(ordinary, altered, 'B44', formula='9000', sheet='Trial_Inputs')
    saved.mkdir()
    return recalculate(altered, saved, directory / 'profile', str(SOFFICE), 360)


class OregonStableBenefitSegmentTests(TestCase):
    """Test positive benefit cash and fail closed outside the proved segment."""

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for the Oregon workbook proof')
    def test_ordered_base_and_selected_trial_use_the_same_oregon_settlement(self) -> None:
        """Reconcile the actual disposable package in both projection routes."""
        draw, state_tax, deposit = independent_settlement()
        with TemporaryDirectory(prefix='oregon-stable-benefit-') as tmp:
            root = Path(tmp)
            source = build(root / 'build', OPTION)
            supported = calculate(source, root, 'supported', fixture())
            with Workbook(supported) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                for prefix in ('', 'Trial_'):
                    projection = book[prefix + 'Projection']
                    expected = {'N': 18_000, 'AI': 0, 'V': 2_000, 'W': draw, 'AN': 0,
                                'AT': state_tax, 'AV': state_tax, 'BC': deposit, 'BD': deposit,
                                'BE': Decimal(12_000) - draw, 'BR': 0}
                    for column, amount in expected.items():
                        cell = f'{column}6'
                        self.assertAlmostEqual(projection[cell].value, float(amount), places=6,
                                               msg=f'{prefix}Projection!{cell}')
                    self.assertEqual(book[prefix + 'Cash_Flow']['AO6'].value, 18_000)
            refusals = {'federal-boundary': fixture(traditional=16_000.01),
                        'possible-credit': fixture(social_security=7499.99)}
            with ThreadPoolExecutor(max_workers=2) as work:
                results = {name: work.submit(calculate, source, root, name, edits)
                           for name, edits in refusals.items()}
                wrong_trial = work.submit(calculate, source, root, 'wrong-trial', fixture(trial=2204))
                wrong_benefit = work.submit(calculate_mismatched_benefit, source, root)
                for name, result in results.items():
                    with self.subTest(name=name), Workbook(result.result()) as book:
                        self.assertIn('benefits untaxed', book['Inputs']['B147'].value)
                        self.assertEqual(book['Inputs']['B70'].value, 0)
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                with Workbook(wrong_trial.result()) as book:
                    self.assertEqual(book['Inputs']['B147'].value, 'OK')
                    self.assertIn('Choose trial 1', book['Market_Paths']['AL4'].value)
                    self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                with Workbook(wrong_benefit.result()) as book:
                    self.assertEqual(book['Inputs']['B147'].value, 'OK')
                    self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                    self.assertEqual(book['Risk_Trials']['C7'].value, 0)
