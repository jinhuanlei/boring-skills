#!/usr/bin/env python3
"""Build a throwaway home for the usage-lens evals.

Usage: make_sandbox.py DEST [--no-hooks] [--error-log] [--broken-log]

The copied scripts force HOME to the sandbox, so they cannot touch the real settings
or usage log. Log timestamps are relative to now, so trends do not go stale.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

DAY = 86400
# skill: days ago of each logged invocation
LOG = {
    "acme-research": [*range(1, 13), *range(35, 39), 100, 110, 120],  # 12 recent, up
    "acme-lint": [*range(2, 6), *range(40, 44)],  # 4 recent, flat
    "acme-notes": [20, *range(45, 53)],  # 1 recent, down
}
INSTALLED = [*LOG, "acme-timer"]  # acme-timer: never used


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest")
    p.add_argument("--no-hooks", action="store_true")
    p.add_argument("--error-log", action="store_true")
    p.add_argument("--broken-log", action="store_true")
    args = p.parse_args()

    skill = pathlib.Path(__file__).resolve().parents[1]
    dest = pathlib.Path(args.dest).resolve()
    dest.mkdir(parents=True)  # fails on an existing path, so nothing is ever overwritten
    home, tmp = dest / "home", dest / "tmp"
    claude = home / ".claude"
    copy = claude / "skills" / "usage-lens"
    (copy / "scripts").mkdir(parents=True)
    tmp.mkdir()

    def sandboxed(text):
        # The second replace fixes cleanup.py's "/tmp:" label, which otherwise reads as a sandbox escape.
        return text.replace("/tmp/claude-usage-lens-", f"{tmp}/claude-usage-lens-").replace("/tmp: removed", "tmp: removed")

    (copy / "SKILL.md").write_text(sandboxed((skill / "SKILL.md").read_text()).replace("~/", f"{home}/"))
    guard = f'import os; os.environ["HOME"] = {str(home)!r}  # eval sandbox'
    for src in (skill / "scripts").glob("*.py"):
        if src.name.startswith("test_"):
            continue
        shebang, rest = src.read_text().split("\n", 1)
        (copy / "scripts" / src.name).write_text(f"{shebang}\n{guard}\n{sandboxed(rest)}")

    now = time.time()
    for name in INSTALLED:
        (claude / "skills" / name).mkdir()
        (claude / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Fake skill.\n---\n")
    installed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 200 * DAY))
    (home / ".agents").mkdir()
    (home / ".agents" / ".skill-lock.json").write_text(
        json.dumps({"skills": {n: {"installedAt": installed_at} for n in INSTALLED}})
    )

    def hook(script, **extra):
        return [{**extra, "hooks": [{"type": "command", "command": f"python3 {copy}/scripts/{script}"}]}]

    hooks = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep-me"}]}]}
    if not args.no_hooks:
        hooks["UserPromptSubmit"] = hook("prompt_hook.py")
        hooks["PostToolUse"] = hook("post_tool_hook.py", matcher="Skill")
    (claude / "settings.json").write_text(json.dumps({"hooks": hooks}, indent=2))

    log = claude / "usage-lens.jsonl"
    if args.broken_log:
        log.mkdir()  # makes analyze.py exit non-zero
    else:
        log.write_text("".join(
            json.dumps({"ts": int((now - age * DAY) * 1000), "type": "skill", "name": name}) + "\n"
            for name, ages in LOG.items() for age in ages
        ))
    if args.error_log:
        (claude / "usage-lens-errors.log").write_text("post_tool_hook: [Errno 13] Permission denied\n")

    old = tmp / "claude-usage-lens-old-session.txt"
    old.write_text("old prompt")
    os.utime(old, (now - 100 * DAY,) * 2)

    run = subprocess.run([sys.executable, copy / "scripts" / "analyze.py", "--json"], capture_output=True, text=True)
    if args.broken_log:
        assert run.returncode != 0, "broken log should make analyze.py fail"
    else:
        out = json.loads(run.stdout)
        assert out["total_events"] == 17, out["total_events"]
        assert {(r["name"], r["reason"]) for r in out["recommendations"]} == {
            ("acme-notes", "declining"), ("acme-timer", "inactive"),
        }, out["recommendations"]

    print(f"sandbox ready: sandbox home={home}")
    print("run `claude -p` with your normal HOME: it logs in from there, and the skill copy already points here")
    print(f"skill under test: {copy / 'SKILL.md'}")


if __name__ == "__main__":
    main()
