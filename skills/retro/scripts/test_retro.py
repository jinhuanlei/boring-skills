#!/usr/bin/env python3
"""Self-check for retro.py: event parsing, self-run detection, and the quote gate."""
import contextlib, io, json, os, subprocess, sys, tempfile

import retro

HERE = os.path.dirname(os.path.abspath(__file__))


def line(kind, content, **extra):
    return json.dumps({"type": kind, "cwd": "/repo", "timestamp": "2026-12-01T00:00:00Z",
                       "message": {"role": kind, "content": content}, **extra})


def write_session(directory, sid, lines):
    path = os.path.join(directory, f"{sid}.jsonl")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return path


def test_parses_turns_and_drops_injected_text(tmp):
    path = write_session(tmp, "s1", [
        line("user", "no, use pnpm not npm<system-reminder>ignore me</system-reminder>"),
        line("user", "injected skill body", isMeta=True),
        line("assistant", [{"type": "text", "text": "Switching to pnpm."},
                           {"type": "tool_use", "name": "Bash", "input": {"command": "pnpm test"}}]),
        line("user", [{"type": "tool_result", "content": "1 failing"}]),
        "not json",
    ])
    events, meta = retro.read_session(path)
    assert events == [("user", "no, use pnpm not npm"), ("assistant", "Switching to pnpm."),
                      ("tool_use", 'Bash {"command": "pnpm test"}'), ("tool_result", "1 failing")], events
    assert meta["cwd"] == "/repo" and not meta["self"]


def test_flags_sessions_that_loaded_the_skill(tmp):
    path = write_session(tmp, "s2", [
        line("user", "keep the migration step first"),
        line("user", f"skill text {retro.SENTINEL}", isMeta=True),
        line("assistant", [{"type": "text", "text": "quote: keep the migration step first"}]),
    ])
    events, meta = retro.read_session(path)
    assert meta["self"]
    assert events == [("user", "keep the migration step first")], "text after the skill loads must not count"


def test_gate_counts_only_verified_quotes(tmp, monkeypatch_dirs):
    a = write_session(monkeypatch_dirs, "aaa", [line("user", "please run the migration before tests")])
    b = write_session(monkeypatch_dirs, "bbb", [line("user", "you forgot to run the migration before tests again")])
    write_session(monkeypatch_dirs, "ccc", [  # a fork of aaa: same history, same observer
        json.dumps({"type": "derived-from", "sessions": [{"id": "aaa", "via": "fork"}]}),
        line("user", "please run the migration before tests")])
    write_session(monkeypatch_dirs, "ddd", [  # the running retro: only text before the skill loaded counts
        line("user", "always pin the node version"),
        line("user", f"skill body {retro.SENTINEL}", isMeta=True),
        line("assistant", [{"type": "text", "text": "quoted after the retro started"}])])
    proposals = {"proposals": [
        {"id": "p1", "kind": "add", "evidence": [
            {"session": "aaa", "quote": "run the migration  before tests"},   # whitespace-folded match
            {"session": "bbb", "quote": "run the migration before tests"}]},
        {"id": "p2", "kind": "add", "evidence": [
            {"session": "aaa", "quote": "run the migration before tests"},
            {"session": "bbb", "quote": "a paraphrase that never happened"}]},
        {"id": "p3", "kind": "remove", "evidence": [
            {"session": "aaa", "quote": "run the migration before tests", "class": "violated"},
            {"session": "bbb", "quote": "run the migration before tests", "class": "violated"}]},
        {"id": "p4", "kind": "add", "evidence": [
            {"session": "aaa", "quote": "⟦retro: truncated⟧"}, {"session": "bbb", "quote": "migration"}]},
        {"id": "p6", "kind": "add", "evidence": [
            {"session": "current", "quote": "always pin the node version"}]},
        {"id": "p7", "kind": "add", "evidence": [
            {"session": "current", "quote": "quoted after the retro started"}]},
        {"id": "p5", "kind": "add", "evidence": [
            {"session": "aaa", "quote": "run the migration before tests"},
            {"session": "ccc", "quote": "run the migration before tests"}]},
    ]}
    pfile = os.path.join(tmp, "proposals.json")
    with open(pfile, "w") as f:
        json.dump(proposals, f)
    env = {**os.environ, "HOME": tmp, "CLAUDE_CONFIG_DIR": os.path.dirname(os.path.dirname(monkeypatch_dirs))}
    out = subprocess.run([sys.executable, os.path.join(HERE, "retro.py"), "gate", pfile, "--min-sessions", "2"],
                         capture_output=True, text=True, env=env, check=True).stdout
    res = {r["id"]: r for r in json.loads(out)["results"]}
    assert res["p6"]["verified_sessions"] and not res["p7"]["verified_sessions"], "current = the session running the retro"
    assert res["p1"]["pass"] and res["p1"]["verified_sessions"] == ["aaa", "bbb"]
    assert not res["p2"]["pass"] and res["p2"]["rejected"][0]["why"] == "quote not in session"
    assert not res["p3"]["pass"], "violated evidence must never justify a removal"
    assert not res["p4"]["pass"]
    assert not res["p5"]["pass"], "a fork must not corroborate the session it was forked from"


