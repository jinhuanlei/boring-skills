## Local rules

Before starting work in this repo, read `CLAUDE.local.md` if it exists and follow it too. It holds the owner's private rules and is not committed. Claude Code loads it on its own; Codex reads only `AGENTS.md` (a link to this file), so it needs this step.

## Issue tracker

Issues live as GitHub Issues on `jinhuanlei/boring-skills`, using the `gh` CLI.

## Skill evals

Every skill the model can auto-invoke (its `SKILL.md` frontmatter lacks `disable-model-invocation: true`) must have evals in `skills/<name>/evals/evals.json`.

## Agent compatibility

Build every feature and skill to work in both Claude Code and Codex, since the user runs these skills in both. Rely on what both agents share: `SKILL.md`, scripts, and plain files. A feature only one agent has (a hook, a tool, the desktop app's browser pane) is an extra on top of a path that works in both, never the only path.
