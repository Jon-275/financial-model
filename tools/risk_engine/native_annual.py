"""Independent annual calculation for the native workbook: the medical reserve of two stresses.

A market path is priced from the plan's facts at its own prices (``market.priced_model``).
The v1.7.0 route that rescaled the facts of the entered rate, ``price_path``, was deleted in
stage S1c of the precision change; ``tests/v170_price_path.py`` keeps it for the oracle.
"""
from collections.abc import Mapping
from dataclasses import replace
from math import isfinite
from types import MappingProxyType

from .annual import AnnualModel


class NativeAnnualModel(AnnualModel):
    """Keep the annual funding policy and add an explicit medical cash reserve.

    ``medical_reserve`` maps the age of each plan year to that year's medical price index and
    long-term care cost. It is read only while ``medical_floor`` is above zero.
    """

    medical_floor: float = 0
    medical_reserve: Mapping[int, tuple[float, float]] = MappingProxyType({})

    def hold_medical_reserve(self, floor: float, prices: Mapping[int, tuple[float, float]]) -> None:
        """Hold a yearly medical cash reserve of ``floor`` in today's dollars after work ends.

        ``prices`` gives, for the age of each plan year after work ends, the medical price
        index and the long-term care cost of that year. Long-term care is outside the reserve.
        """
        if not isfinite(floor) or floor < 0:
            raise ValueError('The medical reserve must be a nonnegative annual amount.')
        self.medical_floor = floor
        self.medical_reserve = MappingProxyType(dict(prices))

    def _advance(self,state,period,rates,cut,audit):
        if self.medical_floor and not period.working:
            i=self.inputs
            if period.age not in self.medical_reserve:
                raise ValueError('The medical reserve needs a price for every year after work ends.')
            medical_price,ltc=self.medical_reserve[period.age]
            surcharge=self._surcharge(state,period)
            floor=self.medical_floor*medical_price*(i[57] if period.survivor else 1)
            extra=max(0,floor-(period.medical+surcharge-ltc))
            period=replace(period,medical=period.medical+extra)
        return super()._advance(state,period,rates,cut,audit)

