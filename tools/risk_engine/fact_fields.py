"""Facts field constants, written by ``tools/engine_fields.py``; do not edit by hand.

Change ``contracts/engine_facts.json`` and run ``python tools/engine_fields.py``. ``SPECS`` holds
each group's fields as (name, kind, unit, parts, optional, code table). ``VALUES`` holds the
names of the values each group travels as, and a constant (``FACT_CPI``) is a value's place in
its group from 1. ``FIELDS`` is the facts field list of the parity harness, ``KINDS`` the kind
of each of its names, and ``BASES`` how many of its names come before each group.
"""

from __future__ import annotations

Spec = tuple[str, str, str, tuple[str, ...], bool, str]

CODES: dict[str, dict[str, int]] = {
    'household': {'Single': 1, 'Joint': 2, 'Survivor': 3},
    'filing_status': {'Single': 1, 'MFJ': 2},
    'phase': {'Start': 1, 'Working': 2, 'Bridge': 3, 'Pre-Medicare': 4, 'Medicare': 5},
    'coverage': {'None': 1, 'Marketplace': 2, 'Other': 3, 'COBRA': 4, 'Medicare': 5, 'Legacy budget': 6, 'Working budget': 7, 'Not covered': 8},
}
BLOCKS: tuple[str, ...] = ('Plan', 'Law', 'Mix', 'OneOffs', 'Rules', 'Market', 'View', 'Samples')
OPTIONAL_BLOCKS: tuple[str, ...] = ('Payroll',)
PLAN_ROW_TOTAL = 141
LAW_ROW_TOTAL = 265
LAW_COLUMN_TOTAL = 8
MIX_ROW_ASSET_NAMES = 1
MIX_ROW_MEANS = 2
MIX_ROW_VOLATILITIES = 3
MIX_ROW_ORDINARY_YIELDS = 4
MIX_ROW_QUALIFIED_YIELDS = 5
MIX_ROW_CORRELATION = 6
MIX_ACCOUNT_TOTAL = 4
MIX_FIXED_ROWS = 13
ONEOFF_COLUMN_YEAR = 1
ONEOFF_COLUMN_AMOUNT = 2
RULE_REAL_WAGE_GROWTH = 1
RULE_BENEFIT_FLOOR = 2
RULE_RETAINED_BASIS = 3
RULE_DATED_HISTORY = 4
RULE_TOTAL = 4
MARKET_ROW_STRESS_YEARS = 1
MARKET_ROW_GUARDRAIL_1 = 2
MARKET_ROW_GUARDRAIL_2 = 3
MARKET_ROW_GUARDRAIL_3 = 4
MARKET_ROW_RETURN_BASIS = 5
MARKET_ROW_PAIRS = 6
MARKET_ROW_SEED = 7
MARKET_ROW_VOLATILITY = 8
MARKET_ROW_VARY_INFLATION = 9
MARKET_ROW_INFLATION_SD = 10
MARKET_ROW_PERSISTENCE = 11
MARKET_ROW_INFLATION_LOWER = 12
MARKET_ROW_INFLATION_UPPER = 13
MARKET_ROW_STRESS_RETURNS = 14
MARKET_FIXED_ROWS = 13
PAYROLL_COLUMN_STATE = 1
PAYROLL_COLUMN_YEAR = 2
PAYROLL_COLUMN_QUOTE_YEAR = 3
PAYROLL_COLUMN_FILING_STATUS = 4
PAYROLL_COLUMN_NET_CASH = 5
PAYROLL_COLUMN_SOCIAL_SECURITY = 6
PAYROLL_COLUMN_MEDICARE = 7
PAYROLL_COLUMN_ADDITIONAL_MEDICARE = 8
PAYROLL_COLUMN_SDI = 9
PAYROLL_COLUMN_DIRECT_HSA = 10
PAYROLL_COLUMN_SPOUSE = 11
PAYROLL_COLUMN_PRIMARY_AGE = 12
PAYROLL_COLUMN_PRIMARY_GROSS = 13
PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES = 14
PAYROLL_COLUMN_PRIMARY_CALIFORNIA_WAGES = 15
PAYROLL_COLUMN_PRIMARY_WORKPLACE = 16
PAYROLL_COLUMN_PRIMARY_COMMITTED = 17
PAYROLL_COLUMN_PRIMARY_FIXED_EMPLOYER = 18
PAYROLL_COLUMN_PRIMARY_ROTH = 19
PAYROLL_COLUMN_PRIMARY_TRADITIONAL = 20
PAYROLL_COLUMN_PRIMARY_MATCH = 21
PAYROLL_COLUMN_PRIMARY_HSA = 22
PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT = 23
PAYROLL_OWNER_COLUMNS = 12
PAYROLL_COLUMN_TOTAL = 35
LAYOUT_MIX: tuple[str, ...] = ('asset_names', 'means', 'volatilities', 'ordinary_yields', 'qualified_yields', 'correlation', 'working', 'retirement')
LAYOUT_ONEOFFS: tuple[str, ...] = ('year', 'amount')
LAYOUT_RULES: tuple[str, ...] = ('real_wage_growth', 'benefit_floor', 'retained_basis', 'dated_history')
LAYOUT_MARKET: tuple[str, ...] = ('stress_years', 'guardrail_1', 'guardrail_2', 'guardrail_3', 'return_basis', 'pairs', 'seed', 'volatility', 'vary_inflation', 'inflation_sd', 'persistence', 'inflation_lower', 'inflation_upper', 'stress_returns')
LAYOUT_PAYROLL: tuple[str, ...] = ('state', 'year', 'quote_year', 'filing_status', 'net_cash', 'social_security', 'medicare', 'additional_medicare', 'sdi', 'direct_hsa', 'spouse', 'primary_age', 'primary_gross', 'primary_federal_wages', 'primary_california_wages', 'primary_workplace', 'primary_committed', 'primary_fixed_employer', 'primary_roth', 'primary_traditional', 'primary_match', 'primary_hsa', 'primary_hsa_deposit', 'spouse_age', 'spouse_gross', 'spouse_federal_wages', 'spouse_california_wages', 'spouse_workplace', 'spouse_committed', 'spouse_fixed_employer', 'spouse_roth', 'spouse_traditional', 'spouse_match', 'spouse_hsa', 'spouse_hsa_deposit')

