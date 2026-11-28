"""The opt-in household profile used for deterministic workbook qualification."""

PROFILE_ROW = 137
PROFILE_LABEL = 'Household filing profile (diagnostic)'
PROFILE_ACTIVE_FORMULA = '=INDEX($D$137:$F$137,1,$B$4)'
HOUSEHOLD_COLUMN = 'CH'
HOUSEHOLD_LABEL = 'Household profile'
MARKET_DISABLED_REASON = 'Market risk is disabled in the household filing profile diagnostic.'

# Keep dormant spouse and survivor inputs out of the independent calculation.
SINGLE_DORMANT_INPUTS = {
    9: 0, 11: 1, 54: 999, 55: 0, 56: 1, 57: 1,
    90: 1, 91: 1, 92: 0, 94: 0, 96: 126,
    103: 0, 105: 126, 107: 0, 109: 0, 111: 0, 113: 0, 115: 0, 117: 0, 118: 0, 120: 0,
    126: 1,
}
