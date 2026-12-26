---
name: retro
description: Retrospective over Claude Code and Codex sessions (this one, or a batch from the last N days) that proposes small, quote-backed edits to the project and user memory files and to skills the user owns. Type /retro or /retro batch in Claude Code, $retro or $retro batch in Codex.
disable-model-invocation: true
---

<!-- retro:self-session -->

A retro reads past sessions as evidence and proposes a few edits to the memory files, each
backed by verbatim quotes. You judge what the sessions show; `scripts/retro.py` does the
counting, so a proposal reaches the user only after the script has found its quotes in the
raw sessions. Run the script as `python3 '<absolute skill directory>/scripts/retro.py'`.

This skill runs in Claude Code and in Codex. In Codex, read `$retro` wherever this file says
`/retro`. When the sandbox blocks a write, ask for approval for that write.

**Root** means the repository this session works in: `git rev-parse --show-toplevel` from
the session's starting directory, or that directory itself outside git. For batch runs,
pass it as `--root`. For the current session, pass the starting directory to `files`.

## Modes

| Command | Sessions | Gate |
|---|---|---|
| `/retro` | this conversation, up to the moment the skill loaded | `--min-sessions 1` |
| `/retro batch [7d]` | sessions whose own repository is the root; a nested repository's sessions belong to that repository | `--min-sessions 2` |
| `/retro batch [7d] --all-projects` | sessions of every project on this machine, each tied to its own repository | `--min-sessions 2` |

`[7d]` limits a batch to sessions from the last 7 days; the user may give another span.

A batch reads Claude Code and Codex sessions, whichever agent runs it. `--source claude` or
`--source codex` after the command reads only that agent's. The source picks what is read;
lessons are still written for every installed agent.

## Targets

A lesson's `scope` picks where it lands:

- **`user` scope**: every file in `user_write_to`, the global instruction file of each
  installed agent (Claude Code's `CLAUDE.md`, Codex's active `AGENTS.override.md` or `AGENTS.md`). Without Claude Code, or
  when neither agent is found, the lists hold only `AGENTS` files. An `add` goes into each
  one that does not already say it; a `rewrite` or `remove` changes each one that holds the
  line. Set `target` to one of them.
- **`project` scope**: every file in the `write_to` list of the session's own project, from
  `projects` in the `prepare` manifest (or `retro.py files --root <root>`). `add`,
  `rewrite` and `remove` apply across them as for `user` scope, and a missing file is
  created. Write the file the user names when they name one. `local_mode` says which files
  these are, set by `localMode` in `~/.config/retro/config.json`:
  - true (default): each installed agent's own uncommitted file (`CLAUDE.local.md`, and
    `AGENTS.local.md` for Codex). `CLAUDE.md` and `AGENTS.md` are shared, so they are only
    read: a `violated` line there becomes an `add` of sharper wording to `write_to`, and a
    `harmful` one is reported as a note.
  - false: the shared project files in `write_to`. An existing
    `.claude/CLAUDE.md` can be the Claude destination. For Codex an existing
    `AGENTS.override.md` takes precedence over its sibling `AGENTS.md`.
  - A `rewrite` or `remove` may also target an existing rule directly in the
    Claude instruction file for the chosen mode, even when it imports the
    Codex destination and is omitted from `write_to`.
- When creating a Claude instruction file would hide the project's fallback
  instructions, keep the imports planned by the script. A proposal is held if
  creation could hide nested or ancestor instructions that need their own scope.
- Codex loads `AGENTS.local.md` only when told to. When a proposal writes one and Codex's
  global file does not mention it, the review page adds the line that does to that
  proposal's changes.

- **`skill` scope**: a file under the skill's `path`, from `skills` in the manifest (`user`
  and each project), when the skill is `editable`. `path` is the real path, so the edit
  lands in the skill's own files. The script marks a skill editable only when it
  finds proof the user owns it; for any other skill, report the lesson as a note naming
  the skill and its `why`. When a name has `copies`, match each session's `source` to
  the copy's `agents` and use its own `path` and `editable`. Cluster by real path.
  If the copy is ambiguous, hold the finding.

