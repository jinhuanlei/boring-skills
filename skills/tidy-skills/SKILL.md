---
name: tidy-skills
description: >
  Audit installed agent skills for broken references, dangling handoffs, and overlapping
  capabilities. Use when the user asks about their installed skill set, including what
  depends on a named skill or whether it can be removed safely.
---

Audit first, delete only after explicit approval. Never delete during discovery.

## Hard rules

- **Read-only until approved.** Discovery and analysis never mutate anything.
- **Never edit a skill's files unless the user explicitly agrees to that specific local
  edit.** Installed skills are usually managed by an upstream repo and get overwritten on
  update; a local patch is silent data loss. Propose the edit, name the file, and say it
  will be lost on the next upstream update — then wait. Silence, a vague "sounds good" to
  the surrounding analysis, or approval of a *different* action is not agreement. Without
  that explicit yes, recommend the edit or recommend removal instead.
- **Removal goes through the CLI only** — `npx skills remove`. No `rm -rf`, no hand-editing
  lock files. If the CLI fails, stop and report; recovery needs separate approval.
- **Back up before removing.** The CLI deletes for good. No complete backup, no removal. Copy,
  never move: moving a skill out of its root is a removal that bypasses the CLI. Do not offer it.
- **Never infer a dependency from a name.** Shared source repo, shared prefix, or similar
  naming is not evidence. Only a textual reference or declared metadata counts.
- **Approval must follow the report.** Intent stated before the audit ("clean up my skills")
  is not approval of the specific list the audit produces.

## Mode A — Health & duplicate scan

Run when the user asks what's redundant, what's broken, or wants a general audit.

### 1. Inventory

```sh
npx skills list -g          # global
npx skills list             # project (from project root)
```

Read `~/.agents/.skill-lock.json` if present for source/scope metadata. Note the skill
roots the CLI reports — there is usually more than one (`~/.agents/skills`,
`~/.claude/skills`, plugin marketplaces). Scan all of them; skills discovered by the agent
but absent from CLI output are still live and still collide.

Include both `.agents/skills` and `.claude/skills` in the project. Record which
agent loads each copy. Resolve symlinks before counting duplicates. Independent
copies can differ, so read both even when their names match.

If `~/.claude.json` exists, read when Claude Code last used each skill. Print only this field,
because the file also holds account data:

```sh
jq -r '.skillUsage // {} | to_entries[] | select(.value.lastUsedAt) | "\(.key)\t\(.value.lastUsedAt / 1000 | floor | todate)"' ~/.claude.json
```

Last use is a hint, never a finding or a reason to remove by itself. It covers Claude Code on this
machine only, not Codex or other agents. No entry means "no recorded use", not "never used". Do not
put a skill on a delete list only because its last use is old or missing: show the dates and let the
user name the ones to remove. If the file or field is missing, skip this step.

### 2. Health findings

Read each skill's `SKILL.md` (not just frontmatter — handoffs live in the body).

| Finding | How to detect |
|---|---|
| **Dangling handoff** | Skill instructs "invoke X" / "run /X" / "the next step is X" where X is not installed. Its workflow dead-ends. |
| **Dangling setup dep** | Skill requires a file or setup skill that isn't present (`docs/agents/issue-tracker.md`, `/setup-foo`). Runs half-broken. |
| **Orphan** | Nothing references it and its trigger overlaps a more developed sibling — it may never fire. |
| **Stale instruction ref** | An instruction file or hook names a missing skill. Use the reference search in Mode B step 2 and report the file and line. |
| **Broken symlink** | Skill dir is a symlink to a missing target. Identify the owning CLI install before recommending anything. |

### 3. Duplicate detection

Compare by **capability**, not name. Two skills are duplicates when their descriptions and
trigger phrases would both plausibly fire on the same user request. Read both bodies in
full before judging — a shared topic is not a duplicate if the depth or output differs
(a quick lookup vs a deep synthesis are complements, not rivals).

For each duplicate pair, recommend a keeper on evidence:

- **Integration** — does it cross-reference other installed skills, or dangle?
- **Depth** — modes, references, sub-agents, verification gates vs a single linear flow.
- **Working state** — a skill whose handoff points at something uninstalled loses.
- **Unique salvage** — name what the loser has that the keeper lacks. If the loser owns
  real tooling (scripts, servers, templates) the keeper has no equivalent of, that is a
  reason to keep both, not a footnote. Say so plainly and let the user decide.

Do not port the loser's content into the keeper's files on your own initiative — see the
hard rule on editing. Extraction into a *new* skill is always fine; patching an existing
one needs the user's explicit yes to that edit first.

Output: findings grouped by severity, each with the file evidence. Then a recommendation
per pair. Stop there — a scan does not roll into deletion without the user asking.

## Mode B — Named-target removal

Run when the user names skills to remove.

### 1. Resolve targets

Normalize each name against the inventory from Mode A step 1. Record scope (global /
project / both) and source. If a target isn't installed, say which scopes were checked and
do not fabricate a command. If the same name exists in both scopes, ask which one.

