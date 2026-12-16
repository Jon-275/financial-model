"""Check VBA engine source against the port rules in docs/decisions/engine-architecture.md.

The lint reads the reviewed text and needs neither Excel nor LibreOffice. It checks the
rules a token or raw-text scan can decide. Every rule it cannot decide is listed and
counted for a reviewer by `--review-sites`. There is no inline suppression.
"""

from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby
import re
import sys
from typing import Protocol

from pyopenvba.exceptions import VBACompileError
from pyopenvba.interpreter import tokenize

from vba_modules import ENGINE, HARNESS, VBA, VbaModule


# The old runner is not held to the port rules. The command line names it and counts what
# the rules would find in it.
EXCLUDED: tuple[VbaModule, ...] = (VbaModule('MarketRiskRunner', VBA / 'RunMarketRisk.bas', 'excel'),)
FAULT_SEAM = 'RunEngine'
FAULT_SEAM_TEST_ENTRY = 'EngineTest_Run'

SUFFIXES = '%&^!#@$'
MODIFIERS = frozenset({'public', 'private', 'friend', 'global'})
PROCEDURES = frozenset({'sub', 'function', 'property'})
REFUSED_EVERYWHERE = {
    'worksheetfunction': ('3', 'WorksheetFunction is not allowed.'),
    'declare': ('3', 'Declare is not allowed.'),
    'longlong': ('4', 'LongLong is not allowed.'),
    'clnglng': ('4', 'CLngLng is not allowed: it returns a LongLong.'),
    'iif': ('6', 'IIf is not allowed: it evaluates both branches.'),
    'round': ('7', 'Round is not allowed.'),
}
KERNEL_SHEET_ACCESS = frozenset({
    'range', 'cells', 'worksheets', 'application', 'evaluate', 'sheets', 'thisworkbook', 'activesheet',
    'activeworkbook',
})
KERNEL_TEXT_NUMBERS = frozenset({'cstr', 'str', 'format', 'val', 'print'})
KERNEL_TYPES = frozenset({'variant', 'integer', 'single', 'currency', 'object'})
ENGINE_FILE_ACCESS = frozenset({'environ', 'open', 'close', 'freefile', 'kill', 'dir'})
REVIEW_WORDS = {
    'mod': '8', 'int': '9', 'fix': '9', 'clng': '9', 'cint': '9', 'xor': '14', 'timer': '19', 'redim': '23',
}
# Rules a reviewer checks. Those with sites are listed line by line; the rest cover the whole module.
REVIEW_RULES = {
    '2': 'Kernel arithmetic uses Double and Long only; a host Variant is copied into typed arrays first.',
    '5': 'No Long times Long and no Long sum that can pass 2,147,483,647.',
    '8': 'Mod and \\ only on Long operands.',
    '9': 'Int, Fix, CLng and CInt match the rounding of the Python engine.',
    '12': 'Never produce infinity.',
    '13': 'Sums are compensated as in Python; max and min return the first argument on a tie.',
    '14': 'A 32-bit word is a whole Double; Xor only on 16-bit halves; no intermediate reaches 2^53.',
    '17': 'Each harness entry point traps its errors, writes a result file and a done-file, and shows no dialog.',
    '19': 'Do not time a single call.',
    '23': 'Size arrays for one path, not for the whole batch.',
}

NUMBER = re.compile(r'(?<![\w.])(\d+\.?\d*|\.\d+)(?:[eEdD]([+-]?\d+))?')
RADIX = re.compile(r'&[hHoO][0-9A-Fa-f]')
WHOLE_PRODUCT = re.compile(r'(?<![\w.])\d+[%&]?\s*\*\s*\d+[%&]?(?![\w.#!@])')
PROCEDURE_LINE = re.compile(
    r'\s*(?:(?:Public|Private|Friend|Static)\s+)*(?:Sub|Function|Property\s+(?:Get|Let|Set))\s+\w', re.IGNORECASE)
VBA_SUPPORT = re.compile(r'\bOption\s+VBASupport\b', re.IGNORECASE)
COMMENT_WORD = re.compile(r'\s*Rem(?:\s|$)', re.IGNORECASE)


