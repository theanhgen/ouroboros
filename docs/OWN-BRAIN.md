# A model of its own

A coding model that runs on the owner's Mac, so that Ouroboros keeps working with the network off,
without a daily limit, and with nothing anyone can withdraw. Target: 20 of the 29 dev bugs with no
outside model (best cycle score so far: 8, in `bench/results.tsv`).

Status, 2026-12-25: everything is ready to run, and **no real model has been scored yet**. That needs
the Mac. The next step is one command there, from a checkout of this branch:

    python3 tools/own_brain.py

## 1. Which model

Looked up on 2026-12-24. Scores differ in harness and effort between sources, so compare within a row's
source, not across. "Maker" means the company that made the model reports it.

| Model | Released, licence | Size at 4 bits | Agentic coding scores | Tools |
|---|---|---|---|---|
| **Qwen4-35B-A3B** | Dec 2026, Apache-2.0 | 36.2 GB, of which 11.5 GB is read from SSD | DeepSWE 61.8 (maker); hardest 51 of SWE-bench Pro: 69.3%, thinking on [1] | yes |
| Qwen3.8-27B | Aug 2026, Apache-2.0 | 16.8 GB | DeepSWE 42.2, SWE-bench Pro 61.7 (maker) [3]; the same 51: 39.2%, but with thinking off [2] | yes |
| Qwen3.6-35B-A3B | Apr 2026, Apache-2.0 | 21-22 GB | SWE-bench Verified 73.4 (maker), Pro 49.5 [3] | yes |
| Laguna XS 2.1 | Jun 2026, OpenMDW-1.1 | 20.3 GB | Verified 70.9, Pro 47.6 [3] | yes |
| gpt-oss-20b | Aug 2025, Apache-2.0 | 11.6 GB | Verified 60.7 [3] | yes |
| Qwen3.5-9B | Mar 2026, Apache-2.0 | 5.7 GB | Verified 50.0, Pro 38.0 [3] | yes |
| Laguna S 2.1 (118B) | Jul 2026, OpenMDW-1.1 | 68 GB | Pro 59.4 [3] | yes |
| Qwen3-Coder-Next (80B) | Feb 2026, Apache-2.0 | 45-52 GB | Verified 70.6 [3] | yes |
| Qwen3.8-Flash-Next | Aug 2026, Qwen Community licence | 80 GiB at 2 bits | Pro 62.5 [3]; DeepSWE 58.7 (maker) | yes |
| DeepSeek V4 Flash | Jul 2026, MIT | 97 GiB at 2 bits | DeepSWE 54.4 [3] | yes |

One model wins at every size: only 3 of its 35 billion weights work on each token, which makes it fast
on a Mac, and it has the highest DeepSWE score of the models that fit, larger ones included. The weak point
of this evidence: the DeepSWE lead over Qwen3.8-27B is the maker's own figure. The one independent test of both found
no difference in quality on 12 small tasks run twice (24 and 23 of 24), but 9.5 minutes against 81 [7]. What
changes with memory is how hard it is compressed:

| Mac | Pick (`tools/own_brain.py` name) | Download | Speed others measured |
|---|---|---|---|
| 16 GB | UD-IQ4_XS, its experts paged from SSD (`paged-q4`) | 32.0 GB | 22 tokens/s at 64k context, reads 137-217/s [4] |
| 24 GB | GSQ-RCO-IQ3_XXS with Unsloth's n-gram table (`gsq-q3`) | 27.1 GB | about 30/s, from a quant of similar size on an M5; reads 400-500/s [5] |
| 32 GB | UD-IQ4_XS, all in memory (`q4-small`) | 32.0 GB | none found; 30-45/s expected |
| 64 GB | UD-Q4_K_XL (`q4`) | 36.2 GB | about 51/s on an M4 Pro [6] |
| 128 GB | UD-Q4_K_XL (`q4`) | 36.2 GB | 79-97/s on an M5 Max, reads about 1,600/s [7] |

- **Do not go to 2 bits on 24 GB**, though it is faster. On long agent tasks one tester measured 43.1
  uncompressed, 35.2 for GSQ-RCO at 3 bits, 33.7 for Q4_K_XL and 6.6 for the 2-bit one [5].