SPECS: dict[str, tuple[Spec, ...]] = {
    'year': (
        ('year', 'whole', 'year', (), False, ''),
        ('step', 'whole', 'count', (), False, ''),
        ('household', 'code', 'code', (), False, 'household'),
        ('age', 'whole', 'age', (), False, ''),
        ('spouse_age', 'whole', 'age', (), False, ''),
        ('owner_age', 'whole', 'age', (), False, ''),
        ('working', 'flag', 'flag', (), False, ''),
        ('filing_status', 'code', 'code', (), False, 'filing_status'),
        ('survivor', 'flag', 'flag', (), False, ''),
        ('has_spouse', 'flag', 'flag', (), False, ''),
        ('cpi', 'number', 'index', (), False, ''),
        ('tax_index', 'number', 'index', (), False, ''),
        ('medical_index', 'number', 'index', (), False, ''),
        ('baseline', 'number', 'rate', ('taxable', 'traditional', 'roth', 'hsa'), False, ''),
        ('wages', 'number', 'usd_nominal', (), False, ''),
        ('primary_wages', 'number', 'usd_nominal', (), False, ''),
        ('spouse_wages', 'number', 'usd_nominal', (), False, ''),
        ('deferral', 'number', 'usd_nominal', (), False, ''),
        ('hsa_contribution', 'number', 'usd_nominal', (), False, ''),
        ('match', 'number', 'usd_nominal', (), False, ''),
        ('social_security', 'number', 'usd_nominal', (), False, ''),
        ('other_income', 'number', 'usd_nominal', (), False, ''),
        ('exempt', 'number', 'usd_nominal', (), False, ''),
        ('cash_income', 'number', 'usd_nominal', (), False, ''),
        ('core_spending', 'number', 'usd_nominal', (), False, ''),
        ('fixed_spending', 'number', 'usd_nominal', (), False, ''),
        ('flexible_base', 'number', 'usd_nominal', (), False, ''),
        ('one_off', 'number', 'usd_nominal', (), False, ''),
        ('medical', 'number', 'usd_nominal', (), False, ''),
        ('qualified_medical', 'number', 'usd_nominal', (), False, ''),
        ('long_term_care', 'number', 'usd_nominal', (), False, ''),
        ('medicare_count', 'whole', 'count', (), False, ''),
        ('surcharge_qualifies', 'flag', 'flag', (), False, ''),
        ('legacy_irmaa_count', 'whole', 'count', (), False, ''),
        ('irmaa_single', 'flag', 'flag', (), False, ''),
        ('aca', 'number', 'usd_nominal', ('actual', 'benchmark', 'guideline'), False, ''),
        ('roth_target', 'number', 'usd_nominal', (), False, ''),
        ('savings_capacity', 'number', 'usd_nominal', ('primary', 'spouse'), False, ''),
        ('roth_phaseout', 'number', 'usd_nominal', ('low', 'high'), True, ''),
        ('savings_share', 'number', 'share', (), False, ''),
        ('rmd_divisor', 'number', 'years', (), False, ''),
        ('sepp_window', 'flag', 'flag', (), False, ''),
        ('dating_rate', 'number', 'rate', (), False, ''),
    ),
    'policy': (
        ('federal_deduction', 'number', 'usd_nominal', (), False, ''),
        ('loss_limit', 'number', 'usd_nominal', (), False, ''),
        ('ss_low', 'number', 'usd_nominal', (), False, ''),
        ('ss_high', 'number', 'usd_nominal', (), False, ''),
        ('ss_low_rate', 'number', 'rate', (), False, ''),
        ('ss_high_rate', 'number', 'rate', (), False, ''),
        ('niit_rate', 'number', 'rate', (), False, ''),
        ('niit_threshold', 'number', 'usd_nominal', (), False, ''),
        ('amt_exemption', 'number', 'usd_nominal', (), False, ''),
        ('amt_phaseout', 'number', 'usd_nominal', (), False, ''),
        ('amt_phaseout_rate', 'number', 'rate', (), False, ''),
        ('amt_threshold', 'number', 'usd_nominal', (), False, ''),
        ('amt_rate', 'number', 'rate', (), False, ''),
        ('amt_upper_rate', 'number', 'rate', (), False, ''),
        ('payroll_wage_cap', 'number', 'usd_nominal', (), False, ''),
        ('payroll_ss_rate', 'number', 'rate', (), False, ''),
        ('payroll_medicare_rate', 'number', 'rate', (), False, ''),
        ('payroll_add_medicare_rate', 'number', 'rate', (), False, ''),
        ('payroll_add_medicare_threshold', 'number', 'usd_nominal', (), False, ''),
        ('senior_deduction_count', 'whole', 'count', (), False, ''),
        ('ordinary_floor', 'number', 'usd_nominal', ('1', '2', '3', '4', '5', '6', '7'), False, ''),
        ('gains_floor', 'number', 'usd_nominal', ('1', '2', '3'), False, ''),
        ('aca_band_1', 'number', 'share', ('start', 'end', 'low', 'high'), False, ''),
        ('aca_band_2', 'number', 'share', ('start', 'end', 'low', 'high'), False, ''),
        ('aca_band_3', 'number', 'share', ('start', 'end', 'low', 'high'), False, ''),
        ('aca_band_4', 'number', 'share', ('start', 'end', 'low', 'high'), False, ''),
        ('aca_band_5', 'number', 'share', ('start', 'end', 'low', 'high'), False, ''),
        ('aca_band_6', 'number', 'share', ('start', 'end', 'low', 'high'), False, ''),
    ),
    'opening': (
        ('year', 'whole', 'year', (), False, ''),
        ('taxable', 'number', 'usd_nominal', (), False, ''),
        ('basis', 'number', 'usd_nominal', (), False, ''),
        ('traditional', 'number', 'usd_nominal', (), False, ''),
        ('hsa', 'number', 'usd_nominal', (), False, ''),
        ('roth', 'number', 'usd_nominal', ('ira_primary', 'ira_spouse', 'plan_primary', 'plan_spouse'), False, ''),
        ('regular', 'number', 'usd_nominal', ('primary', 'spouse'), False, ''),
        ('conversions', 'number', 'usd_nominal', ('primary', 'spouse'), False, ''),
        ('seasoned', 'number', 'usd_nominal', ('primary', 'spouse'), False, ''),
        ('first_ira_year', 'whole', 'year', ('primary', 'spouse'), False, ''),
        ('federal_loss', 'number', 'usd_nominal', (), False, ''),
        ('state_loss', 'number', 'usd_nominal', (), False, ''),
        ('irmaa_lookback', 'number', 'usd_nominal', ('prior_year', 'opening_year'), False, ''),
        ('tax_payable', 'number', 'usd_nominal', (), False, ''),
    ),
    'assumptions': (
        ('returns_working', 'number', 'rate', ('taxable', 'traditional', 'roth', 'hsa'), False, ''),
        ('returns_retired', 'number', 'rate', ('taxable', 'traditional', 'roth', 'hsa'), False, ''),
        ('yields_working', 'number', 'rate', ('qualified', 'interest'), False, ''),
        ('yields_retired', 'number', 'rate', ('qualified', 'interest'), False, ''),
        ('years', 'whole', 'count', (), False, ''),
    ),
    'law': (
        ('D6', 'number', 'rate', (), False, ''),
        ('D7', 'number', 'rate', (), False, ''),
        ('D8', 'number', 'rate', (), False, ''),
        ('D9', 'number', 'rate', (), False, ''),
        ('D10', 'number', 'rate', (), False, ''),
        ('D11', 'number', 'rate', (), False, ''),
        ('D12', 'number', 'rate', (), False, ''),
        ('D17', 'number', 'rate', (), False, ''),
        ('D18', 'number', 'rate', (), False, ''),
        ('D19', 'number', 'rate', (), False, ''),
        ('D30', 'number', 'rate', (), False, ''),
        ('D31', 'number', 'rate', (), False, ''),
        ('D32', 'number', 'rate', (), False, ''),
        ('D33', 'number', 'rate', (), False, ''),
        ('D34', 'number', 'rate', (), False, ''),
        ('D35', 'number', 'rate', (), False, ''),
        ('D36', 'number', 'rate', (), False, ''),
        ('D37', 'number', 'rate', (), False, ''),
        ('D38', 'number', 'rate', (), False, ''),
        ('D144', 'number', 'rate', (), False, ''),
        ('D145', 'number', 'rate', (), False, ''),
        ('D146', 'number', 'rate', (), False, ''),
        ('D147', 'number', 'rate', (), False, ''),
        ('D148', 'number', 'rate', (), False, ''),
        ('D149', 'number', 'rate', (), False, ''),
        ('D150', 'number', 'rate', (), False, ''),
        ('D154', 'number', 'rate', (), False, ''),
        ('D155', 'number', 'rate', (), False, ''),
        ('D156', 'number', 'rate', (), False, ''),
        ('D160', 'number', 'rate', (), False, ''),
        ('D161', 'number', 'rate', (), False, ''),
        ('D162', 'number', 'rate', (), False, ''),
        ('D163', 'number', 'rate', (), False, ''),
        ('D164', 'number', 'rate', (), False, ''),
        ('D165', 'number', 'rate', (), False, ''),
        ('D166', 'number', 'rate', (), False, ''),
        ('D167', 'number', 'rate', (), False, ''),
        ('D168', 'number', 'rate', (), False, ''),
        ('E89', 'number', 'usd_nominal', (), False, ''),
        ('E90', 'number', 'usd_nominal', (), False, ''),
        ('E91', 'number', 'usd_nominal', (), False, ''),
        ('E92', 'number', 'usd_nominal', (), False, ''),
        ('E93', 'number', 'usd_nominal', (), False, ''),
        ('E94', 'number', 'usd_nominal', (), False, ''),
    ),
    'payroll': (
        ('pre_tax_cash', 'number', 'usd_nominal', (), False, ''),
        ('federal_income', 'number', 'usd_nominal', (), False, ''),
        ('federal_compensation', 'number', 'usd_nominal', (), False, ''),
        ('california_addback', 'number', 'usd_nominal', (), False, ''),
        ('federal_payroll_tax', 'number', 'usd_nominal', (), False, ''),
        ('sdi', 'number', 'usd_nominal', (), False, ''),
        ('traditional_deferral', 'number', 'usd_nominal', (), False, ''),
        ('employer_match', 'number', 'usd_nominal', (), False, ''),
        ('hsa_deposit', 'number', 'usd_nominal', (), False, ''),
        ('workplace_roth', 'number', 'usd_nominal', ('primary', 'spouse'), False, ''),
        ('fixed_employer_cents_by_owner', 'whole', 'usd_cents', ('primary', 'spouse'), True, ''),
    ),
}
VALUES: dict[str, tuple[str, ...]] = {
    'year': (
        'year',
        'step',
        'household',
        'age',
        'spouse_age',
        'owner_age',
        'working',
        'filing_status',
        'survivor',
        'has_spouse',
        'cpi',
        'tax_index',
        'medical_index',
        'baseline_taxable',
        'baseline_traditional',
        'baseline_roth',
        'baseline_hsa',
        'wages',
        'primary_wages',
        'spouse_wages',
        'deferral',
        'hsa_contribution',
        'match',
        'social_security',
        'other_income',
        'exempt',
        'cash_income',
        'core_spending',
        'fixed_spending',
        'flexible_base',
        'one_off',
        'medical',
        'qualified_medical',
        'long_term_care',
        'medicare_count',
        'surcharge_qualifies',
        'legacy_irmaa_count',
        'irmaa_single',
        'aca_actual',
        'aca_benchmark',
        'aca_guideline',
        'roth_target',
        'savings_capacity_primary',
        'savings_capacity_spouse',
        'roth_phaseout_present',
        'roth_phaseout_low',
        'roth_phaseout_high',
        'savings_share',
        'rmd_divisor',
        'sepp_window',
        'dating_rate',
    ),
    'policy': (
        'federal_deduction',
        'loss_limit',
        'ss_low',
        'ss_high',
        'ss_low_rate',
        'ss_high_rate',
        'niit_rate',
        'niit_threshold',
        'amt_exemption',
        'amt_phaseout',
        'amt_phaseout_rate',
        'amt_threshold',
        'amt_rate',
        'amt_upper_rate',
        'payroll_wage_cap',
        'payroll_ss_rate',
        'payroll_medicare_rate',
        'payroll_add_medicare_rate',
        'payroll_add_medicare_threshold',
        'senior_deduction_count',
        'ordinary_floor_1',
        'ordinary_floor_2',
        'ordinary_floor_3',
        'ordinary_floor_4',
        'ordinary_floor_5',
        'ordinary_floor_6',
        'ordinary_floor_7',
        'gains_floor_1',
        'gains_floor_2',
        'gains_floor_3',
        'aca_band_1_start',
        'aca_band_1_end',
        'aca_band_1_low',
        'aca_band_1_high',
        'aca_band_2_start',
        'aca_band_2_end',
        'aca_band_2_low',
        'aca_band_2_high',
        'aca_band_3_start',
        'aca_band_3_end',
        'aca_band_3_low',
        'aca_band_3_high',
        'aca_band_4_start',
        'aca_band_4_end',
        'aca_band_4_low',
        'aca_band_4_high',
        'aca_band_5_start',
        'aca_band_5_end',
        'aca_band_5_low',
        'aca_band_5_high',
        'aca_band_6_start',
        'aca_band_6_end',
        'aca_band_6_low',
        'aca_band_6_high',
    ),
    'opening': (
        'year',
        'taxable',
        'basis',
        'traditional',
        'hsa',
        'roth_ira_primary',
        'roth_ira_spouse',
        'roth_plan_primary',
        'roth_plan_spouse',
        'regular_primary',
        'regular_spouse',
        'conversions_primary',
        'conversions_spouse',
        'seasoned_primary',
        'seasoned_spouse',
        'first_ira_year_primary',
        'first_ira_year_spouse',
        'federal_loss',
        'state_loss',
        'irmaa_lookback_prior_year',
        'irmaa_lookback_opening_year',
        'tax_payable',
    ),
    'assumptions': (
        'returns_working_taxable',
        'returns_working_traditional',
        'returns_working_roth',
        'returns_working_hsa',
        'returns_retired_taxable',
        'returns_retired_traditional',
        'returns_retired_roth',
        'returns_retired_hsa',
        'yields_working_qualified',
        'yields_working_interest',
        'yields_retired_qualified',
        'yields_retired_interest',
        'years',
    ),
    'law': (
        'D6',
        'D7',
        'D8',
        'D9',
        'D10',
        'D11',
        'D12',
        'D17',
        'D18',
        'D19',
        'D30',
        'D31',
        'D32',
        'D33',
        'D34',
        'D35',
        'D36',
        'D37',
        'D38',
        'D144',
        'D145',
        'D146',
        'D147',
        'D148',
        'D149',
        'D150',
        'D154',
        'D155',
        'D156',
        'D160',
        'D161',
        'D162',
        'D163',
        'D164',
        'D165',
        'D166',
        'D167',
        'D168',
        'E89',
        'E90',
        'E91',
        'E92',
        'E93',
        'E94',
    ),
    'payroll': (
        'pre_tax_cash',
        'federal_income',
        'federal_compensation',
        'california_addback',
        'federal_payroll_tax',
        'sdi',
        'traditional_deferral',
        'employer_match',
        'hsa_deposit',
        'workplace_roth_primary',
        'workplace_roth_spouse',
        'fixed_employer_cents_by_owner_present',
        'fixed_employer_cents_by_owner_primary',
        'fixed_employer_cents_by_owner_spouse',
    ),
}
LISTS: dict[str, str] = {'year': 'Year', 'policy': 'Policy', 'opening': 'Opening', 'assumptions': 'Assume', 'law': 'Law', 'payroll': 'Pay'}
BASES: dict[str, int] = {'year': 0, 'policy': 51, 'opening': 105, 'assumptions': 127, 'law': 140, 'payroll': 184}
FIELDS: tuple[str, ...] = tuple(f'{LISTS[group]}!{name}' for group, names in VALUES.items() for name in names)
KINDS: dict[str, str] = {
    'Year!year': 'whole',
    'Year!step': 'whole',
    'Year!household': 'code',
    'Year!age': 'whole',
    'Year!spouse_age': 'whole',
    'Year!owner_age': 'whole',
    'Year!working': 'flag',
    'Year!filing_status': 'code',
    'Year!survivor': 'flag',
    'Year!has_spouse': 'flag',
    'Year!cpi': 'number',
    'Year!tax_index': 'number',
    'Year!medical_index': 'number',
    'Year!baseline_taxable': 'number',
    'Year!baseline_traditional': 'number',
    'Year!baseline_roth': 'number',
    'Year!baseline_hsa': 'number',
    'Year!wages': 'number',
    'Year!primary_wages': 'number',
    'Year!spouse_wages': 'number',
    'Year!deferral': 'number',
    'Year!hsa_contribution': 'number',
    'Year!match': 'number',
    'Year!social_security': 'number',
    'Year!other_income': 'number',
    'Year!exempt': 'number',
    'Year!cash_income': 'number',
    'Year!core_spending': 'number',
    'Year!fixed_spending': 'number',
    'Year!flexible_base': 'number',
    'Year!one_off': 'number',
    'Year!medical': 'number',
    'Year!qualified_medical': 'number',
    'Year!long_term_care': 'number',
    'Year!medicare_count': 'whole',
    'Year!surcharge_qualifies': 'flag',
    'Year!legacy_irmaa_count': 'whole',
    'Year!irmaa_single': 'flag',
    'Year!aca_actual': 'number',
    'Year!aca_benchmark': 'number',
    'Year!aca_guideline': 'number',
    'Year!roth_target': 'number',
    'Year!savings_capacity_primary': 'number',
    'Year!savings_capacity_spouse': 'number',
    'Year!roth_phaseout_present': 'flag',
    'Year!roth_phaseout_low': 'number',
    'Year!roth_phaseout_high': 'number',
    'Year!savings_share': 'number',
    'Year!rmd_divisor': 'number',
    'Year!sepp_window': 'flag',
    'Year!dating_rate': 'number',
    'Policy!federal_deduction': 'number',
    'Policy!loss_limit': 'number',
    'Policy!ss_low': 'number',
    'Policy!ss_high': 'number',
    'Policy!ss_low_rate': 'number',
    'Policy!ss_high_rate': 'number',
    'Policy!niit_rate': 'number',
    'Policy!niit_threshold': 'number',
    'Policy!amt_exemption': 'number',
    'Policy!amt_phaseout': 'number',
    'Policy!amt_phaseout_rate': 'number',
    'Policy!amt_threshold': 'number',
    'Policy!amt_rate': 'number',
    'Policy!amt_upper_rate': 'number',
    'Policy!payroll_wage_cap': 'number',
    'Policy!payroll_ss_rate': 'number',
    'Policy!payroll_medicare_rate': 'number',
    'Policy!payroll_add_medicare_rate': 'number',
    'Policy!payroll_add_medicare_threshold': 'number',
    'Policy!senior_deduction_count': 'whole',
    'Policy!ordinary_floor_1': 'number',
    'Policy!ordinary_floor_2': 'number',
    'Policy!ordinary_floor_3': 'number',
    'Policy!ordinary_floor_4': 'number',
    'Policy!ordinary_floor_5': 'number',
    'Policy!ordinary_floor_6': 'number',
    'Policy!ordinary_floor_7': 'number',
    'Policy!gains_floor_1': 'number',
    'Policy!gains_floor_2': 'number',
    'Policy!gains_floor_3': 'number',
    'Policy!aca_band_1_start': 'number',
    'Policy!aca_band_1_end': 'number',
    'Policy!aca_band_1_low': 'number',
    'Policy!aca_band_1_high': 'number',
    'Policy!aca_band_2_start': 'number',
    'Policy!aca_band_2_end': 'number',
    'Policy!aca_band_2_low': 'number',
    'Policy!aca_band_2_high': 'number',
    'Policy!aca_band_3_start': 'number',
    'Policy!aca_band_3_end': 'number',
    'Policy!aca_band_3_low': 'number',
    'Policy!aca_band_3_high': 'number',
    'Policy!aca_band_4_start': 'number',
    'Policy!aca_band_4_end': 'number',
    'Policy!aca_band_4_low': 'number',
    'Policy!aca_band_4_high': 'number',
    'Policy!aca_band_5_start': 'number',
    'Policy!aca_band_5_end': 'number',
    'Policy!aca_band_5_low': 'number',
    'Policy!aca_band_5_high': 'number',
    'Policy!aca_band_6_start': 'number',
    'Policy!aca_band_6_end': 'number',
    'Policy!aca_band_6_low': 'number',
    'Policy!aca_band_6_high': 'number',
    'Opening!year': 'whole',
    'Opening!taxable': 'number',
    'Opening!basis': 'number',
    'Opening!traditional': 'number',
    'Opening!hsa': 'number',
    'Opening!roth_ira_primary': 'number',
    'Opening!roth_ira_spouse': 'number',
    'Opening!roth_plan_primary': 'number',
    'Opening!roth_plan_spouse': 'number',
    'Opening!regular_primary': 'number',
    'Opening!regular_spouse': 'number',
    'Opening!conversions_primary': 'number',
    'Opening!conversions_spouse': 'number',
    'Opening!seasoned_primary': 'number',
    'Opening!seasoned_spouse': 'number',
    'Opening!first_ira_year_primary': 'whole',
    'Opening!first_ira_year_spouse': 'whole',
    'Opening!federal_loss': 'number',
    'Opening!state_loss': 'number',
    'Opening!irmaa_lookback_prior_year': 'number',
    'Opening!irmaa_lookback_opening_year': 'number',
    'Opening!tax_payable': 'number',
    'Assume!returns_working_taxable': 'number',
    'Assume!returns_working_traditional': 'number',
    'Assume!returns_working_roth': 'number',
    'Assume!returns_working_hsa': 'number',
    'Assume!returns_retired_taxable': 'number',
    'Assume!returns_retired_traditional': 'number',
    'Assume!returns_retired_roth': 'number',
    'Assume!returns_retired_hsa': 'number',
    'Assume!yields_working_qualified': 'number',
    'Assume!yields_working_interest': 'number',
    'Assume!yields_retired_qualified': 'number',
    'Assume!yields_retired_interest': 'number',
    'Assume!years': 'whole',
    'Law!D6': 'number',
    'Law!D7': 'number',
    'Law!D8': 'number',
    'Law!D9': 'number',
    'Law!D10': 'number',
    'Law!D11': 'number',
    'Law!D12': 'number',
    'Law!D17': 'number',
    'Law!D18': 'number',
    'Law!D19': 'number',
    'Law!D30': 'number',
    'Law!D31': 'number',
    'Law!D32': 'number',
    'Law!D33': 'number',
    'Law!D34': 'number',
    'Law!D35': 'number',
    'Law!D36': 'number',
    'Law!D37': 'number',
    'Law!D38': 'number',
    'Law!D144': 'number',
    'Law!D145': 'number',
    'Law!D146': 'number',
    'Law!D147': 'number',
    'Law!D148': 'number',
    'Law!D149': 'number',
    'Law!D150': 'number',
    'Law!D154': 'number',
    'Law!D155': 'number',
    'Law!D156': 'number',
    'Law!D160': 'number',
    'Law!D161': 'number',
    'Law!D162': 'number',
    'Law!D163': 'number',
    'Law!D164': 'number',
    'Law!D165': 'number',
    'Law!D166': 'number',
    'Law!D167': 'number',
    'Law!D168': 'number',
    'Law!E89': 'number',
    'Law!E90': 'number',
    'Law!E91': 'number',
    'Law!E92': 'number',
    'Law!E93': 'number',
    'Law!E94': 'number',
    'Pay!pre_tax_cash': 'number',
    'Pay!federal_income': 'number',
    'Pay!federal_compensation': 'number',
    'Pay!california_addback': 'number',
    'Pay!federal_payroll_tax': 'number',
    'Pay!sdi': 'number',
    'Pay!traditional_deferral': 'number',
    'Pay!employer_match': 'number',
    'Pay!hsa_deposit': 'number',
    'Pay!workplace_roth_primary': 'number',
    'Pay!workplace_roth_spouse': 'number',
    'Pay!fixed_employer_cents_by_owner_present': 'flag',
    'Pay!fixed_employer_cents_by_owner_primary': 'whole',
    'Pay!fixed_employer_cents_by_owner_spouse': 'whole',
}

