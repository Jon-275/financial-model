"""Compare a selected Excel trial with the independent annual calculation."""
import argparse
from collections.abc import Mapping,Sequence
from dataclasses import dataclass
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from fresh_risk_fixture import fresh_risk_workbook
from native_risk import MODEL_SHEETS
from risk_engine.annual import AnnualModel,first_yielding_sale
from risk_engine.market import PathSpec,path_model
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.paths import Guardrail,RiskInputs
from risk_engine.native_paths import NativeReturnModel
from risk_engine.scenario import load_scenario
from model_acceptance import validate_model
from xlsx_acceptance import scan_errors
from xlsx_read import Workbook


class TrialScope:
    def __init__(self,book):
        self.book=book
        self.parts={**book.parts,**{source:book.parts[trial] for source,trial in MODEL_SHEETS.items()}}

    def __getitem__(self,name):return self.book[MODEL_SHEETS.get(name,name)]


@dataclass(frozen=True)
class TrialYears:
    """What ``compare_years`` held and what it counted as known H2 differences."""

    prefix: int
    workbook_first: int | None
    engine_first: int | None
    compared: int
    largest: float
    later: int
    later_differing: int
    later_largest: float


def compare_years(saved: Sequence[Mapping[str, Mapping[str, float]]], engine: Sequence[Mapping[str, Mapping[str, float]]],
                  trial: int) -> TrialYears:
    """Hold each value to a cent before the first yielding sale, and count the later years (ruling 2026-12-16).

    ``saved`` and ``engine`` hold, per year, the audited sheets' values by column. The first
    brokerage sale with a yield is read from both sides by ``first_yielding_sale`` and the
    earlier is used, as ``annual.reconcile`` does. A plan with no yielding sale is held in
    every year.
    """
    workbook_first = first_yielding_sale([year['Projection'] for year in saved])
    engine_first = first_yielding_sale([year['Projection'] for year in engine])
    found = [position for position in (workbook_first, engine_first) if position is not None]
    prefix = min(found) if found else len(engine)
    compared = later = later_differing = 0
    largest = later_largest = 0.0
    for position, (saved_year, engine_year) in enumerate(zip(saved, engine, strict=True)):
        for sheet, values in engine_year.items():
            for column, value in values.items():
                actual = saved_year[sheet][column]
                assert isinstance(actual, (int, float)), (trial, sheet, column, position, actual)
                difference = abs(actual - value)
                if position >= prefix:
                    later += 1
                    later_differing += difference > .01
                    later_largest = max(later_largest, difference)
                    continue
                assert difference <= .01, (trial, sheet, column, position, actual, value, difference)
                largest = max(largest, difference)
                compared += 1
    return TrialYears(prefix, workbook_first, engine_first, compared, largest, later, later_differing, later_largest)