class Token(Protocol):
    """The fields this lint reads from a tokenizer token."""

    kind: str
    text: str
    lower: str
    line: int


def _label(rule: str) -> str:
    """Name a rule for the reader: a port rule by its number, a project check by its name."""
    return f'rule {rule}' if rule.isdigit() else rule


def _rule_order(item: tuple[str, int]) -> tuple[bool, int, str]:
    """Order counted rules for printing: port rules by number, then the project checks by name."""
    rule = item[0]
    return (not rule.isdigit(), int(rule) if rule.isdigit() else 0, rule)


@dataclass(frozen=True, order=True)
class Finding:
    """One broken rule at one line of one module."""

    module: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        """Show the finding as one line a reader can follow to the source."""
        return f'{self.module}:{self.line}: {_label(self.rule)}: {self.message}'


@dataclass(frozen=True, order=True)
class ReviewSite:
    """One place a reviewer must read because no token decides the rule there."""

    module: str
    line: int
    rule: str
    text: str


@dataclass(frozen=True)
class _Line:
    """One physical source line: its code with strings emptied, and its comment."""

    number: int
    code: str
    comment: str | None


def _name(token: Token) -> str:
    """Return an identifier in lower case without its type suffix."""
    return token.lower.rstrip(SUFFIXES)


def _is_op(token: Token, text: str) -> bool:
    """Say whether the token is the given operator."""
    return token.kind == 'op' and token.text == text


def _statements(source: str) -> list[list[Token]]:
    """Split the source into statements of tokens. Comments and blank lines hold none."""
    tokens: Sequence[Token] = tokenize(source, retain_errors=True)
    return [list(group) for boundary, group in groupby(tokens, lambda token: token.kind in ('eos', 'eof'))
            if not boundary]


def _split_top_level(tokens: Sequence[Token]) -> list[list[Token]]:
    """Split tokens at the commas that sit outside every pair of brackets."""
    items: list[list[Token]] = [[]]
    depth = 0
    for token in tokens:
        if _is_op(token, '('):
            depth += 1
        elif _is_op(token, ')'):
            depth -= 1
        if depth == 0 and _is_op(token, ','):
            items.append([])
        else:
            items[-1].append(token)
    return items


def _group(tokens: Sequence[Token], start: int) -> tuple[list[Token], int]:
    """Return the tokens inside the bracket that opens at `start`, and the index after it closes."""
    depth = 0
    for index in range(start, len(tokens)):
        if _is_op(tokens[index], '('):
            depth += 1
        elif _is_op(tokens[index], ')'):
            depth -= 1
            if depth == 0:
                return list(tokens[start + 1:index]), index + 1
    return list(tokens[start + 1:]), len(tokens)


def _has_word(tokens: Sequence[Token], word: str) -> bool:
    """Say whether the keyword appears outside every pair of brackets."""
    depth = 0
    for token in tokens:
        if _is_op(token, '('):
            depth += 1
        elif _is_op(token, ')'):
            depth -= 1
        elif depth == 0 and token.kind == 'ident' and token.lower == word:
            return True
    return False


def _statement_shape(statement: Sequence[Token]) -> tuple[str, int]:
    """Classify a statement and return the index of its first token after the keywords.

    The shape is 'procedure', 'variable', 'const', 'redim', 'block' (Type or Enum) or ''.
    """
    words = [token.lower if token.kind == 'ident' else '' for token in statement]
    index = 0
    while index < len(words) and words[index] in MODIFIERS:
        index += 1
    if index == len(words):
        return '', index
    word = words[index]
    following = words[index + 1] if index + 1 < len(words) else ''
    if word == 'static' and following in PROCEDURES:
        index, word = index + 1, following
    if word in ('sub', 'function'):
        return 'procedure', index + 1
    if word == 'property' and following in ('get', 'let', 'set'):
        return 'procedure', index + 2
    if word in ('type', 'enum'):
        return 'block', index + 1
    if word == 'const':
        return 'const', index + 1
    if word in ('dim', 'static'):
        return 'variable', index + 1
    if word == 'redim' and index == 0:
        return 'redim', index + (2 if following == 'preserve' else 1)
    if index and word not in ('declare', 'event', 'withevents', 'implements', 'option'):
        return 'variable', index
    return '', index


