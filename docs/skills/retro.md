# retro

A retrospective over your Claude Code and Codex sessions. It reads what actually happened (corrections you made, rules the agent ignored, mistakes no rule covers, tool calls that failed before the agent found what worked) and proposes a few small edits to your memory files. Every proposed edit carries verbatim quotes from real sessions, and a script checks those quotes against the raw transcripts before you see anything. Edits to user-level files are written only after you accept them; edits that stay inside a project are [applied automatically](#automatic-project-edits).

Inspired by [backpass](https://github.com/kunchenguid/backpass), reduced to the core loop: reads Claude Code and Codex sessions, no API keys, no extra CLI, and only skills you own are ever edited.

---

## Install

```sh
npx skills add jinhuanlei/boring-skills -g --copy -a claude-code codex -s retro
```

Requires Python 3 (stdlib only), `git` and a browser. The command above installs copies for both agents. Codex reads it from `~/.agents/skills`. A new skill is picked up by the agent's next session.

---

## Commands

| Command | Reads | Writes |
|---|---|---|
| `/retro` | This conversation, up to where you typed `/retro` | The current project's [instruction files](#where-each-lesson-is-written), your global instruction files |
| `/retro batch [7d]` | This repository's sessions from the last 7 days | Same as above, then a [review of your learnings](#learnings-review) |
| `/retro batch [7d] --all-projects` | Sessions from every project on this machine, last 7 days | Your global instruction files and each project's own, then the same review |

In Codex, type `$retro` and `$retro batch`. Codex cannot start retro on its own (`agents/openai.yaml`), only you can.

Use `/retro` at the end of a session that went badly. Use `/retro batch` about once a week. A batch reads the last 7 days unless you pass another span (`/retro batch 30d`, or hours like `12h`); go longer when you use Claude Code less often. A batch only proposes lessons seen in at least two separate sessions, so it needs enough history to work with.

### Which agent's sessions

A batch reads both agents' sessions, whichever one you run it from. Narrow it with `--source`:

```
/retro batch 30d --source codex
```

| `--source` | Reads |
|---|---|
| `all` (default) | Claude Code and Codex |
| `claude` | `~/.claude/projects` |
| `codex` | `sessions/` and `archived_sessions/` under `~/.codex` (or `$CODEX_HOME`) |

The source picks what is read. Lessons are still written for every installed agent. A Codex session is graded against the files Codex loads (`AGENTS.md`), not against `CLAUDE.md`, which it never saw. Subagent and internal Codex sessions are skipped, as are compressed `.jsonl.zst` ones. ChatGPT web chats are not on your disk and are not read.

Codex traces include failed `CommandExecution` events and older shell output formats. Retro checks the default instruction chain from the repository root down to the session's starting directory. It reconstructs this from files on disk today, so custom fallback names, byte limits and later file changes can affect the match.

For a single session, the quote check requires the saved transcript containing the retro invocation and the matching host ID (`CODEX_THREAD_ID` or `CLAUDE_CODE_SESSION_ID`). If the ID or transcript is missing, the check stops.

### Which sessions count as "this project"

A session belongs to the git repository its working directory is in. Running `/retro batch` inside `~/code/app` reads sessions from `~/code/app` and its subfolders, but not from `~/code/app/packages/api` if that is a separate repository: those sessions belong to `api`. A folder outside git is its own project and never absorbs the folders under it.

Running from a parent folder that holds many repositories (such as `~/code`)? Use `--all-projects` instead, so each lesson goes back to the repository it came from.

### Where each lesson is written

Each finding is about **you** (how you want any agent to work), **the project** (this codebase's conventions, commands, traps), or **a skill** the session used (its instructions were wrong or missed a case).

- **You** go to the global instruction file of every agent you have installed: Claude Code's `~/.claude/CLAUDE.md`, and Codex's `~/.codex/AGENTS.md` when `~/.codex` (or `$CODEX_HOME`) exists. Codex reads `AGENTS.override.md` instead when that file has content, so the lesson goes there. If `CLAUDE.md` only imports the Codex file, or is the same file through a symlink, it is written once.
- **Without Claude Code** (no `~/.claude/projects` folder), no `CLAUDE` file is written: your lessons go to `AGENTS.md` and project lessons to `AGENTS.local.md`, or `AGENTS.md` with `localMode` off. The same files are the fallback when neither agent is found.
- **Project** goes where [`localMode`](#local-mode) says: by default to your own uncommitted files in the project. Name a different file during review to override.
- Codex does not load `AGENTS.local.md` by itself. The first time one is written, the review also proposes one line for your global Codex file telling it to read that file. Codex follows it as an instruction, so loading is not guaranteed the way it is for `AGENTS.md`.
- A root that is not a git repository (such as a folder of repos) is its own project. Its `CLAUDE.local.md` may load in the repos below it too, so treat that file as close to user scope.
- **Skill** goes to that skill's own files, but only when the skill is yours (see below). The edit is made at the skill's real path, so a skill symlinked from your repo changes in that repo. For any other skill, the lesson is reported as a note naming the skill.

### Automatic project edits

The `autoApplyProjectEdits` setting decides whether edits that stay inside one project need your review.

Set it in `~/.config/retro/config.json`. It applies to every project.

```json
{"autoApplyProjectEdits": false}
```

| `autoApplyProjectEdits` | Project edits | User-level edits |
|---|---|---|
| `true` (default) | Applied with the suggested choice, without asking. The session shows you the diff afterwards | Asked on the review page |
| `false` | Asked on the review page | Asked on the review page |

- **Project edits** are project lessons, edits to a project's own skills, and `.learnings/project.md` entries. This includes deleting a stale entry.
- **User-level edits** are anything that touches a file your agents load everywhere, such as your global instruction files or `~/.learnings/global.md`. Moving a project entry to the global store is one, so it is asked.
- A proposal still has to pass the quote check before it is applied.
- With [`localMode`](#local-mode) off, automatic project edits go to the committed `CLAUDE.md` and `AGENTS.md`.
- When the review page times out, nothing is applied, automatic edits included.
- The value must be `true` or `false`. Anything else stops the script with an error.

### Local mode

Set in `~/.config/retro/config.json`. It applies to every project.

```json
{"localMode": false}
```

| `localMode` | Project lessons go to | Shared `CLAUDE.md` and `AGENTS.md` |
|---|---|---|
| `true` (default) | `CLAUDE.local.md`, plus `AGENTS.local.md` when `~/.codex` exists | Only read. A rule there that was ignored gets sharper wording in your local file; one that did harm is reported as a note |
| `false` | The active project instruction files. Codex uses an existing `AGENTS.override.md` in preference to `AGENTS.md`. Claude Code may still use `AGENTS.md` through fallback or import. | Edits can be committed with the repository |

When a new `CLAUDE.local.md` would hide existing shared instructions, retro adds an explicit import for `AGENTS.md` or `.claude/AGENTS.md` in that file. [Claude Code instruction discovery](https://code.claude.com/docs/en/memory#agents-md)

Missing files are created. In local mode, a file git does not ignore yet is added to `.git/info/exclude`, never to `.gitignore`.

Everything else that loads into a session is read as **context** and never edited by a proposal: the project's `CLAUDE.md` and `AGENTS.md` (in local mode), `~/.claude/rules/*.md`, the project's `.claude/rules/*.md`, Claude Code's auto memory (`MEMORY.md`), plugins, and the [auto-learnings](auto-learnings.md) stores (`~/.learnings/global.md` and `.learnings/project.md`). A lesson already stated there is dropped.

### Learnings review

A batch ends by checking every entry in your learnings stores; those on the page come one at a time, if you use auto-learnings. Each comes with what the check found and a suggestion, and you choose: keep, reword, move between global and project, move into your instruction files (your global ones for a global entry, the project's files for a project entry), move to its own file read only when needed, or delete. Every choice shows the exact edit it makes, file by file, before you pick it. An entry you do not decide stays as it is. You approved these entries when they were saved, so they need no session quotes.

With `--all-projects`, only projects with sessions in that time span are reviewed. Only the store at a repository's root is read; one in a subfolder is missed.

### Which skills count as yours

The inventory groups symlinks by real path. Independent copies with the same name appear under `copies`. Each copy has its own agents and edit permissions. A quote counts only for the matching copy, using the recorded skill path when Codex provides one.

The script decides from the skill's real path (after following symlinks). A skill in `~/.claude/skills`, `~/.agents/skills`, or the project's `.claude/skills` or `.agents/skills` is editable only when none of these hold:

1. It matches `exclude` in `~/.config/retro/config.json`: its name, or a folder its real path is inside.
2. It was installed with `npx skills` (its name is in `~/.agents/.skill-lock.json`).
3. Its real path is under `~/.claude/plugins/`.
4. `include` is set in the same file and does not match it.
5. `include` is not set and its real path is not inside a git repository.

So without `include`, a skill symlinked from your own repo is editable, and a copied folder with no git history is not. The gate enforces this with an allowlist: a `user` proposal may only write those global instruction files, a `project` proposal only that project's instruction files for the current [local mode](#local-mode), and a `skill` proposal only files inside an editable skill. Anything else is held, including a skill that is not yours. A `skill` proposal also only counts sessions that actually used that skill (through the Skill tool or its slash command; in Codex, a `$name` mention).

### Naming your skill folders

Set `include` when git is the wrong test: your skills live in a plain folder, or third-party repos sit next to them.

```json
{"include": ["~/my-skills", "~/code/app/.claude/skills"]}
```

Entries work like `exclude` entries (below). Once `include` is set, only matching skills can be editable, so list every folder that holds your own skills. An empty list makes no skill editable. Rules 1 to 3 still win.

An included skill that is not in git carries a `warning`, shown at review: that edit cannot be undone with git.

### Excluding skills

Most third-party skills are already caught by rules 2, 3 and 5. Use the exclude list for the ones they miss, for example a third-party repo cloned straight into `~/.claude/skills` (it has its own git history, so rule 5 passes it), or every plain folder there when `~/.claude` itself is a git repo.

1. Create `~/.config/retro/config.json`:

   ```json
   {"exclude": ["some-cloned-skill", "~/code/vendor-skills"]}
   ```

2. Fill `exclude` with any mix of:
   - **A skill name**, such as `some-cloned-skill`: excludes the skill with that folder name.
   - **A folder**, any entry with a `/` or a leading `~`: excludes every skill whose real path is inside it. Use this to exclude a whole collection at once.

3. Check the result. Each skill is listed with `editable`, plus `rule` (`include` or `git`) when editable and `why` when not:

   ```sh
   python3 ~/.claude/skills/retro/scripts/retro.py files --root .
   ```

A file that is not valid JSON, or a list that is not a list of strings, stops the script with an error, so a typo never silently changes what is editable.

#### Symlinks

Both sides are compared by real path, after following symlinks. `include` entries match the same way. What that means in practice for `exclude`:

| You write | What gets excluded |
|---|---|
| A symlink to one skill, such as `~/.claude/skills/check` | That skill. Same as writing its target, `~/.agents/skills/check` |
| The target of one skill, such as `~/.agents/skills/check` | That skill |
| A folder of symlinks, such as `~/.claude/skills` | Only the skill folders that physically live there. Symlinks inside it that point elsewhere are not excluded |
| The folder the symlinks point to, such as `~/code/vendor-skills` | Every skill linked from it |

So to exclude everything in `~/.claude/skills` except your own skills, write `~/.claude/skills` and keep your own skills symlinked in from your repo: their real path is in the repo, so they stay editable.

---

## How it works

```
sessions on disk (~/.claude/projects, ~/.codex/sessions)
    │
    ▼  retro.py prepare        find sessions, group by repository, collapse fork/resume/compact
    │                          copies, distill each to user + assistant text and tool calls,
    │                          marking each failed call (no model)
    ▼  cheap subagent × N      one per session: what was ignored, what was missing, which failed
    │                          call had a workaround, each finding with one verbatim quote
    ▼  main agent              merge findings across sessions, draft at most 5 edits
    │
    ▼  retro.py gate           find every quote in the raw session, count distinct sessions,
    │                          reject evidence from another project and edits to skills you
    │                          do not own
    ▼  retro.py review         shows them on a local page; you accept or reject, then submit
    │
    ▼  memory files edited
    │
    ▼  learnings review        batch only: you decide what happens to each saved entry
```

The model judges; the script counts. The gate refuses an edit when:

- a quote is not in the session it cites (a paraphrase counts as made up);
- fewer than two separate sessions back it in a batch (a fork or resume of a session is the same session);
- it removes a rule without two sessions showing that following the rule caused harm (a rule the agent *ignored* needs sharper wording, not deletion);
- the evidence for a project lesson comes from another project.

Held edits are listed with the reason, so you can see what nearly made it. They may pass in a later run.

### Failed tool calls

The distilled trace marks every tool call that failed: an error result in Claude Code, a non-zero exit in Codex. Each failure keeps more of its output than other calls do. The grader pairs each failure with what the agent did next. When a later call reached the same goal and the agent could have known up front (a command, flag or path that does not work here, an action your setup blocks), the finding is a rule naming what worked: "for X, use Y". A failure that a retry fixed, or one caused by a typo, is not a finding. Like every other lesson, it needs two sessions before it is offered.

A long session is cut to its start and end. Failed calls from the cut middle are kept, each with the call that failed and the attempt after it.

---

## Review page

The findings open on a page in your browser instead of filling the chat. `retro.py review` serves it on `127.0.0.1`.

- One decision at a time, with numbered steps at the top to jump between them. Each reads top to bottom: what went wrong, the edit (each file it touches, the text now and the text after, with the changed words marked), the quotes behind it (folded, marked "You said" or "The agent said"), and your choices.
- Every card also offers "Talk it over in chat first", for when you are not sure a lesson is a pattern or a one-off. Picking it opens a box for a question or an instruction ("is this a one-off?", "add it, but only for evals"). Nothing is written for that card; after you finish, the session starts from your note in chat and writes only what you ask for.
- Each choice says what it does and to which files ("Adds it to ~/.claude/CLAUDE.md"). Picking one shows its edit. The suggestion starts selected, so a step you skip takes it. Keys: ← → move between steps, 1-9 choose, Enter goes to the next step or finishes (Cmd/Ctrl+Enter from the note box).
- The last step lists every change grouped by file, the rest under "No change", and the proposals the gate held, with the reason. Its button says what will happen ("Apply 1 change and finish" or "Finish, change nothing"). Your session then wakes up, applies only what you accepted, and reports what it wrote. The files are read again when you submit, so a rule that another review wrote meanwhile is not written twice; it is reported as skipped.
- The [learnings review](#learnings-review) uses the same page, with each saved entry you are asked about as a step.

The page is one fixed file, [`assets/review.html`](../../skills/retro/assets/review.html), filled with data at run time. Its address holds a random token, the server takes a submit only from that page, and it stops after one submit, or after 24 hours with nothing accepted. The page itself never edits files.

If the page cannot open (a remote machine, no browser), the review happens in the chat. If a sandbox blocks loopback, use the same chat review.

---

## Cost

One subagent per session (Haiku in Claude Code), roughly 65k to 120k tokens each (most of it the trace). A 20-session batch took a few minutes. `/retro` on the current session uses no subagents.

---

## Limits

- Claude Code and Codex sessions only.
- A Codex skill that the model picked up without a `$name` mention is not counted as used.
- At most 5 edits per run, on purpose: small steps, and the next retro sees the result.
- Rejected edits are not remembered, so a later run may propose one again.
- When a session was forked into branches, only the branch with the most turns is read.

---

## Files

| Path | Purpose |
|---|---|
| `skills/retro/SKILL.md` | The steps the agent follows |
| `skills/retro/references/analyze.md` | Prompt for each per-session subagent |
| `skills/retro/scripts/retro.py` | `prepare`, `gate`, `review`, `files` |
| `skills/retro/assets/review.html` | The review page |
| `skills/retro/agents/openai.yaml` | Stops Codex from starting retro on its own |
| `skills/retro/scripts/test_retro.py` | Self-check: `python3 test_retro.py` |
