"""Check VBA engine source against the port rules in docs/decisions/engine-architecture.md.

The lint reads the reviewed text and needs neither Excel nor LibreOffice. It checks the
rules a token or raw-text scan can decide. Every rule it cannot decide is listed and
counted for a reviewer by `--review-sites`. There is no inline suppression.

The command fails on any finding, and on a listed module whose file is missing unless
the module list marks it as not written yet. The old runner is not held to the port
rules: what they would find in it is counted. It is still part of the project checks,
and only its counted casing findings are left out there.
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

from pyopenvba.interpreter import tokenize

from vba_modules import ENGINE, HARNESS, VBA, Kind, VbaModule


# The old runner is not held to the port rules. The command line names it and counts what
# the rules would find in it.
EXCLUDED: tuple[VbaModule, ...] = (VbaModule('MarketRiskRunner', VBA / 'RunMarketRisk.bas', 'excel'),)
# The project findings of the old runner that are counted and not refused: Excel already
# re-cases five of its identifiers. Every other project finding in it is refused.
OLD_RUNNER_PROJECT_RULES = frozenset({'casing'})
FAULT_SEAM = 'RunEngine'
FAULT_SEAM_TEST_ENTRY = 'EngineTest_Run'
# A parameter whose name starts with this word carries a fault to a later stage.
FAULT_PARAMETER = 'fault'
# Members and functions that start a procedure by a name built at run time.
RUN_BY_NAME_MEMBERS = frozenset({'run', 'ontime'})
RUN_BY_NAME_FUNCTIONS = frozenset({'callbyname'})
# Words that assign to the name after them.
ASSIGNING_WORDS = frozenset({'let', 'set', 'for'})
# The words a harness module may use without declaring them. `undeclared_names` refuses every
# other name that no module of the installed set declares.
VBA_WORDS = frozenset({
    'and', 'append', 'as', 'binary', 'boolean', 'byref', 'byval', 'call', 'case', 'close', 'const', 'dim', 'do', 'double',
    'each', 'else', 'elseif', 'end', 'enum', 'error', 'exit', 'explicit', 'false', 'for', 'function', 'get', 'gosub',
    'goto', 'if', 'in', 'input', 'integer', 'is', 'let', 'line', 'long', 'loop', 'mod', 'next', 'not', 'on', 'open',
    'option', 'optional', 'or', 'output', 'preserve', 'print', 'private', 'public', 'put', 'redim', 'reset', 'resume',
    'select', 'set', 'static', 'step', 'string', 'sub', 'then', 'to', 'true', 'type', 'until', 'wend', 'while',
    'with', 'write', 'xor',
})
VBA_BUILT_INS = frozenset({
    'abs', 'asc', 'cdbl', 'chr', 'clng', 'cstr', 'environ', 'eof', 'err', 'exp', 'fix', 'freefile', 'instr', 'int',
    'kill', 'lbound', 'left', 'len', 'log', 'mid', 'right', 'split', 'sqr', 'strcomp', 'ubound',
})
# The words that are followed by a label.
JUMPS = frozenset({'goto', 'gosub', 'resume'})

SUFFIXES = '%&^!#@$'
MODIFIERS = frozenset({'public', 'private', 'friend', 'global'})
PROCEDURES = frozenset({'sub', 'function', 'property'})
REFUSED_EVERYWHERE = {
    'worksheetfunction': ('3', 'WorksheetFunction is not allowed.'),
    'declare': ('3', 'Declare is not allowed.'),
    'longlong': ('4', 'LongLong is not allowed.'),
    'longptr': ('4', 'LongPtr is not allowed: it is a LongLong in 64-bit Excel.'),
    'clnglng': ('4', 'CLngLng is not allowed: it returns a LongLong.'),
    'clngptr': ('4', 'CLngPtr is not allowed: it returns a LongLong in 64-bit Excel.'),
    'iif': ('6', 'IIf is not allowed: it evaluates both branches.'),
    'round': ('7', 'Round is not allowed.'),
    'ccur': ('9', 'CCur is not allowed: it rounds to a type the Python engine does not have.'),
    'csng': ('9', 'CSng is not allowed: it rounds to a type the Python engine does not have.'),
    'cbyte': ('9', 'CByte is not allowed: it rounds to a type the Python engine does not have.'),
    'cdec': ('9', 'CDec is not allowed: it rounds to a type the Python engine does not have.'),
}
# A Def statement gives a type to every name by its first letter (rule 2).
DEF_STATEMENTS = frozenset({
    'defbool', 'defbyte', 'defint', 'deflng', 'deflnglng', 'deflngptr', 'defcur', 'defsng', 'defdbl', 'defdec',
    'defdate', 'defstr', 'defobj', 'defvar',
})
# The members of Application an engine or harness module may use. Any other member can be
# a worksheet function, such as Application.Max (rule 3).
APPLICATION_MEMBERS = frozenset({
    'calculate', 'calculation', 'cursor', 'displaystatusbar', 'enablecancelkey', 'enableevents', 'screenupdating',
    'statusbar',
})
KERNEL_SHEET_ACCESS = frozenset({
    'range', 'cells', 'worksheets', 'application', 'evaluate', 'sheets', 'thisworkbook', 'activesheet',
    'activeworkbook',
})
KERNEL_TEXT_NUMBERS = frozenset({
    'cstr', 'str', 'format', 'val', 'print', 'formatnumber', 'formatcurrency', 'formatpercent',
})
# The kernel may name four built-in types. Every other built-in type is refused there, and a
# type name the lint does not know is listed for review.
KERNEL_ALLOWED_TYPES = frozenset({'double', 'long', 'boolean', 'string'})
KERNEL_TYPES = frozenset({'variant', 'integer', 'single', 'currency', 'object', 'byte', 'date', 'decimal', 'cvar'})
NARROW_TYPES = frozenset({'single', 'currency', 'byte', 'date', 'decimal'})
NARROW_SUFFIXES = '!@%'
# The library names that reach a file statement through a dot, as in VBA.Environ.
VBA_LIBRARIES = frozenset({'vba', 'filesystem', 'interaction'})
ENGINE_FILE_ACCESS = frozenset({'environ', 'open', 'close', 'freefile', 'kill', 'dir'})
REVIEW_WORDS = {
    'mod': '8', 'int': '9', 'fix': '9', 'clng': '9', 'cint': '9', 'xor': '14', 'timer': '19', 'redim': '23',
}
# Rules a reviewer checks. Those with sites are listed line by line; the rest cover the whole module.
REVIEW_RULES = {
    '2': 'Kernel arithmetic uses Double and Long only, and no Boolean takes part in it; a host Variant is copied '
         'into typed arrays first. Listed: each Variant, narrow type and narrow type suffix outside the kernel, and '
         'each type name in the kernel that the lint does not know.',
    '3': 'No worksheet function through Evaluate, a bracket, a With block or a variable that holds Application. '
         'Listed: each Evaluate and each bracket outside the kernel.',
    '5': 'No Long times Long and no Long sum that can pass 2,147,483,647, also behind a name or a bracket.',
    '8': 'Mod and \\ only on Long operands.',
    '9': 'Int, Fix, CLng and CInt match the rounding of the Python engine; no Double is assigned to a Long or '
         'passed as one unless it is already whole.',
    '10': 'No constant expression that LibreOffice would fold, such as a constant divided by a literal. '
          'Listed: each / with a literal on one side.',
    '12': 'Never produce infinity: no division by a value that can be zero.',
    '13': 'Sums are plain left-to-right adds from zero, as facts._total does in Python; max and min return the first '
          'argument on a tie.',
    '14': 'A 32-bit word is a whole Double; Xor only on 16-bit halves; no intermediate reaches 2^53.',
    '16': 'In the kernel no number becomes text and no text becomes a number: CDbl takes a number, & joins texts '
          'only, and no text takes part in arithmetic. Listed: each CDbl and each & in the kernel.',
    '17': 'Each harness entry point traps its errors, writes a result file and a done-file, and shows no dialog.',
    '19': 'Do not time a single call.',
    '23': 'Size arrays for one path, not for the whole batch.',
}
# Review rules that apply to one kind of module only.
REVIEW_RULE_KINDS: dict[str, Kind] = {'16': 'kernel', '17': 'harness'}
INTEGER_LIMIT = 32767
LONG_LIMIT = 2147483647

NUMBER = re.compile(r'(?<![\w.])(\d+\.?\d*|\.\d+)(?:[eEdD]([+-]?\d+))?')
# `&H` and `&O` literals, and the bare octal form `&17`. Saved source always has a space
# after the & that joins two texts, so an & followed by a digit is a literal.
RADIX = re.compile(r'&[hHoO][0-9A-Fa-f]|(?<![\w")\]])&[0-7]')
_WHOLE = r'\d+[%&]?'
_WHOLE_LEFT = rf'(?:\(\s*[-+]?\s*{_WHOLE}\s*\)|(?<![\w.]){_WHOLE})'
_WHOLE_RIGHT = rf'[-+]?\s*(?:\(\s*[-+]?\s*{_WHOLE}\s*\)|{_WHOLE}(?![\w.#!@]))'
WHOLE_PRODUCT = re.compile(rf'{_WHOLE_LEFT}\s*\*\s*{_WHOLE_RIGHT}')
WHOLE_SUM = re.compile(r'(?<![\w.])(\d+)([%&]?)\s*\+\s*(\d+)([%&]?)(?![\w.#!@])')
NARROW_LITERAL = re.compile(r'(?<![\w.])(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?[!@]')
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
    """Split the source into statements of tokens. Comments and blank lines hold none.

    Text the tokenizer cannot read stays in its statement as a token of kind `invalid`,
    which `_syntax_findings` reports.
    """
    tokens: Sequence[Token] = tokenize(source, retain_errors=True)
    return [list(group) for boundary, group in groupby(tokens, lambda token: token.kind in ('eos', 'eof'))
            if not boundary]


def _syntax_findings(module: str, statements: Sequence[Sequence[Token]]) -> Iterator[Finding]:
    """Report each piece of text the tokenizer cannot read, so no rule is skipped without a finding."""
    for statement in statements:
        for token in statement:
            if token.kind == 'invalid':
                yield Finding(module, token.line, 'syntax', f'The source cannot be read: {token.text}.')


def _clauses(statement: Sequence[Token]) -> list[list[Token]]:
    """Split a one-line If at its Then and Else, so a statement after either is seen as a statement."""
    clauses: list[list[Token]] = [[]]
    depth = 0
    for token in statement:
        if _is_op(token, '('):
            depth += 1
        elif _is_op(token, ')'):
            depth -= 1
        if depth == 0 and token.kind == 'ident' and token.lower in ('then', 'else'):
            clauses.append([])
        else:
            clauses[-1].append(token)
    return [clause for clause in clauses if clause]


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
        elif shape != 'procedure':
            for clause in _clauses(statement):
                shape, start = _statement_shape(clause)
                if shape not in ('variable', 'redim', 'const'):
                    continue
                for item in _split_top_level(clause[start:]):
                    if not item:
                        continue
                    if shape != 'const':
                        yield from _bounds_findings(module.name, item, redim=shape == 'redim')
                    suffixed = item[0].text[-1] in SUFFIXES  # `_word_findings` judges the type a suffix gives.
                    if kernel and shape != 'redim' and not suffixed and not _has_word(item, 'as'):
                        yield Finding(module.name, item[0].line, '2', f'{item[0].text} is declared without a type.')
        elif kernel and start < len(statement):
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


def _literal_before(statement: Sequence[Token], index: int) -> bool:
    """Say whether the operand that ends before `index` is one numeric literal, bare or in brackets."""
    if index >= 1 and statement[index - 1].kind == 'number':
        return True
    return (index >= 3 and _is_op(statement[index - 1], ')') and statement[index - 2].kind == 'number'
            and _is_op(statement[index - 3], '('))


def _literal_after(statement: Sequence[Token], index: int) -> bool:
    """Say whether the operand that starts after `index` is one numeric literal, with any sign or bracket."""
    at = index + 1
    while at < len(statement) and statement[at].kind == 'op' and statement[at].text in ('(', '-', '+'):
        at += 1
    return at < len(statement) and statement[at].kind == 'number'


def _starts_operand(token: Token | None) -> bool:
    """Say whether a token can start the right side of an operator."""
    return token is not None and (token.kind in ('number', 'ident', 'string', 'bracket')
                                  or (token.kind == 'op' and token.text in ('(', '-', '+')))


def _word_findings(module: VbaModule, statements: Sequence[Sequence[Token]]) -> Iterator[Finding]:
    """The token rules that refuse a word or an operator: rules 1, 3, 4, 6, 7, 9, 15, 16, 20, 22, part of 2 and of 10."""
    kernel = module.kind == 'kernel'
    engine = module.kind in ('kernel', 'excel')
    body = [statement for statement in statements if statement[0].lower != 'attribute']
    if not body or [token.lower for token in body[0]] != ['option', 'explicit']:
        yield Finding(module.name, body[0][0].line if body else 1, '1', 'The module must start with Option Explicit.')
    for statement in statements:
        for index, token in enumerate(statement):
            line = token.line
            after_dot = index > 0 and _is_op(statement[index - 1], '.')
            owner = statement[index - 2].lower if after_dot and index > 1 and statement[index - 2].kind == 'ident' else ''
            after = statement[index + 1] if index + 1 < len(statement) else None
            following = after.lower if after is not None else ''
            if _is_op(token, '^') and _starts_operand(after):
                yield Finding(module.name, line, '7', 'The ^ operator is not allowed: write a power as multiplications.')
            elif _is_op(token, '^'):
                yield Finding(module.name, line, '4', f'The ^ suffix declares a LongLong: {statement[index - 1].text}^.'
                              if index else 'The ^ suffix declares a LongLong.')
            if _is_op(token, '/') and _literal_before(statement, index) and _literal_after(statement, index):
                yield Finding(module.name, line, '10', 'One literal is divided by another: the quotient is a '
                              'constant expression. Build it once from variables.')
            if token.kind == 'bracket' and kernel:
                yield Finding(module.name, line, '15', f'The kernel has no worksheet access: [{token.text}].')
            if token.kind != 'ident':
                continue
            name = _name(token)
            if name in REFUSED_EVERYWHERE:
                rule, message = REFUSED_EVERYWHERE[name]
                yield Finding(module.name, line, rule, message)
            if name in DEF_STATEMENTS and index == 0:
                yield Finding(module.name, line, '2', f'{token.text} is not allowed: it types names by their first letter.')
            if not kernel and owner == 'application' and name not in APPLICATION_MEMBERS and name != 'worksheetfunction':
                yield Finding(module.name, line, '3', f'Application.{token.text} is not a member the engine may use: '
                              'it can be a worksheet function.')
            if kernel and token.text[-1] in NARROW_SUFFIXES:
                yield Finding(module.name, line, '2', f'Kernel arithmetic uses Double and Long only: {token.text}.')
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
            if engine and (not after_dot or owner in VBA_LIBRARIES) and name in ENGINE_FILE_ACCESS:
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
    """The raw-text rules 10, 11, 18 and 21, and the whole-number product and sum of rule 5.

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
        for narrow in NARROW_LITERAL.finditer(line.code):
            yield Finding(module.name, line.number, '10', f'{narrow[0]} is a Single or Currency literal: '
                          'it is not the Double its digits show.')
        for match in NUMBER.finditer(RADIX.sub('', line.code)):
            literal = match[1] + (f'E{match[2]}' if match[2] else '')
            if len(match[1].replace('.', '').lstrip('0')) > 15:
                yield Finding(module.name, line.number, '11', f'{match[0]} has more than 15 significant digits.')
            if Decimal(literal) != Decimal(float(literal)):
                yield Finding(module.name, line.number, '10', f'{match[0]} is not exactly representable.')
    for number, code in _logical_lines(lines):
        if WHOLE_PRODUCT.search(code):
            yield Finding(module.name, number, '5', 'Two whole-number literals are multiplied: convert one side first.')
        for found in WHOLE_SUM.finditer(code):
            total = int(found[1]) + int(found[3])
            both_integer = max(int(found[1]), int(found[3])) <= INTEGER_LIMIT and '&' not in found[2] + found[4]
            if total > LONG_LIMIT or (both_integer and total > INTEGER_LIMIT):
                yield Finding(module.name, number, '5', f'The whole-number literals in {found[0]} add up past the '
                              'limit of their type: convert one side first.')
        if PROCEDURE_LINE.match(code) and number - 1 not in comment_only:
            yield Finding(module.name, number, '21', 'The procedure needs a header comment on the line before it.')


