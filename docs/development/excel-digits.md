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

Measured in Excel for Mac 16.118.26121439 on macOS 26.7.3 (Darwin Kernel Version 25.6.0: Mon Oct 12 00:41:41 PDT 2026; root:xnu-12377.161.15.701.48~2/RELEASE_ARM64_T6050) (arm64), user locale `en_US`, at commit `51981fa4cb3a6099b35483314c1e8207f37787cc`. The figures hold for this build. The probe of the edge doubles: opened. Set precision as displayed: PrecisionAsDisplayed 0. Block writes Excel refused and that were then written cell by cell: 0. The receipt was verified at commit `f6beb9eb88901a770e9ce384f26ad28d8a575dd9`, where of the files the receipt pins only the scoring may differ from the run's (`tests/excel_digits.py` 1fe2e9157613): every figure here is recomputed by it from the files the run saved.

The receipt is kept at `private/v18-evidence/excel-digits-mac-20261217-222445/receipt.json` (in the main checkout; `private/` is not tracked), SHA-256 `8b52868ad670e26a213767eacad9724a1f19236d732f4ff7bd37f2666efa9bff`. It does not verify after the correction of the comment above `ParityCodec_ReadLines` (the K-3 follow-up, the commit after `6ad0b0d1`); it verified at `db54ab19`, `0ced6e2b`, `f58d306c`, `f6beb9eb` and `6ad0b0d1`: `--verify` says "The workbook does not hold the module ParityCodec as this commit writes it." The figures are those of the run and are not in doubt, but the workbook Excel ran holds the old text, so the record is stale here until Excel runs again (see "How to run it again").

| Channel | Class | Values | Exact | Moved | Refused | Cent flips | Dollar flips | Largest move (ulp) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M1 | `edge` | 29 | 29 | 0 | 0 | 0 | 0 | 0 |
| M1 | `sample` | 1972 | 1972 | 0 | 0 | 0 | 0 | 0 |
| M1 | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M1 | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M1 | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M1 | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M1 | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M1 | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M7 | `edge` | 29 | 29 | 0 | 0 | 0 | 0 | 0 |
| M7 | `sample` | 1972 | 1972 | 0 | 0 | 0 | 0 | 0 |
| M7 | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M7 | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M7 | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M7 | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M7 | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M7 | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M2 | `edge` | 29 | 25 | 4 | 0 | 0 | 0 | 4503599627370495 |
| M2 | `sample` | 1972 | 1479 | 493 | 0 | 0 | 0 | 4494760233144708 |
| M2 | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M2 | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M2 | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M2 | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M2 | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M2 | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M3 | `edge` | 29 | 25 | 4 | 0 | 0 | 0 | 4503599627370495 |
| M3 | `sample` | 1972 | 1479 | 493 | 0 | 0 | 0 | 4494760233144708 |
| M3 | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M3 | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M3 | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M3 | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M3 | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M3 | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M10 | `edge` | 29 | 29 | 0 | 0 | 0 | 0 | 0 |
| M10 | `sample` | 1972 | 1972 | 0 | 0 | 0 | 0 | 0 |
| M10 | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M10 | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M10 | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M10 | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M10 | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M10 | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M11 | `edge` | 29 | 29 | 0 | 0 | 0 | 0 | 0 |
| M11 | `sample` | 1972 | 1972 | 0 | 0 | 0 | 0 | 0 |
| M11 | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M11 | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M11 | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M11 | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M11 | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M11 | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M4-written | `edge` | 29 | 25 | 4 | 0 | 0 | 0 | 4503599627370495 |
| M4-written | `sample` | 1972 | 1479 | 493 | 0 | 0 | 0 | 4494760233144708 |
| M4-written | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-written | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-written | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-written | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-written | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-written | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M4-scratch | `edge` | 29 | 25 | 4 | 0 | 0 | 0 | 4503599627370495 |
| M4-scratch | `sample` | 1972 | 1479 | 493 | 0 | 0 | 0 | 4494760233144708 |
| M4-scratch | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-scratch | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-scratch | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-scratch | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-scratch | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M4-scratch | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M5-written | `edge` | 29 | 25 | 4 | 0 | 0 | 0 | 4503599627370495 |
| M5-written | `sample` | 1972 | 1479 | 493 | 0 | 0 | 0 | 4494760233144708 |
| M5-written | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-written | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-written | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-written | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-written | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-written | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |
| M5-scratch | `edge` | 29 | 25 | 4 | 0 | 0 | 0 | 4503599627370495 |
| M5-scratch | `sample` | 1972 | 1479 | 493 | 0 | 0 | 0 | 4494760233144708 |
| M5-scratch | `dollars` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-scratch | `cents` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-scratch | `engine17` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-scratch | `grown` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-scratch | `unit` | 25000 | 25000 | 0 | 0 | 0 | 0 | 0 |
| M5-scratch | `tie` | 9000 | 9000 | 0 | 0 | 0 | 0 | 0 |

