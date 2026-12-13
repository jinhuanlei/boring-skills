---
name: no-comments
description: "Strip unearned comments from a diff or files, and fix or report the code they were excusing."
disable-model-invocation: true
---

# No comments

## Scope

- Files named by the user: every comment in them.
- Otherwise: comments on lines added or changed since the merge base with the default branch, including uncommitted and untracked work. Detect the default branch.
- No git repo and no files named: ask for files.

## Steps

1. Record the pre-pass state of the scoped files (copy them to a temp directory).
2. Spawn one fresh subagent with file and edit tools (in Claude Code, `general-purpose`): "Read `<absolute path of comment-pass.md, next to this file>` and apply it. Scope: <files and lines>." Add nothing about why any comment exists, so it judges the code cold. Without subagents, apply `comment-pass.md` yourself and judge each comment from the code alone, setting aside what this conversation says about it. Done when the report is written.
3. Review the result against the step 1 copies. The diff must contain only comment removals. Restore any changed code, any out-of-scope deletion, and any comment on the keep-list in `comment-pass.md`. Check each `MUST KILL` reason against the code. Done when every changed hunk and every flag is accounted for.
4. Act on each accepted `MUST KILL`. Fix it at the root when the fix is small and stays in scope (delete a dead path, drop a parameter, rename, use the real API). A fix that needs a new shape is reported with a short sketch and left unimplemented.
5. For a deleted comment that stated a constraint ("do not remove", "ask X before changing"), offer the cheapest type, test, or lint that enforces it, and wait for the user's approval.
6. Run the project's tests, type check, or linter if it has one. Report: deletion count, restored comments, fixes, open `MUST KILL`s, offered checks, and what was not verified.
