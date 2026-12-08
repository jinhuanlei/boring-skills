# retro

A retrospective over your Claude Code sessions. It reads what actually happened (corrections you made, rules the agent ignored, mistakes no rule covers) and proposes a few small edits to your memory files. Every proposed edit carries verbatim quotes from real sessions, and a script checks those quotes against the raw transcripts before you see anything. Nothing is written until you accept it.

Inspired by [backpass](https://github.com/kunchenguid/backpass), reduced to the core loop: Claude Code only, no API keys, no extra CLI, and skills are never edited.

---

## Install

```sh
npx skills add jinhuanlei/boring-skills -g -s retro
```

Requires Python 3 (stdlib only) and `git`. A new skill is picked up by the next Claude Code session.

---

## Commands

| Command | Reads | Writes (after you accept) |
|---|---|---|
| `/retro` | This conversation, up to where you typed `/retro` | The current project's memory file, `~/.claude/CLAUDE.md` |
| `/retro batch [30d]` | Sessions of the current repository in the window | Same as above |
| `/retro batch [30d] --all-projects` | Every project's sessions in the window | `~/.claude/CLAUDE.md`, and each project's own memory file |

Use `/retro` at the end of a session that went badly. Use `/retro batch` every few weeks, once sessions have piled up: a batch only proposes lessons seen in at least two separate sessions, so it needs history to work with.

### Which sessions count as "this project"

A session belongs to the git repository its working directory is in. Running `/retro batch` inside `~/code/app` reads sessions from `~/code/app` and its subfolders, but not from `~/code/app/packages/api` if that is a separate repository: those sessions belong to `api`. A folder outside git is its own project and never absorbs the folders under it.

Running from a parent folder that holds many repositories (such as `~/code`)? Use `--all-projects` instead, so each lesson goes back to the repository it came from.

### Where each lesson is written

Each finding is either about **you** (how you want any agent to work) or about **the project** (this codebase's conventions, commands, traps).

- **You** go to `~/.claude/CLAUDE.md`.
- **Project** goes to the project's `CLAUDE.local.md` when it exists, since that is your own uncommitted file. Otherwise it goes to `CLAUDE.md`, or to `AGENTS.md` when `CLAUDE.md` is only an `@AGENTS.md` pointer. If the project has none of these, the proposal creates `CLAUDE.md` and says so. Name a different file during review to override.
- A root that is not a git repository (such as a folder of repos) is its own project, but Claude Code also loads a parent folder's `CLAUDE.md` in every repo below it. Project lessons written there reach all nested repos, so treat that file as close to user scope.

Everything else that loads into a session is read as **context** and never edited: `~/.claude/rules/*.md`, the project's `.claude/rules/*.md`, Claude Code's auto memory (`MEMORY.md`), and all skills and plugins. A lesson already stated there is dropped. A lesson that belongs in a skill is reported as a note naming the skill.

---

## How it works

```
sessions on disk (~/.claude/projects/*.jsonl)
    │
    ▼  retro.py prepare        find sessions, group by repository, collapse fork/resume/compact
    │                          copies, distill each to user + assistant text (no model)
    ▼  Haiku subagent × N      one per session: what helped, what was ignored, what was missing,
    │                          each finding with one verbatim quote
    ▼  main agent              merge findings across sessions, draft at most 5 edits
    │
    ▼  retro.py gate           find every quote in the raw session, count distinct sessions,
    │                          reject evidence from another project
    ▼  you                     reply with the ids to accept
    │
    ▼  memory files edited
```

The model judges; the script counts. The gate refuses an edit when:

- a quote is not in the session it cites (a paraphrase counts as made up);
- fewer than two separate sessions back it in a batch (a fork or resume of a session is the same session);
- it removes a rule without two sessions showing that following the rule caused harm (a rule the agent *ignored* needs sharper wording, not deletion);
- the evidence for a project lesson comes from another project.

Held edits are listed with the reason, so you can see what nearly made it. They may pass in a later run.

---

## Example

```
p1 · rewrite · ~/.claude/CLAUDE.md · 4 sessions
- - **Cite and verify**: Back each factual claim with a source ...
+ - **Cite and verify**: Back each factual claim with a source ... A claim about a whole set
+   (none, only, all, a count) needs the whole set checked; otherwise say exactly what was checked. ...
  9946ce81 (11-27): "我之前说里面只有一条规则，这是错的，我当时只看了当前目录。"
  534e81e8 (12-08): "外部 npm 包、MCP server、hook 都没有"

held: h1 · 1 session · needs 2 session(s) with verified quotes, has 1
```

Reply `p1 p3` to accept those two; anything not named is rejected.

---

## Cost

One Haiku subagent per session, roughly 65k to 120k tokens each (most of it the trace). A 20-session batch took a few minutes. `/retro` on the current session uses no subagents.

---

## Limits

- Claude Code sessions only.
- At most 5 edits per run, on purpose: small steps, and the next retro sees the result.
- Rejected edits are not remembered, so a later run may propose one again.
- When a session was forked into branches, only the branch with the most turns is read.

---

## Files

| Path | Purpose |
|---|---|
| `skills/retro/SKILL.md` | The steps the agent follows |
| `skills/retro/references/analyze.md` | Prompt for each per-session subagent |
| `skills/retro/scripts/retro.py` | `prepare`, `gate`, `files` |
| `skills/retro/scripts/test_retro.py` | Self-check: `python3 test_retro.py` |
