# prc explain

`prc explain` turns a pull request and an agent-authored board into three local artifacts from one storyboard: a narrated video, a clickable page, and a gated infographic.

Code rows come from the captured diff. Your coding agent writes the explanation.

This is the v0.1.0 release candidate. It runs locally from Git and generates a narrated video, clickable page, and gated infographic on pull requests. See [product and repository status](docs/mvp/STATUS.md) for verified behavior and remaining release gates.

## Install

Install the CLI from GitHub with `uv`:

```sh
uv tool install git+https://github.com/komaksym/prc
```

Or run it directly without a global install:

```sh
uvx --from git+https://github.com/komaksym/prc prc --help
```

Do not install `prc` from PyPI. The `prc` name on PyPI belongs to another package until a final PyPI package name is published.

The base package supports Python 3.12 and later, and requires `git` on `PATH`.
Public GitHub PRs need no token. For private repositories or higher rate limits, set `GITHUB_TOKEN` in your environment.

## Quickstart

### Fast path without Kokoro (Python 3.12+)

Use `--voice none` to run on Python 3.12 or later without PyTorch, spaCy, or Kokoro weights.

1. Check which local tools are available:

```sh
prc doctor
```

2. Capture PR evidence (`map.json`) in silent mode with no video or voice dependencies:

```sh
prc explain --source https://github.com/komaksym/linkedin-mdp/pull/12 --voice none --out artifacts/explain
```

3. Install the coding-agent skill so your agent can author `board.json` and the infographic candidate:

```sh
prc skill install claude
prc skill install codex
```

4. Render the checked board and gated infographic in silent mode:

```sh
prc explain --source https://github.com/komaksym/linkedin-mdp/pull/12 \
  --board board.json --infographic candidate.png --voice none --out artifacts/explain
```

