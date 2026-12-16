"""Build the engine's base-plan model for one recorded household.

``tests/test_python_baseline.py`` runs the model this returns and compares it with the frozen
v1.7.0 record. This file is the only part of that gate a later change may edit, and only to
change where the model's facts come from: the record's expectations never come from here.

Today the model is built from the calculated cells the v1.7.0 loader read, as stored in the
record, so the gate needs no workbook and no LibreOffice. When the engine stops reading
calculated cells, the same function builds the model from the household's entered inputs.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import python_baseline
from risk_engine.native_annual import NativeAnnualModel


def model(record: Mapping[str, Any]) -> NativeAnnualModel:
    """Return the base-plan model of a stored household."""
    return NativeAnnualModel(python_baseline.scenario_from(record))
