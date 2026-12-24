# boring-skills

A personal collection of agent skills I use across my own coding sessions. Each skill lives under `skills/<name>/` and installs via the `skills` CLI into any agent that discovers skills there.

Works with Claude Code, opencode, Cursor, and any agent that reads `AGENTS.md` or `CLAUDE.md`.

---

## Catalog

| Skill | Description | Docs |
|-------|-------------|------|
| [auto-learnings](./skills/auto-learnings) | Cross-session memory: captures corrections, preferences, project facts, and debug insights so future sessions remember without re-explaining. | [Guide](./docs/skills/auto-learnings.md) |
| [usage-lens](./skills/usage-lens) | Tracks which skills you actually invoke via hooks, then surfaces usage patterns and inactive-skill recommendations. | [Guide](./docs/skills/usage-lens.md) |
| [retro](./skills/retro) | Retrospective over this session or a batch of recent Claude Code and Codex sessions, run from either agent: proposes at most 5 quote-backed edits to memory files, from your corrections and from failed tool calls the agent later worked around, routing user lessons to the global instruction file of each installed agent (Claude Code, Codex) and project lessons to each repository's uncommitted `CLAUDE.local.md` (and `AGENTS.local.md` for Codex), or to the shared files with `localMode` off (only the `AGENTS` files without Claude Code). A script verifies every quote and counts distinct sessions first, and you accept or reject each user-level edit on a local web page (project-level edits apply automatically unless `autoApplyProjectEdits` is off). Edits only skills you own, never installed third-party ones. | [Guide](./docs/skills/retro.md) |
| [tidy-skills](./skills/tidy-skills) | Audits installed skills for health problems and duplicates, then removes named skills only after checking what depends on them. | — |
| [no-comments](./skills/no-comments) | Strips unearned comments from a diff or named files via a fresh subagent, then fixes or reports the code they were excusing. Distilled from [pstack](https://github.com/cursor/plugins/tree/main/pstack) (MIT, Lauren Tan). | - |

---

## Install

Install with [`skills`](https://www.npmjs.com/package/skills) — no clone, no manual symlinking:

```sh
# install specific skills globally
npx skills add jinhuanlei/boring-skills -g -s auto-learnings,usage-lens

# install everything globally
npx skills add jinhuanlei/boring-skills -g --all
```

Drop `-g` to install into the current project instead. Use `npx skills add jinhuanlei/boring-skills -l` to list available skills without installing.

Some skills need one-time setup after installing — check the individual guide.

---

## Docs

- [`docs/skills/`](./docs/skills/) — per-skill guides (commands, config, storage)