def _bounds_findings(module: str, item: Sequence[Token], *, redim: bool) -> Iterator[Finding]:
    """Rule 20: every dimension of a declared or resized array is written `lo To hi`."""
    opening = next((index for index, token in enumerate(item) if _is_op(token, '(')), None)
    if opening is None or (not redim and opening != 1):
        return
    dimensions, _ = _group(item, opening)
    if not dimensions and not redim:
        return  # A dynamic array gets its bounds at its ReDim.
    if not dimensions or any(not _has_word(part, 'to') for part in _split_top_level(dimensions)):
        yield Finding(module, item[0].line, '20', f'Array {item[0].text} needs explicit lower and upper bounds.')


def _declaration_findings(module: VbaModule, statements: Sequence[Sequence[Token]]) -> Iterator[Finding]:
    """Rule 20 for every array, and for the kernel the part of rule 2 a declaration shows."""
    kernel = module.kind == 'kernel'
    block = ''
    for statement in statements:
        words = [token.lower for token in statement if token.kind == 'ident']
        if block:
            if words[:2] == ['end', block]:
                block = ''
            elif block == 'type':
                yield from _bounds_findings(module.name, statement, redim=False)
                if kernel and not _has_word(statement, 'as'):
                    yield Finding(module.name, statement[0].line, '2', f'Member {statement[0].text} has no type.')
            continue
        shape, start = _statement_shape(statement)
        if shape == 'block':
            block = statement[start - 1].lower
        elif shape in ('variable', 'redim', 'const'):
            for item in _split_top_level(statement[start:]):
                if not item:
                    continue
                if shape != 'const':
                    yield from _bounds_findings(module.name, item, redim=shape == 'redim')
                if kernel and shape != 'redim' and not _has_word(item, 'as'):
                    yield Finding(module.name, item[0].line, '2', f'{item[0].text} is declared without a type.')
        elif shape == 'procedure' and kernel and start < len(statement):
            name = statement[start]
            rest = statement[start + 1:]
            if rest and _is_op(rest[0], '('):
                parameters, after = _group(rest, 0)
                for parameter in _split_top_level(parameters):
                    if parameter and not _has_word(parameter, 'as'):
                        yield Finding(module.name, parameter[0].line, '2',
                                      f'A parameter of {name.text} is declared without a type.')
                rest = rest[after:]
            returns = any(token.lower in ('function', 'get') for token in statement[:start] if token.kind == 'ident')
            if returns and not _has_word(rest, 'as'):
                yield Finding(module.name, name.line, '2', f'{name.text} returns a value without a type.')


def _word_findings(module: VbaModule, statements: Sequence[Sequence[Token]]) -> Iterator[Finding]:
    """The token rules that refuse a word or an operator: rules 1, 3, 4, 6, 7, 15, 16, 20, 22 and part of 2."""
    kernel = module.kind == 'kernel'
    engine = module.kind in ('kernel', 'excel')
    body = [statement for statement in statements if statement[0].lower != 'attribute']
    if not body or [token.lower for token in body[0]] != ['option', 'explicit']:
        yield Finding(module.name, body[0][0].line if body else 1, '1', 'The module must start with Option Explicit.')
    for statement in statements:
        for index, token in enumerate(statement):
            line = token.line
            after_dot = index > 0 and _is_op(statement[index - 1], '.')
            following = statement[index + 1].lower if index + 1 < len(statement) else ''
            if _is_op(token, '^'):
                yield Finding(module.name, line, '7', 'The ^ operator is not allowed: write a power as multiplications.')
            if token.kind == 'ident' and token.text.endswith('^'):
                yield Finding(module.name, line, '4', f'The ^ suffix declares a LongLong: {token.text}.')
            if token.kind == 'bracket' and kernel:
                yield Finding(module.name, line, '15', f'The kernel has no worksheet access: [{token.text}].')
            if token.kind != 'ident':
                continue
            name = _name(token)
            if name in REFUSED_EVERYWHERE:
                rule, message = REFUSED_EVERYWHERE[name]
                yield Finding(module.name, line, rule, message)
            if name == 'option' and index == 0 and following == 'base':
                yield Finding(module.name, line, '20', 'Option Base is not allowed.')
            if name == 'value' and after_dot:
                yield Finding(module.name, line, '15', 'Use .Value2, never .Value.')
            if kernel and name in KERNEL_SHEET_ACCESS:
                yield Finding(module.name, line, '15', f'The kernel has no worksheet access: {token.text}.')
            if kernel and name in KERNEL_TEXT_NUMBERS:
                yield Finding(module.name, line, '16', f'The kernel never turns a number into text or back: {token.text}.')
            if kernel and name in KERNEL_TYPES:
                yield Finding(module.name, line, '2', f'Kernel arithmetic uses Double and Long only: {token.text}.')
            if engine and not after_dot and name in ENGINE_FILE_ACCESS:
                yield Finding(module.name, line, '22', f'The engine opens no file and reads no environment: {token.text}.')
            if engine and not after_dot and name == 'line' and following == 'input':
                yield Finding(module.name, line, '22', 'The engine opens no file and reads no environment: Line Input.')


