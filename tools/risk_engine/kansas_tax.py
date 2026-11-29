"""Estimate annual Kansas income tax for full-year residents using standard deductions.

Sources for the two supported tax years:
- 2026 K-40ES annual liability schedules: https://www.ksrevenue.gov/pdf/k-40es26.pdf
- 2026 HB 2029, sections 23–24 (rates and personal exemptions):
  https://www.sos.ks.gov/publications/sessionlaws/2026/Chapter-155-HB-2029.html
- Kansas DOR Notice 26-11 (no rate reduction for 2027):
  https://www.ksrevenue.gov/taxnotices/notice26-11.pdf
- K.S.A. 79-32,119 (standard deduction and age additions):
  https://www.kslegislature.gov/b2025_26/laws/079_000_0000_chapter/079_032_0000_article/079_032_0119_section/079_032_0119_k/
- K.S.A. 79-32,117 (income modifications):
  https://www.kslegislature.gov/b2025_26/laws/079_000_0000_chapter/079_032_0000_article/079_032_0117_section/079_032_0117_k/
- Kansas DOR Schedule S instructions and age worksheet:
  https://www.ksrevenue.gov/incomebook25.html
"""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True, slots=True)
class KansasFilingAmounts:
    """Share the published resident schedule with the worksheet compiler."""

    standard_deduction: int
    age_addition: int
    personal_exemption: int
    lower_band_limit: int


KANSAS_SINGLE_AMOUNTS = KansasFilingAmounts(3605, 850, 9160, 23000)
KANSAS_JOINT_AMOUNTS = KansasFilingAmounts(8240, 700, 18320, 46000)
KANSAS_LOWER_RATE = .052
KANSAS_UPPER_RATE = .0558


@dataclass(frozen=True, slots=True, kw_only=True)
class KansasAgiInputs:
    """Supply federal AGI and the classified amounts needed to adjust it for Kansas.

    Federal AGI includes taxable Social Security, retirement income, interest,
    dividends and signed net capital income according to federal rules. Enter
    only the federally included amounts of Social Security and Kansas-exempt
    retirement income, such as qualifying KPERS, military or civil service
    benefits. Enter eligible U.S. obligation interest or dividends included in
    federal AGI after deducting directly related expenses. The additions cover
    federally exempt taxable non-Kansas municipal interest and employee KPERS
    contributions excluded from federal AGI. Enter zero for an absent amount.
    """

    federal_agi: float
    federal_taxable_social_security: float
    federal_taxable_kansas_exempt_retirement: float
    federal_taxable_us_obligation_interest: float
    federal_exempt_non_kansas_municipal_interest: float
    federal_excluded_kpers_contributions: float


@dataclass(frozen=True, slots=True)
class KansasTaxQuote:
    """Expose the annual income tax estimate and the amounts behind it."""

    tax_year: int
    kansas_agi: float
    standard_deduction: float
    personal_exemption: float
    taxable_income: float
    income_tax: float


def quote_kansas_resident(
    tax_year: int,
    filing_status: str,
    primary_age: int,
    spouse_age: int | None,
    income: KansasAgiInputs,
) -> KansasTaxQuote:
    """Price a Kansas Single or Married Filing Jointly standard-deduction return.

    Supply the filer ages used to determine age-65 eligibility for the tax
    year, with no spouse age for Single. The quote uses the continuous annual
    rate schedules before tax-table or whole-dollar return rounding. Scope is
    full-year Kansas residency for both filers, no dependents or blindness
    deductions, matching federal and Kansas investment basis and loss history,
    and only the listed modifications. Credits, payments, local taxes,
    payroll and itemized deductions are outside this quote.
    """
    if type(tax_year) is not int or tax_year not in (2026, 2027):
        raise ValueError('Kansas tax year must be 2026 or 2027.')
    if type(primary_age) is not int or primary_age < 0:
        raise ValueError('Kansas primary age must be a non-negative whole number.')

    if filing_status == 'MFJ':
        if type(spouse_age) is not int or spouse_age < 0:
            raise ValueError('Kansas Joint requires a non-negative whole-number spouse age.')
        aged_filers = int(primary_age >= 65) + int(spouse_age >= 65)
        amounts = KANSAS_JOINT_AMOUNTS
    elif filing_status == 'Single':
        if spouse_age is not None:
            raise ValueError('Kansas Single requires an empty spouse age.')
        aged_filers = int(primary_age >= 65)
        amounts = KANSAS_SINGLE_AMOUNTS
    else:
        raise ValueError('Kansas filing status must be Single or MFJ.')

    if type(income.federal_agi) not in (int, float) or not isfinite(income.federal_agi):
        raise ValueError('Kansas federal AGI must be a finite number.')
    for label, amount in (
        ('taxable Social Security', income.federal_taxable_social_security),
        ('taxable Kansas-exempt retirement', income.federal_taxable_kansas_exempt_retirement),
        ('taxable U.S. obligation interest', income.federal_taxable_us_obligation_interest),
        ('federally exempt non-Kansas municipal interest', income.federal_exempt_non_kansas_municipal_interest),
        ('federally excluded KPERS contributions', income.federal_excluded_kpers_contributions),
    ):
        if type(amount) not in (int, float) or not isfinite(amount) or amount < 0:
            raise ValueError(f'Kansas {label} must be a finite non-negative number.')

    kansas_agi = (
        income.federal_agi
        + income.federal_exempt_non_kansas_municipal_interest
        + income.federal_excluded_kpers_contributions
        - income.federal_taxable_social_security
        - income.federal_taxable_kansas_exempt_retirement
        - income.federal_taxable_us_obligation_interest
    )
    if not isfinite(kansas_agi):
        raise ValueError('Kansas adjusted gross income must be finite.')
    standard_deduction = amounts.standard_deduction + amounts.age_addition * aged_filers
    taxable_income = max(0.0, kansas_agi - standard_deduction - amounts.personal_exemption)
    lower_band_income = min(taxable_income, amounts.lower_band_limit)
    income_tax = lower_band_income * KANSAS_LOWER_RATE + (taxable_income - lower_band_income) * KANSAS_UPPER_RATE
    return KansasTaxQuote(
        tax_year=tax_year,
        kansas_agi=kansas_agi,
        standard_deduction=standard_deduction,
        personal_exemption=amounts.personal_exemption,
        taxable_income=taxable_income,
        income_tax=income_tax,
    )