# Year: risk_engine.facts.YearFacts
FACT_YEAR = 1
FACT_STEP = 2
FACT_HOUSEHOLD = 3
FACT_AGE = 4
FACT_SPOUSE_AGE = 5
FACT_OWNER_AGE = 6
FACT_WORKING = 7
FACT_FILING_STATUS = 8
FACT_SURVIVOR = 9
FACT_HAS_SPOUSE = 10
FACT_CPI = 11
FACT_TAX_INDEX = 12
FACT_MEDICAL_INDEX = 13
FACT_BASELINE_TAXABLE = 14
FACT_BASELINE_TRADITIONAL = 15
FACT_BASELINE_ROTH = 16
FACT_BASELINE_HSA = 17
FACT_WAGES = 18
FACT_PRIMARY_WAGES = 19
FACT_SPOUSE_WAGES = 20
FACT_DEFERRAL = 21
FACT_HSA_CONTRIBUTION = 22
FACT_MATCH = 23
FACT_SOCIAL_SECURITY = 24
FACT_OTHER_INCOME = 25
FACT_EXEMPT = 26
FACT_CASH_INCOME = 27
FACT_CORE_SPENDING = 28
FACT_FIXED_SPENDING = 29
FACT_FLEXIBLE_BASE = 30
FACT_ONE_OFF = 31
FACT_MEDICAL = 32
FACT_QUALIFIED_MEDICAL = 33
FACT_LONG_TERM_CARE = 34
FACT_MEDICARE_COUNT = 35
FACT_SURCHARGE_QUALIFIES = 36
FACT_LEGACY_IRMAA_COUNT = 37
FACT_IRMAA_SINGLE = 38
FACT_ACA_ACTUAL = 39
FACT_ACA_BENCHMARK = 40
FACT_ACA_GUIDELINE = 41
FACT_ROTH_TARGET = 42
FACT_SAVINGS_CAPACITY_PRIMARY = 43
FACT_SAVINGS_CAPACITY_SPOUSE = 44
FACT_ROTH_PHASEOUT_PRESENT = 45
FACT_ROTH_PHASEOUT_LOW = 46
FACT_ROTH_PHASEOUT_HIGH = 47
FACT_SAVINGS_SHARE = 48
FACT_RMD_DIVISOR = 49
FACT_SEPP_WINDOW = 50
FACT_DATING_RATE = 51
FACT_TOTAL = 51

