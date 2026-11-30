"""Invert Oregon taxable-income edges for ordinary-income cash candidates.

The scope is full-year Oregon Single or Joint, with published federal tables,
no premium credit, and no nonordinary income or state adjustments. At-par
brokerage can change the cash requested without changing candidate AGI.
"""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from math import floor

import published_tax
from oregon_candidate_worksheet import CAP_ROW, YEAR
from risk_engine.oregon_tax import _amount, _federal_agi_boundaries
from risk_engine.tax import YearTax


_MAX_TAX_SLOPE = Fraction('.89')


@dataclass(frozen=True, slots=True)
class OregonChartCutoff:
    """AGI infimum and a small inclusive range to check the actual predicate.

    A continuous edge stays in the old bracket at equality. A cap drop can
    cross the chart edge exactly at the AGI threshold. Price the nearby cents
    using the original Oregon taxable-income calculation to decide inclusion.
    """

    agi: float
    lower_agi_cent: int
    upper_agi_cent: int


def _number(value: object, label: str) -> Fraction:
    """Keep the model input's decimal value through the analytic inversion."""
    return Fraction(str(_amount(value, label)))


def _ordinary_cutoff(federal: YearTax, target: Fraction) -> Fraction:
    """Invert the maximum of the continuous increasing federal tax bands."""
    brackets = federal._ordinary
    deduction = _number(federal.federal_deduction, 'federal standard deduction')
    rates = tuple(_number(rate, 'federal regular marginal rate') for rate in brackets.rates)
    if (len(rates) != len(published_tax.FEDERAL[6]) or tuple(sorted(rates)) != rates
            or rates[-1] > _MAX_TAX_SLOPE):
        raise ValueError('Oregon chart inversion requires increasing, bounded federal rates.')
    roots = [target]
    for low, base, rate in zip(brackets.floors, brackets.bases, rates, strict=True):
        intercept = _number(base, 'federal bracket base') - rate * (deduction + _number(low, 'federal bracket floor'))
        roots.append((target + intercept) / (1 - rate))
    return max(roots)


def _amt_cutoff(federal: YearTax, target: Fraction) -> Fraction:
    """Invert tentative AMT before, during, and after its exemption phaseout."""
    exemption = _number(federal._amt_exemption, 'federal AMT exemption')
    start = _number(federal._amt_phaseout, 'federal AMT phaseout start')
    step = _number(federal._amt_threshold, 'federal AMT rate threshold')
    rate, high, phaseout = (_number(value, 'federal AMT marginal rate') for value in
                            (federal._amt_rate, federal._amt_upper_rate, federal._amt_phaseout_rate))
    if rate > high or high * (1 + phaseout) > _MAX_TAX_SLOPE:
        raise ValueError('Oregon chart inversion requires increasing, bounded federal AMT rates.')

    def cutoff(scale: Fraction | int, offset: Fraction | int) -> Fraction:
        """Invert both tentative tax rates for affine AMT taxable income."""
        return max((target - rate * offset) / (1 - rate * scale),
                   (target - high * offset - (high - rate) * step) / (1 - high * scale))

    # Tentative AMT taxable income is the smaller of AGI and the maximum of
    # zero, AGI less the base exemption, and AGI less the phased exemption.
    phased = cutoff(1 + phaseout, exemption + phaseout * start)
    return min(cutoff(1, 0), max(target, cutoff(1, exemption), phased))


def oregon_chart_cutoff(*, federal: YearTax, joint: bool, state_deduction: float, chart_edge: float,
                        cap_values: tuple[float, ...]) -> OregonChartCutoff:
    """Find the earliest AGI that can pass the identified Oregon chart edge."""
    if (not isinstance(federal, YearTax) or type(federal.tax_year) is not int or federal.tax_year < YEAR
            or type(joint) is not bool or federal.filing_status != ('MFJ' if joint else 'Single')):
        raise ValueError('Oregon chart inversion needs dated, matching federal filing rules.')
    target = _number(state_deduction, 'state standard deduction') + _number(chart_edge, 'state chart edge')
    _, limits = _federal_agi_boundaries(joint)
    caps = tuple(_number(cap, 'federal subtraction cap') for cap in cap_values)
    if len(caps) != len(limits) + 1 or tuple(sorted(caps, reverse=True)) != caps:
        raise ValueError('Oregon chart inversion needs the complete descending federal subtraction caps.')

    # Subtracting the lesser of federal liability and the state cap means
    # AGI can reach the target through either route. Federal liability is the
    # greater of ordinary tax and tentative AMT, so both federal routes apply.
    federal_cutoff = max(_ordinary_cutoff(federal, target), _amt_cutoff(federal, target))
    cap_cutoff = min(max(lo, target + cap) for lo, cap in zip((0, *limits), caps, strict=True))
    agi = min(federal_cutoff, cap_cutoff)
    cent = floor(agi * 100)
    return OregonChartCutoff(float(agi), max(0, cent - 1), cent + 2)