def validate_trial(path, reference, *, allow_state_pilot: bool = False, allow_state_filing_preview: bool = False) -> None:
    """Compare a live trial's annual ledger against the independent model, up to its first yielding sale."""
    scenario=load_scenario(reference, allow_state_pilot=allow_state_pilot,
                           allow_state_filing_preview=allow_state_filing_preview)
    calendar=NativeAnnualModel(scenario)

    def price_path(rates: Sequence[float], *, end_age: int, medical_floor: float = 0) -> AnnualModel:
        """Price the plan's facts on an inflation path to a last age, with an optional medical reserve."""
        return path_model(calendar.plan_inputs,PathSpec(0,(),tuple(rates),end_age,float(medical_floor),False))

    allocation=scenario.allocation
    returns=NativeReturnModel(RiskInputs(allocation.means,allocation.volatilities,allocation.correlation,
                                        allocation.working,allocation.retirement))
    with Workbook(path) as book:
        scan_errors(book)
        scope=TrialScope(book)
        ledger=validate_model(scope,include_reports=False)
        trial=book['Risk_Trials']['B3'].value
        settings=book['Risk_Settings']
        assert book['Market_Paths']['J3'].value=='OK'
        end_age=int(scope['Inputs']['B53'].value)
        years=end_age-calendar.opening_age
        rate=.04 if trial==2201 else .05 if trial in (2202,2205) else scenario.inputs[14]
        annual=price_path([rate]*years,end_age=end_age,
                          medical_floor=18000 if trial==2206 else 25000 if trial==2207 else 0)
        baseline=price_path([scenario.inputs[14]]*(int(book['Inputs']['B53'].value)-calendar.opening_age),
                            end_age=int(book['Inputs']['B53'].value))
        planned=baseline.planned_openings(baseline.run(baseline.baseline_returns))
        flexible=1001<=trial<=2000 or 2101<=trial<=2113
        kwargs=({'guardrail':Guardrail(*(scenario.sequence[i] for i in (6,7,8))),
                 'planned_openings':planned} if flexible else {})
        if 1<=trial<=2000:
            path=returns.market_path(annual.ages,annual.retirement_age,int(settings['B30'].value),
                                      (trial-1)%1000,float(settings['B31'].value),scenario.return_basis,annual.baseline_returns,
                                      inflation=scenario.inputs[14],vary_inflation=settings['B32'].value==1,
                                      inflation_sd=settings['B33'].value,persistence=settings['B34'].value,
                                      lower=settings['B35'].value,upper=settings['B36'].value)
            annual=price_path(path.inflation,end_age=end_age)
            market=path.returns
        elif 2001<=trial<=2013 or 2101<=trial<=2113:
            market=returns.sequence_path(annual.ages,max(annual.opening_age+1,annual.retirement_age),
                                         int(settings['B5'].value),scenario.stress_returns[(trial-1)%100],annual.baseline_returns)
        elif trial==2205:
            gross=tuple(1+max(-1,mean-.02) for mean in allocation.means)
            market=tuple(returns._apply(age>=annual.retirement_age,original,gross)
                         for age,original in zip(annual.ages,annual.baseline_returns,strict=True))
        else:
            market=annual.baseline_returns
        expected=annual.run(market,audit=True,**kwargs)
        saved=[]
        for offset,(result,period) in enumerate(zip(expected.years,annual.periods,strict=True),6):
            for column,value in (('G',period.cpi),('H',period.tax_index)):
                assert abs(scope['Projection'][f'{column}{offset}'].value-value)<1e-10,(trial,column,offset)
            saved.append({sheet:{column:scope[sheet][f'{column}{offset}'].value for column in values}
                          for sheet,values in result.audit.items()})
        held=compare_years(saved,[result.audit for result in expected.years],trial)
        later=(f'; from the first brokerage sale with a yield in plan year {held.prefix+1}, {held.later} values in '
               f'{len(saved)-held.prefix} years are known H2 differences, not held ({held.later_differing} differ '
               f'by more than 0.01, the largest by {held.later_largest:.2f})' if held.later else '')
        print(f'PASS trial {trial}: {held.compared} independent annual values in {held.prefix} of {len(saved)} years; '
              f'largest difference ${held.largest:.8f}{later}; '+
              f'{sum(row.real_cut>0 for row in expected.years)} years with cuts',flush=True)
        if trial>=2201:
            if trial in (2201,2202,2205):
                rate=.04 if trial==2201 else .05
                for row in range(6,5+int(scope['Inputs']['B70'].value)):
                    assert abs(scope['Projection'][f'G{row}'].value-(1+rate)**(row-5))<1e-10
            if trial in (2203,2204,2205):
                assert scope['Inputs']['B53'].value>= (100 if trial==2203 else 105)
            if trial in (2206,2207):
                minimum=18000 if trial==2206 else 25000
                for row in range(6,5+int(scope['Inputs']['B70'].value)):
                    if scope['Projection'][f'E{row}'].value=='Working':continue
                    price=book['Market_Paths'][f'I{row+1}'].value
                    survivor=scope['Inputs']['B57'].value if scope['Projection'][f'F{row}'].value=='Single' else 1
                    gross=scope['Healthcare'][f'P{row}'].value
                    ltc=scope['Healthcare'][f'K{row}'].value
                    assert gross-ltc+.01>=minimum*price*survivor
            print(f'PASS stress {trial}: {ledger}',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbooks',type=Path,nargs='+')
    parser.add_argument('--reference',type=Path)
    args=parser.parse_args()
    reference = args.reference or fresh_risk_workbook()
    for path in args.workbooks:validate_trial(path,reference)
