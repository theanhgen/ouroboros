# Record hunt

Searches for better write-once-memory (WOM) codes than the best ones in Bert Dobbelaere's public tables
(github.com/bertdobbelaere/bertdobbelaere.github.io, `WOM/`). A WOM code stores several messages, one after
another, in bits that can only go from 0 to 1. `<M1,M2>/n` stores one of M1 messages, then one of M2, in n bits.

- `check/check_wom.py` exact checker, standard library only, shares no code with the searches. `check/test_check.py` tests it against brute force.
- `check/import_table.py` reads the table from a clone and re-checks the certificates published there.
- `baseline.py` the value to beat: everything printed, plus every side-by-side combination.
- `search/*.c` the searches; `hunt2.py`, `huntk.py`, `linwarm.py`, `warm.py`, `huntt.py` drive them and log every attempt to `log/attempts.tsv`.
- `check/linear_optimum.py` exact best over all linear codes, to show what a plain linear construction can reach.
- `candidates/` certificates that pass the checker and beat the table. `settle.py <clone>` re-checks them and writes their status.
- `pi/` service files for the Raspberry Pi, not installed.

Check everything: `python3 check/test_check.py && python3 check/check_wom.py candidates/*.json`

All finds use the "known write number" rule: the reader knows whether one or two messages have been written.
Of the printed rows beaten, those marked `derived` are weak: the author filled them in by combining shorter codes, and a plain linear search beats them too.
Nothing here has been submitted. "Beats the table" is confirmed; "new to the literature" is not, see `status` in each file.
The paper that most needs checking is Chee, Kiah, Vardy, Yaakobi, IEEE Trans. Inf. Theory 66(5), 2020: its Table I compares with this same table.

## Against the 2020 paper

Chee, Kiah, Vardy, Yaakobi, "Explicit and Efficient WOM Codes of Finite Length" (IEEE Trans. Inf. Theory 66(5), 2020) was read on
2026-12-25. Its Tables I and II cover two and three writes only, so it has no five-write value to compare with `<7,6,4,7,2>/6` and
`<35,7,6,7,4>/8`. Its best two-write sum-rate at length 6 is 1.37465, taken from Dobbelaere; `<22,14>/6` reaches 1.37781. It lists
rates, not single `<M1,4>` or `<M1,8>` entries, so it does not settle the length 7, 8 and 16 finds. Not read: Baruch, Klein,
Shapira, "Guided blocks WOM codes" (Inf. Process. Lett. 179, 2023). The `status` fields in `candidates/` predate this check.
