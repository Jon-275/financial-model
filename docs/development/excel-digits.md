# Excel for Mac and 17-digit numbers

This record answers four things the [engine decision record](../decisions/engine-architecture.md)
leaves unmeasured, and confirms what the exact transport of the parity harness relies on:

1. How Excel for Mac writes a double into the saved workbook: 15 digits, 17 digits or the shortest exact text.
2. How Excel reads 16- and 17-digit cell text when it opens a file.
3. What `Range.Value2` returns for a double written by `Range.Value2`, and for negative zero, the
   subnormal numbers, 1 + 2^-52 and the largest double.
4. What `Val` and `CDbl` do to decimal text (port rule 16 forbids both in the kernel).

## The route

`tests/excel_digits_mac.py` runs one fixed set of 136,001 fictional test doubles through twelve channels.
`tests/ExcelDigits.bas` is the VBA it runs in a throwaway test workbook, beside the exact codec `ParityCodec`.
The module is never packaged into the product. Every number leaves Excel as four integers, so no channel
depends on how Excel prints a number.

| Class | Values | What it holds |
| --- | ---: | --- |
| `edge` | 29 | Zero, negative zero, the smallest and largest subnormal, the smallest normal, the largest double, 1 + 2^-52 and the other format edges of parity rule 8 |
| `sample` | 1,972 | The rest of the 2,001 doubles parity rule 8 measured in LibreOffice |
| `dollars` | 25,000 | Whole dollars up to the $8e12 yearly total of one-time expenses |
| `cents` | 25,000 | Amounts in cents up to $1e10 |
| `engine17` | 25,000 | Random doubles below $1e12 that need 16 or 17 digits |
| `grown` | 25,000 | From $1e12 to 2^53: half random doubles that need 16 or 17 digits, half amounts in cents. The input cap bounds inputs only, and above 2^53 no whole-dollar figure is exact in any engine |
| `unit` | 25,000 | Random doubles from -2 to 2, half of them needing 17 digits: rates, shares and factors |
| `tie` | 9,000 | 1,000 amounts ending in half a cent, each with its four neighbours on either side |

| Channel | What runs | Gated |
| --- | --- | --- |
| M1 | Every value read and written by the exact codec | Yes |
| M7 | The top 32 bits of every value, by `Put` and `Get` | Yes |
| M6 | Five files with LF, CR, CRLF, mixed and no final line end, read by `ParityCodec_ReadLines`; one line written by `Print #` | Yes for the three files whose lines end with LF or CRLF, and for `Print #`. The two files that end a line with CR alone are measured and named |
| M2 | Every value written to a cell by `Range.Value2` and read back by `Range.Value2` | No |
| M3 | Every value as Excel read its shortest exact text when it opened the workbook | No |
| M10, M11 | `Val` and `CDbl` of the shortest exact decimal text | No |
| M4-written, M4-scratch | The text Excel's save left for the cells of M3 and of M2, read from the saved XML | No |
| M5-written, M5-scratch | The same cells after Excel reopened its own save | No |
| M4b | Whether a second save changes the text | No |

A value is exact when it comes back with the same 64 bits. Nothing is rounded and no tolerance exists:
negative zero and zero differ. A moved value is also counted as a cent flip or a dollar flip when its exact
binary value rounds half-even to another cent or another dollar.

## Result

Not measured. The driver is built and tested up to Excel itself. It has not been run in Excel for Mac. This record holds no figure until the run below has been made and its receipt verifies.

## How to run it again

Have at most one Excel process, no workbook open, Automatic calculation and "Set precision as displayed"
off. The driver never quits Excel and closes only the workbook it opened. It takes about one to three minutes.

```sh
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py OUT_DIR
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py --verify OUT_DIR/receipt.json
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py --summary OUT_DIR/receipt.json > evidence.json
PYTHONPATH=tools:tests python3 tests/excel_digits_record.py evidence.json
```

`OUT_DIR` must be new and outside the repository. If the driver reports `timed-out`, quit Excel, run
`--clear-stale OUT_DIR` and start again with a new folder. The same route runs in headless LibreOffice
with `--calc --classes edge,sample`; `EXCEL_DIGITS_CALC=1` adds that run to `test_excel_digits_mac`.

## What this does not show

- Windows, 32-bit Excel and any Excel build but the one named above. That includes what `Line Input` and
  `Print #` do with line ends on Windows.
- Whether an engine can compute a subnormal number. The sample holds them as format edges; no test here
  bounds the products of rates and factors an engine forms.
- Text cells and empty cells: only numeric cells are measured.
- `Print #` and `CStr` of a double: port rule 16 forbids both in the kernel, so neither is measured.
- A typed entry. The largest admitted money input, $999,999,999,999.99, has 15 significant digits, so every
  admitted money input can be typed exactly.
- The largest amount the engine can write. The `grown` class stops at 2^53.
- Whether Excel's list of recent files gains the session files: the driver asks Excel not to list them.
