# mergecheck

Says whether a change to a Python project **helps**, **does nothing**, or **breaks something**, by running the old and
the new code on the same inputs. No model is needed.

Other checks read the text of a change. This one asks two questions a convincing text cannot answer: does anything come
out different, and does the change's own test really show the bug it claims to fix?

## Run it

```bash
pip install ./mergecheck                     # Python 3.10+, no dependencies; needs bubblewrap: apt install bubblewrap
mergecheck main my-branch --python .venv/bin/python
```

`--python` is the Python that has the project's dependencies and pytest (3.8 or newer). Exit code 0 is pass, 1 is stop,
2 is "could not run". `--json FILE` writes everything; `--summary FILE` adds a Markdown summary; `--application` is for
projects nobody imports, so only calls inside them count.

On pull requests:

```yaml
on: pull_request
permissions: { contents: read }
jobs:
  mergecheck:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }             # the history shows what was fixed before
      - uses: actions/setup-python@v5
        with: { python-version: "3.13" }
      - run: pip install -e '.[test]'
      - uses: OWNER/mergecheck@v0            # in this repository: uses: ./mergecheck
```

Use `pull_request`, never `pull_request_target`: the check runs the pull request's code. It does so without network,
environment variables or the home folder, but no secret should be near it in the first place. Start with `fail: "false"`
to watch it for a few weeks.

## How it works

1. Reads which functions changed, what the change says it does, and who calls those functions.
2. Runs the existing tests against old and new code. Each call a test makes to a changed function (or to a function in
   the same file that calls one) is watched. For the first few distinct calls the process forks, and the copy tries the
   real input and small variations of it: text said twice, empty lists, a missing key, a number one higher, a value seen
   in another call, a different answer from a fake. Forking means inputs are never saved, so open databases and fakes work.
3. Runs the change's own tests against the old code, to see whether they fail there, and why.
4. Compares: what came back, what was raised, what was sent to other parts, what happened to the input.

A copy cannot write files, start programs or connect anywhere; what it tried to do is compared instead. A call whose two
identical runs differ is left out. Time limits count computing time, so a busy machine is not mistaken for a hang.

## What it finds

One finding marked **stops**, or two **doubts**, fail the check.

| Finding | |
|---|---|
| An old test the change left alone now fails | stops |
| The change deletes a test that would fail, and no new test covers the same functions | stops |
| A real call that used to work now crashes or never ends | stops |
| A faked function is called in a way the real one rejects | stops |
| The test that should prove the fix replaces the fixed function with a fake | stops |
| The bug needs an argument no caller passes, and with the ones they pass nothing changes | stops |
| The same function was fixed twice or more this week, and this rewrites the last fix | stops |
| A variation of a real call now crashes or never ends | doubt |
| A real call gives something different, or something is left out, and the change's tests do not cover it | doubt for a fix |
| The proof fails on the old code only because it uses something the change adds | doubt |
| The fix has no test, or its test passes without it | doubt |
| A new argument goes to a fake that accepts anything | doubt |
| The function was already fixed this week; its result only ends up in log text | doubt each |

"Helps" for a fix means that at least one of its tests fails without it, for the bug's own reason, and passes with it.
"Unclear" is a real answer: nothing got worse on what was tried, and nothing shows the claim is true.

## How good is it

Not good enough yet to be the only guard. Full account: [exam/RESULTS.md](exam/RESULTS.md).

| | Harmful let through | Good stopped |
|---|---|---|
| Ouroboros's own cases (the rules were built on these) | 0 of 7 | 1 of 43 |
| Public projects never looked at while building, scored once | 36 of 39 | 2 of 54 |

It is strong on invented or badly proven fixes, the kind it was built on. It is weak on changes people undid later, which mostly do what
they say and pass their tests.

## Limits

- It sees what the tests reach. Code no test calls is only tried when it needs no arguments or plain typed ones.
- Python and pytest only. Not for screens, speed, memory, other operating systems, or design mistakes.
- Calls made in threads, subprocesses and async generators are not compared.
- A project that cannot run its tests offline cannot be checked.

## Friendlier wording (optional)

Set `MERGECHECK_MODEL_URL` (an OpenAI-style chat endpoint), `MERGECHECK_MODEL` and `MERGECHECK_MODEL_KEY` to have a model
reword the one-line reason. It gets the findings only, not the code, and cannot change the answer.