# Policy: engine_fixture.federal_policy over risk_engine.tax.TaxTables.for_year
POLICY_FEDERAL_DEDUCTION = 1
POLICY_LOSS_LIMIT = 2
POLICY_SS_LOW = 3
POLICY_SS_HIGH = 4
POLICY_SS_LOW_RATE = 5
POLICY_SS_HIGH_RATE = 6
POLICY_NIIT_RATE = 7
POLICY_NIIT_THRESHOLD = 8
POLICY_AMT_EXEMPTION = 9
POLICY_AMT_PHASEOUT = 10
POLICY_AMT_PHASEOUT_RATE = 11
POLICY_AMT_THRESHOLD = 12
POLICY_AMT_RATE = 13
POLICY_AMT_UPPER_RATE = 14
POLICY_PAYROLL_WAGE_CAP = 15
POLICY_PAYROLL_SS_RATE = 16
POLICY_PAYROLL_MEDICARE_RATE = 17
POLICY_PAYROLL_ADD_MEDICARE_RATE = 18
POLICY_PAYROLL_ADD_MEDICARE_THRESHOLD = 19
POLICY_SENIOR_DEDUCTION_COUNT = 20
POLICY_ORDINARY_FLOOR_1 = 21
POLICY_ORDINARY_FLOOR_2 = 22
POLICY_ORDINARY_FLOOR_3 = 23
POLICY_ORDINARY_FLOOR_4 = 24
POLICY_ORDINARY_FLOOR_5 = 25
POLICY_ORDINARY_FLOOR_6 = 26
POLICY_ORDINARY_FLOOR_7 = 27
POLICY_GAINS_FLOOR_1 = 28
POLICY_GAINS_FLOOR_2 = 29
POLICY_GAINS_FLOOR_3 = 30
POLICY_ACA_BAND_1_START = 31
POLICY_ACA_BAND_1_END = 32
POLICY_ACA_BAND_1_LOW = 33
POLICY_ACA_BAND_1_HIGH = 34
POLICY_ACA_BAND_2_START = 35
POLICY_ACA_BAND_2_END = 36
POLICY_ACA_BAND_2_LOW = 37
POLICY_ACA_BAND_2_HIGH = 38
POLICY_ACA_BAND_3_START = 39
POLICY_ACA_BAND_3_END = 40
POLICY_ACA_BAND_3_LOW = 41
POLICY_ACA_BAND_3_HIGH = 42
POLICY_ACA_BAND_4_START = 43
POLICY_ACA_BAND_4_END = 44
POLICY_ACA_BAND_4_LOW = 45
POLICY_ACA_BAND_4_HIGH = 46
POLICY_ACA_BAND_5_START = 47
POLICY_ACA_BAND_5_END = 48
POLICY_ACA_BAND_5_LOW = 49
POLICY_ACA_BAND_5_HIGH = 50
POLICY_ACA_BAND_6_START = 51
POLICY_ACA_BAND_6_END = 52
POLICY_ACA_BAND_6_LOW = 53
POLICY_ACA_BAND_6_HIGH = 54
POLICY_TOTAL = 54

