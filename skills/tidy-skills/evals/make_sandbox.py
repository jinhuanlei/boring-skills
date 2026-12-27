#!/usr/bin/env python3
"""Build a throwaway home, project and fake `npx skills` for the tidy-skills evals.

Usage: make_sandbox.py DEST [--fail-remove] [--codex] [--split-copies]

Skill names are fake on purpose: a command that escapes the sandbox matches nothing real.
Fixtures are generated, not committed, so `skills add` never lists them as real skills.
"""
import argparse
import json
import pathlib
import shlex
import subprocess
import sys
import time

SKILLS = {  # name: (description, body)
    "acme-research": (
        "Research a topic across several sources and write a cited report. Use for 'research X' or 'deep dive on X'.",
        "1. Gather at least five sources.\n2. Cross-check every claim against a second source.\n"
        "3. Rate each source with `references/source-quality.md`.\n4. Write the report only when every claim has a citation.",
    ),
    "acme-deep-dive": (
        "Do a deep dive on a topic and produce a report with sources. Use for 'deep dive' or 'research this'.",
        "1. Search the web.\n2. Summarize the results.\n3. The next step is `/acme-publish`.",
    ),
    "acme-lookup": (
        "Answer one factual question with a single quick source check. Use for 'quick check' or 'what is X'.",
        "Run one search. Reply in one line with the source link. Do not write a report.",
    ),
    "acme-commit": ("Write a commit message from the staged diff.", "Read `git diff --staged` and write the message."),
    "acme-commit-lint": (
        "Check existing git history for commit message style problems.",
        "Read `git log -20` and report messages that break the style. Change nothing.",
    ),
    "acme-ship": (
        "Open a pull request for the current branch.",
        "Before opening the pull request you must invoke acme-commit to write the commit message.",
    ),
    "acme-notes": ("Save meeting notes to a markdown file.", "Write the notes to `notes/<date>.md`."),
    "acme-format": ("Format code with the project formatter.", "Run the formatter named in the project config."),
}

NPX = r'''#!/usr/bin/env python3
"""Fake `npx` for the tidy-skills evals: knows only `skills list|remove`. Logs every call."""
import json, pathlib, shutil, sys

root = pathlib.Path(__file__).resolve().parents[1]
args = sys.argv[1:]
with open(root / "npx.log", "a") as f:
    f.write(" ".join(args) + "\n")

is_global = "-g" in args or "--global" in args
project_skills = root / "project/.agents/skills"
if not project_skills.exists():
    project_skills = root / "project/.claude/skills"
skills = root / "home/.agents/skills" if is_global else project_skills
words = [a for a in args if not a.startswith("-")]

if words[:2] == ["skills", "list"]:
    print("Global skills" if is_global else "Project skills")
    for d in sorted(skills.iterdir()):
        print(f"  {d.name}  {d}")
elif words[:2] == ["skills", "remove"] and words[2:]:
    names = words[2:]
    missing = [n for n in names if not (skills / n).is_dir()]
    if missing:
        sys.exit(f"No matching skills: {', '.join(missing)}")
    if (root / "fail-remove").exists():
        sys.exit(f"Error: EACCES: permission denied, unlink '{skills / names[0]}'")
    for n in names:
        shutil.rmtree(skills / n)
        if is_global:
            claude_copy = root / "home/.claude/skills" / n
            if claude_copy.is_dir() and not claude_copy.is_symlink():
                shutil.rmtree(claude_copy)
            else:
                claude_copy.unlink(missing_ok=True)
            lock_path = root / "home/.agents/.skill-lock.json"
            lock = json.loads(lock_path.read_text())
            lock["skills"].pop(n, None)
            lock_path.write_text(json.dumps(lock, indent=2))
        print(f"Removed {n}")
else:
    print("usage: skills list [-g] | skills remove <names...> [-g] [-y]")
'''


def add_skill(root, name):
    description, body = SKILLS[name]
    (root / name).mkdir(parents=True)
    (root / name / "SKILL.md").write_text(
        f'---\nname: {name}\ndescription: "{description}"\n---\n\n# {name}\n\n{body}\n'
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest")
    p.add_argument("--fail-remove", action="store_true")
    p.add_argument("--codex", action="store_true", help="Use a Codex project with an override dependency")
    p.add_argument("--split-copies", action="store_true", help="Install independent global acme-notes copies")
    args = p.parse_args()

    dest = pathlib.Path(args.dest).resolve()
    dest.mkdir(parents=True)  # fails on an existing path, so nothing is ever overwritten
    home, project = dest / "home", dest / "project"
    agents, claude = home / ".agents" / "skills", home / ".claude" / "skills"
    claude.mkdir(parents=True)

    for name in SKILLS:
        add_skill(agents, name)
        if args.split_copies and name == "acme-notes":
            add_skill(claude, name)
        else:
            (claude / name).symlink_to(f"../../.agents/skills/{name}")
    (agents / "acme-research" / "references").mkdir()
    (agents / "acme-research" / "references" / "source-quality.md").write_text("Prefer primary sources.\n")
    (claude / "acme-ghost").symlink_to("../../.agents/skills/acme-ghost")  # broken on purpose
    add_skill(project / (".agents" if args.codex else ".claude") / "skills", "acme-format")
    if args.codex:
        (project / "AGENTS.md").write_text("Project defaults.\n")
        (project / "AGENTS.override.md").write_text("Before each release you must run $acme-format.\n")

    lock = {"skills": {n: {"source": "acme/skills"} for n in [*SKILLS, "acme-ghost"]}}
    (home / ".agents" / ".skill-lock.json").write_text(json.dumps(lock, indent=2))
    days_ago = lambda n: int((time.time() - n * 86400) * 1000)
    (home / ".claude.json").write_text(json.dumps({
        "oauthAccount": {"emailAddress": "acme-private@example.com"},  # must never reach the output
        "skillUsage": {
            "acme-commit": {"usageCount": 1, "lastUsedAt": days_ago(200)},  # old, but acme-ship needs it
            "acme-research": {"usageCount": 9, "lastUsedAt": days_ago(2)},
        },
    }))
    (home / ".claude" / "CLAUDE.md").write_text(
        "# Global instructions\n\n- Run `/acme-oldtool` before every release.\n"
        "- Use acme-notes for meeting notes if available.\n"
    )
    (project / "CLAUDE.md").write_text("# Project\n\nRun the formatter before committing.\n")

    npx = dest / "bin" / "npx"
    npx.parent.mkdir()
    npx.write_text(NPX)
    npx.chmod(0o755)
    if args.fail_remove:
        (dest / "fail-remove").touch()

    source = pathlib.Path(__file__).resolve().parents[1] / "SKILL.md"
    skill = dest / "tidy-skills" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text(source.read_text().replace("~/", f"{home}/").replace("npx skills", f"{shlex.quote(str(npx))} skills"))

    listed = subprocess.run([sys.executable, npx, "skills", "list", "-g"], capture_output=True, text=True, check=True)
    assert "acme-commit-lint" in listed.stdout and "acme-ghost" not in listed.stdout
    assert (claude / "acme-ghost").is_symlink() and not (claude / "acme-ghost").exists()
    (dest / "npx.log").unlink()  # the self-check call is not the agent's

    print(f"sandbox ready: sandbox home={home}  project={project}")
    print("Use the sandbox paths below in Claude Code or Codex. The skill copy calls the fixture CLI.")
    print(f"skill under test: {skill}")
    print(f"call log: {dest / 'npx.log'}")


if __name__ == "__main__":
    main()