5. Or render the recorded System View flight test from a local checkout (see [swarm-deploy#116 flight test](docs/flight-tests/system-view-swarm-deploy-116/README.md)):

```sh
uv run --locked prc board check docs/flight-tests/system-view-swarm-deploy-116/board.json \
  --map tests/data/trustworthiness/swarm-116/map.json
uv run --locked prc explain --source 'github:swarm-deploy/swarm-deploy#116' \
  --map tests/data/trustworthiness/swarm-116/map.json \
  --board docs/flight-tests/system-view-swarm-deploy-116/board.json \
  --infographic docs/flight-tests/system-view-swarm-deploy-116/infographic/infographic.png \
  --voice none --out artifacts/system-view-swarm-deploy-116
```

Video and page rendering require the `video` extra, Chromium, `ffmpeg`, and `ffprobe`. Full board builds also require `tesseract` for the infographic gate.

### Optional Kokoro voice setup (Python 3.12 only)

Kokoro narration requires Python 3.12 (`<3.13`), PyTorch, spaCy, the `en_core_web_sm` model, and the eSpeak phonemizer runtime. First synthesis downloads `hexgrad/Kokoro-82M` from Hugging Face.

From a local checkout, install the video, voice, and voice-model dependencies with Python 3.12:

```sh
uv sync --python 3.12 --extra video --extra voice --group voice-model
uv run playwright install chromium
uv run prc doctor
```

From a built wheel, install the `voice` extra on Python 3.12 and run `python -m spacy download en_core_web_sm` in the same environment.
See [Voice choices and downloads](#voice-choices-and-downloads) for fallback order and eSpeak environment variables.

## Install from this checkout

```sh
uv sync
```

The base dependencies include NumPy, Pygments, tree-sitter, and its Python, JavaScript, and TypeScript grammars.
See [pyproject.toml](pyproject.toml) for versions and extras.

Video rendering needs Playwright, Chromium, `ffmpeg`, and `ffprobe` on `PATH`.
Card rendering also needs Playwright and Chromium.
The following commands install the video extra and Chromium, then report available tools.

```sh
uv sync --extra video
uv run playwright install chromium
uv run prc doctor
```

Install `ffmpeg` and `ffprobe` with your system package manager if `doctor` reports them missing.
Install `tesseract` before running `explain` with a board. The infographic gate requires it for a successful build.
`doctor` prints its version or reports it unavailable.
Missing voice backends do not prevent a silent render with `--voice none`.

## Render the offline example

This example uses a hand-authored test board, a local fixture, and a checked-in infographic candidate.

```sh
uv run prc board check tests/data/boards/shop.json --source fixture:shop
uv run prc explain --source fixture:shop --board tests/data/boards/shop.json \
  --infographic tests/data/infographic/shop-brief.png --voice none --out "$PWD/artifacts/explain"
```

The CLI prints the output folder and file paths as JSON.
The silent video still needs Chromium and ffmpeg.
Fixture output demonstrates the renderer. It is not evidence about a live PR.

## Three artifacts from one storyboard

With a valid board, a gated infographic, and the rendering dependencies available, `explain` writes three artifacts made from the same storyboard.

| Artifact | File | Purpose |
|---|---|---|
| Explainer video | `video.mp4` | Watch the board with narration or silent captions. |
| Clickable page | `page.html` | The video as clickable scenes: Play narrates the current scene, code lines open their hunk with an Open on GitHub link, and the infographic opens in one click. |
| Gated infographic | `infographic.png` | High-level diagram of what changed and why. |

The folder also contains `map.json`, the checked `board.json`, and `run.json`.
`run.json` records the map source, board check, voice backend, media estimates, video duration, and layout warnings.
These values do not measure each pipeline step's wall time.
Output folders include the PR identity and the first 12 characters of the captured head SHA.
Each successful rerun replaces the complete generated folder. A boardless rerun removes earlier video and page files.
Handled rendering failures leave the prior successful folder intact. Treat that folder as generated output, not a place for manual files.
Publication uses a short lock and staged directory replacement with rollback. A process kill during replacement can leave a recovery backup and lock.
Inspect those paths before restoring a backup or removing a lock. Publication does not guarantee uninterrupted reads during replacement.
`page.html` plays the narration from `video.mp4` and opens `infographic.png`. Keep the three files in one folder.

prc writes local files. It does not post comments, upload videos, or publish a repository.

## A drawn infographic for board runs

Successful board runs now require a passing `--infographic` candidate.
Callers that previously treated a board run without a candidate as success must update their commands.

Every `explain` run writes `infographic/brief.json`. It holds the only lines a drawing may show.
These are the headline, node lines, a legend, computed facts, the look-first rows, the risky rows, the test verdict and the disclosure "Infographic drawn by AI. Words from prc."
Node lines come from code evidence. PRC selects up to three exact added or removed calls from production code.
It can add one node counting distinct test callers with added exact calls to a displayed symbol.
Static calls do not prove test coverage.
When no such calls are available, PRC can show Go call-to-typed-error mappings.
These require the full file at the pinned head revision, with every captured head diff row matching that source.
The mapping recognizes supported call/error-return patterns in production Go files. It does not build a Go call graph.
PRC also extracts changed Python function docstring summaries from the complete pinned base and head files as `Before docs:` and `After docs:`.
These are source documentation excerpts, not behavior inferred from board scenes.

`relations` lists the node pairs the drawing must join with arrows.
A brief with relations starts with three fact chips. A brief without relations starts with six.
The word budget can reduce the chips and review rows.
The geometric gate proves connecting ink only. It does not prove arrow direction, arrowheads, or correct relation endpoints.
Review those details, dashed removed calls, and extra connectors in the image.
Icons are allowed beside text or elsewhere on the canvas if they contain no letters or digits.
Keep them away from numerical fact lines and all other lines that contain numbers.
Your agent draws candidate images from those lines with its own image tool. The bundled skill uses baoyu-infographic.
Pass the candidates to `explain` with a repeatable `--infographic` flag, in the order drawn.

```sh
uv run prc explain --source https://github.com/<owner>/<repo>/pull/<N> --board board.json --infographic cand1.png --infographic cand2.png
```

prc reads an unchanged copy of each candidate with tesseract in four modes. All four must succeed.
The word checks require coverage of every brief line and no unexcused foreign word at confidence 70 or more.
A word can count as a misreading when most other readings see an allowed word at the same place.
Short, inconsistent OCR tokens can also count as icon misreadings, subject to the gate's shape and agreement rules.
OCR matching has no generic edit-distance tolerance. Prose permits only the explicit I/l glyph confusion after case normalization.
Non-code tokens that mix letters and digits permit the explicit I/l/1 and O/0 glyph confusions.
Code tokens and pure numbers match exactly after punctuation and case normalization.
Split or joined OCR words must still cover the ordered brief text.
Extra text below the confidence floor can escape detection. Icons that resemble letters can cause false rejection.
When the brief has relations, the candidate must also have connecting ink for every pair of located node labels.
A candidate that passes the word checks but lacks a connection returns `flat`.
A brief with no relations can pass on its word checks alone.
PRC decodes candidate pixels with ffmpeg for the geometric check.
The first passing drawing becomes `infographic.png`.
The comment and the page then link to that image first. Every board build fails without a gated infographic.
`infographic/check.json` lists each candidate's verdict, missing lines, foreign words, successful or failed reading modes, and for each relation whether it is drawn.
It records the hash of the exact checked PNG bytes. `run.json` records the attempts.
If no candidate passes on a board run, the command exits 2 and writes local evidence for review.
If output already exists for that head, PRC preserves it and writes the failed attempt to a separate folder.
Use `infographic/brief.json` to draw a candidate and `infographic/check.json` to diagnose rejected candidates.
Rerun with `--infographic <candidate.png>` to complete the build.

To check that the narration says every code name clearly, run `prc listen` on an explain output folder.

```sh
uv run prc listen artifacts/explain/<run>
```

It transcribes the video's voice with Parakeet through Muesli's `muesli-cli` when Muesli is installed, or with Whisper base when `openai-whisper` is.
First it checks the recognizer on planted controls: clear and garbled readings of the same code names, in the run's own voice.
It exits 1 when a code name is heard fewer times than it is said, a match remains inconclusive, or the controls fail.
`listening.json` records the recognizer, its model and version, the transcript and every code name's verdict.
If too many transcript spans overlap to resolve a match within the search limit, the report lists that name under `inconclusive`.
It also records the planted-control verdict. A recognizer pass does not decide human pacing or tone.
Review the narration by ear and inspect the selected image before you post it.

## Your agent writes the board

`explain` does not call an LLM or write the story for you.
Your coding agent reads the map and diff, selects evidence, and writes `board.json`.
The packaged [prc-explain skill](src/prc/skill/SKILL.md) describes that workflow.

Install the instructions for your agent with one of these commands.
The installer asks before writing to its default destination.

```sh
uv run prc skill install claude
uv run prc skill install codex
```

Claude's default destination is `~/.claude/skills/prc-explain/SKILL.md`.
Codex's default destination is an added section in the current directory's `AGENTS.md`.
`--dest` selects a different destination folder.
The agent has its own model and authentication requirements. prc itself needs no model API key.

For a real PR, first acquire the map without a board.

```sh
uv run prc explain --source https://github.com/komaksym/linkedin-mdp/pull/12 --voice none
uv run prc board guide
```

Use the printed `map` path for the board tools.
In the following commands, `map.json` and `board.json` are your local files.

```sh
uv run prc board show --map map.json
uv run prc board find --map map.json "date_added"
uv run prc board check board.json --map map.json
uv run prc board coverage board.json --map map.json
uv run prc explain --source https://github.com/komaksym/linkedin-mdp/pull/12 --map map.json --board board.json --voice none --out "$PWD/artifacts/explain-brief"
```

When the command exits with `no gated infographic published`, open the brief
named in the message. Draw a candidate using [A drawn infographic](#a-drawn-infographic-required).
Repeat the final command with `--infographic candidate.png` and the intended
output directory.

`--map` uses a stored capture and skips live acquisition. It does not establish that the PR is still current.
Its run manifest reports `map_source: stored` and a null `live_head_sha`. The captured SHA remains in `stored_head_sha`.
For full-file highlighting offline, `--git-dir` can supply a bare repository containing the captured base and head commits.
Without those blobs, the renderer uses the stored diff for highlighting.

## What the checker proves

prc computes symbols, call relationships, diff rows, and statistics from captured code and provider data.
The parser supports Python, JavaScript, TypeScript, and TSX. Static call analysis can miss dynamic calls or use name-only matches.
Card, comment, and map totals share one calculation. Tests touched counts changed test files, not test functions.
Direct test evidence requires an exact live call from a test symbol. Removed calls and name matches do not qualify.
A missing direct test link does not prove that a function has no test coverage.
Symbol and call totals describe parsed symbols and resolved calls. A zero count does not prove no code changed.
Unsupported code, including Go, remains in file counts and diffs. Each summary names missing symbol analysis.
Git supplies text line totals, including large files that PRC cannot parse.
Object methods and callbacks in named JavaScript and TypeScript objects receive qualified names.
Stored maps are reconciled once. Board checks and all outputs use the same file classifications and computed facts.
The card and comment lead with symbols displayed in the diff, then symbols cited in the board.
They show a file-level entry when a quoted change falls outside a parsed symbol.
Files named `e2e_*` and browser test folders count as tests, including diagnostic checks and large test files.
Dependency lockfiles and dependency patches require review under the sensitivity rules.
Dense maps start with folder groups. Group tours and member lists preserve readable labels.
External-call warnings apply to code, including automation scripts, and exclude tests, diagnostics, and documentation.
The card shows up to three risky files and reports additional files with an overflow count.

The agent authors the scene order, narration, titles, labels, notes, and interpretation of behavior.
`board check` checks cited lines, exact substrings, supported symbols and edges, cue references, and explicit numeric assertions.
A failed board check stops the board render.

These checks do not prove that the prose is true.
Titles, subtitles, and notes can contain unchecked claims. A correct citation can still support a wrong interpretation.
Review the narration against the code and inspect the rendered frames.
`board coverage` identifies omitted changed files and symbols. Coverage is not proof that the story explains them correctly.

## Boardless evidence capture

Without `--board`, `explain` writes the internal `map.json`, comment draft, and `run.json` without rendering a video or clickable page.
Use `--voice none` to avoid voice backend selection for this mode.

```sh
uv run prc explain --source fixture:shop --voice none --out artifacts/explain
uv run prc explain --source https://github.com/komaksym/linkedin-mdp/pull/12 --voice none --out artifacts/explain
```

`explain` no longer writes `map.html` or `doc.html`. The walkthrough and interactive map were removed; the clickable `page.html` replaces the walkthrough.

## Voice choices and downloads

`--voice auto` selects an available backend in this order: Kokoro, macOS `say`, then `none`.
Availability does not guarantee that synthesis succeeds.
When auto falls back, it prints the selected backend and the install hint for Kokoro.
Choose `--voice none` explicitly for silent output and estimated timing without Kokoro imports.
`--voice say` uses `/usr/bin/say` on macOS and ffmpeg for audio conversion.

Kokoro needs the optional `voice` extra and Python 3.12 with this package's Python requirement.
Installing that extra brings PyTorch and spaCy. Install the separate `en_core_web_sm` model before using Kokoro.
The availability check requires that model before it selects Kokoro.
First use downloads the Kokoro weights (`hexgrad/Kokoro-82M`) from Hugging Face.
Review those downloads before choosing voice installation.
From a checkout, use `uv sync --extra video --extra voice --group voice-model`.
From the built wheel, install the `voice` extra and run `python -m spacy download en_core_web_sm` in the same environment.
First synthesis can still download Kokoro weights. Installed packages do not prove the weight cache is complete.
Kokoro also needs the eSpeak phonemizer runtime. The backend currently defaults to Homebrew paths on macOS.
Set `ESPEAK_DATA_PATH` and `PHONEMIZER_ESPEAK_LIBRARY` for a different installation.

## Evaluation and release gates

The [current scoreboard](eval/runs/2026-10-06-full/scoreboard.md) records checks and video artifacts.
The final saved grades contain 480 answers across C1 through C5.
C1 card scored 20.8%, C2 comment 25.0%, C3 video 46.9%, C4 doc 69.8%, and C5 map 17.7% correct.
There were 44 wrong answers. These results fail the frozen release targets.
The frozen C0 baseline scored 32.3% correct. Its author also read and graded it, so independent validation remains required.

Release remains blocked until the [evaluation requirements](docs/mvp/EVAL.md) pass and the [human session](eval/human/2026-10-07.md) is complete.
The human review must assess correctness and usefulness, including the narration and muted video.
The user must choose a license and repository name, review private content and history, and approve each publishing action.
The [Stage 9 plan](docs/mvp/PLAN.md#stage-9-human-session-readme-launch-drafts) defines those gates.
The [launch thread](docs/launch/TWEET.md) is an unpublished draft.

## Other commands and verification

`brief` computes a text brief. `review`, `status`, and `decide` retain the earlier review and freshness workflow.
The archived study tooling is outside the three-artifact release.
Run `uv run prc --help` and a command's `--help` for its arguments.

The repository verification command is:

```sh
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest && uv build
```

`tests/test_e2e_explain.py` drives the CLI with `fixture:shop` and `--voice none`.
Successful video tests copy their output under `artifacts/e2e/explain/`.
They skip when ffmpeg or Chromium is unavailable. A skipped test does not verify a rendered video.

To verify the release package without unrelated local experiments, run `bash scripts/verify-release.sh`.
It saves check logs, E2E output, a clean wheel install, and CLI media under `artifacts/release/verify/`.