- **More than 4 bits buys little**: distance from the original is .043 at 8 bits and .050 at Q4_K_XL [5].
  A 128 GB Mac is better spent on speed than on a larger file.
- **16 GB is the weakest pick**: it works because one person got it to [4]. If it swaps, the fallback is
  Qwen3.5-9B, which is much weaker.
- **Engine: llama.cpp.** It runs these split files, pages experts, and drafts ahead. Ollama cannot pull the
  split files [8]. MLX reads prompts about twice as fast but writes slower (74.5 against 88 tokens/s) and
  keeps the whole model in memory [7].

Sources, opened unless marked: [1] https://github.com/huggingface/blog `qwen4-harness-adapters.md`
(high effort, in the Pi harness); [2] same repository, `harness-adapters-at-scale.md`; [3]
https://github.com/jakemanger/whatmodel, which collects published scores; [4]
https://github.com/Nandraj/qwen4-35b-a3b-apple-silicon; [5] https://github.com/momoha29294324/qwen4-local-bench;
[6] a Hugging Face discussion, read only as a search summary; [7]
https://github.com/bluehawana/qwen4-35b-a3b-m5max-eval; [8]
https://github.com/imagewize/llama-cpp-opencode-setup. huggingface.co itself was refused in the session
that wrote this, so file sizes come from [4], [5] and [7]; the script asks the hosts for exact ones.

## 2. The command

It reads the chip and memory itself, prints every file with its size, asks, downloads, checks each
file's SHA-256, starts the server on 127.0.0.1, measures reading and writing speed at a short and a long
prompt, checks that known fixes score as fixes, and runs the 29 dev bugs through the multi-step solver
(`bench/local.py`). `bench/local.py` runs nothing if the sandbox cannot be shown to cut the network.
Results are copied to this checkout's `bench/results/`. `plan`, `speed`, `stop` and `undo` do the parts.
Everything is in `/Users/Shared/ouroboros-brain`; `undo` stops the server and deletes that folder. It uses
no sudo, changes no system setting and needs no account.

| Part | State |
|---|---|
| Pick, plan, asking, download, resume, checksum, stop, undo | tested on Linux against made-up hosts (`tests/test_own_brain.py`) |
| Server options | accepted by llama.cpp on Linux (conda-forge build 13636) with a random-weights file |
| Bench step, client, solver, sandbox, scoring | ran on Linux with a scripted model that fixes one dev bug |
| Real hosts, the macOS engine, Metal, `sandbox-exec`, real speeds | **not run: needs a Mac** |
| Any real weights | **not run: huggingface.co, its mirrors, ollama.com and modelscope.cn are refused here** |

Expect hours for the 29 bugs. A solver gets 2 hours per bug here instead of 25 minutes.

## 3. The repairer without a model

`bench/repair.py` finds the lines that failing tests run most, tries single edits there in the
order published studies found them common (TSSB-3M, https://github.com/cedricrupb/TSSB3M; TBar,
https://arxiv.org/abs/1903.08409), and keeps one only if the failing tests pass and nothing else breaks.
The edit list was committed (`a35ba674`) before it was scored and has not changed since.

**Score by the bench's own rule: 0 of 29** (run `20261224-230930-repair-4368`, 10 minutes and two processes a
bug, 99,908 edits tried). It offered no wrong fix either: it returned no patch for any bug.

- In 22 bugs it tried every edit on its list. In 7 it stopped earlier, 6 of them out of time on a shared
  machine, so a faster one might change those.
- In 5 bugs some edit made the failing tests pass but broke others, and was refused.
- The likely reason, looked at after the edit list was fixed: these are not one-edit bugs. Of the 29 real fixes only 3
  add fewer than 4 lines, and most add 10 or more, often a missing check or branch. Studies count common *small*
  fixes; the commits in this bench are larger.

So it adds nothing to the target by itself. A longer list of single edits is not worth writing; its test
runner and localiser may still be of use to the solver.

It stays in `bench/` and out of the agent's package, since it solved nothing.

## 4. Training, only if it is needed

**Start only if** the untrained model, in the solver, with the network cut, solves fewer than 20 of 29.