Every other memory file is **context**: rules files, Claude Code's auto memory, and
installed third-party skills and plugins. Read it so a lesson it already states is dropped,
and leave it unchanged.

## Batch steps

1. **Prepare.** Run `retro.py prepare --root <root> --since <span>` (or
   `--all-projects` in place of `--root`), adding `--source <agent>` when the user gave one.
   `<span>` is the user's, else `7d`. It prints a manifest: the `user` memory files, each
   project's memory files under `projects`, and one distilled trace per session (fork,
   resume and compact copies collapse into one), plus counts of what it skipped. Tell the user the session count per project and
   the skips. Zero sessions ends the retro.
2. **Read memory.** Read every file in `user` (`user_write_to` included) and in each
   project's `targets`, `context` and `write_to`. Done when you can say which lines each one holds.
3. **Analyze.** For each manifest session, dispatch one subagent on your cheapest model
   (`model: "haiku"` in Claude Code), whose prompt is
   [`references/analyze.md`](references/analyze.md) with `{TRACE}`, `{SESSION}`, `{MEMORY_FILES}` (that session's `memory_files`), and `{SKILLS}` (its
   `skills_used`) filled in. Start them in batches of at most 8 parallel subagents. Done
   when every session has returned JSON or is listed as failed. Without subagents, grade the
   traces yourself, one at a time, with the same prompt.
4. **Cluster.** Merge findings that describe the same mistake or the same memory line.
   `user` findings merge across all projects; `project` findings merge only within one
   project; `skill` findings merge per skill. Read the `SKILL.md` of every editable skill
   a finding names. Drop any that a target or context file already states; keep a `user` or
   `project` one while a file it would be written to still lacks it. Then draft at
   most 5 proposals:
   - `kind`: `add` for a `gap`, `rewrite` for a `violated` line (sharper wording, same
     place), `remove` for a `harmful` line.
   - `scope`: `user`, `project`, or `skill`.
   - `target`: the file from **Targets**.
   - `project`: the project path, for `project` scope and for a skill under a project's
     `.claude/skills` or `.agents/skills`.
   - `skill`: the skill name, for `skill` scope only.
   - `text`: the exact line or lines, one rule per line, written the way the target file
     already writes.
   - `old`: for `rewrite` and `remove`, the line or lines being replaced, copied exactly
     from the file.
   - `why`: one sentence on what went wrong, from the findings' `mistake`. It heads the card
     the user decides on, so write it for someone who remembers none of those sessions:
     their language, everyday words, "you" and "the agent", no ids or class names.
   - `evidence`: every supporting `{session, quote, class}` from the findings, unedited.
   Rank by how many sessions each cluster spans.
5. **Gate.** Write `{"proposals": [{"id", "kind", "scope", "target", "project", "skill",
   "old", "text", "why", "evidence"}]}` to `<manifest out>/proposals.json` and run
   `retro.py gate <that file> --min-sessions 2`. The script rejects a quote it cannot find,
   evidence for a `project` proposal from another project's session, evidence for a
   `skill` proposal from a session that never used the skill, and any target outside its
   scope's files: the `user_write_to` files, the allowed project instruction files
   above, or an editable skill's folder. A proposal with `"pass": false` is held: list it with the
   script's reason and leave it out of the review. Done when every proposal shown to the
   user has `"pass": true`.
   **Project edits are automatic.** `review` decides by itself every item that stays inside one
   project (`project` proposals, project skills): it takes the
   suggestion, lists the id in `auto`, and leaves it off the page. The page asks only about
   user-level files (and anything outside the project). With nothing to ask, it opens no page
   and exits at once. `"autoApplyProjectEdits": false` in `~/.config/retro/config.json` puts everything
   on the page again.

