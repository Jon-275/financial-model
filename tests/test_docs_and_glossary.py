"""Automated checks for documentation links, glossary acronym coverage and prose hygiene."""

import ast
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
USER_DOCS = (
    'README.md',
    'docs/README.md',
    'docs/glossary.md',
    'docs/getting-started.md',
    'docs/investing-early.md',
    'docs/model-guide.md',
    'docs/model-methods.md',
    'docs/risk-analysis.md',
    'docs/input-reference.md',
    'docs/portfolio-management.md',
    'docs/workbook-schedules.md',
)
ALL_DOCS = USER_DOCS + (
    'tests/README.md',
    'docs/annual-tax-review.md',
    'docs/macro-runner.md',
    'docs/publishing.md',
) + tuple(path.relative_to(ROOT).as_posix() for folder in ('docs/development', 'docs/decisions')
          for path in sorted((ROOT / folder).glob('*.md')))
# Spreadsheet column letters and hardware size units that are not financial acronyms.
NON_ACRONYM_TOKENS = {
    'AE', 'AH', 'AI', 'AM', 'AR', 'AW', 'BD', 'CE', 'CF',
    'GB', 'RAM', 'README', 'LICENSE',
}
RETIRED_PHRASES = (
    'choose your path',
    'guided safari',
    'executive verdict',
    'decision takeaway',
    '[top 10]',
    'zero macros',
    'benchmark website',
)


# Release-facing pages checked for claims from the v1.6 workbook.
RELEASE_FACING = USER_DOCS + ('docs/annual-tax-review.md', 'site/index.html')
STALE_STATE_CLAIMS = (
    r'(?i)\bstate details\b',
    r'(?i)\bprepared (?:missouri |market )?(?:examples?|paths)\b',
    r'(?i)\bmissouri (?:offers|has) two\b',
    r'(?i)\bmissouri examples?\b',
    r'(?i)\bnarrower (?:input )?limits\b',
)


def _slugify_heading(text: str) -> str:
    clean = re.sub(r'`([^`]*)`', r'\1', text.strip().lower())
    clean = re.sub(r'[^\w\s-]', '', clean)
    return re.sub(r'\s+', '-', clean).strip('-')


def _anchors_in_markdown(path: Path) -> set[str]:
    text = path.read_text(encoding='utf-8')
    anchors = set(re.findall(r'<a\s+id=["\']([^"\']+)["\']', text))
    seen: dict[str, int] = {}
    for line in text.splitlines():
        match = re.match(r'^#{1,6}\s+(.+?)\s*$', line)
        if not match:
            continue
        base = _slugify_heading(match.group(1))
        count = seen.get(base, 0)
        seen[base] = count + 1
        anchors.add(base if count == 0 else f'{base}-{count}')
    return anchors


def _plain_text(path: Path) -> str:
    """Return a page's words without HTML tags or Markdown emphasis, so bold numbers still match."""
    text = re.sub(r'<[^>]+>', ' ', path.read_text(encoding='utf-8'))
    return re.sub(r'[ \t]+', ' ', re.sub(r'[*_`]', '', text))