def lint_module(module: VbaModule, source: str) -> list[Finding]:
    """Return every port-rule finding for one module, in line order."""
    findings = list(_text_findings(module, source))
    statements = _statements(source)
    findings.extend(_syntax_findings(module.name, statements))
    findings.extend(_word_findings(module, statements))
    findings.extend(_declaration_findings(module, statements))
    return sorted(findings)


def review_sites(module: VbaModule, source: str) -> list[ReviewSite]:
    """List the places in one module that the lint leaves to a reviewer."""
    sites: list[ReviewSite] = []
    kernel = module.kind == 'kernel'
    for statement in _statements(source):
        shape, start = _statement_shape(statement)
        private = any(token.lower == 'private' for token in statement[:start])
        if module.kind == 'harness' and shape == 'procedure' and not private and start < len(statement):
            sites.append(ReviewSite(module.name, statement[start].line, '17', statement[start].text))
        for index, token in enumerate(statement):
            name = _name(token) if token.kind == 'ident' else ''
            typed = index > 0 and statement[index - 1].lower in ('as', 'new') and statement[index - 1].kind == 'ident'
            if _is_op(token, '\\'):
                sites.append(ReviewSite(module.name, token.line, '8', token.text))
            elif _is_op(token, '/') and _literal_before(statement, index) != _literal_after(statement, index):
                sites.append(ReviewSite(module.name, token.line, '10', token.text))
            elif _is_op(token, '&') and kernel:
                sites.append(ReviewSite(module.name, token.line, '16', token.text))
            elif token.kind == 'bracket' and not kernel:
                sites.append(ReviewSite(module.name, token.line, '3', f'[{token.text}]'))
            elif name in REVIEW_WORDS:
                sites.append(ReviewSite(module.name, token.line, REVIEW_WORDS[name], token.text))
            elif name == 'cdbl' and kernel:
                sites.append(ReviewSite(module.name, token.line, '16', token.text))
            elif name == 'evaluate' and not kernel:
                sites.append(ReviewSite(module.name, token.line, '3', token.text))
            elif not kernel and name and (name == 'variant' or name in NARROW_TYPES or token.text[-1] in NARROW_SUFFIXES):
                sites.append(ReviewSite(module.name, token.line, '2', token.text))
            elif (kernel and typed and name not in KERNEL_ALLOWED_TYPES and name not in KERNEL_TYPES
                  and name not in REFUSED_EVERYWHERE and name != 'new'):
                sites.append(ReviewSite(module.name, token.line, '2', token.text))
    return sorted(sites)