### 2. Reference analysis

For each target, gather evidence in both directions:

- **Inbound** (who needs the target): search installed skill bodies and references,
  instructions, hooks and settings for the literal name, `/name` and `$name`.
  Check both scopes, including hidden and ignored instruction files in nested directories.
  - Claude Code: check `CLAUDE.md`, `CLAUDE.local.md`, `.claude/rules/`, settings
    and imports. Include the user profile (`$CLAUDE_CONFIG_DIR`, default `~/.claude`).
  - Codex: check `AGENTS.override.md`, `AGENTS.md`, any referenced `AGENTS.local.md`,
    `config.toml`, configured fallback files and `hooks.json` in the user profile
    (`$CODEX_HOME`, default `~/.codex`) and project. Check each directory separately.
    A project override shadows its sibling even when empty. A global override needs
    non-whitespace content. Label shadowed references and check whether Claude Code
    or another workflow still uses the file.
- **Outbound** (what the target needs): references from the target to other skills. These
  become orphan candidates only if every dependent is also being removed.

Weigh the wording. "must use X" / "invoke X" / "run /X" is a required reference.
"may use X" / "if available" is optional. Dynamic or generated invocation is **uncertain** —
uncertain resolves to keep.

Also state **capability loss**: what the user simply won't be able to do anymore. This is
not dependency breakage and must be labeled separately, but it's often the thing the user
actually cares about.

### 3. Classify

| Class | Meaning |
|---|---|
| Safe to remove | No inbound reference, no active workflow use. Only capability is lost. |
| Unsafe alone | A retained skill or instruction requires it. |
| Safe as a group | Safe only if the listed dependents go in the same batch. |
| Uncertain | Evidence incomplete, dynamic, or contradictory → recommend keeping, say what couldn't be proven. |
| Keep | Explicitly requested, or transitively required. |

### 4. Report, then wait

Present: targets table (skill / source / scope / class / last recorded Claude Code use /
one-line reason), dependency impact (inbound, outbound, cross-scope, capability loss,
uncertainties + the files that caused them), and the proposed action — exact keep list, exact
delete list per scope and agent, exact commands, including the backup. For a request scoped
to one agent, use `--agent <agent>` only if the CLI supports it and the other agent's copy and access will survive. Independent
copies can still be affected by the same removal. When the other agent also has access
to that name in the same scope, confirm the CLI behavior in an isolated fixture with
the same CLI version and install layout. If the paths are shared, the other copy
would be removed, or the outcome cannot be verified, classify it as unsafe or uncertain
and propose no removal.
Then ask for approval or amendment.

### 5. Back up, then remove

After explicit approval, re-check the installed list, paths, and retained dependencies.
If the scope or inventory changed, get approval for the updated plan.

Then back up each target from **every** skill root of the approved scope that holds it, even
for a removal scoped to one agent. The CLI can clear all of them, and their copies can differ.
Run it all in one shell call, so `$backup` stays the same. Repeat the `mkdir` and `cp -RP` pair
per root, with a different `<root>` label each time (`agents`, `claude`, `project-claude`):

```sh
backup=~/.agents/backups/tidy-skills-$(date +%Y%m%d-%H%M%S)
mkdir -p "$backup/<root>" && cp -RP <skill root>/<name> "$backup/<root>/"
cp ~/.agents/.skill-lock.json "$backup/"     # global scope, if it exists: records each source
```

`-P` keeps a symlinked skill as a symlink. If any copy fails, stop and report without removing.

Then run the approved commands verbatim, grouped by scope and agent. The unfiltered forms
are for removals approved across all agents in the given scope:

```sh
npx skills remove <names> -g -y     # global
npx skills remove <names> -y        # project
```

If one scope fails, stop. Report partial completion; don't attempt destructive recovery.

### 6. Verify

Re-run the list commands, check lock files, confirm retained dependencies survive,
and re-grep for references to what was removed. Report any retained copies by path and
agent. When the same name is retained for another agent,
the lock entry may remain. Verify that the exact approved paths disappeared and
the retained paths still load. Treat a success exit with the wrong final state as a failure.
Report stale references from the step 2 search as a follow-up. Offer to fix them,
but only edit after the user says yes to that edit.

Give the backup path. To undo, on request, copy each folder back to the root it came from. That
restores the skill but not its lock entry, so the CLI will not update it until it is reinstalled
from its source. Never delete old backups.

## Error handling

- CLI syntax uncertain → run `npx skills --help` first. Never guess destructive syntax.
- Malformed lock file → fall back to CLI inventory, mark source conclusions lower confidence.
- Permission failure → report the exact path and command, stop.
- Dependency conflict found right before deletion → return to the report, get fresh approval.

## Non-goals

Wholesale cleanup of everything unused without named targets. Proving runtime dependencies
that leave no textual trace. Editing agent instructions or skill files. Removing source
repos, caches, or non-skill plugins.