def _lines(source: str) -> list[_Line]:
    """Split each physical line into code and comment. Strings are emptied, so a quote hides no rule."""
    lines: list[_Line] = []
    continued_comment = False
    for number, text in enumerate(source.splitlines(), 1):
        if continued_comment:
            code, comment = '', text
        elif COMMENT_WORD.match(text):
            code, comment = '', text.strip()[3:]
        else:
            parts: list[str] = []
            comment = None
            in_string = False
            for index, character in enumerate(text):
                if character == '"':
                    in_string = not in_string
                    parts.append('"')
                elif not in_string and character == "'":
                    comment = text[index + 1:]
                    break
                elif not in_string:
                    parts.append(character)
            code = ''.join(parts)
        continued_comment = comment is not None and comment.endswith(' _')
        lines.append(_Line(number, code, comment))
    return lines


def _logical_lines(lines: Sequence[_Line]) -> list[tuple[int, str]]:
    """Join continuation lines. Each result is the first line number and the joined code."""
    joined: list[tuple[int, str]] = []
    pending: tuple[int, str] | None = None
    for line in lines:
        start, code = (pending[0], pending[1] + ' ' + line.code) if pending else (line.number, line.code)
        stripped = code.rstrip()
        if line.comment is None and (stripped.endswith(' _') or stripped == '_'):
            pending = (start, stripped[:-1])
        else:
            pending = None
            joined.append((start, code))
    if pending:
        joined.append(pending)
    return joined


def _text_findings(module: VbaModule, source: str) -> Iterator[Finding]:
    """The raw-text rules 10, 11, 18 and 21, and the whole-number product of rule 5.

    The tokenizer drops comments, rewrites hex literals and drops the `#` of `65536#`,
    so these rules read the text.
    """
    lines = _lines(source)
    comment_only = {line.number for line in lines
                    if line.comment is not None and line.comment.strip() and not line.code.strip()}
    for number, text in enumerate(source.splitlines(), 1):
        if not text.isascii():
            yield Finding(module.name, number, '18', 'The source must be ASCII.')
    for line in lines:
        if VBA_SUPPORT.search(line.code):
            yield Finding(module.name, line.number, '18', 'Option VBASupport is added by the CI installer only.')
        if RADIX.search(line.code):
            yield Finding(module.name, line.number, '11', 'Hex and octal literals are not allowed.')
        for match in NUMBER.finditer(RADIX.sub('', line.code)):
            literal = match[1] + (f'E{match[2]}' if match[2] else '')
            if len(match[1].replace('.', '').lstrip('0')) > 15:
                yield Finding(module.name, line.number, '11', f'{match[0]} has more than 15 significant digits.')
            if Decimal(literal) != Decimal(float(literal)):
                yield Finding(module.name, line.number, '10', f'{match[0]} is not exactly representable.')
    for number, code in _logical_lines(lines):
        if WHOLE_PRODUCT.search(code):
            yield Finding(module.name, number, '5', 'Two whole-number literals are multiplied: convert one side first.')
        if PROCEDURE_LINE.match(code) and number - 1 not in comment_only:
            yield Finding(module.name, number, '21', 'The procedure needs a header comment on the line before it.')


