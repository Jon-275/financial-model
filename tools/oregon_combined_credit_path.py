"""Author the private 2027–2028 Oregon settlement handoff."""

from types import ModuleType

import oregon_combined_credit_quote as quote
import oregon_combined_credit_search as search
import oregon_combined_credit_settlement as settlement
from oregon_dated_settlement import Year


SCHEMA = 'oregon-combined-credit-path-v1'
QUOTE = f'{quote.SHEET} 2028'
SEARCH = f'{search.SHEET} 2028'
BANK = f'{search.BANK} 2028'
SETTLEMENT = f'{settlement.SHEET} 2028'


def configure(model: ModuleType, years: dict[int, Year], *, schema: str = SCHEMA, live_spending: bool = False) -> None:
    """Bind both years to one workbook schema, household, and opening state."""
    quote.configure(model, years, funding_sheet=search.SHEET, fixed_year=2027)
    search.configure(model, years, settlement=True, live_spending=live_spending)
    settlement.configure(model, schema=schema, fixed_year=2027)
    quote.configure(model, years, sheet=QUOTE, funding_sheet=SEARCH, fixed_year=2028, prior_quote=quote.SHEET)
    search.configure(model, years, settlement=True, sheet=SEARCH, bank_name=BANK,
                     quote_sheet=QUOTE, prior=settlement.SHEET, live_spending=live_spending)
    settlement.configure(model, sheet=SETTLEMENT, search_sheet=SEARCH, quote_sheet=QUOTE,
                         schema=schema, fixed_year=2028)
    for sheet, year in ((settlement.SHEET, 2027), (SETTLEMENT, 2028)):
        model.put(sheet, 'A1', f'Oregon annual settlement • {year}', 'report_title')
    for sheet, year in ((search.SHEET, 2027), (SEARCH, 2028)):
        model.put(sheet, 'A1', f'Oregon funding search • {year}', 'report_title')
    for sheet, year in ((quote.SHEET, 2027), (QUOTE, 2028)):
        model.put(sheet, 'A1', f'Oregon tax and credits • {year}', 'report_title')
    model.put(SETTLEMENT, 'A2', 'Opening balances link from 2027. Use the 2028 tabs to update this year’s assumptions.',
              'report_caption')
    model.put(SEARCH, 'A2', 'Enter 2028 cash and account limits here. Enter this year’s tax and coverage facts on the 2028 quote.',
              'report_caption')
    model.put('README', 'B15', 'Enter the 2027 and 2028 facts in the dated Oregon sheets. Review both settlements.',
              'report_caption')
