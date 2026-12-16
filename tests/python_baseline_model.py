"""Build the engine's base-plan model for one recorded household.

``tests/test_python_baseline.py`` runs the model this returns and compares it with the frozen
v1.7.0 record. This file is the only part of that gate a later change may edit, and only to
change where the model's facts come from: the record's expectations never come from here.

The model is built from the household's entered inputs alone: the tracked workbook's formula
view, which is never recalculated, with the record's entered overrides laid over it. Nothing
comes from the record's ``facts`` or from any calculated cell. The tracked file's own
calculated cells belong to the Example plan, so a fact still read from a calculated cell
would be another household's and could not match the record. The gate needs no LibreOffice.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import saved_ledger
from risk_engine.facts import plan_facts
from risk_engine.native_annual import NativeAnnualModel


def model(record: Mapping[str, Any]) -> NativeAnnualModel:
    """Return the base-plan model of a stored household, from its entered inputs."""
    inputs = saved_ledger.plan_inputs(record)
    built = NativeAnnualModel.from_facts(inputs, plan_facts(inputs))
    assert isinstance(built, NativeAnnualModel)
    return built
