"""The inventory of draw-dependent rules: every name a trace may emit.

``FEDERAL_RULES`` lists the account split, the federal return, payroll and the Marketplace
credit, in form order. The state rules are listed by unit P-3b in
``state_schedules.STATE_RULES`` and joined below, so each file has one writer. A trace that
notes a name not listed here is a fault. ``EXCEPTION_REGISTER`` names every case the
schedules do not describe, or describe with a stated limit, and what happens instead.

Kinds: ``'K'`` a continuous knot, ``'J'`` a jump (``owner`` is the side that owns the knot
value), ``'C'`` a charge that does not depend on the draw and so is never noted.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schedule import Rule
from .state_schedules import STATE_RULES


@dataclass(frozen=True, slots=True)
class RegisterEntry:
    """One case outside the plain schedule shape: where it is, why, and how it is treated."""

    name: str
    where: str
    why: str
    treatment: str


FEDERAL_RULES: tuple[Rule, ...] = (
    # The account split (allocation.py); the names are the allocation unit's.
    Rule('Brokerage draw', 'Allocation', 'draw', 'K'),
    Rule('Traditional draw', 'Allocation', 'draw', 'K'),
    Rule('Roth draw', 'Allocation', 'draw', 'K'),
    Rule('Conversion balance cap', 'Allocation', 'traditional_draw', 'K'),
    Rule('Conversion request cap', 'Allocation', 'traditional_draw', 'K'),
    Rule('Conversion headroom cap', 'Allocation', 'traditional_draw', 'K'),
    # Capital loss limit (tax.py:307) and the split of capital income by sign (:318-319).
    Rule('FederalLossLimit', 'Federal', 'realized_gain', 'K'),
    Rule('GainSign', 'Federal', 'federal_capital', 'K'),
    # Taxable Social Security (tax.py:309-316): base amount, half-benefit plateau, adjusted base, 85% cap.
    Rule('SocialSecurityLow', 'Federal', 'provisional', 'K'),
    Rule('SocialSecurityPlateau', 'Federal', 'provisional', 'K'),
    Rule('SocialSecurityHigh', 'Federal', 'provisional', 'K'),
    Rule('SocialSecurityCap', 'Federal', 'provisional', 'K'),
    # Deduction and ordinary chart (tax.py:322-325, :329).
    Rule('FederalDeduction', 'Federal', 'ordinary', 'K'),
    Rule('OrdinaryChart', 'Federal', 'ordinary_taxable', 'K'),
    Rule('TaxableIncomeFloor', 'Federal', 'federal_agi', 'K'),
    # Stacked gains (tax.py:326-329, :342), their cap and floor.
    Rule('GainTaxableFloor', 'Federal', 'federal_agi', 'K'),
    Rule('GainsChart', 'Federal', 'ordinary_taxable', 'K'),
    Rule('GainsTaxCap', 'Federal', 'ordinary_taxable', 'K'),
    Rule('GainsTaxFloor', 'Federal', 'ordinary_taxable', 'K'),
    # Net investment income tax (tax.py:331-333): continuous at its threshold, not a jump.
    Rule('NiitIncomeFloor', 'Federal', 'federal_capital', 'K'),
    Rule('NiitThreshold', 'Federal', 'federal_agi', 'K'),
    Rule('NiitSwitch', 'Federal', 'federal_agi', 'K'),
    # Alternative minimum tax (tax.py:334-344) and its two rates (:206-209).
    Rule('AmtPhaseOut', 'Federal', 'federal_agi', 'K'),
    Rule('AmtExemptionGone', 'Federal', 'federal_agi', 'K'),
    Rule('AmtIncomeFloor', 'Federal', 'federal_agi', 'K'),
    Rule('AmtPreferentialCap', 'Federal', 'amt_income', 'K'),
    Rule('AmtRates', 'Federal', 'amt_income', 'K'),
    Rule('AmtPreferentialSwitch', 'Federal', 'amt_income', 'K'),
    Rule('AmtFloor', 'Federal', 'amt_income', 'K'),
    # Payroll (tax.py:180-189 and the state payroll line): wages only, constant in the draw.
    Rule('FederalPayroll', 'Payroll', 'wages', 'C'),
    Rule('StatePayroll', 'Payroll', 'wages', 'C'),
    # Marketplace credit (tax.py:191-204): eligibility from 100% (owned above) to 400% (owned below) of
    # the poverty line; the rate steps up at the end of the first band and is continuous where later
    # bands meet; the credit is capped by the premium and floored at zero.
    Rule('MarketplaceFloor', 'Marketplace', 'marketplace_magi', 'J', 'right'),
    Rule('MarketplaceCliff', 'Marketplace', 'marketplace_magi', 'J', 'left'),
    Rule('MarketplaceBands', 'Marketplace', 'marketplace_ratio', 'J', 'right'),
    Rule('MarketplaceCreditFloor', 'Marketplace', 'marketplace_magi', 'K'),
    Rule('MarketplaceCap', 'Marketplace', 'marketplace_magi', 'K'),
)
RULES: tuple[Rule, ...] = FEDERAL_RULES + STATE_RULES

EXCEPTION_REGISTER: tuple[RegisterEntry, ...] = (
    RegisterEntry(
        'Owned brokerage', 'quote.py (_split, _cash), owned_brokerage.py',
        'Sales are exact decimals by owner with per-owner basis, not one pooled float schedule.',
        'local_quote raises NeedsReview. The plain quote and the existing selector price it as before.'),
    RegisterEntry(
        'Missouri at-par quote', 'quote.py (quote, quote_cash), missouri_editable_tax.py',
        'One exact decimal quote is fixed over the whole withdrawal range.',
        'local_quote raises NeedsReview. The plain quote and the existing selector price it as before.'),
    RegisterEntry(
        'Marketplace interior band', 'tax.py:200-203; rule MarketplaceBands',
        'The contribution is income times a rate that rises with income, so the credit is curved.',
        'A registered shape: the piece has a curvature term, LocalQuote.quadratic is true, and a crossing '
        'is found as the root of a quadratic.'),
    RegisterEntry(
        'California exemption credit steps', 'state_quote.py:238-239, california_exemption.py:70-90',
        'Up to 32 equal steps, each a jump owned from above.',
        'A jump schedule that carries Schedule.period (first knot, interval, count), listed by the state '
        'unit. Nothing selects on the period in this change.'),
    RegisterEntry(
        'Degree above two or an undeclared measure', 'schedule.mul, schedule.ratio_lookup, quote_local._Measures',
        'The shape is not a quadratic in the draw, or a rule reads a value no step declared.',
        'NeedsReview, naming the rule or the measure. Nothing is priced from it.'),
)