class TestDocsAndGlossary(unittest.TestCase):
    def test_relative_links_and_anchors_resolve(self):
        link_re = re.compile(r'\[[^\]]+\]\(([^)]+)\)')
        for rel in ALL_DOCS:
            source = ROOT / rel
            text = re.sub(r'```.*?```', '', source.read_text(encoding='utf-8'), flags=re.S)
            for raw_target in link_re.findall(text):
                target = raw_target.strip()
                if target.startswith(('http://', 'https://', 'mailto:')):
                    continue
                file_part, _, fragment = target.partition('#')
                resolved = (source.parent / file_part).resolve() if file_part else source.resolve()
                self.assertTrue(
                    resolved.exists(),
                    f'{rel}: broken relative link {raw_target!r} -> {resolved}',
                )
                if fragment and resolved.suffix.lower() == '.md':
                    anchors = _anchors_in_markdown(resolved)
                    self.assertIn(
                        fragment,
                        anchors,
                        f'{rel}: missing #{fragment} in {resolved.relative_to(ROOT)}',
                    )

    def test_user_docs_acronyms_are_defined_in_glossary(self):
        glossary_text = (ROOT / 'docs/glossary.md').read_text(encoding='utf-8')
        defined = set(re.findall(r'\*\*([A-Z]{2,6})\*\*', glossary_text))
        missing: dict[str, list[str]] = {}
        for rel in USER_DOCS:
            text = (ROOT / rel).read_text(encoding='utf-8')
            text = re.sub(r'```.*?```', '', text, flags=re.S)
            text = re.sub(r'`[^`]+`', '', text)
            text = re.sub(r'\]\([^)]+\)', ']()', text)
            for token in sorted(set(re.findall(r'\b[A-Z]{2,6}\b', text))):
                if token in NON_ACRONYM_TOKENS or token in defined:
                    continue
                missing.setdefault(token, []).append(rel)
        self.assertEqual(
            missing,
            {},
            f'Define missing acronyms in docs/glossary.md: {missing}',
        )

    def test_current_walkthroughs_use_the_ordered_input_sheet(self) -> None:
        """Send readers to the editable worksheet used in the current release."""
        for filename, section in (
            ('docs/risk-analysis.md', '# Market risk'),
            ('tests/README.md', '## Verify a changed workbook in Excel'),
        ):
            with self.subTest(filename=filename):
                text = (ROOT / filename).read_text(encoding='utf-8')
                first_paragraph = text.split(section + '\n\n', 1)[1].split('\n\n', 1)[0]
                self.assertIn('**Plan Inputs**', first_paragraph)

    def test_guides_name_the_release_example_scenario(self) -> None:
        """The release opens on scenario 1, and every scenario has the state and filing dropdowns."""
        for filename in RELEASE_FACING:
            with self.subTest(filename=filename):
                text = _plain_text(ROOT / filename)
                for pattern in (r'(?i)\bscenario (?:3|three)\b', r'(?i)\bshows (?:3|three)\b'):
                    found = re.search(pattern, text)
                    self.assertIsNone(found, f'{filename} sends readers to {found and found.group(0)!r}')
        site = (ROOT / 'site/index.html').read_text(encoding='utf-8')
        self.assertIn('Confirm scenario 1, the fictional Texas Single example plan.', site)
        guide = _plain_text(ROOT / 'docs/getting-started.md')
        self.assertIn('shows 1 and Example plan · TX · Single', guide)

    def test_guides_describe_one_engine_for_all_six_states(self) -> None:
        """v1.7 has no State Details sheet, no Missouri prepared examples and no narrower state limits."""
        for filename in RELEASE_FACING:
            with self.subTest(filename=filename):
                text = _plain_text(ROOT / filename)
                for pattern in STALE_STATE_CLAIMS:
                    found = re.search(pattern, text)
                    self.assertIsNone(found, f'{filename} still says {found and found.group(0)!r}')

    def test_user_hub_keeps_maintainer_roadmaps_in_tests_readme(self):
        hub = (ROOT / 'docs/README.md').read_text(encoding='utf-8')
        self.assertIn('(glossary.md)', hub)
        self.assertNotIn('enhancement-plan.md', hub)
        self.assertNotIn('macro-runner.md', hub)

    def test_no_retired_phrases_or_tool_attribution(self):
        banned_tools = re.compile(
            r'\b(claude|chatgpt|copilot|cursor|hermes|codex|openai|anthropic|llm)\b',
            re.I,
        )
        for rel in USER_DOCS:
            text = (ROOT / rel).read_text(encoding='utf-8')
            lower = text.lower()
            for phrase in RETIRED_PHRASES:
                self.assertNotIn(phrase, lower, f'{rel} contains retired phrase {phrase!r}')
            self.assertIsNone(
                banned_tools.search(text),
                f'{rel} contains coding-tool attribution',
            )


