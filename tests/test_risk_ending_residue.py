"""Keep sub-cent float residue out of Roth closings and the representative-path ranking.

A Roth draw that takes every accessible layer subtracted the earlier layers from the
draw, which can fall an ulp short of the next layer's access. The layer then kept a
residue (about 4e-12) that compounded to the plan's end and ranked an empty portfolio
above every other empty one. The three ranking engines (Python, the VBA runner and the
worksheet rank formulas) now compare whole cents, so residue ties and the documented
tie-breakers decide.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import model_plan
import native_capture
from native_results import write_rank_formulas
from risk_engine.annual import roth_layer_draws
from risk_engine.paths import TrialOutcome
from risk_engine.report import _representative_trials, ending_cents

ROOT = Path(__file__).resolve().parents[1]
RUNNER = (ROOT / 'tools/vba/RunMarketRisk.bas').read_text()
# Phase 3 ca-joint, path 1353, 2045: the Roth draw equals the summed access of two layers,
# but the draw less the first layer is 27386.614082216838, an ulp pair below the second.
ACCESS = (5735.515790633965, 27386.61408221684, 0.0, 0.0)


def runner_procedure(name: str) -> str:
    """Return one VBA procedure of the market risk runner."""
    match = re.search(rf'^Private Function {name}\b.*?^End Function$', RUNNER, re.M | re.S)
    if match is None:
        raise AssertionError(f'Missing runner procedure: {name}')
    return match[0]


def roth_row(r: int) -> dict[str, str]:
    """Return the compiled Roth_Access formulas of one annual row."""
    with patch.object(model_plan, 'put') as put:
        model_plan.roth()
    return {call.args[1][:-len(str(r))]: call.args[2] for call in put.call_args_list
            if call.args[0] == 'Roth_Access' and call.args[1].endswith(str(r))
            and call.args[1][:-len(str(r))].isalpha()}


def calc(book: Workbook, root: Path) -> Workbook:
    """Recalculate a workbook in LibreOffice and return its saved values."""
    office = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')
    if office is None:
        raise unittest.SkipTest('Install LibreOffice or set SOFFICE_BIN for formula execution.')
    source, output = root / 'input.xlsx', root / 'calc'
    output.mkdir()
    book.save(source)
    subprocess.run([office, f'-env:UserInstallation={root.as_uri()}/profile', '--headless',
                    '--convert-to', 'xlsx', '--outdir', str(output), str(source)],
                   check=True, timeout=60, capture_output=True)
    return load_workbook(output / source.name, data_only=True)


class RothLayerResidueTests(unittest.TestCase):
    def test_the_fixture_reproduces_the_float_shortfall(self) -> None:
        """Subtracting the first layer from the full draw falls short of the second layer."""
        self.assertLess(sum(ACCESS) - ACCESS[0], ACCESS[1])

    def test_a_draw_of_all_access_pays_every_layer_in_full(self) -> None:
        """Each layer the draw covers pays its whole access, so it closes at exactly zero."""
        draws = roth_layer_draws(sum(ACCESS), ACCESS)
        self.assertEqual(draws, ACCESS)
        self.assertEqual([limit - draw for limit, draw in zip(ACCESS, draws)], [0.0] * 4)

    def test_a_partial_draw_keeps_layer_order(self) -> None:
        """A draw below the access still takes layers in order and leaves the rest."""
        self.assertEqual(roth_layer_draws(10_000.0, ACCESS), (ACCESS[0], 10_000.0 - ACCESS[0], 0.0, 0.0))
        self.assertEqual(roth_layer_draws(1_000.0, ACCESS), (1_000.0, 0.0, 0.0, 0.0))
        self.assertEqual(roth_layer_draws(0.0, ACCESS), (0.0, 0.0, 0.0, 0.0))
        self.assertEqual(roth_layer_draws(40.0, (10.0, 0.0, 20.0, 15.0)), (10.0, 0.0, 20.0, 10.0))

    def test_workbook_layers_use_the_same_breakpoints(self) -> None:
        """Each later layer pays its access once the draw covers the access through it."""
        cells = roth_row(6)
        y = model_plan.pj('Y', 6)
        expected = {
            'U': f'MIN({y},P6)',
            'V': f'IF({y}>=SUM(P6:Q6),Q6,MIN(MAX(0,{y}-U6),Q6))',
            'W': f'IF({y}>=SUM(P6:R6),R6,MIN(MAX(0,{y}-SUM(U6:V6)),R6))',
            'X': f'IF({y}>=SUM(P6:S6),S6,MIN(MAX(0,{y}-SUM(U6:W6)),S6))',
        }
        for column, formula in expected.items():
            with self.subTest(column=column):
                self.assertEqual(cells[column], model_plan.active(6, formula))

    def test_calc_calculates_the_compiled_layer_draws(self) -> None:
        """The compiled draws calculate in Calc for a full and a partial draw.

        Calc snaps a near-equal subtraction to zero, so it never showed the residue; Excel and
        the Python engine did. The breakpoint test above is the check that fails without the fix.
        """
        book = Workbook()
        book.active.title = 'Inputs'
        book['Inputs']['B70'] = 125
        accounts = book.create_sheet('Roth_Access')
        projection = book.create_sheet('Projection')
        cases = {6: ACCESS, 7: (10.0, 0.0, 20.0, 15.0)}
        for r, access in cases.items():
            for column, value in zip('PQRS', access):
                accounts[f'{column}{r}'] = value
            cells = roth_row(r)
            for column in 'TUVWX':
                accounts[f'{column}{r}'] = cells[column]
            projection[f'Y{r}'] = f'=Roth_Access!T{r}'
            # The closing of each layer whose opening equals its access.
            for column, draw, closing in zip('PQRS', 'UVWX', ('AI', 'AJ', 'AK', 'AL')):
                accounts[f'{closing}{r}'] = f'=MAX(0,{column}{r}-{draw}{r})'
        with TemporaryDirectory(prefix='roth-residue-') as directory:
            saved = calc(book, Path(directory))
            self.addCleanup(saved.close)
            sheet = saved['Roth_Access']
            for r, access in cases.items():
                with self.subTest(row=r):
                    # Calc saves 15 significant digits.
                    for column, limit in zip('UVWX', access):
                        self.assertAlmostEqual(sheet[f'{column}{r}'].value, limit, places=6)
                    self.assertEqual([sheet[f'{column}{r}'].value for column in ('AI', 'AJ', 'AK', 'AL')], [0] * 4)


class EndingBalanceRankTests(unittest.TestCase):
    def test_cents_round_half_up(self) -> None:
        """Residue rounds to zero cents and a genuine cent stays distinct."""
        self.assertEqual([ending_cents(value) for value in (0.0, 4.344041527678507e-12, 0.004, 0.005, 0.01, 1234.5)],
                         [0, 0, 0, 1, 1, 123450])

    def test_paths_differing_by_residue_fall_to_the_tie_breakers(self) -> None:
        """An empty path with 1e-12 left ranks with the other empty paths, by first shortfall age."""
        residue = TrialOutcome(92, 70, 1e-12, 727_036.02)
        empty = TrialOutcome(5, 80, 0.0, 500_000.0)
        self.assertEqual(_representative_trials([empty, residue])[0], ('Low', 10, 92))
        self.assertEqual(_representative_trials([residue, empty])[0], ('Low', 10, 92))

    def test_a_cent_still_outranks_an_empty_path(self) -> None:
        """Rounding only removes sub-cent differences."""
        cent = TrialOutcome(92, 70, 0.01, 0.0)
        empty = TrialOutcome(5, 80, 0.0, 500_000.0)
        self.assertEqual(_representative_trials([cent, empty])[0], ('Low', 10, 5))

    def test_runner_compares_the_same_whole_cents(self) -> None:
        """ComparePaths ranks by the whole-cent key Python uses before its tie-breakers."""
        compare = runner_procedure('ComparePaths')
        self.assertIn('difference = EndingCents(data(a, ENDING_REAL_FIELD)) - EndingCents(data(b, ENDING_REAL_FIELD))',
                      compare)
        self.assertNotIn('CDbl(data(a, ENDING_REAL_FIELD)) - CDbl(data(b, ENDING_REAL_FIELD))', compare)
        cents = runner_procedure('EndingCents')
        self.assertIn('EndingCents = Int(CDbl(value) * 100# + 0.5)', cents)

    def test_rank_formulas_compare_whole_cents_in_calc(self) -> None:
        """The worksheet rank that validates the chosen paths ties residue the same way."""
        book = Workbook()
        book.active.title = 'Risk_Settings'
        book['Risk_Settings']['B29'] = 3
        trials = book.create_sheet('Risk_Trials')
        write_rank_formulas(lambda address, value, _: trials.__setitem__(address, value))
        first = native_capture.FIRST
        for offset, (code, balance, age, gap) in enumerate(((1, 1e-12, 70, 727_036.02),
                                                            (2, 0.0, 80, 500_000.0),
                                                            (3, 0.01, None, 0.0))):
            r = first + offset
            for column, value in (('A', code), ('C', 1), ('E', age), ('F', gap), ('G', balance)):
                trials[f'{column}{r}'] = value
        with TemporaryDirectory(prefix='rank-residue-') as directory:
            saved = calc(book, Path(directory))
            self.addCleanup(saved.close)
            ranks = [saved['Risk_Trials'][f'{native_capture.RANK}{first + offset}'].value for offset in range(3)]
        self.assertEqual(ranks, [1, 2, 3])


if __name__ == '__main__':
    unittest.main()