1. Run the dev split twice. A score near 20 moves by two or three bugs between runs by luck alone, so if
   the two average 18 to 22, run it a third time and use the average.
2. Average 20 or more: **no training.** Check it once on the held-out bugs, then use it.
3. Below 20: read why the misses missed. Training teaches choosing and writing the fix. If most misses
   are time-outs, lost connections or harness faults, repair those and score again: **no training yet.**
4. Otherwise ask the owner for the pilot. The full run needs its own yes, after the pilot.

**Recipe.** A LoRA adapter on the same Qwen4-35B-A3B, trained in Ouroboros's own solver.

1. *Bugs.* About 5,000 from 50 or more permissively licensed Python projects with fast tests, made the
   SWE-smith way (https://github.com/SWE-bench/SWE-smith, MIT: 50,000 instances from 128 repositories),
   but at least half from having a model attempt a feature and break something. BugPilot
   (https://arxiv.org/abs/2510.19898) reports those teach more than bugs put in on purpose. Keep a bug only
   if its tests fail before the fix and pass after it, and the untrained model solves it sometimes,
   not always and not never.
2. *Worked examples.* The untrained model attempts each bug several times in the solver, on the rented
   cards. Keep the shortest attempts whose fix passes. Aim for 8,000. No outside model writes any,
   so no provider's terms apply to the result.
3. *Train* on those. Only if this gains and then stalls: reinforcement learning on the same bugs, scored by
   the tests, as in [1] (150 steps on two B200 cards).
4. Compress the result as in section 1 and score *that*, on the Mac.

**Contamination rules.**

- Never in the training data: the 43 bench bugs (29 dev, 14 held-out), any Ouroboros commit after the
  parent of the earliest of them, and any project used for the final test, whole, with its forks.
- Ouroboros's own code may be used from before that point, with new bugs, but not in a function that a bench
  fix touches. A script makes that list and prints only counts, so nobody reads a held-out fix.
- Remove near-copies: drop any training example sharing a 50-token run with a bench patch or test.
- Freeze and hash the data before the first score. Tune on fresh validation bugs, not on the dev bugs.
- Ouroboros is public, so the untrained model may already have seen some fixes. The final test therefore
  includes at least 60 bugs fixed in other projects after the model's release (4 December 2026).
- The agent's own record (about 3,500 one-line notes) is used only to choose kinds of bugs, not as text.

**Cost.**

| Step | Cards | Cost at $2.20 to $5.30 a card-hour |
|---|---|---|
| Pilot: 500 bugs, 1,000 examples, one training run | 2 for 24 h | $105 to $255 |
| Full: examples for 5,000 bugs | 2 for 5 days | $530 to $1,270 |
| Full: training, three runs | 2 for 2 days | $210 to $510 |
| **Both** | | **$850 to $2,040** |
| Reinforcement learning, if added | 2 for 3 to 5 days | $320 to $1,270 more |

The card-days are an estimate, not a quote. Two published figures say it is the right size: Ai2's SERA reports
$2,000 and 40 card-days for a general 32B agent, and $1,300 to specialise one to a codebase
(https://arxiv.org/abs/2601.20789). Card prices are December 2026 search summaries for H100 and
H200 (Vast.ai about $2.20 median, RunPod $4.39 and $5.29, Lambda $4.89). arxiv.org was refused here, so
the SERA and BugPilot figures were read as search summaries.

**Go or stop.**

- *After the pilot:* go on only if, on 100 fresh validation bugs, it solves at least 8 more than the
  untrained model does. Otherwise stop, having spent about $250 at most.
- *After the full run:* use it only if, compressed and in the same solver, it solves 20 or more of 29 dev
  bugs, more than the untrained model on the held-out 14 and the 60 outside bugs together, and merges
  no more wrong fixes. Score held-out once.

What to expect: published gains go both ways. Adapters trained this way took Qwen3.8-27B from 39.2% to 64.7%
on the hardest 51 of SWE-bench Pro, but with thinking off; its authors say the model partly learned to think
aloud [2]. For Qwen4-35B-A3B with thinking on, which is what runs here, accuracy stayed the same (69.3% both)
and it wrote 19 to 33% less [1]. So training may well make it faster rather than better.