NUMBER_WORDS = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten')


def _facts_test_counts(module: str) -> tuple[int, int]:
    """Return a facts test module's counts of tests that need no Calc and tests in Calc.

    The source is read, not imported, so the documentation job needs no installed packages.
    """
    tree = ast.parse((ROOT / 'tests' / f'{module}.py').read_text(encoding='utf-8'))
    no_calc = in_calc = 0
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        if not any(isinstance(base, ast.Name) and base.id == 'TestCase' for base in node.bases):
            continue
        tests = sum(isinstance(item, ast.FunctionDef) and item.name.startswith('test')
                    for item in node.body)
        if node.name.endswith('InLibreOffice'):
            in_calc += tests
        else:
            no_calc += tests
    return no_calc, in_calc


class TestFactsTestCounts(unittest.TestCase):
    """The guide and the workflow note give the facts route test counts the modules hold."""

    def test_guide_rows_give_the_facts_test_counts(self) -> None:
        guide = (ROOT / 'tests/README.md').read_text(encoding='utf-8')
        no_calc, in_calc = _facts_test_counts('test_engine_facts_export')
        row = re.search(r'^\| `test_engine_facts_export` .*$', guide, re.M)
        assert row is not None
        self.assertIn(f'({in_calc} tests in Calc; {no_calc} tests that need no Calc)', row.group(0))
        self.assertIn(f'Calc for {in_calc} |', row.group(0))
        no_calc, in_calc = _facts_test_counts('test_engine_facts_mac')
        row = re.search(r'^\| `test_engine_facts_mac` .*$', guide, re.M)
        assert row is not None
        self.assertIn(f'({no_calc} tests that need no Calc; {in_calc} in Calc)', row.group(0))
        self.assertIn(f'Calc for {in_calc} |', row.group(0))

    def test_workflow_note_gives_the_facts_skip_counts(self) -> None:
        workflow = (ROOT / '.github/workflows/workbook-checks.yml').read_text(encoding='utf-8')
        note = ' '.join(line.strip().lstrip('#').strip() for line in workflow.splitlines()
                        if line.strip().startswith('#'))
        _, export_calc = _facts_test_counts('test_engine_facts_export')
        _, mac_calc = _facts_test_counts('test_engine_facts_mac')
        self.assertIn(f'test_engine_facts_export its {NUMBER_WORDS[export_calc]} facts parity tests', note)
        self.assertIn(f'test_engine_facts_mac skips its {NUMBER_WORDS[mac_calc]} Calc tests', note)


RECORD = ROOT / 'docs/decisions/engine-architecture.md'


def _rule_21_section() -> str:
    """Return the text of the record's rule 21 header section, up to the next heading."""
    text = RECORD.read_text(encoding='utf-8')
    match = re.search(r'^### Rule 21 headers\n(.*?)(?=^#{2,3} )', text, re.M | re.S)
    assert match is not None, 'the record has no "Rule 21 headers" section'
    return match.group(1)


def _defines(dotted: str) -> bool:
    """Say whether a ``package.module:qualname`` name is a function or method of a file under tools/.

    The qualname is a top-level function, or a class and a method of it joined by a dot.
    """
    module, _, qualname = dotted.partition(':')
    path = ROOT / 'tools' / (module.replace('.', '/') + '.py')
    if not path.exists() or not qualname:
        return False
    body: list[ast.stmt] = ast.parse(path.read_text(encoding='utf-8')).body
    *owners, name = qualname.split('.')
    for owner in owners:
        found = [node for node in body if isinstance(node, ast.ClassDef) and node.name == owner]
        if not found:
            return False
        body = found[0].body
    return any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name for node in body)


