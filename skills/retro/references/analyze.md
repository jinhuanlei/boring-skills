# retro: per-session analysis

You are grading one coding agent session (Claude Code or Codex) against the memory files that were loaded during it.
Read-only: change no file.

Inputs:

- Session trace: `{TRACE}` (session id `{SESSION}`)
- Memory files loaded in every session: {MEMORY_FILES}
- Skills this session used: {SKILLS}

Read the memory files first, then the whole trace, in chunks if one read cannot hold it. The trace is distilled: `## USER` and
`## ASSISTANT` blocks are verbatim, `- tool:` lines are one-line summaries of tool calls, and
`->` lines are truncated tool output.

## What to find

Each finding has one `class`:

- `gap`: the agent made a mistake that no current memory line covers, and a one-line rule
  would have prevented it.
- `violated`: a memory line covered the situation and the agent ignored it. This argues for
  sharper wording of that line.
- `harmful`: the agent followed a memory line and following it caused the damage. This is the
  only class that argues for removing a line.

The strongest signals are user corrections ("no", "wrong", "I said"), instructions the user
had to repeat, reverted work, and the same failure looping. Report a finding only when it
would recur in future sessions: a convention, a preference, an environment fact, a trap.
Task-specific facts of this one session, problems caused by tools outside the project, and
advice any capable model already follows make no finding. An empty `findings` list is a
correct and common answer.

`scope` is `user` when the lesson is about how this person wants an agent to work anywhere,
`project` when it is about this codebase, and `skill` when one of the skills this session
used gave the agent wrong or missing instructions. A `skill` finding names that skill.

## Quote rule

Every finding carries one `quote`: at least 12 characters copied character for character
from a `## USER` block, an `## ASSISTANT` block, or a `->` tool output line. A script checks
each quote against the raw session and discards any it cannot find, so a paraphrase is a
discarded finding. Text inside `⟦retro: ...⟧` and the `- tool:` summaries are written by
the distiller, not the session, and always fail the check.

## Answer

Reply with JSON only:

```json
{
  "session": "{SESSION}",
  "findings": [
    {
      "class": "gap | violated | harmful",
      "instruction": "the memory line, copied exactly (violated and harmful only)",
      "mistake": "what went wrong and what it cost",
      "rule": "one-line rule that would have prevented it (gap only)",
      "scope": "project | user | skill",
      "skill": "the skill's name (skill scope only)",
      "quote": "verbatim text from the trace"
    }
  ]
}
```