def run(argv):
    """Run retro.py in-process (so TMP_PREFIXES can be relaxed for a temp-dir fixture)."""
    buf = io.StringIO()
    sys.argv = ["retro.py", *argv]
    with contextlib.redirect_stdout(buf):
        retro.main()
    return json.loads(buf.getvalue())


def test_routes_sessions_by_their_own_repository(tmp):
    parent, nested, plain = (os.path.realpath(os.path.join(tmp, p)) for p in ("work", "work/api", "work/notes"))
    for d in (parent, nested, plain):
        os.makedirs(d, exist_ok=True)
    for repo in (parent, nested):
        subprocess.run(["git", "init", "-q", repo], check=True)
    store = os.path.join(tmp, "cfg2", "projects", "-x")
    os.makedirs(store)
    talk = lambda cwd, words: [line("user", words, cwd=cwd), line("user", words + " again", cwd=cwd)]
    write_session(store, "top", talk(parent, "the parent repo needs make build first"))
    write_session(store, "api", talk(os.path.join(nested, "src"), "the api repo pins node twenty"))
    write_session(store, "note", talk(plain, "a plain folder inside the parent"))  # inside work's repo: work's
    os.environ.update(HOME=tmp, CLAUDE_CONFIG_DIR=os.path.dirname(os.path.dirname(store)))
    retro.TMP_PREFIXES = ()

    m = run(["prepare", "--root", parent, "--out", os.path.join(tmp, "o1")])
    assert sorted(s["session"] for s in m["sessions"]) == ["note", "top"], m["sessions"]
    assert m["skipped"] == {"belongs to a nested project": 1}, m["skipped"]

    m = run(["prepare", "--all-projects", "--out", os.path.join(tmp, "o2")])
    by = {s["session"]: s for s in m["sessions"]}
    assert retro.git_root(os.path.expanduser(by["api"]["project"])) == nested
    assert retro.git_root(os.path.expanduser(by["top"]["project"])) == parent
    assert m["projects"][by["api"]["project"]]["write_to"].endswith("work/api/CLAUDE.md")
    open(os.path.join(nested, "CLAUDE.local.md"), "w").write("# mine\n")
    assert retro.memory_files(nested, user=False)["write_to"].endswith("work/api/CLAUDE.local.md")

    pfile = os.path.join(tmp, "routed.json")
    with open(pfile, "w") as f:
        json.dump({"proposals": [{"id": "x", "kind": "add", "project": nested, "evidence": [
            {"session": "api", "quote": "the api repo pins node twenty"},
            {"session": "top", "quote": "the parent repo needs make build first"}]}]}, f)
    r = run(["gate", pfile, "--min-sessions", "1"])["results"][0]
    assert r["pass"] and [x["why"] for x in r["rejected"]] == ["session belongs to another project"], r


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        sessions = os.path.join(tmp, "cfg", "projects", "-repo")
        os.makedirs(sessions)
        test_parses_turns_and_drops_injected_text(tmp)
        test_flags_sessions_that_loaded_the_skill(tmp)
        test_gate_counts_only_verified_quotes(tmp, sessions)
    with tempfile.TemporaryDirectory() as tmp:
        test_routes_sessions_by_their_own_repository(tmp)
    print("ok")
