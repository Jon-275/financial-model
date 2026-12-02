# Shared state catalog refresh contract

The shared preview uses the same formula graph for CA, FL, TX and OR.
The audit reads the actual authored workbook and includes both branches of
each state guard. It checks the opening ledger, every later ledger slot,
trial input preparation, shared formula ownership, the bounds of translated
references, the funding caches, and the current trial and ranked captures.
The Oregon receipt must use the expected dated policy and literal editor
inputs. Its dependencies must resolve before the selected capture can pass.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_native_shared_refresh test_native_order
```

## Physical layout

| Model row | Solver width | Funding input cache |
| --- | --- | --- |
| 6, first cash year | Columns A through CA, with BE held separately | BE2:BE373 |
| 7–92 | Columns A through CA, with BE held separately | 91 slots per row, starting at BE374 |
| 93–130 | Columns A through AO | 36 slots per row, starting at BE8200 |

The solver uses 123 rows per cash year. Its later cache ranges are derived
from the actual references. They may reuse only stable first-bank values.
For trial preparation the ordered layout also requires
`Trial_Inputs!B143:B146`, which contains the selected Oregon hours.

The current v6 schedule fails on this workbook. In the first cash year its
BE234 cutoff misses a common cash-flow dependency at BE243:BE246. That
dependency is active in CA, FL and TX as well as OR. The second cash year
uses BE374:BE464, where the old schedule expects BE235:BE270. The existing
`A:AO` solver range misses the Oregon helper used by D2 at BA2.

The dependency walk resolves with the widened logical stages. It does not
specify how Excel should calculate an A:CA area with the BE cache interleaved.
Consequently a runtime may not reuse the v6 range schedule or treat the
logical walk as proof of a specific multi-area Excel calculation call.

## Proposed private runner

1. Add a distinct shared runtime, editor and scalar signature version.
   Bind the four-policy registry, exact compiled layout, active scenario,
   filing, state, policy and market inputs. Keep the typed live Oregon
   receipt behind the Oregon path. A CA, FL or TX batch derives its identity
   from the same common context and its own state and filing gates.
2. Read the selected literals and verify their canonical relays before
   changing any saved result. Run the full baseline calculation, then read
   back the state, filing and market eligibility. Require the valid Oregon
   scope and typed coverage in Oregon. Refuse a failed gate before marking a
   batch as running.
3. Use the existing complete calculation and balance check for the first
   trial computation, retry and restored inspection in all four states.
   The existing full helper calls `Application.CalculateFull`. Verify
   state, filing and scalar identity on every capture. Verify the Oregon
   typed receipt, selected trial years and balances on every Oregon capture
   or reuse before it enters the batch. Restore the user's Excel state
   after verifying the prior or new batch.
4. Treat stored trial rows, IDs, ranked paths, metadata and the Oregon
   receipt as one transaction. Back them up before writes, publish
   metadata last, recalculate and verify the matching result. On failure
   restore the prior saved fields. An Oregon receipt can remain dormant
   during a non-Oregon run because the verifier binds distinct state
   identities. An inactive Oregon field cannot change the status of the
   non-Oregon batch.
5. Qualify the full calculation path on the private Mac candidate before
   measuring a separate ordered retry. Any later scoped optimization needs
   a generated, versioned per-year range map and fresh checks for selective
   calculation, cache order, state or filing switches, stale inputs and
   failed writes. Windows remains unverified.
