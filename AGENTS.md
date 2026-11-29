# prc agent routing

Before spawning a pstack subagent for this repository, use the model and effort
in the matching row. Review the dispatch arguments against that row before sending.
If your Codex installation has a local `pstack-models.md` override sheet, compare
the matching rows when you update this table.

<!-- pstack-models:start -->

## pstack model configuration (rows this repo depends on)

why investigators: opencode-go/deepseek-v4.1-flash @max
why synthesizer: opencode-go/muse-spark-1.3-contributor @xhigh

<!-- pstack-models:end -->

## Rule table

| Rule | Enforcement | Limit |
| --- | --- | --- |
| Close every dispatch: call `wait_agent` on a long timeout and integrate each result before ending the turn | `tests/test_dispatch_collection.py` fails when this row is absent | No repo check observes turn-end behavior; the test guards the rule's presence, not compliance |
| Use the model and effort in the matching investigator or synthesizer row | Manual dispatch review | Policy only |
| Before any handoff of the paired session hub to the operator, run the button-level end-to-end pass and cite its checks.json and screenshots | `tests/test_verify_paired_hub.py` fails when `.agents/skills/verify/features/paired.md` does not require `scripts/verify_paired_hub.py`; `tests/test_dispatch_collection.py` fails when this row is absent | Fixture API checks alone do not prove the hub buttons work; covers the paired session hub first |
| Before any operator-facing handoff of the hub URL, run the supervised handoff script against the exact handed-off server and cite its artifacts/handoff record (scripts/handoff_study_hub.py, pidfile, screenshot) | `tests/test_verify_paired_hub.py` fails when the recipe or drive section does not require `scripts/handoff_study_hub.py`; `tests/test_dispatch_collection.py` fails when this row is absent | Fixture link pass alone does not prove the handed-off server is live; covers the supervised handoff first |