def chart_cutoff_formulas(ref: Callable[[str], str], schedule_ref: Callable[[str], str]) -> dict[str, str]:
    """Emit the inverse for one edge, using existing federal and Oregon cells.

    Supply `year`, `filing`, `target` (state deduction including age plus
    chart edge), `federal_deduction`, `federal_index`, and `federal_inflation`
    (the published-base denominator used by the federal candidate). The
    caller supplies references for each returned result. The Oregon schedule
    supplies D13:D18. Formulas omit the leading equals sign. The caller must
    price the original chart predicate at reachable AGI cents in the envelope.
    """
    def value(key: str) -> str:
        """Accept either a reference or a caller's arithmetic expression."""
        return f'({ref(key)})'

    target, factor, deduction = map(value, ('target', 'federal_factor', 'federal_deduction'))
    filing = value('filing')
    joint, single = f'EXACT({filing},"MFJ")', f'EXACT({filing},"Single")'
    ready = published_tax.use(value('year'), YEAR)
    slope_limit = float(_MAX_TAX_SLOPE)

    def ordinary(start: int) -> str:
        """Invert each ordinary regular bracket with the existing incremental rates."""
        roots = [target]
        for end in range(start, start + len(published_tax.FEDERAL[start])):
            slopes = f'Tax_Tables!$D${start}:$D${end}'
            floors = f'Tax_Tables!$E${start}:$E${end}'
            rate = f'SUM({slopes})'
            roots.append(f'({target}-{deduction}*{rate}-{factor}*SUMPRODUCT({floors},{slopes}))/(1-{rate})')
        return f'IF(AND(MIN({slopes})>=0,{rate}<={slope_limit}),MAX({",".join(roots)}),NA())'

    def federal_scalar(single_row: int, joint_row: int) -> str:
        """Read a published federal amount using the candidate's inflation factor."""
        return f'({factor}*IF({single},Tax_Tables!$B${single_row},Tax_Tables!$B${joint_row}))'

    exemption, start = federal_scalar(236, 235), federal_scalar(238, 237)
    step = f'({factor}*Tax_Tables!$B$239)'
    rate, high, phaseout = (f'Tax_Tables!$B${row}' for row in (83, 84, 82))

    def amt(scale: str, offset: str) -> str:
        """Invert the two tentative tax rates for one exemption stage."""
        return (f'MAX(({target}-{rate}*({offset}))/(1-{rate}*({scale})),'
                f'({target}-{high}*({offset})-({high}-{rate})*{step})/(1-{high}*({scale})))')

    amt_phased = amt(f'1+{phaseout}', f'{exemption}+{phaseout}*{start}')
    amt_inverse = f'MIN({amt("1", "0")},MAX({target},{amt("1", exemption)},{amt_phased}))'
    amt_guard = f'AND({phaseout}>=0,{rate}>=0,{high}>={rate},{high}*(1+{phaseout})<={slope_limit})'
    _, single_limits = _federal_agi_boundaries(False)
    _, joint_limits = _federal_agi_boundaries(True)
    caps = tuple(f'({schedule_ref(f"D{row}")})' for row in range(CAP_ROW, CAP_ROW + 6))
    cap_roots = [f'{target}+{caps[0]}']
    for lo, joint_lo, cap in zip(single_limits, joint_limits, caps[1:], strict=True):
        cap_roots.append(f'MAX(IF({joint},{joint_lo},{lo}),{target}+{cap})')
    cap_order = ','.join(f'{before}>={after}' for before, after in zip(caps, caps[1:]))
    cap_guard = f'AND(COUNT({",".join(caps)})={len(caps)},{caps[-1]}>=0,{cap_order})'
    cent = f'INT({value("agi_cutoff")}*100)'
    return {
        'federal_factor': f'IF(AND({ready},{value("federal_index")}>0,{value("federal_inflation")}>-1),'
                          f'{value("federal_index")}/(1+{value("federal_inflation")}),NA())',
        'ordinary_cutoff': f'IF({single},{ordinary(144)},{ordinary(6)})',
        'amt_cutoff': f'IF({amt_guard},{amt_inverse},NA())',
        'cap_cutoff': f'IF({cap_guard},MIN({",".join(cap_roots)}),NA())',
        'agi_cutoff': f'IF(AND(OR({single},{joint}),{target}>=0),'
                      f'MIN(MAX({value("ordinary_cutoff")},{value("amt_cutoff")}),{value("cap_cutoff")}),NA())',
        'lower_agi_cent': f'MAX(0,{cent}-1)',
        'upper_agi_cent': f'{cent}+2',
    }