@dataclass(frozen=True)
class _Declared:
    """One name other modules can see: where it is declared and what it names."""

    token: Token
    kind: str


def _public_names(statements: Sequence[Sequence[Token]]) -> dict[str, _Declared]:
    """Return the first declaration of each name other modules can see.

    These are the procedures, constants, variables, types, enumerations and enumeration
    members that are not private. A constant or a variable is public only when it says
    so; a procedure, a type and an enumeration are public unless they say Private.
    """
    names: dict[str, _Declared] = {}
    inside = False
    members = False
    for statement in statements:
        words = [token.lower for token in statement if token.kind == 'ident']
        if len(words) == 2 and words[0] == 'end':
            inside = inside and words[1] not in PROCEDURES
            members = members and words[1] != 'enum'
            continue
        if members:
            names.setdefault(_name(statement[0]), _Declared(statement[0], 'enumeration member'))
            continue
        if inside:
            continue
        shape, start = _statement_shape(statement)
        modifiers = {token.lower for token in statement[:start] if token.kind == 'ident'}
        if start >= len(statement) or 'private' in modifiers:
            inside = inside or shape == 'procedure'
            continue
        if shape == 'procedure':
            inside = True
            names.setdefault(_name(statement[start]), _Declared(statement[start], 'procedure'))
        elif shape == 'block':
            kind = 'type' if statement[start - 1].lower == 'type' else 'enumeration'
            members = kind == 'enumeration'
            names.setdefault(_name(statement[start]), _Declared(statement[start], kind))
        elif shape in ('const', 'variable') and modifiers & {'public', 'global'}:
            for item in _split_top_level(statement[start:]):
                if item and item[0].kind == 'ident':
                    names.setdefault(_name(item[0]), _Declared(item[0], 'constant' if shape == 'const' else 'variable'))
    return names


