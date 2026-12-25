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
