## Issue tracker

Issues live as GitHub Issues on `jinhuanlei/boring-skills`, using the `gh` CLI.

## Skill evals

Every skill the model can auto-invoke (its `SKILL.md` frontmatter lacks `disable-model-invocation: true`) must have evals in `skills/<name>/evals/evals.json`.

## Verification

After changing `skills/retro/scripts/`, run `python3 skills/retro/scripts/test_retro.py`.

## Agent compatibility

Build every feature and skill to work in both Claude Code and Codex, since the user runs these skills in both. Rely on what both agents share: `SKILL.md`, scripts, and plain files. A feature only one agent has (a hook, a tool, the desktop app's browser pane) is an extra on top of a path that works in both, never the only path.

## Installing and developing skills

Install global skill copies with `npx skills add` and `--copy`. Keep the global skill directories independent of the development checkout and avoid symlinking installed skills to it.

Test changes from the checkout first. When an in-agent test needs an installed copy, reinstall only the skill under test with `--copy`. Refresh the daily-use global copies from `jinhuanlei/boring-skills` after the changes are verified and pushed.

## Hook commands

Claude Code hooks run under `/bin/sh` with a minimal PATH. Never write a bare `python` (or any PATH-resolved interpreter) into `settings.json`: macOS has only `python3`, and pyenv shims may not be on the hook PATH. Write the absolute interpreter path from `sys.executable`, or guard the command: `command -v node >/dev/null 2>&1 && node ... || exit 0`.