def lint_module(module: VbaModule, source: str) -> list[Finding]:
    """Return every port-rule finding for one module, in line order."""
    findings = list(_text_findings(module, source))
    try:
        statements = _statements(source)
    except VBACompileError as error:
        return sorted([*findings, Finding(module.name, 1, 'syntax', f'The source cannot be read: {error}')])
    findings.extend(_word_findings(module, statements))
    findings.extend(_declaration_findings(module, statements))
    return sorted(findings)


def review_sites(module: VbaModule, source: str) -> list[ReviewSite]:
    """List the places in one module that the lint leaves to a reviewer."""
    sites: list[ReviewSite] = []
    for statement in _statements(source):
        shape, start = _statement_shape(statement)
        private = any(token.lower == 'private' for token in statement[:start])
        if module.kind == 'harness' and shape == 'procedure' and not private and start < len(statement):
            sites.append(ReviewSite(module.name, statement[start].line, '17', statement[start].text))
        for token in statement:
            if _is_op(token, '\\'):
                sites.append(ReviewSite(module.name, token.line, '8', token.text))
            elif token.kind == 'ident' and _name(token) in REVIEW_WORDS:
                sites.append(ReviewSite(module.name, token.line, REVIEW_WORDS[_name(token)], token.text))
            elif token.kind == 'ident' and _name(token) == 'variant' and module.kind != 'kernel':
                sites.append(ReviewSite(module.name, token.line, '2', token.text))
    return sorted(sites)


def _public_procedures(statements: Sequence[Sequence[Token]]) -> dict[str, Token]:
    """Return the first declaration of each procedure other modules can call."""
    names: dict[str, Token] = {}
    for statement in statements:
        shape, start = _statement_shape(statement)
        private = any(token.lower == 'private' for token in statement[:start])
        if shape == 'procedure' and not private and start < len(statement):
            names.setdefault(_name(statement[start]), statement[start])
    return names


def _seam_findings(module: str, statements: Sequence[Sequence[Token]]) -> Iterator[Finding]:
    """Only the test entry point may pass a fault to the seam, and nothing in the project calls that entry."""
    seam, entry = FAULT_SEAM.lower(), FAULT_SEAM_TEST_ENTRY.lower()
    current = ''
    for statement in statements:
        shape, start = _statement_shape(statement)
        words = [token.lower for token in statement if token.kind == 'ident']
        if shape == 'procedure' and start < len(statement):
            current = _name(statement[start])
            continue
        if len(words) == 2 and words[0] == 'end' and words[1] in PROCEDURES:
            current = ''
            continue
        for index, token in enumerate(statement):
            if token.kind != 'ident':
                continue
            if _name(token) == entry:
                yield Finding(module, token.line, 'fault-seam',
                              f'{FAULT_SEAM_TEST_ENTRY} is a test entry point: no code may call it.')
            if _name(token) != seam or current == entry:
                continue
            arguments = [item for item in statement[index + 1:] if not (_is_op(item, '(') or _is_op(item, ')'))]
            zeros = (len(arguments) == 3 and arguments[0].kind == 'number' and arguments[0].text == '0'
                     and _is_op(arguments[1], ',') and arguments[2].kind == 'number' and arguments[2].text == '0')
            if not zeros:
                yield Finding(module, token.line, 'fault-seam',
                              f'Only {FAULT_SEAM_TEST_ENTRY} may pass a fault to {FAULT_SEAM}: call it with 0, 0.')


