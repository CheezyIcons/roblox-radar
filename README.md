# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/cheezyicons/roblox-radar/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/cheezyicons/roblox-radar/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Offline forecaster (`main.py`, Python 3 stdlib only) for the make.fun bounty **Undervisited Radar: Rank the Next Roblox Breakout**.

Reads a single JSON snapshot of Roblox games and outputs a ranked shortlist of up to 10 eligible game IDs (`visits < 25,000`) most likely to reach at least `100,000` total visits within the next 30 days.

## Approach

- **Platform regime & drift**: Estimates market-wide daily log-drift from established games (`visits >= 25,000`, shrunk toward 0 on small snapshots) and clean-grower slope distribution to infer week regime (`zero`, `quiet`, `normal`, `viral`).
- **Spike filtering**: Detects single-day spikes (large 1-day jump vs prior day and pre-spike median that either lands on the final day or decays afterward) and projects them from their pre-spike baseline plus a fast-decaying tail instead of extrapolating the spike.
- **Staying power & Bayesian trend projection**: Uses OLS log-linear slope with Gaussian-Gaussian Bayesian shrinkage (accounting for sample length and noise), dampens recent fading reversals, and scales 30-day growth persistence with staying power (`favorites / visits` and `avg_session_min`). Young launches (`age <= 4`) penalize fading high-volume launches.
- **Expected-score list length (`K in 0..10`)**: Converts each game's projected 30-day gain vs `100,000 - visits` into a calibrated breakout probability and picks the cutoff `K` maximizing expected competition DCG score—returning `[]` when no breakout is plausible.

## How to Run

### 1. make.fun `program/v1` File Interface (Grader Mode)

Reads all `*.in` files from `$MAKEFUN_INPUT_DIR` (default `/input`) and writes corresponding `<id>.out` files to `$MAKEFUN_OUTPUT_DIR` (default `/output`):

```bash
MAKEFUN_INPUT_DIR=/path/to/input MAKEFUN_OUTPUT_DIR=/path/to/output python3 main.py
```

### 2. Stdin-to-Stdout Mode

Reads one JSON snapshot from `stdin` and writes `{"ranked":[...]}` to `stdout`:

```bash
python3 main.py < tests/sustained_vs_spike.json
```

### 3. Direct File CLI Mode

```bash
python3 main.py tests/sustained_vs_spike.json [output.json]
```

### 4. Run Test Suite

```bash
MAKEFUN_KIT_DIR=/path/to/kit python3 test_radar.py
```

## Test Results

All **20/20** tests pass (both `stdin -> stdout` and `program/v1` file mode produce byte-identical deterministic output).

### Synthetic Behavioral Tests (`tests/`)

| Test | Check | Result | Output |
|---|---|---|---|
| `sustained_vs_spike` | Sustained grower ranks #1 above single-day spikes | PASS | `["g101"]` |
| `flat_games` | Grower ranks #1; flat games omitted | PASS | `["g201"]` |
| `cutoff_25000` | Excludes `25000+`; allows `24999` (`g304`) #1 | PASS | `["g304"]` |
| `no_breakout` | No plausible breakout returns empty list | PASS | `[]` |
| `near_cutoff_grower` | Strong sustained grower near cutoff (`24500`) #1 | PASS | `["g501"]` |
| `cap_10_picks` | Capped at 10 unique eligible IDs | PASS | `["g601".."g610"]` |
| `duplicate_id` | Ineligible first copy of a duplicate id does not shadow the eligible later copy | PASS | `["g701"]` |

### Kit Public Examples (`ex1`, `p01`–`p12`)

| Case | Checker Score | Result |
|---|---:|---|
| `ex1` | `1.0000` | PASS |
| `p01` | `0.4693` | PASS |
| `p02` | `0.4693` | PASS |
| `p03` | `0.7654` | PASS |
| `p04` | `0.5531` | PASS |
| `p05` | `0.6367` | PASS |
| `p06` | `0.6646` | PASS |
| `p07` | `0.7255` | PASS |
| `p08` | `0.9364` | PASS |
| `p09` | `0.8263` | PASS |
| `p10` | `1.0000` | PASS |
| `p11` | `1.0000` | PASS |
| `p12` | `1.0000` | PASS |

Mean score across `p01`–`p12`: **0.7588**.