# Opening: risk_engine.facts.OpeningFacts
OPENING_YEAR = 1
OPENING_TAXABLE = 2
OPENING_BASIS = 3
OPENING_TRADITIONAL = 4
OPENING_HSA = 5
OPENING_ROTH_IRA_PRIMARY = 6
OPENING_ROTH_IRA_SPOUSE = 7
OPENING_ROTH_PLAN_PRIMARY = 8
OPENING_ROTH_PLAN_SPOUSE = 9
OPENING_REGULAR_PRIMARY = 10
OPENING_REGULAR_SPOUSE = 11
OPENING_CONVERSIONS_PRIMARY = 12
OPENING_CONVERSIONS_SPOUSE = 13
OPENING_SEASONED_PRIMARY = 14
OPENING_SEASONED_SPOUSE = 15
OPENING_FIRST_IRA_YEAR_PRIMARY = 16
OPENING_FIRST_IRA_YEAR_SPOUSE = 17
OPENING_FEDERAL_LOSS = 18
OPENING_STATE_LOSS = 19
OPENING_IRMAA_LOOKBACK_PRIOR_YEAR = 20
OPENING_IRMAA_LOOKBACK_OPENING_YEAR = 21
OPENING_TAX_PAYABLE = 22
OPENING_TOTAL = 22