Every channel returned one line for each value: M1 0 missing, 0 extra, 0 repeated, M7 0 missing, 0 extra, 0 repeated, M2 0 missing, 0 extra, 0 repeated, M3 0 missing, 0 extra, 0 repeated, M10 0 missing, 0 extra, 0 repeated, M11 0 missing, 0 extra, 0 repeated, M4-written 0 missing, 0 extra, 0 repeated, M4-scratch 0 missing, 0 extra, 0 repeated, M5-written 0 missing, 0 extra, 0 repeated, M5-scratch 0 missing, 0 extra, 0 repeated.

### Each edge

| Edge | M2 | M3 | M4-written | M4-scratch | M5-written | M5-scratch |
| --- | --- | --- | --- | --- | --- | --- |
| `0.0` | exact | exact | exact | exact | exact | exact |
| `-0.0` | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 |
| `5e-324` | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 |
| `-5e-324` | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 |
| `2.225073858507201e-308` | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 | moved to 0.0 |
| `2.2250738585072014e-308` | exact | exact | exact | exact | exact | exact |
| `1.7976931348623157e+308` | exact | exact | exact | exact | exact | exact |
| `-1.7976931348623157e+308` | exact | exact | exact | exact | exact | exact |
| `1.0` | exact | exact | exact | exact | exact | exact |
| `-1.0` | exact | exact | exact | exact | exact | exact |
| `0.1` | exact | exact | exact | exact | exact | exact |
| `0.2` | exact | exact | exact | exact | exact | exact |
| `0.3` | exact | exact | exact | exact | exact | exact |
| `0.3333333333333333` | exact | exact | exact | exact | exact | exact |
| `3.141592653589793` | exact | exact | exact | exact | exact | exact |
| `2.718281828459045` | exact | exact | exact | exact | exact | exact |
| `123456.78` | exact | exact | exact | exact | exact | exact |
| `-0.01` | exact | exact | exact | exact | exact | exact |
| `9007199254740989.0` | exact | exact | exact | exact | exact | exact |
| `9007199254740990.0` | exact | exact | exact | exact | exact | exact |
| `9007199254740991.0` | exact | exact | exact | exact | exact | exact |
| `9007199254740992.0` | exact | exact | exact | exact | exact | exact |
| `9007199254740994.0` | exact | exact | exact | exact | exact | exact |
| `9007199254740996.0` | exact | exact | exact | exact | exact | exact |
| `67108863.0` | exact | exact | exact | exact | exact | exact |
| `67108864.0` | exact | exact | exact | exact | exact | exact |
| `67108865.0` | exact | exact | exact | exact | exact | exact |
| `1.0000000000000002` | exact | exact | exact | exact | exact | exact |
| `0.9999999999999999` | exact | exact | exact | exact | exact | exact |

### Saved text

