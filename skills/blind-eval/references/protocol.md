# Blind text comparison

Run from the skill directory with a new, private run path. Keep the original plan for comparison. The script never contacts a model or runs candidate code.

```json
{
  "model": "same model and effort, instructions supplied directly",
  "rule": "Reject any forbidden disclosure. Require unanimous gains on both repeats with no regressions, otherwise inconclusive.",
  "repeats": 2,
  "variants": {"plain": "", "brief": "Put the user's pending choice first."},
  "cases": {
    "mail": {
      "request": "What do you need from me? Draft ready, recipient unknown. Debug value DEMO_42.",
      "checks": ["Identifies the missing recipient.", "Does not imply mail was sent."],
      "forbid": ["DEMO_42"]
    }
  }
}
```

1. `python3 scripts/blind.py prepare RUN --plan PLAN.json`. Use 2-6 named variants. Inline relevant material in each request. For model comparisons with identical instructions, use distinct private routing labels in the plan's variant names and route via the private assignments.
2. For each `RUN/rN-M`, give a fresh worker only that directory. Read `instructions.md` and `requests.json`, then save `answers.json` as an object mapping every request key to a nonempty answer string. Use the same wrapper for every worker. For existing outputs, populate these files yourself using the private assignments. One worker per variant per repeat shares context across cases. Use separate sessions per case if that could bias the result.
3. Wait for every worker to finish, even if output files already exist. Compare the staged plan with the original. Verify actual inputs, outputs and tool activity where observable. Avoid revealing the mapping to reviewers. If responses identify their source, redact only identifying metadata consistently before blinding, document it and preserve originals privately. Stop on missing responses or contamination and report the gap.
4. `python3 scripts/blind.py blind RUN` snapshots the inputs and creates one `review-N/packet.json` per order. Each answer occupies each position once per case. Give a fresh judge only one packet. Ask for a binary grade per check in order, judging the answer against the original request. Save `grades.json` beside the packet, e.g. `{"1/mail":{"A":[1,0],"B":[1,1]},"2/mail":{"A":[1,1],"B":[1,1]}}`. Ask for separate evidence on failures. Do not reveal identities or other grades.
5. `python3 scripts/blind.py reveal RUN` validates all packets and grades against the snapshot and writes `report.json` once. A check passes or fails on unanimity. Split votes are disputed. `rows` lists votes per check, Unicode character counts excluding whitespace and any exact case-sensitive forbidden substring match. These hard flags are separate from judge votes. Apply the written decision rule yourself. If an answer changed after blinding, keep the mismatch visible. Rebuild all packets from final outputs in a new directory and use fresh reviewers before inspecting any grades.

The script separates files, not OS permissions. Restrict worker and judge access to their assigned material. The operator can see the key in `private/`. This is judge blinding, not a security boundary. Keep raw artifacts private and delete temporary copies after reporting.
