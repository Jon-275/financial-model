"""Build spreadsheet expressions for lossless typed receipt comparisons."""


def typed_formula(ref: str) -> str:
    """Keep the original number and distinguish text, blank and logical values."""
    return (f'IF(ISBLANK({ref}),"b",IF(ISNUMBER({ref}),{ref},'
            f'IF(ISLOGICAL({ref}),IF({ref},"v1","v0"),IF(AND(ISTEXT({ref}),LEN({ref})<=512),"t"&{ref},NA()))))')


def literal_match(live: str, saved: str) -> str:
    """Match a literal preserved value without rounding numbers to text."""
    return (f'AND(NOT(_xlfn.ISFORMULA({saved})),IF(ISNUMBER({live}),'
            f'AND(ISNUMBER({saved}),ABS({live}-{saved})=0),'
            f'IF(EXACT({live},""),OR(ISBLANK({saved}),AND(ISTEXT({saved}),EXACT({saved},""))),'
            f'AND(ISTEXT({saved}),EXACT({live},{saved})))))')
