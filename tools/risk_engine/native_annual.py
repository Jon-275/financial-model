"""Independent annual calculation for the native workbook: the medical reserve of two stresses and the v1.7.0 price path."""
from collections.abc import Mapping, Sequence
from copy import copy
from dataclasses import replace
from math import isfinite
from types import MappingProxyType

from .annual import AnnualModel
from roth_contributions import annual_limits


class NativeAnnualModel(AnnualModel):
    """Keep the annual funding policy and add an explicit medical cash reserve.

    ``medical_reserve`` maps the age of each plan year to that year's medical price index and
    long-term care cost. It is read only while ``medical_floor`` is above zero.
    """

    medical_floor: float = 0
    medical_reserve: Mapping[int, tuple[float, float]] = MappingProxyType({})

    def hold_medical_reserve(self, floor: float, prices: Mapping[int, tuple[float, float]]) -> None:
        """Hold a yearly medical cash reserve of ``floor`` in today's dollars after work ends.

        ``prices`` gives, for the age of each plan year after work ends, the medical price
        index and the long-term care cost of that year. Long-term care is outside the reserve.
        """
        if not isfinite(floor) or floor < 0:
            raise ValueError('The medical reserve must be a nonnegative annual amount.')
        self.medical_floor = floor
        self.medical_reserve = MappingProxyType(dict(prices))

    def _advance(self,state,period,rates,cut,audit):
        if self.medical_floor and not period.working:
            i=self.inputs
            if period.age not in self.medical_reserve:
                raise ValueError('The medical reserve needs a price for every year after work ends.')
            medical_price,ltc=self.medical_reserve[period.age]
            surcharge=self._surcharge(state,period)
            floor=self.medical_floor*medical_price*(i[57] if period.survivor else 1)
            extra=max(0,floor-(period.medical+surcharge-ltc))
            period=replace(period,medical=period.medical+extra)
        return super()._advance(state,period,rates,cut,audit)


