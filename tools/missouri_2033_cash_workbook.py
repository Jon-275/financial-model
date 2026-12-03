"""Inspect the live Missouri Joint cash handoff from 2032 to 2033."""

from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from author_model import author
from missouri_2032_cash_workbook import (
    CASE as PRIOR_INPUTS, CASH as PRIOR_CASH, _JointCashInputs, _joint_cash_sheets, cash_2032_sheets,
)
from missouri_2033_joint import Missouri2033JointSettlement
from risk_engine.tax import TaxTables


CASE = 'Missouri 2033 Inputs'
TAX = 'Missouri 2033 Taxes'
SEARCH = 'Missouri 2033 Draw'
CASH = 'Missouri 2033 Cash'


def author_missouri_2033_cash(
    source: Path, proof: Missouri2033JointSettlement, tables: TaxTables, output: Path,
) -> None:
    """Price the selected year from the preceding spreadsheet's actual close."""
    if not isinstance(proof, Missouri2033JointSettlement) or proof.mandatory_draw:
        raise ValueError('Supply a verified Joint cash year before mandatory distributions.')
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a new macro-free workbook for the reviewed Missouri 2033 case.')
    digest = sha256(source.read_bytes()).hexdigest()
    if digest != proof.prefix.history.identity.source_sha256:
        raise ValueError('Use the original source for both reviewed Missouri cash years.')
    facts = proof.facts
    inputs = _JointCashInputs(
        proof.annual, proof.policy, digest, facts.traditional_owner, facts.requested_access, facts.living_spending,
        proof.dated_expenses, sum((owner.cash_cost.dollars for owner in facts.medicare), Decimal(0)),
        facts.prior_magi, Decimal(0), float(format(proof.closing.price_index, '.15g')),
        float(proof.closing.rates.traditional_return),
    )
    prior_input, prior_cash = (f"'{name}'!" for name in (PRIOR_INPUTS, PRIOR_CASH))
    owner = 'BC'[facts.traditional_owner - 1]
    prior_ready = f'EXACT({prior_cash}B2,"Ready")'
    sheets = cash_2032_sheets(source, proof.prefix, tables)
    sheets.update(_joint_cash_sheets(
        inputs, tables, (CASE, TAX, SEARCH, CASH),
        evidence={
            'A34': 'Current inflation', 'B34': float(proof.closing.rates.inflation),
            'A35': 'First required distribution year', 'B35': proof.required_distribution_year,
            'A36': 'Mandatory draw in cents', 'B36': 0,
        },
        input_links={f'{owner}31': f'=IF({prior_ready},{prior_cash}B45,0)',
                     'B28': f'=IF({prior_ready},{prior_input}B28*(1+B34),0)'},
        prior_cash_links={f'{col}{current}': f'=IF({prior_ready},{prior_cash}{col}{previous},0)'
                          for current, previous in ((11, 40), (16, 43), (17, 44)) for col in 'BC'},
        prior_ready=prior_ready,
    ))
    author({'order': list(sheets), 'cells': sheets}, output)