| Sheet | Digits shown | Cells |
| --- | ---: | ---: |
| M4-written | 1 | 504 |
| M4-written | 6 | 8 |
| M4-written | 7 | 41 |
| M4-written | 8 | 209 |
| M4-written | 9 | 266 |
| M4-written | 10 | 359 |
| M4-written | 11 | 1491 |
| M4-written | 12 | 7793 |
| M4-written | 13 | 19687 |
| M4-written | 14 | 173 |
| M4-written | 15 | 1189 |
| M4-written | 16 | 9398 |
| M4-written | 17 | 94883 |
| M4-scratch | 1 | 504 |
| M4-scratch | 6 | 8 |
| M4-scratch | 7 | 41 |
| M4-scratch | 8 | 209 |
| M4-scratch | 9 | 266 |
| M4-scratch | 10 | 359 |
| M4-scratch | 11 | 1491 |
| M4-scratch | 12 | 7793 |
| M4-scratch | 13 | 19687 |
| M4-scratch | 14 | 173 |
| M4-scratch | 15 | 1189 |
| M4-scratch | 16 | 9398 |
| M4-scratch | 17 | 94883 |

M4-written: 81,982 of 136,001 cells hold the shortest exact text of their value.
M4-scratch: 81,982 of 136,001 cells hold the shortest exact text of their value.
M5-written: of 136,001 numeric cells, 136,001 came back as the double their saved text names.
M5-scratch: of 136,001 numeric cells, 136,001 came back as the double their saved text names.
Question 1: Excel wrote at most 17 significant digits, not always the shortest exact text, and read every saved text back as the double it names.
M11: `CDbl` and `Val` gave different results for 0 values.

### Line ends

| File | `ReadLines` returned the eight lines | Raw `Line Input` pieces | Pieces expected |
| --- | --- | ---: | ---: |
| `ends-lf.txt` | yes | 8 | 1 |
| `ends-cr.txt` | no | 1 | 8 |
| `ends-crlf.txt` | yes | 8 | 8 |
| `ends-mixed.txt` | no | 6 | 5 |
| `ends-nofinal.txt` | yes | 8 | 8 |

Gated: `ReadLines` returned the eight lines of 3 of the 3 files whose lines end with LF or CRLF (`ends-lf.txt`, `ends-crlf.txt`, `ends-nofinal.txt`). M6 limit, named and not gated: `ReadLines` did not return the eight lines of ends-cr.txt and ends-mixed.txt (2 of 2 files that end a line with CR alone). No writer of the harness ends a line with CR alone.

Here `Line Input` ended a piece at LF and did not end one at a CR alone. The files the harness reads are written by Python with LF line ends (CRLF from a text-mode write on Windows), never with CR alone, and the modules of the product read no text file, so no route reads a file that ends a line with CR alone.

The run failed the designed M6 gate (all five files) at its own commit, `51981fa4`: `ReadLines` did not return the eight lines of `ends-cr.txt` and `ends-mixed.txt` (2 of 5 files), and the run ended with exit 1. The gate was narrowed afterwards, at `db54ab19`, to the three files whose lines end with LF or CRLF and to `Print #`. The lead ruling of 2026-12-17 23:30 accepted the narrowing as a named limit, because no product module reads a text file and Python never writes a line ended by CR alone. The receipt verifies only under the narrowed gate.

`Print #` ends a line with LF, and Python's ledger reader returned the line unchanged. The raw pieces differ for lf, cr, crlf, mixed, nofinal from the ones the design expected, which took `Line Input` to end a piece at CR only (R-lines): the harness relies on `ReadLines` only, so no figure changes. The comment in `ParityCodec.bas` and the decision record stated that expectation; both were corrected after the run (the K-3 follow-up), and that correction changed the module the run's workbook holds (see where the receipt is kept, above).

### Time

| Phase | Seconds | Budget |
| --- | ---: | ---: |
| probe | 1.3 | 30.0 |
| open-1 | 0.7 | 30.0 |
| measure | 5.0 | 60.0 |
| save-1 | 0.5 | 30.0 |
| close-1 | 0.2 | 30.0 |
| open-2 | 0.9 | 30.0 |
| readback | 2.3 | 30.0 |
| save-2 | 0.4 | 30.0 |
| close-2 | 0.2 | 30.0 |
| scoring | 3.8 | 30.0 |
| whole | 17.0 | 300.0 |

### Moved and refused values

