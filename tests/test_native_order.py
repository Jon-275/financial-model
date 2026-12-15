"""The dependency check must reject a missing stage and unsafe dynamic addresses."""
import unittest
from pathlib import Path
from native_order_acceptance import (
    amount_columns, annual_reference, public_input_link, read_stages, references, solver_read_kind, solver_references,
    verify_funding_cleanup, verify_state_preparation, walk_order,
)


class OrderedCalculationTests(unittest.TestCase):
    def test_v4_must_prepare_state_before_using_trial_inputs(self) -> None:
        """An omitted or late cloned jurisdiction leaves the v4 input stage unprepared."""
        state = ('Trial_Inputs', (2, 136, 2, 136))
        controls = ('Trial_Inputs', (2, 4, 3, 133))
        verify_state_preparation([state, controls])
        verify_state_preparation([('Trial_Inputs', (2, 4, 3, 136))])
        for regions in ([controls], [controls, state]):
            with self.subTest(regions=regions), self.assertRaisesRegex(ValueError, 'B136 must calculate before'):
                verify_state_preparation(regions)

    def test_a_range_resolves_its_internal_dependencies(self):
        graph={('market',1):set(),('market',2):{('market',1)},('projection',1):{('market',2)}}
        walk_order(graph,('market','projection'))

    def test_earlier_range_must_recalculate_after_new_cross_sheet_precedent(self):
        graph={('projection',1):set(),('funding',1):{('projection',1)},('projection',2):{('funding',1)}}
        with self.assertRaisesRegex(ValueError,'unresolved'):
            walk_order(graph,('projection','funding'))
        walk_order(graph,('projection','funding','projection'))

    def test_cyclic_and_unknown_cell_references_do_not_pass(self):
        with self.assertRaisesRegex(ValueError,'unresolved'):
            walk_order({('projection',1):{('cash',1)},('cash',1):{('projection',1)}},('projection','cash')*2)
        for formula in ('INDIRECT(A1)', 'OFFSET(A1,1,0)', 'UnclassifiedSourceRange', '[other.xlsx]Inputs!B8'):
            with self.subTest(formula=formula), self.assertRaises(ValueError):
                list(references(formula,'Trial_Projection'))

    def test_future_year_rejected_and_previous_year_already_settled(self):
        current, = references('Trial_Projection!BH7', 'Trial_Checks')
        fields = {('Trial_Projection', 60)}
        self.assertEqual(annual_reference(current, 7, fields), fields)
        self.assertEqual(annual_reference(current, 8, fields), set())
        with self.assertRaisesRegex(ValueError, 'Forward financial dependency'):
            annual_reference(current, 6, fields)

    def test_trial_expenses_must_reach_the_same_public_input(self):
        with self.assertRaisesRegex(ValueError, 'Missing Trial_Inputs!C75'):
            public_input_link(3, 75, {})
        with self.assertRaisesRegex(ValueError, 'does not read its public input'):
            public_input_link(3, 75, {(3, 75): 'Inputs!C76'})
        public_input_link(3, 75, {(3, 75): 'IF(ISBLANK(Inputs!C75),"",Inputs!C75)'})

    def test_shared_solver_formula_cannot_read_a_future_year_at_its_far_end(self):
        with self.assertRaisesRegex(ValueError, 'reads outside its year'):
            list(solver_references(2, 2, 'A3', 'B2:B124', 2, 44))
        local = list(solver_references(2, 2, 'A2', 'B2:B124', 2, 44))
        self.assertEqual({ref.top for ref in local}, {2, 124})

    def test_later_funding_inputs_must_be_calculated_before_their_withdrawal_search(self):
        source = (Path(__file__).resolve().parents[1] / 'tools/vba/RunMarketRisk.bas').read_text()
        later_source = 'solver.Range("BE" & firstSourceRow & ":BE" & (firstSourceRow + 35)).Calculate'
        solve = 'solver.Range("A" & firstSolverRow & ":AS" & (firstSolverRow + 122)).Calculate'
        self.assertEqual(source.count(later_source), 1)
        self.assertEqual(source.count(solve), 1)
        unsafe = source.replace(later_source, '').replace(solve, solve + '\n            If yearRow > 6 Then ' + later_source)
        with self.assertRaisesRegex(ValueError, 'funding source branches'):
            read_stages(unsafe)

    def test_year_amounts_are_calculated_before_the_withdrawal_search(self):
        """The year's state amounts (CC:CD) come before the candidates that read them in every later year."""
        source = (Path(__file__).resolve().parents[1] / 'tools/vba/RunMarketRisk.bas').read_text()
        self.assertEqual(amount_columns(source), (81, 82))
        amounts = 'solver.Range("CC" & firstSolverRow & ":CD" & (firstSolverRow + 122)).Calculate'
        solve = 'solver.Range("A" & firstSolverRow & ":AS" & (firstSolverRow + 122)).Calculate'
        graph = {('amounts', 0): {('sources', 0)}, ('solve', 0): {('sources', 0), ('amounts', 0)}, ('sources', 0): set()}
        walk_order(dict(graph), read_stages(source)[0][2])
        late = source.replace(amounts + '\n', '').replace(solve, solve + '\n            ' + amounts)
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            walk_order(dict(graph), read_stages(late)[0][2])

    def test_state_amounts_cannot_read_the_withdrawal_search(self):
        """A state amount reading a search column would need the search first, which the order graph cannot see."""
        amounts, width = (81, 82), 45
        search, = references('Trial_Funding_Calc!D2', 'Trial_Funding_Calc')
        own, = references('Trial_Funding_Calc!CC2', 'Trial_Funding_Calc')
        self.assertEqual(solver_read_kind(search, 'D2', False, amounts, width), 'solve')
        self.assertEqual(solver_read_kind(own, 'CD2', True, amounts, width), 'amounts')
        with self.assertRaisesRegex(ValueError, 'State amounts read the withdrawal search at CC2'):
            solver_read_kind(search, 'CC2', True, amounts, width)

    def test_cumulative_index_endpoints_are_both_visible(self):
        rr=list(references('MAX(INDEX($G$5:G12,2):G12)','Trial_Projection'))
        self.assertEqual([(r.left,r.top,r.right,r.bottom) for r in rr],[(7,5,7,12),(7,12,7,12)])

    def test_inactive_solver_years_follow_the_model_horizon_and_full_table_width(self):
        vba = (Path(__file__).resolve().parents[1] / 'tools/vba/RunMarketRisk.bas').read_text()
        horizon, = references('Trial_Inputs!$B$70', 'Trial_Funding_Calc')
        verify_funding_cleanup(vba, horizon, 45)
        for actual in (None, next(references('Inputs!$B$70', 'Trial_Funding_Calc'))):
            with self.subTest(horizon=actual), self.assertRaisesRegex(ValueError, 'horizon'):
                verify_funding_cleanup(vba, actual, 45)
        for old, new in (('FUNDING_ROWS_PER_YEAR As Long = 123', 'FUNDING_ROWS_PER_YEAR As Long = 122'),
                         ('":AS" & lastRow', '":AR" & lastRow'),
                         ('If years > 1 Then firstRow', 'If years > 2 Then firstRow')):
            with self.subTest(change=old), self.assertRaisesRegex(ValueError, 'Inactive funding'):
                verify_funding_cleanup(vba.replace(old, new), horizon, 45)

if __name__=='__main__':
    unittest.main()
