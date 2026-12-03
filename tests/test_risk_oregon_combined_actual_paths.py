"""Reprice the existing dated IRA credit with real standard market vectors."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from unittest import TestCase

from oregon_dated_settlement import full_horizon_calendar
from risk_engine.oregon_actual_paths import CombinedOregonPath, DatedCash, MarketYear, settle_oregon_path
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.paths import ReturnModel, RiskInputs
from oregon_actual_cash_reference import Sample, expected_years
import test_risk_oregon_signed_funding as reference
from xlsx_read import Workbook


class OregonActualPathTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the actual workbook risk assumptions and a zero-return at-cost allocation."""
        reference.OregonSignedFundingTests.setUpClass()
        cls.tables=reference.OregonSignedFundingTests.tables
        cls.calendar=full_horizon_calendar()
        release=Path(__file__).resolve().parents[1]/'workbook'/'retirement-model.xlsm'
        with Workbook(release) as book:
            settings=book['Risk_Settings']
            cls.shocks={code:settings[f'B{14+code-2001}'].value for code in range(2001,2014)}
        mixes=((0.,1.),(1.,0.),(0.,1.),(0.,1.))
        cls.markets=ReturnModel(RiskInputs((0.,0.),(0.,0.),((1.,0.),(0.,1.)),mixes,mixes,equity_assets=(0,)))

    def plan(self, filing: str) -> tuple[CombinedOregonPath, Sample]:
        """Create the exact opening-dollar inputs used by the audited date fixtures."""
        joint=filing=='MFJ'
        opening=((31_000,42_500,10_000,11_400,0),(31_000,42_500,12_000,13_000,1)) if joint else (
            (21_000,31_100,12_000,12_000,0),
        )*2
        indexed=tuple(
            tuple(float(Decimal(value)*Decimal('1.01')**row) for value in year[:4])+(year[4],)
            for row,year in enumerate(opening,1)
        )
        sample = (Sample('Joint', (61, 62), 2, 250.0375, 20_000, indexed) if joint else
                  Sample('Single', (63, None), 1, 100.0125, 15_000, indexed))
        dated=[]
        for row,data in enumerate(indexed,1):
            amounts=tuple((Decimal(str(value))/Decimal('1.01')**row).quantize(Decimal('.0001')) for value in data[:4])
            income,expense,premium,benchmark=amounts
            # Medical cost and living spend carry the same CPI in this initial contract.
            covered=OregonMarketplaceCoverage(year=2026+row,primary_full_year=True,spouse_full_year=bool(data[4]))
            dated.append(DatedCash(covered,income,expense,premium,benchmark))
        return CombinedOregonPath(filing,sample.ages[0]-1,sample.ages[1]-1 if joint else None,sample.owner,
                                  Decimal(str(sample.brokerage)),Decimal(str(sample.ira)),tuple(dated)),sample

    def vectors(self, plan: CombinedOregonPath, code: int) -> tuple[MarketYear,...]:
        """Bind actual standard stress rates to the selected two annual market steps."""
        ages=(plan.primary_opening_age+1,plan.primary_opening_age+2)
        rates=(self.markets.sequence_path(ages,ages[0],2,self.shocks[code]) if code in self.shocks
               else self.markets.baseline_path(ages,ages[0]))
        cpi={2201:.04,2202:.05}.get(code,.01)
        return tuple(MarketYear(year,cpi,returns) for year,returns in zip((2027,2028),rates,strict=True))

    def test_existing_stress_paths_match_dated_cash_reference(self) -> None:
        """Match both credits, taxes and ending cash for 16 existing selectors."""
        for filing in ('Single','MFJ'):
            plan,sample=self.plan(filing)
            for code in (1,*self.shocks,2201,2202):
                with self.subTest(filing=filing,code=code):
                    vectors=self.vectors(plan,code)
                    actual=settle_oregon_path(plan,vectors,tables=self.tables,calendar=self.calendar)
                    cpi=Decimal(str(vectors[0].inflation))
                    years=tuple(tuple(float(Decimal(str(v))*((1+cpi)/Decimal('1.01'))**year) for v in values[:4])
                                +(values[4],) for year,values in enumerate(sample.yearly,1))
                    ira_returns=tuple(Decimal(str(round(period.returns[1],4))) for period in vectors)
                    wanted=expected_years(self.tables, replace(sample, yearly=years), first_year_inflation=float(cpi),
                                          ira_returns=ira_returns)
                    for result,expected in zip(actual,wanted,strict=True):
                        self.assertEqual(result.funding.funded,expected[5]=='Funded')
                        for observed,index in (
                            (result.funding.traditional_draw,34),(result.funding.tax.premium_credit,13),
                            (result.retirement_credit.credit,14),(result.funding.tax.tax_due,15),
                            (result.closing_ira,35),(result.closing_brokerage,32),
                            (result.unpaid_tax,22),(result.unpaid_spending,23),
                        ):
                            self.assertAlmostEqual(float(observed),expected[index],places=6)

    def test_exact_ira_carry_exhaustion_and_tiny_positive_close(self) -> None:
        """Keep the full rational balance when the observed path crosses an exact endpoint."""
        plan,_=self.plan('MFJ')
        vectors=self.vectors(plan,2001)
        for opening,first_close,second_draw,terminal in (
            ('20000.0126','13968.64008',874.9752229949053,False),
            ('3000.0126','368.64008',368.64008,True),
            ('3632.9316','874.97528',874.9752229949053,False),
        ):
            with self.subTest(opening=opening):
                first,last=settle_oregon_path(replace(plan,opening_ira=Decimal(opening)),vectors,
                                              tables=self.tables,calendar=self.calendar)
                self.assertEqual(first.closing_ira,Fraction(first_close))
                self.assertAlmostEqual(last.funding.traditional_draw,second_draw,places=8)
                if terminal:
                    self.assertEqual(last.closing_ira,0)
                else:
                    self.assertGreater(last.closing_ira,0)
                    if opening=='3632.9316':
                        self.assertLess(last.closing_ira,Fraction('.0001'))

    def test_outside_proved_rates_and_dates_refuse_the_entire_path(self) -> None:
        """Require both actual fiscal years and avoid rounding unproved rates."""
        plan,_=self.plan('MFJ')
        first,second=self.vectors(plan,2002)
        for altered,message in (
            ((first,), '2027 and 2028'),
            ((second,first), '2027 and 2028'),
            ((first,replace(second,inflation=.04)),'fixed CPI'),
            ((first,replace(second,returns=(.01,0.,0.,0.))),'at-cost brokerage'),
            ((first,replace(second,returns=(0.,-.183221,0.,0.))),'basis points'),
        ):
            with self.subTest(message=message),self.assertRaisesRegex(ValueError,message):
                settle_oregon_path(plan,altered,tables=self.tables,calendar=self.calendar)