def price_path(model: AnnualModel, inflation_rates: Sequence[float], *, end_age: int | None = None,
               medical_floor: float = 0) -> AnnualModel:
    """Reprice a plan's indexed cash flows for one inflation path, with the arithmetic of v1.7.0.

    ``model`` holds the plan at its entered inflation rate, to ``end_age`` or later. Each
    indexed amount of a year is rescaled by the path's price index over the plan's own, with
    the host's power function, as v1.7.0 did; the release run prices every path this way,
    the entered rate included. This keeps the first v1.8.0 engine change from moving any
    market figure. The next change deletes this function and counts the last-digit moves.

    Pay growth remains the entered nominal rate, inclusive of inflation.
    Mortgage payments and statutory fixed thresholds remain nominal amounts.
    The annual CPI approximation holds Social Security benefits at their
    prior high after benefits begin. The workbook documents the CPI-W lag
    that this annual approximation omits.
    """
    if end_age is None:
        end_age = model.ages[-1]
    coverage = model.periods
    length=end_age-model.opening_age
    if length<1 or length>len(coverage) or len(inflation_rates)!=length:
        raise ValueError('The independent calendar must cover the selected end age.')
    rates=tuple(inflation_rates)
    if any(not isfinite(r) or r<=-1 for r in rates):
        raise ValueError('Each inflation rate must be finite and greater than -100%.')
    if not isfinite(medical_floor) or medical_floor<0:
        raise ValueError('The medical reserve must be a nonnegative annual amount.')
    if medical_floor and not isinstance(model,NativeAnnualModel):
        raise TypeError('Use NativeAnnualModel for a medical reserve stress.')
    result=copy(model)
    result.inputs={**model.inputs}
    i=result.inputs
    base_inflation=model.inputs[14]
    i[14]=rates[0] if model.opening_year==2026 else base_inflation
    i[53]=end_age;i[70]=length+1
    reserve={}
    cpi=medical_index=1
    previous_tax_index=(1+base_inflation)**(model.opening_year-2026)
    benefit_peak=1 if model.opening_age>=i[45] else 0
    constant=len(set(rates))==1
    periods=[]
    for elapsed,(period,rate) in enumerate(zip(coverage[:length],rates,strict=True),1):
        cpi=(1+rate)**elapsed if constant else cpi*(1+rate)
        med_rate=(i[132] if rate==base_inflation
                  else (1+i[132])*(1+rate)/(1+base_inflation)-1)
        medical_index=(1+med_rate)**elapsed if constant else medical_index*(1+med_rate)
        tax_index=((1+base_inflation)**(period.sheet.year-2026)
                   if constant and rate==base_inflation
                   else cpi*(1+base_inflation)**(model.opening_year-2026))
        tax=result.tables.for_year(period.sheet.year,i[14],tax_index,period.filing_status,period.age,period.spouse_age)
        payroll,sdi=tax.payroll_taxes(period.sheet.projection['BT'],period.sheet.projection['BU'])
        deferral=min(max(0,period.wages),i[32]*cpi) if period.working else 0
        owner_age=period.age if i[121]==1 else period.spouse_age
        medicare_age=i[104] if i[121]==1 else i[105]
        may_contribute=(not result.detailed_health or
                        (i[121]==1 or period.has_spouse) and
                        (medicare_age==126 or owner_age<medicare_age))
        hsa=min(max(0,period.wages-deferral),i[34]*cpi) if period.working and may_contribute else 0
        match=i[33]*cpi if period.working else 0
        if period.age>=i[45]:benefit_peak=max(benefit_peak,cpi)
        social=((i[55] if period.survivor else i[44])*benefit_peak if period.age>=i[45] else 0)
        other=period.other_income*cpi/period.cpi
        exempt=period.exempt*cpi/period.cpi
        cash=period.wages-deferral-hsa+social+other*i[86]+exempt*i[89]
        fixed=period.core_spending-period.flexible_base
        flexible=period.flexible_base*cpi/period.cpi
        med_ratio=medical_index/(1+i[132])**elapsed
        aca_actual,benchmark,fpl=period.aca
        if fpl and period.sheet.year>result.scenario.tax['A214']:
            fpl=result.scenario.tax['C215' if period.has_spouse else 'B215']*previous_tax_index
        previous_tax_index=tax_index
        limits=annual_limits(result.scenario.tax,period.sheet.year,tax_index,i[14],period.filing_status=='Single')
        if limits is None:
            limit,catchup=(result.scenario.tax[cell]*cpi for cell in ('B61','B62'))
            phaseout=None
        else:limit,catchup,low,high=limits;phaseout=(low,high)
        if medical_floor and not period.working:reserve[period.age]=(medical_index,period.sheet.health['K']*med_ratio)
        repriced = replace(period,year_tax=tax,
            cpi=cpi,tax_index=tax_index,deferral=deferral,hsa_contribution=hsa,match=match,
            social_security=social,other_income=other,exempt=exempt,cash_income=cash,
            payroll=payroll,sdi=sdi,
            core_spending=fixed+flexible,flexible_base=flexible,one_off=period.one_off*cpi/period.cpi,
            medical=period.medical*med_ratio,qualified_medical=period.qualified_medical*med_ratio,
            aca=(aca_actual*med_ratio,benchmark*med_ratio,fpl),roth_target=i[35]*cpi if period.working else 0,
            savings_capacity=(limit+(catchup if period.age>=50 else 0),
                              limit+(catchup if period.spouse_age>=50 else 0) if period.has_spouse else 0),
            roth_phaseout=phaseout,dating_rate=i[14])
        periods.append(repriced)
    result.periods=tuple(periods)
    result.ages=tuple(p.age for p in periods)
    result.baseline_returns=tuple(p.baseline for p in periods)
    if isinstance(result,NativeAnnualModel):result.hold_medical_reserve(medical_floor,reserve)
    return result