def _parameters(statement: Sequence[Token], start: int) -> list[str]:
    """Return the parameter names of the procedure declared with its name at `start`."""
    rest = statement[start + 1:]
    if not rest or not _is_op(rest[0], '('):
        return []
    inside, _ = _group(rest, 0)
    names: list[str] = []
    for part in _split_top_level(inside):
        words = [token for token in part
                 if token.kind == 'ident' and token.lower not in ('byval', 'byref', 'optional', 'paramarray')]
        names.append(_name(words[0]) if words else '')
    return names


def _fault_positions(name: str, parameters: Sequence[str]) -> list[int]:
    """Return the positions of the parameters that carry a fault: all of the seam's, and any named so elsewhere."""
    if name == FAULT_SEAM.lower():
        return list(range(len(parameters)))
    return [position for position, parameter in enumerate(parameters) if parameter.startswith(FAULT_PARAMETER)]


def _fault_takers(statements: Sequence[Sequence[Token]]) -> dict[str, list[int]]:
    """Return each procedure of one module that takes a fault, with the positions of its fault parameters."""
    takers: dict[str, list[int]] = {}
    for statement in statements:
        shape, start = _statement_shape(statement)
        if shape == 'procedure' and start < len(statement):
            name = _name(statement[start])
            positions = _fault_positions(name, _parameters(statement, start))
            if positions:
                takers.setdefault(name, positions)
    return takers