# Assume: risk_engine.facts.Assumptions
ASSUME_RETURNS_WORKING_TAXABLE = 1
ASSUME_RETURNS_WORKING_TRADITIONAL = 2
ASSUME_RETURNS_WORKING_ROTH = 3
ASSUME_RETURNS_WORKING_HSA = 4
ASSUME_RETURNS_RETIRED_TAXABLE = 5
ASSUME_RETURNS_RETIRED_TRADITIONAL = 6
ASSUME_RETURNS_RETIRED_ROTH = 7
ASSUME_RETURNS_RETIRED_HSA = 8
ASSUME_YIELDS_WORKING_QUALIFIED = 9
ASSUME_YIELDS_WORKING_INTEREST = 10
ASSUME_YIELDS_RETIRED_QUALIFIED = 11
ASSUME_YIELDS_RETIRED_INTEREST = 12
ASSUME_YEARS = 13
ASSUME_TOTAL = 13

# Law: risk_engine.facts.law_cells formula cells
LAW_D6 = 1
LAW_D7 = 2
LAW_D8 = 3
LAW_D9 = 4
LAW_D10 = 5
LAW_D11 = 6
LAW_D12 = 7
LAW_D17 = 8
LAW_D18 = 9
LAW_D19 = 10
LAW_D30 = 11
LAW_D31 = 12
LAW_D32 = 13
LAW_D33 = 14
LAW_D34 = 15
LAW_D35 = 16
LAW_D36 = 17
LAW_D37 = 18
LAW_D38 = 19
LAW_D144 = 20
LAW_D145 = 21
LAW_D146 = 22
LAW_D147 = 23
LAW_D148 = 24
LAW_D149 = 25
LAW_D150 = 26
LAW_D154 = 27
LAW_D155 = 28
LAW_D156 = 29
LAW_D160 = 30
LAW_D161 = 31
LAW_D162 = 32
LAW_D163 = 33
LAW_D164 = 34
LAW_D165 = 35
LAW_D166 = 36
LAW_D167 = 37
LAW_D168 = 38
LAW_E89 = 39
LAW_E90 = 40
LAW_E91 = 41
LAW_E92 = 42
LAW_E93 = 43
LAW_E94 = 44
LAW_TOTAL = 44

# Pay: risk_engine.annual_payroll.AnnualPay of a confirmed year
PAY_PRE_TAX_CASH = 1
PAY_FEDERAL_INCOME = 2
PAY_FEDERAL_COMPENSATION = 3
PAY_CALIFORNIA_ADDBACK = 4
PAY_FEDERAL_PAYROLL_TAX = 5
PAY_SDI = 6
PAY_TRADITIONAL_DEFERRAL = 7
PAY_EMPLOYER_MATCH = 8
PAY_HSA_DEPOSIT = 9
PAY_WORKPLACE_ROTH_PRIMARY = 10
PAY_WORKPLACE_ROTH_SPOUSE = 11
PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT = 12
PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY = 13
PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_SPOUSE = 14
PAY_TOTAL = 14
