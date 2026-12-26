---
name: save-rule
description: Save one rule or fact now to the right instruction file, user, project, or project local, and report the path. Type /save-rule [user|project|local] <text> in Claude Code, $save-rule in Codex.
disable-model-invocation: true
---

# Save Rule

Write one rule to an instruction file that later sessions load. The invocation is the approval: pick the level, write, then report. With no text, use the last rule the user stated in this conversation, and ask if there is none.

Stop and ask before writing only when:

- the text holds a password, token, or other secret: no level is safe for it;
- it contradicts a rule already in one of the files: show both and ask which one wins.

## 1. Pick the level

A leading `user` (or `global`), `project`, or `local` decides it. Otherwise take the first match, without asking:

1. True in any repository (personal style, general workflow): **user**.
2. About only this user or this machine (local paths, ports, personal habits in this repository): **local**.
3. Any other fact or convention of this repository:
   - `AGENTS.local.md` or `CLAUDE.local.md` exists in the main checkout: **local**.
   - People other than the user have commits (`git shortlog -sne HEAD`, ignoring bots and the user's other addresses), or the clone is shallow: **local**. A fork counts as shared.
   - Otherwise: **project**.

Unsure between user and the other two: not user. Outside git there is no local level: use **project** in the current folder.

## 2. Find the file

Follow symlinks to the real file and edit that. When one file imports the other with an `@` line, or both are the same file, write once, to the imported one.

- **user**: the global instruction file of each installed agent. Claude Code: `~/.claude/CLAUDE.md`. Codex: in `$CODEX_HOME` (default `~/.codex`), `AGENTS.override.md` if it is non-empty, else `AGENTS.md`.
- **project**: `AGENTS.md` and `CLAUDE.md` at the root of the current worktree, whichever exist. Neither exists: create `AGENTS.md`, which both agents read. Leave the change uncommitted.
- **local**: `AGENTS.local.md` at the root of the main checkout, the first path in `git worktree list`, even when you are in another worktree. See "Local files".

## 3. Write

Read every file from all three levels that exists. If one already states the rule, say where (`path:line`) and stop, unless the user named a different level.

Add the rule once, under the section that fits, in the file's language and style. Keep every condition the user gave, and the reason if they gave one. Never invent a reason. Change nothing else.

**chezmoi**: when `chezmoi source-path <real file>` succeeds, the file is managed. Run `chezmoi diff <real file>` before editing, and `chezmoi re-add <real file>` after. With `autoCommit` and `autoPush` on, that also pushes to the dotfiles remote. If the first diff was not empty, the re-add carries those older differences too: say what they were. If the push is rejected, the rule is still saved locally: report the remote commits that are missing and leave pulling to the user. Never force-push.

## 4. Report

Give the level, the full path as a link, the reason for the level in a few words, and the diff. Add what applies: not committed yet, pushed by chezmoi, or only `CLAUDE.md` exists so Codex does not see it.

When the user answers with another level ("make it user"), move the rule: remove it from the first file, write it to the new one, and report again.

## Local files

`AGENTS.local.md` holds the rules. Neither agent loads it by itself, so on each local write make sure these are in place:

1. **`CLAUDE.local.md`** next to it has the line `@AGENTS.local.md`. If the repository has `AGENTS.md` but no `CLAUDE.md`, it also has the line `@AGENTS.md`: once a `CLAUDE.local.md` exists, Claude Code stops reading `AGENTS.md` by itself. Keep anything already in the file.
2. **Both are ignored by git.** For each one `git check-ignore -q` does not match, add its name to the file that `git rev-parse --git-path info/exclude` names. Leave `.gitignore` alone: it is shared.
3. **The user level mentions it**, for Codex and for other worktrees. If no global instruction file says `AGENTS.local.md`, add this line there, as a **user** write:

   ```
   - Before working in a git repository, read `AGENTS.local.md` in its root and in the main checkout's root (the first path in `git worktree list`), if they exist and are not already loaded.
   ```