def _call_arguments(statement: Sequence[Token], index: int) -> list[list[Token]]:
    """Return the arguments of the call whose procedure name is at `index`, with or without brackets."""
    rest = list(statement[index + 1:])
    if rest and _is_op(rest[0], '('):
        rest, _ = _group(rest, 0)
    else:
        # Without brackets the arguments run to the end of the statement, or to the Else of a one-line If.
        ends = [at for at, token in enumerate(rest) if token.kind == 'ident' and token.lower in ('then', 'else')]
        rest = rest[:ends[0]] if ends else rest
    return _split_top_level(rest) if rest else []


def _seam_findings(module: str, statements: Sequence[Sequence[Token]], takers: Mapping[str, Sequence[int]],
                   modules: frozenset[str]) -> Iterator[Finding]:
    """Only the test entry point may start a fault, and nothing in the project calls that entry.

    `takers` names every procedure of the project that takes a fault. A call to one must
    pass 0 at each fault position, or pass on unchanged a fault parameter of the procedure
    it is in. The call is checked with or without a module name from `modules` in front
    of it; a member of anything else is not a call to the procedure. No procedure but the
    test entry may assign to its fault parameter, in a statement of its own or after the
    Then or Else of a one-line If. The test
    entry may not be named in code or in a text, and no code may start a procedure by a
    name built at run time, because that could reach the test entry unseen.
    """
    entry = FAULT_SEAM_TEST_ENTRY.lower()
    current = ''
    passed: set[str] = set()
    for statement in statements:
        shape, start = _statement_shape(statement)
        words = [token.lower for token in statement if token.kind == 'ident']
        if shape == 'procedure' and start < len(statement):
            current = _name(statement[start])
            parameters = _parameters(statement, start)
            passed = {parameters[position] for position in _fault_positions(current, parameters)}
            continue
        if len(words) == 2 and words[0] == 'end' and words[1] in PROCEDURES:
            current, passed = '', set()
            continue
        for clause in _clauses(statement) if current != entry else ():
            # A one-line If assigns after its Then or Else; Let, Set and For assign to the name after them.
            target = clause[1:] if clause[0].kind == 'ident' and clause[0].lower in ASSIGNING_WORDS else clause
            if (len(target) > 1 and target[0].kind == 'ident' and _name(target[0]) in passed
                    and _is_op(target[1], '=')):
                yield Finding(module, target[0].line, 'fault-seam',
                              f'Only {FAULT_SEAM_TEST_ENTRY} may set a fault: {target[0].text} is assigned here.')
        for index, token in enumerate(statement):
            after_dot = index > 0 and _is_op(statement[index - 1], '.')
            # A procedure called through its module's name, as in EngineWriter.EngineWriter_Commit, is a call.
            member = after_dot and not (index > 1 and statement[index - 2].kind == 'ident'
                                        and _name(statement[index - 2]) in modules)
            if token.kind == 'string' and entry in token.text.lower():
                yield Finding(module, token.line, 'fault-seam',
                              f'{FAULT_SEAM_TEST_ENTRY} is a test entry point: no code may name it in a text.')
            if token.kind != 'ident':
                continue
            name = _name(token)
            if name == entry:
                yield Finding(module, token.line, 'fault-seam',
                              f'{FAULT_SEAM_TEST_ENTRY} is a test entry point: no code may call it.')
            if (after_dot and name in RUN_BY_NAME_MEMBERS) or (not after_dot and name in RUN_BY_NAME_FUNCTIONS):
                yield Finding(module, token.line, 'fault-seam',
                              f'{token.text} starts a procedure by a name built at run time, which could be '
                              f'{FAULT_SEAM_TEST_ENTRY}: call the procedure by its name.')
            if name not in takers or current == entry or member:
                continue
            opens = index + 1 < len(statement) and _is_op(statement[index + 1], '(')
            if name == current and not opens:
                continue  # The name of a function inside it is its result, not a call.
            arguments = _call_arguments(statement, index)
            for position in takers[name]:
                argument = arguments[position] if position < len(arguments) else []
                zero = len(argument) == 1 and argument[0].kind == 'number' and argument[0].text == '0'
                handed_on = len(argument) == 1 and argument[0].kind == 'ident' and _name(argument[0]) in passed
                if not (zero or handed_on):
                    yield Finding(module, token.line, 'fault-seam',
                                  f'Only {FAULT_SEAM_TEST_ENTRY} may pass a fault to {token.text}: pass 0, or pass '
                                  'on a fault parameter unchanged.')
                    break