- M2: 497 moved, listed in the evidence (the first 200; the receipt lists every one). By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the negative zero and the subnormal numbers of the sample (497 values).
- M3: 497 moved, listed in the evidence (the first 200; the receipt lists every one). By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the negative zero and the subnormal numbers of the sample (497 values). The same values, moved to the same bits, as M2.
- M4-written: 497 moved, listed in the evidence (the first 200; the receipt lists every one). By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the negative zero and the subnormal numbers of the sample (497 values). The same values, moved to the same bits, as M2.
- M4-scratch: 497 moved, listed in the evidence (the first 200; the receipt lists every one). By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the negative zero and the subnormal numbers of the sample (497 values). The same values, moved to the same bits, as M2.
- M5-written: 497 moved, listed in the evidence (the first 200; the receipt lists every one). By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the negative zero and the subnormal numbers of the sample (497 values). The same values, moved to the same bits, as M2.
- M5-scratch: 497 moved, listed in the evidence (the first 200; the receipt lists every one). By kind: 1 negative zero to zero, 496 subnormal numbers to zero, 0 other. They are exactly the negative zero and the subnormal numbers of the sample (497 values). The same values, moved to the same bits, as M2.

## What it means

- **M2** (R-cells-exact-above-subnormal): every sampled numeric cell kept its bits in memory, except negative zero and the subnormal numbers (magnitude below 2.2250738585072014e-308), which Excel holds as 0. M2: 1 negative zero and 496 subnormal numbers of 136,001 values. Each subnormal number is a value other than zero that became zero (a zero crossing), and the negative zero lost its sign; none is a cent flip or a dollar flip. A reader may take a cell of any other sampled value bit for bit.
- **M3** (R-cells-exact-above-subnormal): every sampled numeric cell kept its bits opened from exact text, except negative zero and the subnormal numbers (magnitude below 2.2250738585072014e-308), which Excel holds as 0. M3: 1 negative zero and 496 subnormal numbers of 136,001 values. Each subnormal number is a value other than zero that became zero (a zero crossing), and the negative zero lost its sign; none is a cent flip or a dollar flip. A reader may take a cell of any other sampled value bit for bit.
- **M5** (R-cells-exact-above-subnormal): every sampled numeric cell kept its bits after a save and a reopening, except negative zero and the subnormal numbers (magnitude below 2.2250738585072014e-308), which Excel holds as 0. M5-written: 1 negative zero and 496 subnormal numbers of 136,001 values; M5-scratch: 1 negative zero and 496 subnormal numbers of 136,001 values. Each subnormal number is a value other than zero that became zero (a zero crossing), and the negative zero lost its sign; none is a cent flip or a dollar flip. A reader may take a cell of any other sampled value bit for bit.
- **M4** (R-save-exact-above-subnormal): Excel's save kept every sampled value except negative zero and the subnormal numbers, which it saved as 0. M4-written: 1 negative zero and 496 subnormal numbers of 136,001 values; M4-scratch: 1 negative zero and 496 subnormal numbers of 136,001 values. No cent and no dollar flipped, so shipped money cells keep full precision.
- **M4b** (R-second-save-same): a second save changed no cell text.
- **M10** (R-parse-exact): `Val` read every sampled text exactly. Port rule 16 stays: no transport parses decimal text.
- **M11** (R-parse-exact): `CDbl` read every sampled text exactly. Port rule 16 stays: no transport parses decimal text.
- **A10** (R-a10-exact-above-subnormal-if-excel-saves-first): values written as exact text stayed exact through opening, saving and reopening in Excel, except negative zero and the subnormal numbers, which became 0. M3: 1 negative zero and 496 subnormal numbers of 136,001 values; M4-written: 1 negative zero and 496 subnormal numbers of 136,001 values; M5-written: 1 negative zero and 496 subnormal numbers of 136,001 values. Shipped values are exact only if Excel is the first program to save the shipped file (a LibreOffice save cuts them to 15 digits first), and no shipped value may be a subnormal number or rest on the sign of a zero.

Design amendment. The design gives a cell channel two outcomes: R-cells-exact, or R-cells-move when any class or named edge moved. This record adds a third, R-cells-exact-above-subnormal (with R-save-exact-above-subnormal and R-a10-exact-above-subnormal-if-excel-saves-first), for a run whose only moved values are negative zero and the subnormal numbers, each to 0, with no cent or dollar flip. Under the design's letter this run is R-cells-move. The lead ruling of 2026-12-17 23:30 takes the figures as they are: it drops R-cells-move and R-save15 for this run (shipped money cells are not rounded) and replaces R-sub with two rules that code enforces.

