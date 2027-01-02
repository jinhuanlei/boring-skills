# boring-skills

A personal collection of agent skills I use across my own coding sessions. Each skill lives under `skills/<name>/` and installs via the `skills` CLI into any agent that discovers skills there.

These skills support Claude Code and Codex.

---

## Catalog

| Skill | Description | Docs |
|-------|-------------|------|
| [blind-eval](./skills/blind-eval) | Compares prompts, skills or text outputs on matched tasks. Rotates anonymous answers and reports disagreements before you decide what to keep. | [Protocol](./skills/blind-eval/references/protocol.md) · [Evals](./skills/blind-eval/evals/evals.json) |
| [catch-me-up](./skills/catch-me-up) | Gives a short progress brief, highlights decisions you own and checks evidence on request. Read-only. | [Evals](./skills/catch-me-up/evals/evals.json) |
| [save-rule](./skills/save-rule) | Saves one rule or fact right when you type it, to the user, project, or uncommitted project-local instruction file that both Claude Code and Codex read, and reports the path. | - |
| [retro](./skills/retro) | Retrospective over this session or a batch of recent Claude Code and Codex sessions, run from either agent: proposes at most 5 quote-backed edits to memory files, from your corrections and from failed tool calls the agent later worked around, routing user lessons to the global instruction file of each installed agent (Claude Code, Codex) and project lessons to each repository's uncommitted `CLAUDE.local.md` (and `AGENTS.local.md` for Codex), or to the shared files with `localMode` off (only the `AGENTS` files without Claude Code). A script verifies every quote and counts distinct sessions first, and you accept or reject each user-level edit on a local web page (project-level edits apply automatically unless `autoApplyProjectEdits` is off). Edits only skills you own, never installed third-party ones. | [Guide](./docs/skills/retro.md) |
| [tidy-skills](./skills/tidy-skills) | Audits installed skills for health problems and duplicates, then removes named skills only after checking what depends on them and backing them up. | — |
| [no-comments](./skills/no-comments) | Strips unearned comments from a diff or named files via a fresh subagent, then fixes or reports the code they were excusing. Distilled from [pstack](https://github.com/cursor/plugins/tree/main/pstack) (MIT, Lauren Tan). | - |

`blind-eval` adapts the [Eval playbook](https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/playbooks/eval.md) from Lauren Tan’s pstack (MIT).

`catch-me-up` draws on Lauren Tan's [Ketchup](https://github.com/cursor/plugins/blob/main/pstack/skills/ketchup/SKILL.md), [Recall](https://github.com/cursor/plugins/blob/main/pstack/skills/recall/SKILL.md) and [Show Me Your Work](https://github.com/cursor/plugins/blob/main/pstack/skills/show-me-your-work/SKILL.md) from pstack (MIT). It works without Cursor.

---

## Install

Install independent copies for Claude Code and Codex with [`skills`](https://www.npmjs.com/package/skills).

```sh
# install specific skills globally
npx skills add jinhuanlei/boring-skills -g --copy -a claude-code codex -s retro save-rule tidy-skills

# install everything globally
npx skills add jinhuanlei/boring-skills -g --copy -a claude-code codex -s '*'
```

Drop `-g` to install into the current project instead. Use `npx skills add jinhuanlei/boring-skills -l` to list available skills without installing.

Try `/blind-eval` in Claude Code or `$blind-eval` in Codex to compare two prompts against the same tasks. The Python helper prepares anonymous packets and scores returned grades locally. Generation and judging use your chosen agents or reviewers.

Use `/catch-me-up` in Claude Code or `$catch-me-up` in Codex for this chat. Add `all` for all accessible projects, `decisions` for open choices only, or `deep` to check the evidence. You can also ask in plain language. Cross-thread coverage depends on available history tools or supplied records.

Use `/retro` and `/no-comments` in Claude Code or `$retro` and `$no-comments` in Codex. Both agents can load `tidy-skills` automatically.

---

## Docs

- [`docs/skills/`](./docs/skills/) — per-skill guides (commands, config, storage)