def lint_project(sources: Mapping[str, str]) -> list[Finding]:
    """Return the findings that need every module at once.

    A public name declared in two modules is refused: a procedure, a constant, a variable,
    a type, an enumeration or one of its members. So is an identifier spelled with two
    casings anywhere in the project: Excel keeps one casing for the whole project and
    rewrites the other on save, which breaks the exact comparison of a module with its
    source. Each module that takes part gets its own finding. The fault seam is checked
    here too, because its caller can sit in any module. Text the tokenizer cannot read is
    a finding, because no check sees it.
    """
    findings: list[Finding] = []
    public: dict[str, dict[str, _Declared]] = {}
    spellings: dict[str, dict[str, dict[str, int]]] = {}
    parsed = {module: _statements(source) for module, source in sources.items()}
    listed = (module.name for module in (*ENGINE, *HARNESS, *EXCLUDED))
    modules = frozenset(name.lower() for name in (*sources, *listed))
    takers: dict[str, list[int]] = {}
    for statements in parsed.values():
        for name, positions in _fault_takers(statements).items():
            takers[name] = sorted({*takers.get(name, []), *positions})
    for module, statements in parsed.items():
        findings.extend(_syntax_findings(module, statements))
        for name, declared in _public_names(statements).items():
            public.setdefault(name, {})[module] = declared
        for statement in statements:
            for token in statement:
                if token.kind == 'ident':
                    seen = spellings.setdefault(_name(token), {}).setdefault(module, {})
                    seen.setdefault(token.text.rstrip(SUFFIXES), token.line)
        findings.extend(_seam_findings(module, statements, takers, modules))
    for by_name in public.values():
        if len(by_name) > 1:
            for module, declared in by_name.items():
                others = ', '.join(sorted(other for other in by_name if other != module))
                findings.append(Finding(module, declared.token.line, 'public-name',
                                        f'Public {declared.kind} {declared.token.text} is also declared in {others}.'))
    for by_module in spellings.values():
        forms = sorted({form for seen in by_module.values() for form in seen})
        if len(forms) > 1:
            for module, seen in by_module.items():
                findings.append(Finding(module, min(seen.values()), 'casing',
                                        f'Identifier is spelled with {len(forms)} casings in the project: '
                                        f'{", ".join(forms)}.'))
    return sorted(set(findings))