class TestPortRule21Record(unittest.TestCase):
    """The record's port rule 21 names the header fields, and its example resolves."""

    def test_the_rule_row_names_the_fields_and_points_to_the_section(self) -> None:
        text = RECORD.read_text(encoding='utf-8')
        row = re.search(r'^\| 21 \| .*$', text, re.M)
        assert row is not None
        for part in ('`Rule:`', '`Source:`', '`Python:`', '(#rule-21-headers)',
                     'Raw-text scan for the comment line; review for the fields'):
            self.assertIn(part, row.group(0))

    def test_the_section_names_the_four_source_kinds(self) -> None:
        section = _rule_21_section()
        for kind in ('`law:<id>`', '`table:<id>`', '`record:<anchor>`', '`doc:<path>#<anchor>`'):
            self.assertIn(kind, section)

    def test_the_example_header_has_every_field_and_resolves(self) -> None:
        block = re.search(r'```vba\n(.*?)```', _rule_21_section(), re.S)
        assert block is not None, 'the section has no vba example'
        header = [line[2:] for line in block.group(1).splitlines() if line.startswith("' ")]
        fields = {key: value.strip() for key, _, value in (line.partition(':') for line in header)
                  if key in ('Rule', 'Source', 'Python')}
        self.assertEqual(set(fields), {'Rule', 'Source', 'Python'})
        self.assertNotIn(header[0].partition(':')[0], fields, 'the first line says what the procedure does')
        law_ids = {item['id'] for item in json.loads(
            (ROOT / 'tests/reference/law.json').read_text(encoding='utf-8'))['fixtures']}
        anchors = _anchors_in_markdown(RECORD)
        for item in (part.strip() for part in fields['Source'].split(',')):
            kind, _, name = item.partition(':')
            self.assertIn(kind, ('law', 'record'), f'{item}: the example cites only kinds that resolve today')
            self.assertIn(name, law_ids if kind == 'law' else anchors, item)
        self.assertTrue(_defines(fields['Python']), fields['Python'])
        procedure = re.search(r'^Public (?:Sub|Function) (\w+)', block.group(1), re.M)
        assert procedure is not None
        module = procedure.group(1).split('_')[0]
        source = (ROOT / 'tools/vba/engine' / f'{module}.bas').read_text(encoding='ascii')
        self.assertIn(procedure.group(0), source, 'the example is a real engine procedure')

    def test_a_python_name_resolves_to_a_function_or_a_method(self) -> None:
        section = _rule_21_section()
        method = re.search(r'`(risk_engine\.[\w.]+:\w+\.\w+)`', section)
        assert method is not None, 'the section gives a method as an example of module:qualname'
        self.assertIn('as `module:qualname`', section)
        self.assertTrue(_defines(method.group(1)), method.group(1))
        self.assertTrue(_defines('risk_engine.facts:plan_facts'))
        for missing in ('risk_engine.tax:TaxTables.for_years', 'risk_engine.tax:TaxTable.for_year',
                        'risk_engine.taxes:TaxTables.for_year', 'risk_engine.tax:'):
            self.assertFalse(_defines(missing), missing)

    def test_the_section_names_every_open_gap(self) -> None:
        section = ' '.join(_rule_21_section().split())
        self.assertIn('not a comment-only line with text. A bare `\'` line, code with a comment after it and a '
                      'blank line each count as no header. It does not read the fields yet.', section)
        for gap in ("The lint's list of rules left to review does not name rule 21, although its fields are "
                    'reviewed.',
                    'No `table:` id exists until plan unit L-2b adds the `Tax_Tables` source blocks',
                    'No step register exists until D-2a, so no test checks that a `Python:` line names a step',
                    'name the Python counterpart in free text, not as `module:qualname`.'):
            self.assertIn(gap, section)
        record = ' '.join(RECORD.read_text(encoding='utf-8').split())
        self.assertIn('The header fields of rule 21 are also left to review, and the list does not name them '
                      '(see [rule 21 headers](#rule-21-headers)).', record)
        guide = ' '.join((ROOT / 'tests/README.md').read_text(encoding='utf-8').split())
        self.assertIn('**Not in that list: the header fields of rule 21.**', guide)


if __name__ == '__main__':
    unittest.main()
