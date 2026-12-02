"""Exhaust nearby requests independently and reconcile the worksheet's selection."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from decimal import Decimal
from math import ceil, floor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from model_plan import _arguments
from oregon_combined_credit_quote import SHEET as QUOTE
from oregon_combined_credit_search import SCHEMA, SHEET
import test_risk_oregon_combined_credit_quote as quote_tests
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_ordered_state_catalog_preflight import build, calculate
from xlsx_read import Workbook


OPTION = '--test-oregon-combined-credit-funding'
UNIT = Decimal('.0001')
CENT = Decimal('.01')


def decimal(value: float | int | str) -> Decimal:
    """Use the entered decimal facts rather than their binary floats."""
    return Decimal(str(value))


@dataclass(frozen=True, slots=True)
class Cash:
    """Supply one year of tightly bounded account and spending facts."""

    quote: quote_tests.Case
    mandatory: Decimal
    ira: Decimal
    brokerage: Decimal = Decimal(0)
    spending: Decimal = Decimal(0)
    income: Decimal = Decimal(30_000)
    prior_tax: Decimal = Decimal('123.125')

    def overrides(self) -> dict:
        """Keep raw IRA payout automatic and enter the tested cash facts."""
        inputs = self.quote.overrides()
        inputs[QUOTE].pop('B23')
        inputs[SHEET] = {f'B{row}': float(amount) for row, amount in enumerate(
            (self.income, self.spending, self.prior_tax, self.brokerage, self.ira, self.mandatory), 14,
        )}
        return inputs


class OregonCombinedCreditSearchTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Initialize the independent annual quote used for direct replay."""
        cls.reference = quote_tests.OregonCombinedCreditQuoteTests()
        cls.reference.setUpClass()

    def test_distinct_preview_option(self) -> None:
        """Select automatic funding with a separate authoring flag."""
        args = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(args.test_oregon_combined_credit_funding)
        self.assertFalse(args.test_oregon_combined_credit_quote)
        self.assertFalse(args.test_ordered_state_catalog_marketplace_native)

    def candidate(self, cash: Cash, request: Decimal) -> tuple[Decimal, Decimal, Decimal, dict[str, float]]:
        """Price each actual draw independently, with premium cash entering once."""
        taxable = min(cash.brokerage, max(Decimal(0), request-cash.mandatory))
        ira = min(cash.ira, max(cash.mandatory, request-taxable))
        taxes = self.reference.expected(replace(cash.quote, draw=float(ira)))
        margin = cash.income+taxable+ira-cash.spending-cash.prior_tax+decimal(taxes['B7'])-decimal(taxes['B11'])
        return margin, taxable, ira, taxes

    def direct(self, cash: Cash) -> tuple[Decimal, tuple[Decimal, Decimal, Decimal, dict[str, float]]]:
        """Find the answer by exact cents and account endpoints without binary search."""
        end = cash.ira+cash.brokerage
        requests = {Decimal(0), cash.mandatory, cash.mandatory+cash.brokerage, end}
        requests.update(Decimal(rank)*CENT for rank in range(floor(cash.mandatory*100)+1, ceil(end*100)))
        best = None
        for request in sorted(requests):
            quote = self.candidate(cash, request)
            if best is None or quote[0] > best[1][0]:
                best = request, quote
            if quote[0] >= 0:
                break
        assert best is not None
        return best

    def around(self, cash: Cash, request: str, offset: str) -> Cash:
        """Set a nominal spending target to a verified four-decimal input."""
        available = self.candidate(cash, decimal(request))[0]
        return replace(cash, spending=(available+decimal(offset)).quantize(UNIT))

    @skipUnless(SOFFICE, 'LibreOffice is needed for Oregon combined funding')
    def test_certified_funding_matches_independent_direct_replay(self) -> None:
        """Exercise both sides of the chart and ACA cutoff and a numerical refusal."""
        chart = Cash(replace(quote_tests.JOINT, ordinary=26_620), decimal('1999.97'), decimal('2000.03'))
        decline = Cash(replace(quote_tests.JOINT, year=2028, ordinary=27_615), decimal('1999.97'), decimal('2000.03'))
        fractional = Cash(quote_tests.FRACTIONAL_JOINT, decimal('65778.50'), decimal('65778.558'), decimal('.037'))
        above = replace(fractional, ira=decimal('65778.568'))
        single = Cash(quote_tests.SINGLE, decimal('53839.95'), decimal('53840.03'))
        upper = Cash(replace(quote_tests.PROJECTED_SINGLE, ordinary=131_405), decimal('1999.95'), decimal('2000.23'))
        self.assertGreater(self.candidate(chart, decimal('2000.01'))[3]['B9']
                           -self.candidate(chart, decimal('2000'))[3]['B9'], .20)
        samples = {
            'chart-funded': (self.around(chart,'2000','-.001'), decimal('2000'), True),
            'chart-best-shortfall': (self.around(chart,'2000','.001'), decimal('2000'), False),
            'fractional-cutoff': (self.around(fractional,'65778.595','-.001'), decimal('65778.595'), True),
            'fractional-cutoff-shortfall': (self.around(above,'65778.59','.001'), decimal('65778.59'), False),
            'single-cutoff-funded': (self.around(single,'53840','-.001'), decimal('53840'), True),
            'capped-upper-chart': (self.around(upper,'2000.06','-.001'), decimal('2000.06'), True),
        }
        prior = self.candidate(decline, decimal('2000'))[0]
        after = self.candidate(decline, decimal('2000.01'))[0]
        self.assertGreater(after-prior, decimal('.40'))
        samples['chart-drop-funds'] = (self.around(decline, '2000.01', '-.10'), decimal('2000.01'), True)
        uncertain = self.around(chart,'2000','0')
        self.assertAlmostEqual(float(self.candidate(uncertain, decimal('2000'))[0]), 0, places=7)
        with TemporaryDirectory(prefix='oregon-combined-funding-') as directory:
            root = Path(directory)
            source = build(root/'draft', OPTION)
            overrides = {key: item.overrides() for key, (item, _, _) in samples.items()} | {'uncertain': uncertain.overrides()}
            with ThreadPoolExecutor(max_workers=2) as workers:
                pending = {key: workers.submit(calculate, source, root, key, values) for key, values in overrides.items()}
                outputs = {key: job.result() for key, job in pending.items()}
            for key, (item, selected, funded) in samples.items():
                with self.subTest(key=key), Workbook(outputs[key]) as book:
                    request, (margin, brokerage, ira, taxes) = self.direct(item)
                    self.assertEqual(request, selected)
                    self.assertEqual(margin >= 0, funded)
                    funding = book[SHEET]
                    self.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
                    self.assertEqual(funding['B5'].value, 'Funded' if funded else 'Unfunded')
                    self.assertEqual(book['Inputs']['B70'].value, 0)
                    self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                    if key == 'capped-upper-chart':
                        bank = book['Oregon Funding Calc']
                        self.assertTrue(bank['B14'].value)
                        self.assertEqual(bank['L17'].value, 200001)
                    for row, expected in zip(range(6, 11), (request, brokerage, ira, margin, max(0,-margin)), strict=True):
                        self.assertAlmostEqual(funding[f'B{row}'].value, float(expected), places=7)
                    for cell, expected in taxes.items():
                        self.assertAlmostEqual(book[QUOTE][cell].value, expected, places=7)
            with Workbook(outputs['uncertain']) as book:
                self.assertIn('too close', book[SHEET]['B5'].value)
                self.assertIsNone(book[SHEET]['B6'].value)
                self.assertIsNone(book[QUOTE]['B7'].value)