def _declared_here(statement: Sequence[Token]) -> list[str]:
    """Return the names one statement declares: a procedure with its parameters, constants, variables or a block."""
    shape, start = _statement_shape(statement)
    if start >= len(statement) or shape in ('', 'redim'):
        return []
    if shape == 'procedure':
        return [_name(statement[start]), *_parameters(statement, start)]
    if shape == 'block':
        return [_name(statement[start])]
    return [_name(item[0]) for item in _split_top_level(statement[start:]) if item and item[0].kind == 'ident']


def undeclared_names(sources: Mapping[str, str]) -> list[Finding]:
    """Return each name a module uses that nothing in this set of modules declares.

    `sources` is the set installed together, so a name declared only in a module outside
    it is a finding: a strict host refuses to compile the module that uses it, and then
    none of its procedures can start. A name is known when it is in `VBA_WORDS` or
    `VBA_BUILT_INS`, names a module of the set, is public in another module of the set,
    is declared at the top of its own module, or is a parameter, variable or constant of
    the procedure it is used in, or a label that a GoTo, GoSub or Resume there names. A
    member after a dot, the name of a named argument and an Attribute line are not
    checked. A ReDim declares nothing here.
    """
    parsed = {module: _statements(source) for module, source in sources.items()}
    shared = {name for statements in parsed.values() for name in _public_names(statements)}
    shared.update(VBA_WORDS, VBA_BUILT_INS, (module.lower() for module in sources))
    findings: list[Finding] = []
    for module, statements in parsed.items():
        top: set[str] = set()
        scopes: list[set[str]] = []
        scope_of: list[int | None] = []
        inside = block = False
        for statement in statements:
            words = [token.lower for token in statement if token.kind == 'ident']
            shape, _ = _statement_shape(statement)
            ends = len(words) == 2 and words[0] == 'end'
            if inside:
                inside = not (ends and words[1] in PROCEDURES)
                scopes[-1].update(_declared_here(statement))
                scopes[-1].update(_name(token) for before, token in zip(statement, statement[1:])
                                  if before.kind == 'ident' and before.lower in JUMPS and token.kind == 'ident')
                scope_of.append(len(scopes) - 1)
                continue
            if shape == 'procedure':
                inside = True
                scopes.append(set(_declared_here(statement)[1:]))
                top.update(_declared_here(statement)[:1])
            elif block:
                block = not (ends and words[1] in ('type', 'enum'))
                top.update([_name(statement[0])] if block else [])
            else:
                block = shape == 'block'
                top.update(_declared_here(statement))
            scope_of.append(len(scopes) - 1 if inside else None)
        for statement, scope in zip(statements, scope_of):
            if statement[0].lower == 'attribute':
                continue  # A header line of the exported file, not code.
            known = shared | top | (scopes[scope] if scope is not None else set())
            for index, token in enumerate(statement):
                skipped = ((index > 0 and _is_op(statement[index - 1], '.'))
                           or (index + 1 < len(statement) and _is_op(statement[index + 1], ':=')))
                if token.kind == 'ident' and not skipped and _name(token) not in known:
                    findings.append(Finding(module, token.line, 'undeclared',
                                            f'{token.text} is declared in no module of this set.'))
    return sorted(set(findings))


