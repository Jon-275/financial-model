"""Check the Missouri risk and funding capture with the exact prepared receipts."""

from decimal import Decimal
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from missouri_dual_profile import mount_missouri_filing_pair
from missouri_mount_parts import _cells, _write
from missouri_retirement_batch import expected_missouri_retirement_batch
from missouri_shared_capture import READY, STATE, _formulas, compile_parts, verify_parts
from package_macro import SOURCE
from package_model import pack, paths, read, x
from shared_cash_private_report import data_formulas
from shared_cash_private_writer import audit_transaction_order, runner_source
from test_risk_missouri_dual_profile import FIXTURES, MOUNTED, build_checkout_donors, build_prepared_source, digest
from workbook_recalc import recalculate
from xlsx_read import Workbook
from xlsx_values import write_values


_CALC = environ.get('SOFFICE_BIN') or which('soffice')


class MissouriSharedCaptureFormulas(TestCase):
    def test_derived_shared_writer_and_report_keep_the_freshness_gates(self) -> None:
        """Keep the inherited transaction and report checks before attaching the new routes."""
        runner = runner_source(SOURCE.read_text(encoding='ascii'), stable_parameters=True)
        audit_transaction_order(runner)
        self.assertIn('RequirePrivateRoute book', runner)
        guard = runner.split('Private Function ReadPrivateRoute(', 1)[1].split('End Function', 1)[0]
        for state in ('MO', 'OR'):
            self.assertIn(f'If SameStateText(code, "{state}") Then RaiseRunError', guard)
        formulas = data_formulas(stable_parameters=True)
        self.assertIn('EXACT(Risk_Data!$Z$8,Market_Paths!$BB$3)', formulas['AA6'])
        self.assertIn('EXACT(Market_Paths!$AL$3,"OK")', formulas['AA6'])

    def test_capture_has_cash_ledger_units_and_protected_horizon(self) -> None:
        """Keep owner IRA cents, nominal debt and current-value funding distinct."""
        authored = _formulas()
        self.assertEqual(authored['Trial_Inputs']['B70'], f"IF({READY},'Missouri Retirement Receipt'!$B$5,0)")
        first, cash = authored['Trial_Projection'], authored['Trial_Cash_Flow']
        self.assertIn('SUM(BC6,BE6)', first['BH6'])
        self.assertIn('BH6/G6', first['BN6'])
        self.assertIn('SUM(Trial_Cash_Flow!O6,Trial_Cash_Flow!Q6)', first['BR6'])
        self.assertIn("SUM('Missouri Retirement Receipt'!Z9,'Missouri Retirement Receipt'!AA9)/100", first['W6'])
        self.assertIn("'Missouri Retirement Receipt'!AU9", cash['O6'])
        self.assertIn("'Missouri Retirement Receipt'!AV9", cash['Q6'])
        self.assertIn("AE7/Trial_Projection!G6", authored['Market_Paths']['AF7'])


@skipUnless(FIXTURES, 'Set MISSOURI_MOUNT_FIXTURES to the exact retained fictional workbook directory.')
class MissouriSharedCaptureReplay(TestCase):
    def test_compiles_approved_formulas_and_refuses_stale_parts(self) -> None:
        """Require both active receipt formulas and untouched formulas for other states."""
        source = Path(FIXTURES) / 'closed-dual-assembled.xlsx'
        self.assertEqual(digest(source), MOUNTED)
        with TemporaryDirectory() as directory, ZipFile(source) as approved:
            result = Path(directory) / 'capture.xlsx'
            compiled = compile_parts(approved)
            tabs = paths(approved)
            self.assertEqual(set(compiled), {tabs[sheet] for sheet in _formulas()})
            self.copy_parts(approved, result, compiled)
            with ZipFile(result) as issued:
                verify_parts(issued, approved_source=approved)
                checks = {
                    ('Trial_Inputs', 'B70'), ('Trial_Projection', 'W6'), ('Trial_Projection', 'BH6'),
                    ('Trial_Cash_Flow', 'Q6'), ('Market_Paths', 'AF7'), ('Trial_Checks', 'N6'),
                }
                for name, address in checks:
                    former = _cells(read(approved, tabs[name]))[address].findtext(x('f'))
                    changed = _cells(read(issued, tabs[name]))[address].findtext(x('f'))
                    expected = _formulas()[name][address]
                    self.assertEqual(changed, f'IF({STATE},{expected},{former})')
                projection = tabs['Trial_Projection']
                draft = read(issued, projection)
                _write(draft, 'BH6', f'=IF({STATE},{_formulas()["Trial_Projection"]["BH6"]},0)')
                replaced = Path(directory) / 'fallback.xlsx'
                self.copy_parts(issued, replaced, {projection: pack(draft)})
                with ZipFile(replaced) as invalid, self.assertRaisesRegex(ValueError, 'approved worksheet Trial_Projection'):
                    verify_parts(invalid, approved_source=approved)

            receipt = tabs['Missouri Retirement Receipt']
            draft = read(approved, receipt)
            _write(draft, 'K51', '=1')
            replaced = Path(directory) / 'receipt.xlsx'
            self.copy_parts(approved, replaced, {receipt: pack(draft)})
            with ZipFile(replaced) as invalid, self.assertRaisesRegex(ValueError, 'receipt changed at K51'):
                compile_parts(invalid)

    @staticmethod
    def copy_parts(archive: ZipFile, result: Path, changed: dict[str, bytes]) -> None:
        """Write the disposable package without saving through a workbook application."""
        with ZipFile(result, 'x', ZIP_DEFLATED) as copy:
            for part in archive.namelist():
                copy.writestr(part, changed[part] if part in changed else archive.read(part))