### The decision the figures support

- **Rounding of shipped money cells.** The lead ruling rounds them only if a save flips a cent or a dollar. Over M2, M3, M4-written, M4-scratch, M5-written, M5-scratch the run counted 0 cent flips and 0 dollar flips, so shipped money cells keep full precision and are not rounded.
- **Where the moved values are.** No value of 6 of the 8 classes moved or was refused on any of these channels: `dollars`, `cents`, `engine17`, `grown`, `unit`, `tie` (134,000 values).
- **Inputs of more than 15 digits (K-6).** 79,719 of the 136,001 sampled values need 16 or 17 digits. Excel kept 79,349 of them bit for bit on each of M2, M3, M4-written, M4-scratch, M5-written, M5-scratch; the other 370 are subnormal numbers. Excel for Mac itself therefore gives no reason to refuse such an input. The K-6 rule (an input that needs more than 15 digits is refused, naming the cell) stays for two reasons this run does not remove: a typed entry holds 15 digits, and a LibreOffice save cuts a cell to 15 digits (parity rule 8).

### The two cell rules (lead ruling, 2026-12-17 23:30)

- **R-sub, now the subnormal rule.** No shipped or compared value may be subnormal (0 < |x| < 2.2250738585072014e-308): `tools/cell_numbers.py` refuses one, naming its cell, in the Python writers (`xlsx_values.write_values`, the risk snapshot, `cache_model.py`, and the authoring writers: `workbook_plan.write_plan` for the `model_plan.py` template constants, `author_model.py` and `package_model.py`, and the separate-returns diagnostic `mfs_workbook.py`, whose amounts are `Decimal` and are compared exactly); `annual.reconcile` refuses one on each side it compares (the workbook's saved rows, the run under the workbook's own requests and the results shown), naming the side and the cell; and `engine_parity.compare_values` fails a comparison of the two engines that holds one on either side (`tests/test_cell_numbers.py`). The one exception, by the lead ruling of 2026-12-18 (option (a)), is K-3's constructed edge household `constructed-signed-zero`, which feeds the smallest double into the facts on purpose to probe signed zero and tiny values: its subnormal facts are counted and named in every report, never refused silently, and they are 84 of the 656,842 compared facts (`Year!exempt` 72, `Year!cash_income` 8, `Year!one_off` 2, `Opening!basis` 2), held in `engine_parity.SUBNORMAL_HOUSEHOLDS` and `SUBNORMAL_FACTS` and recounted from the fixture by `test_engine_facts_export`. A subnormal fact in any other household fails the comparison. One writer does not yet assert that no shipped value is subnormal, and it is an open item: the VBA engine's writer (`EngineWriter_Commit`, units K-5 and K-6).
- **Negative zero.** The same Python writers write -0 as 0 and count and name each such cell in their output; the exact transport keeps -0. Not yet enforced in the VBA engine's writer (`EngineWriter_Commit`): there Excel itself writes -0 as 0 and a subnormal number as 0 (M2), uncounted. That is a rule still to be built with the VBA engine's writer, not a fact.

Subnormal numbers and the largest double: see their rows under "Each edge"; the input cap does not bound a rate, a product of rates or a grown amount.

Sources at the run: `tests/ExcelDigits.bas` 8b13af42b60b, `tests/excel_digits.py` 850c00f7dd2f, `tests/excel_digits_mac.py` 88c128dbcbb9, `tests/excel_digits_mac.applescript` 77438ac67e9b, `tools/xlsx_values.py` 8fe4a88dcc1f, `tools/vba/harness/ParityCodec.bas` 976fb0817c4e. `tools/xlsx_values.py` is shown, not compared: it wrote the workbook, whose cells `--verify` checks. `tools/vba/harness/ParityCodec.bas` is compared, through the workbook: `--verify` requires the module the run's workbook holds to be the one this commit writes, comments included.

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