def old_runner_counted(finding: Finding) -> bool:
    """Say whether a project finding is one the old runner is known to carry: counted, not refused."""
    return finding.rule in OLD_RUNNER_PROJECT_RULES and finding.module in {module.name for module in EXCLUDED}


def _print_review(modules: Mapping[VbaModule, str]) -> None:
    """Print each review site and a count for every rule left to review, in every module."""
    for module, source in modules.items():
        sites = review_sites(module, source)
        counts = Counter(site.rule for site in sites)
        print(f'Review list for {module.name} ({module.kind}): {len(sites)} sites.')
        for rule, text in REVIEW_RULES.items():
            if REVIEW_RULE_KINDS.get(rule, module.kind) != module.kind:
                continue
            scope = f'{counts[rule]} sites' if counts[rule] else 'whole module, no site listed'
            print(f'  rule {rule} ({scope}): {text}')
        for site in sites:
            print(f'    {site.module}:{site.line}: rule {site.rule}: {site.text}')


def main(arguments: Sequence[str] | None = None) -> int:
    """Lint the engine and harness modules, and name and count everything left out.

    The exit code is 1 when a rule is broken, or when a listed module has no file and the
    module list does not mark it as not written yet.
    """
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--review-sites', action='store_true',
                        help='List and count the places left to a reviewer.')
    options = parser.parse_args(arguments)
    present: dict[VbaModule, str] = {}
    pending: list[VbaModule] = []
    missing: list[VbaModule] = []
    for module in (*ENGINE, *HARNESS):
        if module.path.exists():
            present[module] = module.path.read_text(encoding='latin-1')
        elif module.pending:
            pending.append(module)
        else:
            missing.append(module)
    findings: list[Finding] = []
    for module, source in present.items():
        found = lint_module(module, source)
        print(f'{module.name} ({module.kind}): {len(found)} findings.')
        findings.extend(found)
    project = lint_project({module.name: source for module, source in present.items()})
    print(f'Project checks over {len(present)} modules: {len(project)} findings.')
    findings.extend([finding for finding in project if finding not in findings])
    # The workbook holds the engine modules beside the old runner, and never the harness.
    old = {module: module.path.read_text(encoding='latin-1') for module in EXCLUDED}
    packaged = {module.name: source for module, source in present.items() if module.kind != 'harness'}
    together = lint_project({**packaged, **{module.name: source for module, source in old.items()}})
    beside = [finding for finding in together if not old_runner_counted(finding)]
    print(f'Project checks over the {len(packaged)} packaged modules beside the old runner: {len(beside)} findings.')
    findings.extend([finding for finding in beside if finding not in findings])
    for finding in findings:
        print(f'  {finding}')
    print(f'Modules not written yet and not linted: {len(pending)}'
          + (f' ({", ".join(module.name for module in pending)}).' if pending else '.'))
    if missing:
        print(f'Listed modules with no source file: {len(missing)} '
              f'({", ".join(f"{module.name} at {module.path}" for module in missing)}). This fails the lint.')
    for module, source in old.items():
        skipped = [*lint_module(module, source), *(finding for finding in together if old_runner_counted(finding))]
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
    return 1 if findings or missing else 0


if __name__ == '__main__':
    sys.exit(main())