6. **Review.** Run `retro.py review <manifest out>/proposals.json --min-sessions 2`. It
   gates the proposals again and opens a page in the user's browser that shows one passing
   proposal left to ask about at a time (what went wrong, each file, its text now and after, the quotes),
   then a last step listing every choice and the held ones. It exits when the user
   submits. Wait for that exit:
   - **Claude Code:** start it with `run_in_background` and end your turn. You are
     re-invoked when it exits.
   - **Codex:** start the review under the current permissions and wait for it to exit.
     If the loopback bind fails, use the chat review below.

   While it waits, tell the user the address (the `review:` line in its output) and how
   many proposals are up. The findings stay on the page. Submitting is the user's act
   alone: never open that address or send to it yourself.

   The exit only means the page is done; the user's answer is in the command's output. If
   they answer in chat while the page is still open, stop the command and use that answer.

   When the page cannot be used (no browser, a remote machine, the port refused, or the
   wait timed out), rerun the same review command with `--plan`. It prints `items`,
   `held` and `auto` without opening a page or accepting anything. Show the planned
   files, diff and one or two quotes for each item outside `auto`, and ask for the ids
   to accept. Every other id outside `auto` is rejected. Run `--plan` again before
   applying. Use only changes whose resolved file, old text and new text were in the
   original plan, and hold any auto item that now needs approval. Keep the planned
   imports and global pointers together with their proposal.
7. **Apply.** For page review, the output of a `review` that exited 0 (also `proposals.decisions.json`) is
   the answer: the user's Submit on the page, plus the `auto` ids. It holds `changes` for the
   accepted ids only, planned from the files as they were at Submit, and `held` with each reason,
   including accepted ones the files already covered by then. Make exactly those edits,
   without asking again in chat. Read each file just before you edit it, since another
   retro may have written since: leave out an `add` the file already says, and report a
   `rewrite` or `remove` whose `old` is gone. The plan names the resolved file.
   If that path now resolves somewhere else, hold the change for a new review.
   In each `file`, replace `old` with `new`. An
   empty `old` adds `new` where the file keeps such rules, creating the file when missing.
   They are the routing decision: write them directly, with no other memory skill in
   between. Before writing a file in a project's `not_ignored`, add its name to the file
   that `git rev-parse --git-path info/exclude` names there; `.gitignore` is committed, so
   leave it. Report what was written where and what was held, and show the diff of every
   `auto` change, since the user has not seen it.

   Every card also offers "Talk it over in chat first". The ids picked that way are in
   `discuss`: nothing was written for them. After reporting, take them one at a time in
   chat. When `notes` holds one for the id, it is the user's own words typed on the page:
   answer that question or follow that instruction first, as if they had said it in chat.
   Otherwise say what the sessions show and your honest read of whether it will recur or
   was a one-off, then ask whether to write it, reword it, or drop it. Write only what the
   note or the chat clearly asks for.

## Current-session steps

The batch steps with four changes:

- **Prepare** becomes `retro.py files --root '<session starting directory>'`.
  The script resolves the repository root. In Codex read `codex_context` for the
  instructions that apply down to the starting directory. Use the project routing
  rules above, `user_write_to` for user targets and `skills` for the skill inventory.
- **Analyze**: grade this conversation yourself against
  [`references/analyze.md`](references/analyze.md), quoting only what was said before
  `/retro` was typed, with `current` as the session id.
- **Gate** runs with `--min-sessions 1`, with `proposals.json` in a new temporary
  directory. Run the script from this session's shell with its original
  `CODEX_THREAD_ID` or `CLAUDE_CODE_SESSION_ID`. If the transcript cannot be
  verified, report that and stop. Never substitute a different thread.
- **Review** takes `--min-sessions 1` too, which marks every proposal "single session",
  since one session cannot show that a lesson recurs.

## Limits

- At most 5 proposals per run: a retro is a small step, and the next retro sees the result.
- When a target is over 20 KB, prefer `rewrite` and `remove` to `add`.
- Rejections are not remembered: a rejected lesson may be proposed again by a later retro.
