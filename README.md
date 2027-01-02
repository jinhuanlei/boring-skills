# boring-skills

A personal collection of skills for Claude Code and Codex.

## When to use each skill

The examples use Claude Code's `/` prefix. In Codex, replace it with `$`, as in `$catch-me-up decisions`.

| When you want to... | Use | Example |
|---|---|---|
| Return to a busy chat and see what needs your decision | [catch-me-up](./skills/catch-me-up) | `/catch-me-up decisions` |
| Save a rule you already know for future sessions | [save-rule](./skills/save-rule) | `/save-rule project Write all test names in English.` |
| Find patterns in corrections you've made across sessions | [retro](./skills/retro) | `/retro batch 7d` |
| Clean up comments that repeat the code before committing | [no-comments](./skills/no-comments) | `/no-comments` |
| Decide whether a new prompt or skill improves on the current version | [blind-eval](./skills/blind-eval) | `/blind-eval Compare both prompts on the same translation samples.` |
| Check for broken links, missing dependencies or duplicate skills before removing one | [tidy-skills](./skills/tidy-skills) | `/tidy-skills Which installed skills overlap?` |

Invoke `save-rule`, `retro` and `no-comments` explicitly. Both agents can also pick up `catch-me-up`, `blind-eval` and `tidy-skills` from a natural-language request.

### Scope and side effects

- **catch-me-up** is read-only. Run it alone for this chat, add `all` for accessible projects, or use `deep` to check a claim like “Did the desktop tests actually pass?” Cross-chat summaries depend on available history tools or records you supply.
- **save-rule** writes one rule when you invoke it. Choose `user` for all projects, `project` for the repository's shared instructions, or `local` for your uncommitted instructions in the main checkout.
- **retro** reviews the current session by default. Use `batch 7d` for the past week in this repository or add `--all-projects` to include other projects. It proposes up to five edits backed by quotes from your sessions. By default, it applies project edits to local instruction files automatically and asks you to review user-level edits.
- **no-comments** edits comments on changed lines by default. Pass a file path to review every comment in that file. It can also make small code fixes when a comment hides a problem, so review the diff before committing.
- **blind-eval** anonymizes answers and tallies scores locally. Set a budget before generating new answers or asking model judges to review them. It leaves the versions under comparison unchanged.
- **tidy-skills** starts with a read-only audit. Before removing a named skill, it checks dependencies, asks you to approve the removal list and makes a backup.

## Install

Install independent copies for Claude Code and Codex with [`skills`](https://www.npmjs.com/package/skills).

```sh
# install specific skills globally
npx skills add jinhuanlei/boring-skills -g --copy -a claude-code codex -s retro save-rule tidy-skills

# install everything globally
npx skills add jinhuanlei/boring-skills -g --copy -a claude-code codex -s '*'
```

Drop `-g` to install into the current project instead. Use `npx skills add jinhuanlei/boring-skills -l` to list available skills without installing.

## Docs

- [Retro guide](./docs/skills/retro.md) covers session selection, storage and approval settings.
- [Blind evaluation protocol](./skills/blind-eval/references/protocol.md) explains how to prepare, score and reveal a comparison.
- Example tasks and expected behavior for [blind-eval](./skills/blind-eval/evals/evals.json) and [catch-me-up](./skills/catch-me-up/evals/evals.json).

## Credits

`no-comments` is distilled from [No Comments](https://github.com/cursor/plugins/blob/main/pstack/skills/no-comments/SKILL.md) in Lauren Tan's pstack (MIT).

`blind-eval` adapts the [Eval playbook](https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/playbooks/eval.md) from Lauren Tan's pstack (MIT).

`catch-me-up` draws on Lauren Tan's [Ketchup](https://github.com/cursor/plugins/blob/main/pstack/skills/ketchup/SKILL.md), [Recall](https://github.com/cursor/plugins/blob/main/pstack/skills/recall/SKILL.md) and [Show Me Your Work](https://github.com/cursor/plugins/blob/main/pstack/skills/show-me-your-work/SKILL.md) from pstack (MIT). It works without Cursor.
