"""Check dated owner medical cash and its supported Medicare surcharge band."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from missouri_2032_joint import Medicare2032OwnerCost
from risk_engine.missouri_exact_cash import CashAmount


_FIRST_YEAR = 2032
_LAST_YEAR = 2069
_IRMAA_LIMITS = (109000, 137000, 171000, 205000, 500000)
_ZERO = CashAmount(0, 0)


def _whole_cash(value: Decimal) -> CashAmount:
    """Convert nonnegative whole-cent inputs without rounding or float transport."""
    exact = CashAmount.from_dollars(value)
    if exact < _ZERO or exact.remainder:
        raise ValueError('Use a nonnegative whole-cent cash amount.')
    return exact


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriRetirementMedical:
    """Owner-specific nominal Medicare, IRMAA and other cash for a later year."""

    owner_number: int
    year: int
    coverage_months: int
    evidence_id: str
    premium: Decimal
    irmaa: Decimal
    other_healthcare: Decimal

    def __post_init__(self) -> None:
        """Require twelve months of reviewed cash evidence for the actual owner."""
        if (type(self.owner_number) is not int or self.owner_number not in (1, 2)
                or type(self.year) is not int or not _FIRST_YEAR <= self.year <= _LAST_YEAR
                or type(self.coverage_months) is not int or self.coverage_months != 12
                or not isinstance(self.evidence_id, str) or not self.evidence_id.strip()):
            raise ValueError('Supply named owner medical evidence covering twelve months of the cash year.')
        for value in (self.premium, self.irmaa, self.other_healthcare):
            _whole_cash(value)

    @property
    def cash_cost(self) -> CashAmount:
        """Combine the separate nominal amounts without indexing or rounding."""
        return _whole_cash(self.premium) + _whole_cash(self.irmaa) + _whole_cash(self.other_healthcare)


def require_zero_irmaa_source(chart: ReadOnlyWorksheet) -> None:
    """Bind the Medicare limits and starting surcharge to the approved source."""
    limits = (*((f'B{row}', value) for row, value in enumerate(_IRMAA_LIMITS, 183)), ('C89', 0), ('D89', 0))
    if (any(chart[cell].data_type != 'n' or chart[cell].value != value for cell, value in limits)
            or chart['E89'].value != '=(C89+D89)*12'):
        raise ValueError('Use the reviewed Missouri zero-IRMAA schedule from the exact source.')


def require_zero_irmaa(
    magi: Decimal, price: Fraction, baseline_inflation: Fraction,
    owners: tuple[MissouriRetirementMedical | Medicare2032OwnerCost, ...], *, filing: str = 'MFJ',
) -> None:
    """Check the stated zero surcharge against the authenticated filing thresholds."""
    if filing not in ('Single', 'MFJ'):
        raise ValueError('Confirm the filing profile for the Missouri zero-IRMAA calculation.')
    thresholds = tuple(1000 * ((limit * price / 1000 + Fraction(1, 2)) // 1)
                       for limit in _IRMAA_LIMITS[:-1])
    top_factor = max(Fraction(1), price / (1 + baseline_inflation))
    multiple, top_multiplier = (2, 1500) if filing == 'MFJ' else (1, 1000)
    top = top_multiplier * ((_IRMAA_LIMITS[-1] * top_factor / 1000 + Fraction(1, 2)) // 1)
    if (any(magi > multiple * threshold for threshold in thresholds) or magi >= top
            or any(owner.irmaa for owner in owners)):
        raise ValueError('The Missouri cash continuation requires verified zero IRMAA for both owners.')
