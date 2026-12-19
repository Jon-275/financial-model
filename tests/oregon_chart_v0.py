"""Step V0 of unit OR-2: check the Oregon chart rule against the Department of Revenue's saved documents.

The documents (OR-ESTIMATE 2024 and 2025, Form OR-40 instructions 2024 and 2025) are kept
outside the repository; ``law_verification.json`` rows 35 to 38 name each by its sha256. They
are untrusted downloads: convert each to text with ``pdftotext -layout`` into a folder of its
own, then run this command on that folder with ``python -I``:

    PYTHONPATH=tools python -I tests/oregon_chart_v0.py FOLDER

It reads the rate charts and the tax tables as text and prints, for each chart, the printed
bases and the rule's (``oregon_shared_quote.chart_bases``), and for each year's tax tables
(taxable income under 50,000) how many entries differ from the rule's chart at the band's
midpoint, rounded to the dollar, and the largest gap at a band's edge. The charts themselves
are transcribed in ``test_oregon_dor_chart`` and held there with no documents needed.
"""

from __future__ import annotations

import re
import sys
from fractions import Fraction
from math import floor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools')]

from risk_engine import oregon_shared_quote as oregon  # noqa: E402  (the path above makes tools importable)
from risk_engine.oregon_shared_quote import OregonAmounts  # noqa: E402

RATES = tuple(Fraction(rate) for rate in ('.0475', '.0675', '.0875', '.099'))
# The final Single floors of 2024 and 2025 (OR-17 2025, last page), which the OR-40 charts and tables use.
FINAL_FLOORS = {2024: (4_300, 10_750), 2025: (4_400, 11_100)}
TOP = 125_000


def number(text: str) -> int:
    """Read a printed dollar figure."""
    return int(text.replace(',', '').replace('$', ''))


def year_amounts(floors: tuple[int, int]) -> OregonAmounts:
    """Return a year's amounts with these Single floors; only the floors matter to the chart."""
    return OregonAmounts(0, 0, 0, floors, (0, 0, 0, 0, 0, 0))


def estimate_charts(text: str) -> dict[int, tuple[tuple[int, int], tuple[int, ...]]]:
    """Read Chart S and Chart J from OR-ESTIMATE p.3: Single floors and the printed bases, by filers."""
    found = [(number(low), number(base))
             for low, base in re.findall(r'Over \$([\d,]+)\s+(?:but not over\s+)?\$([\d,]+) plus', text)]
    if len(found) != 6:
        raise ValueError(f'expected six chart rows, read {len(found)}')
    single, joint = found[:3], found[3:]
    return {1: ((single[0][0], single[1][0]), tuple(base for _, base in single)),
            2: ((joint[0][0] // 2, joint[1][0] // 2), tuple(base for _, base in joint))}


def chart_tax(income: Fraction, floors: tuple[int, int], filers: int) -> Fraction:
    """Return the rule's chart tax at ``income``; the band below a floor owns it."""
    edges = (0, *(f * filers for f in floors), TOP * filers)
    bases = (0, *oregon.chart_bases(year_amounts(floors), filers))
    band = sum(income > edge for edge in edges[1:])
    return bases[band] + RATES[band] * (income - edges[band])


def tables(text: str) -> list[tuple[int, int, int, int]]:
    """Read every (at least, less than, column S, column J) row of the OR-40 tax tables."""
    rows = []
    for line in text.splitlines():
        for match in re.finditer(r'([\d,]+)\s*[–—-]\s*([\d,]+)\s+([\d,]+)\s+([\d,]+)', line):
            low, high, single, joint = (number(group) for group in match.groups())
            if low < high <= 50_000 and high - low <= 100:
                rows.append((low, high, single, joint))
    return rows


def main(folder: Path) -> int:
    """Print the V0 comparison; return the number of table entries that differ from the rule."""
    differ = 0
    for year in (2024, 2025):
        charts = estimate_charts((folder / f'publication-or-estimate_101-026_{year}.txt').read_text())
        for filers, (floors, printed) in charts.items():
            rule = oregon.chart_bases(year_amounts(floors), filers)
            print(f'OR-ESTIMATE {year} {"S" if filers == 1 else "J"}: floors {floors}, printed {printed}, rule {rule}')
        rows = tables((folder / f'form-or-40-inst_101-040-1_{year}.txt').read_text())
        missed, worst = 0, Fraction(0)
        for low, high, single, joint in rows:
            for filers, printed in ((1, single), (2, joint)):
                floors = FINAL_FLOORS[year]
                if floor(chart_tax(Fraction(low + high, 2), floors, filers) + Fraction(1, 2)) != printed:
                    missed += 1
                worst = max(worst, *(abs(printed - chart_tax(Fraction(edge), floors, filers)) for edge in (low, high)))
        print(f'OR-40 {year} tax tables: {len(rows)} rows x 2 columns; differ from the rule at the band midpoint: '
              f'{missed}; largest gap at a band edge {float(worst)}')
        differ += missed
    return differ


if __name__ == '__main__':
    sys.exit(1 if main(Path(sys.argv[1])) else 0)