def lint_project(sources: Mapping[str, str]) -> list[Finding]:
    """Return the findings that need every module at once.

    A public procedure name declared in two modules is refused. So is an identifier
    spelled with two casings anywhere in the project: Excel keeps one casing for the
    whole project and rewrites the other on save, which breaks the exact comparison of
    a module with its source. Each module that takes part gets its own finding. The
    fault seam is checked here too, because its caller can sit in any module.
    """
    findings: list[Finding] = []
    public: dict[str, dict[str, Token]] = {}
    spellings: dict[str, dict[str, dict[str, int]]] = {}
    for module, source in sources.items():
        try:
            statements = _statements(source)
        except VBACompileError as error:
            findings.append(Finding(module, 1, 'syntax', f'The source cannot be read: {error}'))
            continue
        for name, token in _public_procedures(statements).items():
            public.setdefault(name, {})[module] = token
        for statement in statements:
            for token in statement:
                if token.kind == 'ident':
                    seen = spellings.setdefault(_name(token), {}).setdefault(module, {})
                    seen.setdefault(token.text.rstrip(SUFFIXES), token.line)
        findings.extend(_seam_findings(module, statements))
    for declared in public.values():
        if len(declared) > 1:
            for module, token in declared.items():
                others = ', '.join(sorted(other for other in declared if other != module))
                findings.append(Finding(module, token.line, 'public-name',
                                        f'Public procedure {token.text} is also declared in {others}.'))
    for by_module in spellings.values():
        forms = sorted({form for seen in by_module.values() for form in seen})
        if len(forms) > 1:
            for module, seen in by_module.items():
                findings.append(Finding(module, min(seen.values()), 'casing',
                                        f'Identifier is spelled with {len(forms)} casings in the project: '
                                        f'{", ".join(forms)}.'))
    return sorted(findings)


def _print_review(modules: Mapping[VbaModule, str]) -> None:
    """Print each review site and a count for every rule left to review, in every module."""
    for module, source in modules.items():
        sites = review_sites(module, source)
        counts = Counter(site.rule for site in sites)
        print(f'Review list for {module.name} ({module.kind}): {len(sites)} sites.')
        for rule, text in REVIEW_RULES.items():
            if rule == '17' and module.kind != 'harness':
                continue
            scope = f'{counts[rule]} sites' if counts[rule] else 'whole module, no site listed'
            print(f'  rule {rule} ({scope}): {text}')
        for site in sites:
            print(f'    {site.module}:{site.line}: rule {site.rule}: {site.text}')


def main(arguments: Sequence[str] | None = None) -> int:
    """Lint the engine and harness modules that exist, and name and count everything left out."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--review-sites', action='store_true',
                        help='List and count the places left to a reviewer.')
    options = parser.parse_args(arguments)
    present: dict[VbaModule, str] = {}
    missing: list[VbaModule] = []
    for module in (*ENGINE, *HARNESS):
        if module.path.exists():
            present[module] = module.path.read_text(encoding='latin-1')
        else:
            missing.append(module)
    findings: list[Finding] = []
    for module, source in present.items():
        found = lint_module(module, source)
        print(f'{module.name} ({module.kind}): {len(found)} findings.')
        findings.extend(found)
    project = lint_project({module.name: source for module, source in present.items()})
    print(f'Project checks over {len(present)} modules: {len(project)} findings.')
    findings.extend(project)
    for finding in findings:
        print(f'  {finding}')
    print(f'Modules not written yet and not linted: {len(missing)}'
          + (f' ({", ".join(module.name for module in missing)}).' if missing else '.'))
    for module in EXCLUDED:
        source = module.path.read_text(encoding='latin-1')
        skipped = [*lint_module(module, source), *lint_project({module.name: source})]
        counts = Counter(finding.rule for finding in skipped)
        detail = ', '.join(f'{_label(rule)}: {count}' for rule, count in sorted(counts.items(), key=_rule_order))
        print(f'Excluded from the lint: {module.name} ({module.path.name}), the old runner. '
              f'The rules would find {len(skipped)} there ({detail or "none"}).')
    if options.review_sites:
        _print_review(present)
    else:
        review = sum(len(review_sites(module, source)) for module, source in present.items())
        print(f'Left to review: {len(REVIEW_RULES)} rules ({", ".join(REVIEW_RULES)}), {review} listed sites. '
              'Run with --review-sites for the list.')
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
