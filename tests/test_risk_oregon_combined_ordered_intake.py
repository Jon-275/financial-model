"""Reconcile real ordered forms and the independent combined credit path."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

from fixtures import COMMON
import input_order
from model_plan import _arguments
import oregon_combined_credit_path as path
import oregon_combined_credit_settlement as settlement
from oregon_combined_ordered_intake import read_intake
from oregon_dated_settlement import FORECAST
from package_macro import package_macro
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.tax import TaxInputs
import test_risk_oregon_signed_funding as signed
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_ordered_state_catalog_preflight import build, calculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, sheet_parts


OPTION = '--test-ordered-state-catalog-combined-credit-intake'
PATH_OPTION = '--test-oregon-combined-credit-path'


def money(value: object) -> Decimal:
    """Represent the nominal fixture amount as a decimal."""
    return Decimal(str(value))


@dataclass(frozen=True, slots=True)
class Sample:
    """Use independent nominal figures and elected options for both tax years."""

    filing: str
    ages: tuple[int, int | None]
    owner: int
    brokerage: float
    ira: float
    yearly: tuple[tuple[float, float, float, float, int], ...]

    def source_edits(self) -> dict[str, dict]:
        """Author scenario 2 on the real ordered form, leaving scenario 1 unrelated."""
        joint = self.filing == 'Joint'
        opening = self.ages[0]-1
        scenario = COMMON['Inputs'] | {
            'D8': opening, 'D9': self.ages[1]-1 if joint else 0, 'D10': opening+1, 'D14': .01, 'D16': 1,
            'D25': self.brokerage, 'D26': self.ira, 'D37': 30_500 if joint else 19_000,
            'D51': self.brokerage, 'D52': 31_000 if joint else 21_000, 'D53': opening+2,
            'D59': 0, 'D87': opening+1, 'D88': opening+2, 'D97': self.owner,
            'D101': 1, 'D102': 1, 'D103': int(joint), 'D104': 65, 'D105': 65,
            'D106': 10_000 if joint else 12_000, 'D107': 2_000 if joint else 0,
            'D112': 0 if joint else 100, 'D113': 0, 'D114': 0, 'D115': 0, 'D116': 0, 'D117': 0,
            'D118': 13_000 if joint else 0, 'D119': 11_400 if joint else 12_000, 'D120': 0,
            'D124': 0, 'D127': 0, 'D136': 'OR', 'D137': self.filing,
        }
        selected = {f'E{key[1:]}': value for key,value in scenario.items() if key.startswith('D')}
        event = ({'A75': 'Fictional repair', 'B75': 2028, 'C75': 30} if not joint else {})
        state = {'E6': 1, 'E7': 0 if joint else None, 'E8': 1, 'E9': 1 if joint else None,
                 'E17': 1, 'E18': self.ages[0], 'E19': self.ages[1], 'E20': 1}
        return {'Inputs': selected | {'B4': 2, 'B130': 2026, 'B131': 0, 'B132': .02} | event,
                'State Details': state, 'Asset_Allocation': COMMON['Asset_Allocation'].copy()}


SINGLE = Sample('Single',(63,None),1,100.0125,15_000,(
    (21_210,31_532,12_240,12_240,0),
    (21_422.1,32_001.343,12_484.8,12_484.8,0),
))
JOINT = Sample('Joint',(61,62),2,250.0375,20_000,(
    (31_310,43_045,10_200,11_628,0),
    (31_623.1,43_597.85,12_484.8,13_525.2,1),
))


class OregonOrderedCombinedIntakeTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use independently read federal rates from the fictional reference workbook."""
        signed.OregonSignedFundingTests.setUpClass()

    def test_intake_mode_is_separate(self) -> None:
        """Do not reuse or silently broaden the shared native CLI."""
        options = _arguments((OPTION,'template.xlsx','plan.json'))
        self.assertTrue(options.test_ordered_state_catalog_combined_credit_intake)
        self.assertFalse(options.test_ordered_state_catalog_marketplace_native)

    def expected_years(
        self, sample: Sample, *, first_year_inflation: float = .01,
        ira_returns: tuple[Decimal, Decimal] = (Decimal(0), Decimal(0)),
    ) -> Iterator[dict[int, str | float]]:
        """Independently price the fixture and carry its actual liabilities and balances."""
        joint = sample.filing == 'Joint'
        filing = 'MFJ' if joint else 'Single'
        basis, ira = map(money,(sample.brokerage,sample.ira))
        prior_tax = prior_cost = Decimal(0)
        for elapsed,(income,expenses,actual,benchmark,spouse_flag) in enumerate(sample.yearly):
            year = 2027+elapsed
            age = sample.ages[0]+elapsed
            spouse = sample.ages[1]+elapsed if joint else None
            inflation = first_year_inflation*elapsed
            fpl = (21_640 if joint else 15_960)*(1+inflation)
            federal = signed.OregonSignedFundingTests.tables.for_year(year,0,1+inflation,filing,age,spouse or 0)
            pricer = OregonCandidatePricer(year=year,filing_status=filing,federal_tax=federal,income=TaxInputs(income),
                primary_age=age,spouse_age=spouse,aca_actual=actual,aca_benchmark=benchmark,aca_fpl=fpl,
                income_forecast=FORECAST if elapsed else None)
            cash = FundingInputs(cash_income=income,required_spending=float(money(expenses)+prior_cost),hsa_paid=0,
                opening_tax_payable=float(prior_tax),taxable_available=float(basis),traditional_available=float(ira),
                roth_available=0,mandatory=0,headroom=0,opening_traditional=float(ira),basis_ratio=1,
                requested_conversion=0,order=1,conversion_allowed=False,aca_actual=actual,aca_benchmark=benchmark,aca_fpl=fpl)
            coverage = OregonMarketplaceCoverage(year=year,primary_full_year=True,spouse_full_year=bool(spouse_flag))
            facts = OregonIraFundingFacts(traditional_owner=sample.owner,primary_year_end_age=age,
                                          spouse_year_end_age=spouse,nonpension_household_income=income)
            result = solve_oregon_ira_credit_funding(pricer,cash,facts,marketplace_coverage=coverage,
                first_year_inflation=inflation if elapsed else None)
            draw = result.funding
            available = money(income)+money(draw.taxable_draw)+money(draw.traditional_draw)+money(draw.tax.premium_credit)
            due_tax = prior_tax+money(draw.tax.tax_due)
            paid_tax = min(due_tax,available)
            old_paid = min(prior_cost,available-paid_tax)
            bills_paid = min(money(expenses),available-paid_tax-old_paid)
            residual = available-paid_tax-old_paid-bills_paid
            prior_tax = due_tax-paid_tax
            prior_cost = prior_cost-old_paid+money(expenses)-bills_paid
            basis += residual-money(draw.taxable_draw)
            ira = (ira-money(draw.traditional_draw))*(1+ira_returns[elapsed])
            amounts = {row:float(value) for row,value in (
                (6,year),(13,draw.tax.premium_credit),(14,result.retirement_credit.credit),(15,draw.tax.tax_due),
                (17,paid_tax),(19,old_paid),(20,expenses),(21,bills_paid),(22,prior_tax),(23,prior_cost),
                (30,draw.taxable_draw),(32,basis),(34,draw.traditional_draw),(35,ira),(36,draw.tax.oregon.income_tax),
            )}
            yield {5:'Funded' if draw.funded else 'Unfunded',**amounts}

    def reconcile(self, work: Workbook, sample: Sample) -> None:
        """Compare the independent figures against each staged worksheet settlement."""
        for sheet, amounts in zip((settlement.SHEET,path.SETTLEMENT),self.expected_years(sample),strict=True):
            settled = work[sheet]
            self.assertEqual(settled['B5'].value,amounts[5])
            self.assertEqual(settled['B6'].value,amounts[6])
            for row in (13,14,17,19,20,21,22,23,32,35):
                self.assertAlmostEqual(settled[f'B{row}'].value,float(amounts[row]),places=6,msg=f'{sheet} B{row}')

    @skipUnless(SOFFICE, 'LibreOffice verifies the mapped Oregon output')
    def test_real_ordered_inputs_qualify_and_map_into_both_financial_years(self) -> None:
        """Use authored worksheet fixtures with actual relays and independently checked outcomes."""
        with TemporaryDirectory(prefix='oregon-combined-ordered-') as folder:
            root = Path(folder)
            with ThreadPoolExecutor(max_workers=2) as workers:
                intake_build = workers.submit(build,root/'intake',OPTION)
                path_build = workers.submit(build,root/'path',PATH_OPTION)
                source,destination = intake_build.result(),path_build.result()
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'blocked.xlsm',state_filing_preflight=True)
            for sample in (SINGLE,JOINT):
                with self.subTest(sample=sample.filing):
                    entered = root/f'{sample.filing}.xlsx'
                    prepare_xlsx(source,entered,sample.source_edits())
                    with closing(load_workbook(entered,read_only=True)) as raw:
                        self.assertEqual(raw[input_order.SHEET][input_order.ENTRIES['E97']].value,sample.owner)
                        self.assertEqual(raw['State Details']['E17'].value,1)
                        self.assertFalse(raw['State Details']['E17'].protection.locked)
                    facts = read_intake(entered)
                    self.assertEqual((facts.scenario,facts.filing,facts.owner,facts.inflation_bps),(2,sample.filing,sample.owner,100))
                    for model,expected in zip(facts.years,sample.yearly,strict=True):
                        self.assertEqual((model.income,model.expenses,model.actual,model.benchmark),tuple(map(money,expected[:4])))
                    self.assertNotIn('B17',facts.path_overrides()[path.SEARCH])
                    output = calculate(destination,root,'mapped-'+sample.filing,facts.path_overrides())
                    with Workbook(output) as work:
                        self.reconcile(work,sample)
            failures = (
                ('trust-income','Inputs',{'E46': 100},'tax-exempt income'),
                ('owner','Inputs',{'E97': 3},'qualifying IRA owner'),
                ('basis','Inputs',{'E51': 99},'at cost'),
                ('income-confirmation','State Details',{'E20': None},'nonpension cash'),
                ('tax-confirmation','State Details',{'G17': 'Use any deduction.'},'residency, deduction and IRA confirmation'),
                ('calendar','State Details',{'A8': 2027},'State Details row 8'),
                ('policy','Tax_Tables',{'B232': 1},'published federal policy'),
                ('precision','Inputs',{'B132': .0034},'four-decimal precision'),
                ('assets','Asset_Allocation',{f'B{row}': .05 for row in range(6,11)},'zero-return brokerage'),
            )
            for label,sheet,changes,message in failures:
                edits = SINGLE.source_edits()
                edits[sheet] = edits.get(sheet,{}) | changes
                altered = root/f'{label}.xlsx'
                prepare_xlsx(source,altered,edits)
                with self.subTest(label=label),self.assertRaisesRegex(ValueError,message):
                    read_intake(altered)
            # Change a protected formula the literal fixture editor refuses to write.
            tampered = root/'relay.xlsx'
            with ZipFile(root/'Single.xlsx') as original, ZipFile(tampered,'w') as output:
                part = sheet_parts(original)['Inputs']
                for entry in original.infolist():
                    payload = original.read(entry)
                    if entry.filename == part:
                        marker = b'<c r="B164"'
                        first = payload.index(b'<f>',payload.index(marker)) + len(b'<f>')
                        payload = payload[:first] + b'1' + payload[payload.index(b'</f>',first):]
                    output.writestr(entry,payload)
            with self.assertRaisesRegex(ValueError,'calculation link to State Details row 17'):
                read_intake(tampered)