@skipUnless(_CALC, 'Use LibreOffice Calc to reconcile the shared Missouri capture')
class MissouriSharedCaptureCalculation(TestCase):
    def test_both_filing_routes_match_the_independent_cash_path(self) -> None:
        """Calculate the real shared capture through age 105, including depletion."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prepared = build_prepared_source(root)
            fixtures = tuple(build_checkout_donors(prepared, root))
            mounted, capture, saved = (root / name for name in ('mounted.xlsx', 'capture.xlsx', 'saved'))
            saved.mkdir()
            mount_missouri_filing_pair(prepared, *(donor for donor, *_ in fixtures), mounted,
                                       approved_common_sha256=digest(prepared), retirement=True)
            with ZipFile(mounted) as source:
                MissouriSharedCaptureReplay.copy_parts(source, capture, compile_parts(source))
            depleted = False
            for slot, (_, nominal, request, years) in enumerate(fixtures, 1):
                with self.subTest(slot=slot):
                    trial = 2204
                    outcomes = expected_missouri_retirement_batch(nominal, request, years, pairs=1, end_age=75)
                    expected = next(outcome for outcome in outcomes if outcome.trial_id == trial)
                    case = root / f'slot-{slot}.xlsx'
                    write_values(capture, case, {'Plan Inputs': {'B4': slot}, 'Risk_Trials': {'B3': trial},
                                                 'Risk_Settings': {'B30': 2026, 'B31': 1, 'B32': 0}})
                    result = recalculate(case, saved, root / f'calc-{slot}', _CALC, 480)
                    with Workbook(result) as book:
                        receipt = book['Missouri Retirement Receipt']
                        self.assertIs(receipt['B6'].value, True)
                        self.assertEqual(receipt['B3'].value, trial)
                        observations = [(year, year.settlement) for year in expected.early.result.years]
                        observations.extend((year, year.taxable_settlement.settlement if year.taxable_settlement
                                             else None) for year in expected.later)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, len(observations) + 1)
                        for index, (year, priced) in enumerate(observations, 6):
                            closing = year.closing
                            ira = sum(owner.balance for owner in closing.owners)
                            depleted |= ira == closing.cash == 0 and closing.bills_payable > 0
                            draw = Decimal(sum(priced.funding.owner_draw_cents)).scaleb(-2) if priced else 0
                            tax = priced.funding.quote.cash_tax_due if priced else 0
                            if priced:
                                tax_paid = priced.prior_tax_paid + priced.current_tax_paid
                                bills_paid = priced.prior_bills_paid + priced.current_bills_paid
                            else:
                                tax_paid = year.opening.tax_payable - closing.tax_payable
                                bills_paid = year.opening.cash - tax_paid - closing.cash
                            projection = (('B', year.rates.year), ('W', draw), ('AV', tax), ('BC', closing.cash),
                                          ('BE', ira), ('BH', ira + closing.cash),
                                          ('BR', closing.tax_payable + closing.bills_payable))
                            cash = (('M', tax), ('N', tax_paid), ('O', closing.tax_payable),
                                    ('P', bills_paid), ('Q', closing.bills_payable))
                            for sheet, amounts in (('Trial_Projection', projection), ('Trial_Cash_Flow', cash)):
                                for column, amount in amounts:
                                    address = f'{column}{index}'
                                    observed = book[sheet][address].value
                                    self.assertIn(type(observed), (int, float), (slot, sheet, address, observed))
                                    self.assertLessEqual(abs(Decimal(str(observed)) - Decimal(str(amount))),
                                                         Decimal('1e-8'), (slot, sheet, address, observed, amount))
            self.assertTrue(depleted, 'The checked paths must cover depleted balances and unpaid bills.')
