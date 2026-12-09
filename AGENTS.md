# prc agent routing

Before spawning a pstack subagent, read the model rows below. Authority lives in
the live override sheet at `/Users/koval/.codex/pstack-models.md`. The rows below
mirror only the sheet rows this repo depends on. Keep every row identical to the
sheet. `check_repo` fails when the mirror drifts. Never substitute the workhorse
model into an investigator role.

<!-- pstack-models:start -->

## pstack model configuration (rows this repo depends on)

why investigators: opencode-go/deepseek-v4.1-flash @max
why synthesizer: opencode-go/muse-spark-1.3-contributor @xhigh

<!-- pstack-models:end -->

## Rule table

| Rule | Enforcement | Limit |
| --- | --- | --- |
| Close every dispatch: call `wait_agent` on a long timeout and integrate each result before ending the turn | `tests/test_dispatch_collection.py` fails when this row is absent | No repo check observes turn-end behavior; the test guards the rule's presence, not compliance |
| why investigators run on the configured flash investigator, never the workhorse model | `check_dispatch` in `src/prc/pstack_models.py` checks dispatches against the live sheet, and `check_repo` fails when the mirror drifts from the sheet naming both files; `tests/test_pstack_models.py` replays the 2026-10-11 omitted-model dispatch, the `gpt-6.1-sol` dispatch, and the stale `@max` mirror against the `@xhigh` sheet as failing fixtures | The guard reads policy text; it cannot intercept a direct host tool call, so call `check_dispatch` with the request before every dispatch. `muse-spark` on this runtime supports low, medium, high, xhigh only; the sheet pins `why synthesizer @xhigh`, so `@xhigh` passes and a stale `@max` mirror fails loudly naming both files instead of enforcing the wrong row. |
| Each transition shows one scene at a time. An added code row opens to its full height before its text shows. | `tests/test_transitions.py` checks scene timing and added rows. `tests/test_dispatch_collection.py` checks this row. | Video handoffs use the transition review in hook case 8. |
| Never hand off a silent (`--voice none`) or unverified explainer video as a narrated demo: run `scripts/verify_video_audio.py` on the exact `video.mp4` and pass an independent verifier before human-facing handoff. | `scripts/verify_video_audio.py` fails on missing audio streams and silent AAC tracks (`max_volume <= -50.0 dB`). `tests/test_verify_video_audio.py` replays the 2026-12-09 silent-AAC `--voice none` failure and checks this row plus `.agents/skills/verify/features/explain.md`. | Loudness confirms audible signal, not narration quality; independent verifier sign-off before human handoff is guarded by rule presence, not a host hook. |
