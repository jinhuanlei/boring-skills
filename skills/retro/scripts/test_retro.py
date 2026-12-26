#!/usr/bin/env python3
"""Self-check for retro.py: event parsing, self-run detection, and the quote gate."""
import contextlib, io, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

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


def test_marks_failed_tool_calls(tmp):
    path = write_session(tmp, "s3", [
        line("assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": "rm -rf build"}}]),
        line("user", [{"type": "tool_result", "content": "Permission denied: rm -rf is blocked", "is_error": True}]),
        line("assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": "make clean"}}]),
        line("user", [{"type": "tool_result", "content": "cleaned"}]),
    ])
    events, meta = retro.read_session(path)
    assert [role for role, _ in events] == ["tool_use", "tool_error", "tool_use", "tool_result"], events
    meta["agent"] = "claude"
    trace = retro.distill(events, "s3", meta)
    assert "-> ⟦retro: failed⟧ Permission denied: rm -rf is blocked" in trace and "  -> cleaned" in trace

    for out, failed in (('{"output": "no such file", "metadata": {"exit_code": 1}}', True),
                        ('{"output": "ok", "metadata": {"exit_code": 0}}', False),
                        ("Exit code: 2\nWall time: 0.1 seconds\nOutput:\nboom", True),
                        ("Process exited with code 0", False), ("Exit code: 0\nok", False), ("plain text", False)):
        assert retro.codex_failed(out) is failed, out

    # A long trace keeps its failures from the elided middle, with the next attempt.
    filler = [("user", "x" * 3000)] * 40
    events = [*filler, ("tool_use", "Bash pnpm i"), ("tool_error", "pnpm: command not found"),
              ("tool_use", "Bash npm i"), ("tool_result", "added 3 packages"), *filler]
    trace = retro.distill(events, "s4", meta)
    assert len(trace) < retro.TRACE_CHARS * 1.3 and "middle elided" in trace
    assert "- tool: Bash pnpm i\n  -> ⟦retro: failed⟧ pnpm: command not found\n- tool: Bash npm i\n  -> added 3" in trace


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
    claude_md = os.path.join(os.path.dirname(os.path.dirname(monkeypatch_dirs)), "CLAUDE.md")
    proposals = {"proposals": [
        {"id": "p1", "kind": "add", "scope": "user", "target": claude_md, "evidence": [
            {"session": "aaa", "quote": "run the migration  before tests"},   # whitespace-folded match
            {"session": "bbb", "quote": "run the migration before tests"}]},
        {"id": "p2", "kind": "add", "scope": "user", "target": claude_md, "evidence": [
            {"session": "aaa", "quote": "run the migration before tests"},
            {"session": "bbb", "quote": "a paraphrase that never happened"}]},
        {"id": "p3", "kind": "remove", "scope": "user", "target": claude_md, "evidence": [
            {"session": "aaa", "quote": "run the migration before tests", "class": "violated"},
            {"session": "bbb", "quote": "run the migration before tests", "class": "violated"}]},
        {"id": "p4", "kind": "add", "scope": "user", "target": claude_md, "evidence": [
            {"session": "aaa", "quote": "⟦retro: truncated⟧"}, {"session": "bbb", "quote": "migration"}]},
        {"id": "p6", "kind": "add", "scope": "user", "target": claude_md, "evidence": [
            {"session": "current", "quote": "always pin the node version"}]},
        {"id": "p7", "kind": "add", "scope": "user", "target": claude_md, "evidence": [
            {"session": "current", "quote": "quoted after the retro started"}]},
        {"id": "p5", "kind": "add", "scope": "user", "target": claude_md, "evidence": [
            {"session": "aaa", "quote": "run the migration before tests"},
            {"session": "ccc", "quote": "run the migration before tests"}]},
    ]}
    pfile = os.path.join(tmp, "proposals.json")
    with open(pfile, "w") as f:
        json.dump(proposals, f)
    env = {**os.environ, "HOME": tmp, "CLAUDE_CONFIG_DIR": os.path.dirname(os.path.dirname(monkeypatch_dirs))}
    env["CLAUDE_CODE_SESSION_ID"] = "ddd"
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
    [local] = m["projects"][by["api"]["project"]]["write_to"]
    assert local.endswith("work/api/CLAUDE.local.md"), local
    open(os.path.join(nested, "CLAUDE.local.md"), "w").write("# mine\n")

    pfile = os.path.join(tmp, "routed.json")
    x = {"id": "x", "kind": "add", "scope": "project", "project": nested,
         "target": os.path.join(nested, "CLAUDE.local.md"), "evidence": [
             {"session": "api", "quote": "the api repo pins node twenty"},
             {"session": "top", "quote": "the parent repo needs make build first"}]}
    with open(pfile, "w") as f:
        json.dump({"proposals": [x, {**x, "id": "other", "target": os.path.join(nested, "README.md")}]}, f)
    r, held = run(["gate", pfile, "--min-sessions", "1"])["results"]
    assert r["pass"] and [x["why"] for x in r["rejected"]] == ["session belongs to another project"], r
    assert not held["pass"] and held["reason"] == "target is not a project memory file", held


def test_user_lessons_reach_every_installed_agent(tmp):
    cfg, codex = os.path.join(tmp, "claude"), os.path.join(tmp, "codex")
    store = os.path.join(cfg, "projects", "-x")
    os.makedirs(store)
    os.environ.update(HOME=tmp, CLAUDE_CONFIG_DIR=cfg, CODEX_HOME=codex)
    claude_md, agents, override = (os.path.join(cfg, "CLAUDE.md"), os.path.join(codex, "AGENTS.md"),
                                   os.path.join(codex, "AGENTS.override.md"))
    open(claude_md, "w").write("# mine\n- be brief\n")
    assert retro.user_files() == [claude_md], "Codex is not installed: nothing is created for it"
    os.makedirs(codex)
    assert retro.user_files() == [claude_md, agents]
    open(override, "w").close()
    assert retro.user_files() == [claude_md, agents], "Codex skips an empty override"
    open(override, "w").write("  \n")
    assert retro.user_files() == [claude_md, agents]
    open(override, "w").write("- local\n")
    assert retro.user_files() == [claude_md, override]
    assert retro.memory_files(None)["targets"] == [retro.shown(claude_md)], "Claude sessions never loaded Codex's file"

    write_session(store, "a", [line("user", "run the migration before tests")])
    pfile = os.path.join(tmp, "user.json")
    p = {"kind": "add", "scope": "user", "evidence": [{"session": "a", "quote": "run the migration before tests"}]}
    json.dump({"proposals": [{**p, "id": "codex", "target": override}, {**p, "id": "shadowed", "target": agents}]},
              open(pfile, "w"))
    ok, held = run(["gate", pfile, "--min-sessions", "1"])["results"]
    assert ok["pass"] and not held["pass"], (ok, held)

    open(claude_md, "w").write(f"# shared\n\n@{override}\n")
    assert retro.user_files() == [override]
    assert retro.memory_files(None)["targets"] == [retro.shown(claude_md), retro.shown(override)]
    os.remove(claude_md)
    os.symlink(override, claude_md)
    assert retro.user_files() == [override]
    del os.environ["CODEX_HOME"]

    repo = os.path.realpath(os.path.join(tmp, "repo"))
    subprocess.run(["git", "init", "-q", repo], check=True)
    for name in ("AGENTS.md", "CLAUDE.md"):
        open(os.path.join(repo, name), "w").write("- shared\n")
    claude_local, agents_local = (os.path.join(repo, n) for n in ("CLAUDE.local.md", "AGENTS.local.md"))
    blocked = lambda path: retro.target_blocked({"scope": "project", "target": path}, repo)
    names = lambda key: [os.path.basename(p) for p in retro.memory_files(repo, user=False)[key]]
    assert names("write_to") == ["CLAUDE.local.md"] and names("not_ignored") == ["CLAUDE.local.md"]
    assert names("targets") == [] and len(names("context")) == 2, "shared files are only read"
    assert blocked(os.path.join(repo, "CLAUDE.md")) and blocked(agents_local) and not blocked(claude_local)
    os.environ["CODEX_HOME"] = codex
    assert names("write_to") == ["CLAUDE.local.md", "AGENTS.local.md"] and not blocked(agents_local)
    open(os.path.join(repo, ".git", "info", "exclude"), "a").write("\nCLAUDE.local.md\n")
    assert names("not_ignored") == ["AGENTS.local.md"]
    open(agents_local, "w").write("- mine\n")
    assert names("targets") == [], "Claude sessions never loaded AGENTS.local.md"
    os.symlink(agents_local, claude_local)
    assert names("write_to") == ["AGENTS.local.md"] and names("targets") == ["CLAUDE.local.md", "AGENTS.local.md"]
    os.remove(claude_local)
    open(claude_local, "w").write("@AGENTS.md\n@AGENTS.local.md\n")  # what the save-rule skill leaves
    assert names("write_to") == ["AGENTS.local.md"], "Claude already gets it through the import"
    del os.environ["CODEX_HOME"]

    # localMode off: the shared files take the lessons, and none of them is hidden from git.
    os.remove(claude_local)
    os.makedirs(os.path.join(tmp, ".config", "retro"))
    config = os.path.join(tmp, ".config", "retro", "config.json")
    json.dump({"localMode": False}, open(config, "w"))
    assert names("write_to") == ["CLAUDE.md", "AGENTS.md"] and names("not_ignored") == []
    assert not blocked(os.path.join(repo, "CLAUDE.md")) and not blocked(os.path.join(repo, "AGENTS.md"))
    open(os.path.join(repo, "CLAUDE.md"), "w").write("<!-- pointer -->\n\n@./AGENTS.md\n")
    assert names("write_to") == ["AGENTS.md"]
    os.remove(os.path.join(repo, "CLAUDE.md"))
    assert names("write_to") == ["AGENTS.md"], "an AGENTS.md-only project gets no new CLAUDE.md"
    os.remove(os.path.join(repo, "AGENTS.md"))
    assert names("write_to") == ["CLAUDE.md"]
    os.environ["CODEX_HOME"] = codex
    assert names("write_to") == ["CLAUDE.md", "AGENTS.md"]
    del os.environ["CODEX_HOME"]
    json.dump({"localMode": "no"}, open(config, "w"))
    try:
        retro.memory_files(repo, user=False)
        raise AssertionError("a localMode that is not a boolean must stop the script")
    except SystemExit:
        pass


def test_machine_without_claude_code_gets_only_agents_files(tmp):
    cfg, codex, repo = (os.path.join(os.path.realpath(tmp), n) for n in ("claude", "codex", "repo"))
    os.makedirs(cfg)  # a config folder with no sessions, as a skill installer can leave it
    subprocess.run(["git", "init", "-q", repo], check=True)
    os.environ.update(HOME=tmp, CLAUDE_CONFIG_DIR=cfg, CODEX_HOME=codex)
    agents = os.path.join(codex, "AGENTS.md")
    assert retro.user_files() == [agents], "AGENTS.md is the fallback even when Codex has no folder yet"
    os.makedirs(codex)
    for f in (os.path.join(cfg, "CLAUDE.md"), os.path.join(repo, "CLAUDE.md"), os.path.join(repo, "CLAUDE.local.md")):
        open(f, "w").write("- stale\n")
    assert retro.user_files() == [agents]
    names = lambda: [os.path.basename(p) for p in retro.memory_files(repo, user=False)["write_to"]]
    blocked = lambda n: retro.target_blocked({"scope": "project", "target": os.path.join(repo, n)}, repo)
    assert names() == ["AGENTS.local.md"] and not blocked("AGENTS.local.md")
    assert blocked("CLAUDE.local.md") and blocked("CLAUDE.md")
    os.makedirs(os.path.join(tmp, ".config", "retro"))
    json.dump({"localMode": False}, open(os.path.join(tmp, ".config", "retro", "config.json"), "w"))
    assert names() == ["AGENTS.md"] and not blocked("AGENTS.md")
    assert blocked("CLAUDE.local.md") and blocked("CLAUDE.md")
    del os.environ["CODEX_HOME"]


def call(url, body=None, **headers):
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def start_review(path, env):
    """A running `review`, and the address it wrote."""
    url_file = os.path.splitext(path)[0] + ".url"
    if os.path.exists(url_file):  # an earlier run's address must not be mistaken for this one's
        os.remove(url_file)
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "retro.py"), "review", path, "--no-open", "--timeout", "30"],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(200):
        if os.path.exists(url_file) and open(url_file).read().endswith("\n"):
            return proc, open(url_file).read().strip()
        assert proc.poll() is None, proc.stderr.read()
        time.sleep(0.05)
    proc.kill()
    raise AssertionError("review never wrote its address")


def test_review_page_collects_only_the_users_choices(tmp):
    tmp = os.path.realpath(tmp)
    cfg = os.path.join(tmp, "claude")
    store = os.path.join(cfg, "projects", "-x")
    os.makedirs(store)
    claude_md = os.path.join(cfg, "CLAUDE.md")
    open(claude_md, "w").write("- run tests with make\n")
    said_it = "run the tests with make test <img src=x>"
    for sid in ("a", "b"):
        write_session(store, sid, [line("user", said_it)])
    env = {**os.environ, "HOME": tmp, "CLAUDE_CONFIG_DIR": cfg}
    evidence = [{"session": s, "quote": said_it} for s in ("a", "b")]
    p = {"kind": "rewrite", "scope": "user", "target": claude_md, "old": "- run tests with make",
         "text": "- run tests with `make test`", "why": "Tests ran the wrong way twice.", "evidence": evidence}
    path = os.path.join(tmp, "proposals.json")
    json.dump({"proposals": [{**p, "id": "p1"}, {**p, "id": "stale", "old": "- never written"},
                             {**p, "id": "thin", "evidence": evidence[:1]}]}, open(path, "w"))

    proc, url = start_review(path, env)
    base = url.rsplit("/", 2)[0]
    status, page = call(url)
    assert status == 200 and b"innerHTML" not in page, "session text must never be parsed as HTML"
    data = json.loads(call(url + "data")[1])
    assert [i["id"] for i in data["items"]] == ["p1"] and [h["id"] for h in data["held"]] == ["stale", "thin"], data
    [item_shown] = data["items"]
    assert item_shown["default"] == "reject" and item_shown["quotes"][0]["quote"] == said_it
    assert item_shown["why"] == p["why"] and item_shown["quotes"][0]["who"] == "user"
    assert [c["old"] for c in item_shown["edits"]["accept"]] == ["- run tests with make"]
    assert item_shown["edits"]["reject"] == []
    assert item_shown["choices"] == ["accept", "reject", "discuss"] and item_shown["edits"]["discuss"] == []

    accept = {"choices": {"p1": "accept"}}
    assert call(base + "/wrong/data")[0] == 404 and call(url + "data", Host="evil.example")[0] == 403
    assert call(url + "submit", accept)[0] == 403, "no Origin"
    assert call(url + "submit", accept, Origin="http://evil.example")[0] == 403
    assert call(base + "/wrong/submit", accept, Origin=base)[0] == 403
    assert call(url + "submit", {"choices": {"stale": "accept"}}, Origin=base)[0] == 400, "held"
    assert call(url + "submit", {"choices": {"p1": "maybe"}}, Origin=base)[0] == 400
    assert proc.poll() is None, "a refused request must not end the review"
    assert call(url + "submit", accept, Origin=base)[0] == 200
    out, err = proc.communicate(timeout=10)
    assert proc.returncode == 0, err
    decisions = os.path.join(tmp, "proposals.decisions.json")
    result = json.loads(out)
    assert result == json.load(open(decisions)) and result["choices"] == {"p1": "accept"}
    assert [c["new"] for c in result["changes"]["p1"]] == ["- run tests with `make test`"]
    assert open(claude_md).read() == "- run tests with make\n", "the page never edits files"

    mute = os.path.join(tmp, "mute.json")
    json.dump({"proposals": [{**p, "id": "p1", "why": " "}]}, open(mute, "w"))
    refused = subprocess.run([sys.executable, os.path.join(HERE, "retro.py"), "review", mute, "--no-open"],
                             env=env, capture_output=True, text=True, timeout=30)
    assert refused.returncode != 0 and "need `why`" in refused.stderr, refused.stderr

    # Another retro writes the same rule while this page is open: it is not written twice.
    longer = {**p, "id": "p1", "text": "- run tests with make test"}  # `old` is part of it
    twice = os.path.join(tmp, "twice.json")
    json.dump({"proposals": [longer]}, open(twice, "w"))
    proc, url = start_review(twice, env)
    open(claude_md, "w").write("- run tests with make test\n")
    assert call(url + "submit", accept, Origin=url.rsplit("/", 2)[0])[0] == 200
    result = json.loads(proc.communicate(timeout=10)[0])
    assert result["changes"] == {} and result["held"] == [{"id": "p1", "reason": "every file already says it"}], result
    open(claude_md, "w").write("- run tests with make\n")

    # Talk it over in chat: nothing is planned, and the id is reported for the session to ask.
    proc, url = start_review(path, env)
    origin = url.rsplit("/", 2)[0]
    asked = {"choices": {"p1": "discuss"}, "notes": {"p1": "  is this a one-off?  "}}
    assert call(url + "submit", {"choices": {"p1": "accept"}, "notes": {"p1": "x"}}, Origin=origin)[0] == 400, \
        "a note only goes with Talk it over"
    assert call(url + "submit", {**asked, "notes": {"p1": "x" * 4001}}, Origin=origin)[0] == 400
    assert call(url + "submit", asked, Origin=origin)[0] == 200
    result = json.loads(proc.communicate(timeout=10)[0])
    assert result["discuss"] == ["p1"] and result["changes"] == {}, result
    assert result["notes"] == {"p1": "is this a one-off?"}, result

    late = subprocess.run([sys.executable, os.path.join(HERE, "retro.py"), "review", path, "--no-open", "--timeout", "1"],
                          env=env, capture_output=True, text=True)
    assert late.returncode != 0 and "nothing is accepted" in late.stderr, late.stderr
    assert not os.path.exists(decisions), "an earlier run's answers must not survive"


def test_project_edits_skip_the_page(tmp):
    tmp = os.path.realpath(tmp)
    repo, cfg = os.path.join(tmp, "repo"), os.path.join(tmp, "claude")
    sessions = os.path.join(cfg, "projects", "-x")
    os.makedirs(sessions)
    subprocess.run(["git", "init", "-q", repo], check=True)
    write_session(sessions, "a", [line("user", "use pnpm here", cwd=repo)])
    env = {**os.environ, "HOME": tmp, "CLAUDE_CONFIG_DIR": cfg, "CODEX_HOME": os.path.join(tmp, "no-codex")}
    p = {"id": "p1", "kind": "add", "scope": "project", "project": repo, "target": os.path.join(repo, "CLAUDE.local.md"),
         "text": "- use pnpm", "why": "npm was used.", "evidence": [{"session": "a", "quote": "use pnpm here"}]}
    path = os.path.join(tmp, "proposals.json")
    args = [sys.executable, os.path.join(HERE, "retro.py"), "review", path, "--min-sessions", "1", "--no-open", "--timeout", "1"]
    def review(proposal):
        json.dump({"proposals": [proposal]}, open(path, "w"))
        return subprocess.run(args, env=env, capture_output=True, text=True, timeout=30)
    done = review(p)
    assert done.returncode == 0 and "review: http" not in done.stderr, done.stderr
    result = json.loads(done.stdout)
    assert result["auto"] == ["p1"] and list(result["changes"]) == ["p1"], result

    # A user-level file is the user's call.
    asked = review({**p, "scope": "user", "target": os.path.join(cfg, "CLAUDE.md")})
    assert asked.returncode != 0 and "nothing is accepted" in asked.stderr, asked.stderr

    os.makedirs(os.path.join(tmp, ".config", "retro"))
    open(os.path.join(tmp, ".config", "retro", "config.json"), "w").write('{"autoApplyProjectEdits": false}')
    off = review(p)
    assert off.returncode != 0 and "nothing is accepted" in off.stderr, off.stderr


def test_review_holds_changed_plan(tmp):
    home = Path(tmp).resolve()
    repo, cfg = home / "repo", home / "claude"
    store = cfg / "projects/repo"
    store.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    env = {**os.environ, "HOME": str(home), "CLAUDE_CONFIG_DIR": str(cfg), "CODEX_HOME": str(home / "no-codex")}
    (repo / "AGENTS.md").write_text("- shared instructions\n")
    local, global_rule = repo / "CLAUDE.local.md", cfg / "CLAUDE.md"
    global_rule.write_text("- global instructions\n")
    quote = "this repo uses pnpm for installs"
    for sid in ("a", "b"):
        write_session(store, sid, [line("user", quote, cwd=str(repo))])
    plan = {"kind": "add", "scope": "project", "project": str(repo), "target": str(local),
            "id": "project", "text": "- use pnpm", "why": "npm was used.",
            "evidence": [{"session": sid, "quote": quote} for sid in ("a", "b")]}
    user = {**plan, "id": "user", "scope": "user", "target": str(global_rule), "text": "- another lesson"}
    proposals = home / "proposals.json"
    proposals.write_text(json.dumps({"proposals": [plan, user]}))
    preview = subprocess.run([sys.executable, os.path.join(HERE, "retro.py"), "review", str(proposals), "--plan"],
                             env=env, capture_output=True, text=True, check=True, timeout=10)
    unapproved = json.loads(preview.stdout)
    assert unapproved["auto"] == ["project"] and len(unapproved["items"]) == 2
    assert any(c["new"] == "@./AGENTS.md" for c in unapproved["items"][0]["edits"]["accept"])
    assert not (home / "proposals.decisions.json").exists() and not (home / "proposals.url").exists()
    for redirect in (False, True):
        local.write_text("@./AGENTS.md\n")
        proc, url = start_review(str(proposals), env)
        assert [i["id"] for i in json.loads(call(url + "data")[1])["items"]] == ["user"]
        local.unlink()
        if redirect:
            local.symlink_to(global_rule)
        assert call(url + "submit", {"choices": {"user": "reject"}}, Origin=url.rsplit("/", 2)[0])[0] == 200
        out, err = proc.communicate(timeout=10)
        assert proc.returncode == 0, err
        result = json.loads(out)
        assert result["changes"] == {} and [item["id"] for item in result["held"]] == ["project"], result


def item(payload, kind="response_item"):
    return json.dumps({"type": kind, "timestamp": "2026-12-01T00:00:00Z", "payload": payload})


def message(role, text):
    return item({"type": "message", "role": role,
                 "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": text}]})


def said(text, paginated=False):
    """A real user turn: the raw message Codex sends the model, and the event saying who typed it."""
    event = ({"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": text}]}}
             if paginated else {"type": "user_message", "message": text})
    return [message("user", text), item(event, "event_msg")]


def test_reads_codex_sessions(tmp):
    tmp = os.path.realpath(tmp)  # macOS temp dirs are symlinks; `shown` compares with HOME
    cfg, codex = os.path.join(tmp, "claude"), os.path.join(tmp, "codex")
    repo = os.path.realpath(os.path.join(tmp, "repo"))
    store, days = os.path.join(cfg, "projects", "-x"), os.path.join(codex, "sessions", "2026", "12", "01")
    archive = os.path.join(codex, "archived_sessions")
    for d in (store, days, archive):
        os.makedirs(d)
    subprocess.run(["git", "init", "-q", repo], check=True)
    os.environ.update(HOME=tmp, CLAUDE_CONFIG_DIR=cfg, CODEX_HOME=codex)
    retro.TMP_PREFIXES = ()
    for f in (os.path.join(cfg, "CLAUDE.md"), os.path.join(codex, "AGENTS.md"),
              os.path.join(repo, "CLAUDE.md"), os.path.join(repo, "AGENTS.md")):
        open(f, "w").write("- rule\n")

    def rollout(thread, lines, folder=days, **extra):
        meta = item({"id": thread, "cwd": repo, "source": "cli", **extra}, "session_meta")
        return write_session(folder, f"rollout-2026-12-01T00-00-00-{thread}", [meta, *lines])

    injected = message("user", "# AGENTS.md instructions for repo\n<INSTRUCTIONS>\nalways indent with tabs\n</INSTRUCTIONS>")
    legacy = rollout("t1", [
        injected,
        *said("## Active file: a.py\n## My request for Codex:\nrun the migration before tests"),
        message("assistant", "Running it now."),
        item({"type": "function_call", "name": "exec_command", "arguments": '{"cmd": "make"}'}),
        item({"type": "function_call_output", "output": [{"type": "input_text", "text": "migration missing"}]}),
        message("user", "<skill>\n<name>mine</name>\n<path>/x</path>\nbody\n</skill>"),
        "not json", item({"type": "message", "role": "user", "content": ["junk"]}),
        *said("and pin the node version")])
    events, meta = retro.read_codex_session(legacy)
    assert events == [("user", "run the migration before tests"), ("assistant", "Running it now."),
                      ("tool_use", 'exec_command {"cmd": "make"}'), ("tool_result", "migration missing"),
                      ("user", "and pin the node version")], events
    assert meta["cwd"] == repo and meta["skills"] == {"mine"} and not meta["self"] and not meta["internal"]

    nested = Path(repo, "app", "src")
    nested.mkdir(parents=True)
    (nested.parent / "AGENTS.md").write_text("hidden")
    (nested.parent / "AGENTS.override.md").write_text("app instructions")
    (nested / "AGENTS.md").write_text("src instructions")
    rollout("t2", [*said("you skipped the migration before tests", True), *said("again, run it first", True)],
            cwd=str(nested))
    rollout("t3", [*said("run the migration before tests"), *said("fork turn")], forked_from_id="t1")
    rollout("t4", [*said("subagent prompt one"), *said("subagent prompt two")],
            source={"subagent": {"thread_spawn": {"parent_thread_id": "t1"}}})
    rollout("t5", [*said("an archived turn"), *said("another archived turn")], folder=archive)
    rollout("t6", [*said("always pin the node version"), *said("thanks"),
                   message("user", f"<skill>\n<name>retro</name>\n{retro.SENTINEL}\n</skill>"),
                   message("assistant", "quoted after the retro started")])
    open(os.path.join(days, "rollout-2026-12-01T00-00-00-t7.jsonl.zst"), "w").write("x")
    talk = lambda words: [line("user", words, cwd=repo), line("user", words + " again", cwd=repo)]
    write_session(store, "c1", talk("claude also forgot the migration before tests"))

    def prepare(source):
        m = run(["prepare", "--root", repo, "--source", source, "--out", os.path.join(tmp, source)])
        return m, {s["session"].rsplit("-", 1)[-1]: s for s in m["sessions"]}

    m, by = prepare("all")
    assert len(by) == 5 and "c1" in by and "t4" not in by and ("t1" in by) != ("t3" in by), by.keys()
    assert m["skipped"] == {"compressed Codex session, not read": 1, "Codex subagent or internal session": 1,
                            "fork/resume/compact copy": 1}, m["skipped"]
    loaded = lambda sid: {f.replace("~/", "") for f in by[sid]["memory_files"]}
    assert loaded("t2") == {"codex/AGENTS.md", "repo/AGENTS.md", "repo/app/AGENTS.override.md",
                            "repo/app/src/AGENTS.md"}, loaded("t2")
    assert "repo/app/src/AGENTS.md" not in loaded("t5")
    assert by["t2"]["source"] == "codex" and by["c1"]["source"] == "claude"
    assert not any("codex" in f for f in loaded("c1"))
    assert set(prepare("claude")[1]) == {"c1"} and "c1" not in prepare("codex")[1]
    override = Path(repo, "AGENTS.override.md")
    override.write_text("Codex only")
    _, by = prepare("all")
    assert "repo/AGENTS.override.md" in loaded("t2") and "repo/AGENTS.md" not in loaded("t2")
    assert "repo/AGENTS.override.md" not in loaded("c1")
    override.unlink()

    ids = {s["session"].rsplit("-", 1)[-1]: s["session"] for s in m["sessions"]}
    ids.update(t1="rollout-2026-12-01T00-00-00-t1", t4="rollout-2026-12-01T00-00-00-t4")
    target = os.path.join(codex, "AGENTS.md")
    add = lambda pid, *ev: {"id": pid, "kind": "add", "scope": "user", "target": target,
                            "evidence": [{"session": s, "quote": q} for s, q in ev]}
    pfile = os.path.join(tmp, "codex.json")
    json.dump({"proposals": [
        add("both", ("c1", "forgot the migration before tests"), (ids["t2"], "skipped the migration before tests")),
        add("injected", (ids["t1"], "always indent with tabs")),
        add("sub", (ids["t4"], "subagent prompt one")),
        add("now", ("current", "always pin the node version")),
        add("after", ("current", "quoted after the retro started")),
    ]}, open(pfile, "w"))
    os.environ["CODEX_THREAD_ID"] = "t6"
    res = {r["id"]: r for r in run(["gate", pfile, "--min-sessions", "1"])["results"]}
    assert res["both"]["pass"] and len(res["both"]["verified_sessions"]) == 2, res["both"]
    assert res["now"]["pass"] and not res["after"]["pass"], res
    assert not res["injected"]["pass"], "injected AGENTS.md text is not something the user said"
    assert res["sub"]["rejected"][0]["why"] == "session not found", res["sub"]
    os.environ["CODEX_THREAD_ID"] = "t2"
    try:
        run(["gate", pfile, "--min-sessions", "1"])
        raise AssertionError("a different thread must never pass as current")
    except SystemExit as error:
        assert "current session" in str(error)
    del os.environ["CODEX_HOME"], os.environ["CODEX_THREAD_ID"]


def test_codex_command_events(tmp):
    def execution(identifier, code, output):
        command = {"type": "CommandExecution", "id": identifier, "command": ["make", identifier],
                   "exit_code": code, "status": "failed" if code else "completed", "aggregated_output": output}
        return item({"type": "item_completed", "item": command}, "event_msg")

    legacy = "Chunk ID: abc\nWall time: 0.1 seconds\nProcess exited with code 1\nOutput:\nmissing compiler"
    success = "Wall time: 0.1 seconds\nProcess exited with code 0\nOutput:\nProcess exited with code 1"
    response = "Exit code: 2\nmissing compiler (as seen by the model)"
    path = write_session(tmp, "commands", [
        execution("build", 2, "missing compiler"),
        item({"type": "function_call_output", "call_id": "build", "output": response}),
        execution("check", 0, "ok"),
        item({"type": "function_call_output", "call_id": "check", "output": success}),
        execution("test", 1, "missing test runner"),
        item({"type": "function_call_output", "call_id": "late", "output": "no test configuration"}),
        execution("late", 1, ""),
        item({"type": "function_call_output", "call_id": "legacy", "output": legacy}),
        item({"type": "custom_tool_call_output", "call_id": "wrapper", "output": "batch result"}),
        item({"type": "function_call_output", "output": '{"exit_code":1,"output":"legacy failure"}'}),
        message("user", retro.SENTINEL),
        execution("later", 3, "after retro"),
    ])
    events, meta = retro.read_codex_session(path)
    assert [text for role, text in events if role == "tool_error"] == [
        "missing compiler", "missing test runner", "no test configuration", legacy,
        '{"exit_code":1,"output":"legacy failure"}']
    assert response.replace("\n", " ") in retro.full_text(events)
    trace = retro.distill(events, "commands", {**meta, "agent": "codex"})
    assert "make test\n  -> ⟦retro: failed⟧ missing test runner" in trace
    assert trace.count("⟦retro: failed⟧") == 5 and "as seen by the model" not in trace
    assert "after retro" not in trace


def test_project_instruction_routing(tmp):
    home = Path(tmp).resolve()
    repo, codex, claude = home / "repo", home / "codex", home / "claude"
    os.environ.update(HOME=str(home), CODEX_HOME=str(codex), CLAUDE_CONFIG_DIR=str(claude))
    (claude / "projects").mkdir(parents=True)
    codex.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "AGENTS.md").write_text("shared instructions")
    local = repo / "CLAUDE.local.md"
    proposal = {"kind": "add", "scope": "project", "target": str(local), "text": "run make test"}
    changes, error = retro.planned_changes(proposal, str(repo))
    assert not error and [c["new"] for c in changes if c["file"] == str(local)] == ["run make test", "@./AGENTS.md"]
    assert any(c["new"] == retro.POINTER for c in changes)
    package = repo / "package"
    package.mkdir()
    (package / "AGENTS.md").write_text("- package instructions\n")
    (repo / ".git/info/exclude").write_text("/package/\n")
    changes, error = retro.planned_changes(proposal, str(repo))
    assert changes is None and "package/AGENTS.md" in error
    (package / "CLAUDE.md").write_text("@./AGENTS.md\n")
    assert retro.planned_changes(proposal, str(repo))[1] is None
    local.write_text("@./AGENTS.md\n")
    changes, _ = retro.planned_changes(proposal, str(repo))
    assert not any(c["new"] == "@./AGENTS.md" for c in changes)
    agents_local = repo / "AGENTS.local.md"
    agents_local.write_text("- keep this\n")
    local.write_text("@./AGENTS.local.md\n- old local rule\n")
    replace = {**proposal, "kind": "rewrite", "old": "- old local rule", "text": "- new local rule"}
    assert retro.target_blocked(proposal, str(repo))
    assert not retro.target_blocked(replace, str(repo))
    assert retro.planned_changes(replace, str(repo)) == ([
        {"file": str(local), "old": "- old local rule", "new": "- new local rule"}], None)
    local.unlink()
    (repo / "CLAUDE.md").symlink_to("AGENTS.md")
    changes, _ = retro.planned_changes(proposal, str(repo))
    assert not any(c["new"] == "@./AGENTS.md" for c in changes)
    (repo / "CLAUDE.md").unlink()
    config = home / ".config/retro/config.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"localMode":false}')
    override = repo / "AGENTS.override.md"
    override.touch()
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/AGENTS.md", "~/repo/AGENTS.override.md"]
    assert "~/repo/AGENTS.md" not in retro.codex_memory_files(str(repo))
    shared = repo / "CLAUDE.md"
    shared.write_text("@./AGENTS.override.md\n- harmful shared rule\n")
    remove = {**proposal, "target": str(shared), "kind": "remove", "old": "- harmful shared rule"}
    assert not retro.target_blocked(remove, str(repo))
    assert retro.planned_changes(remove, str(repo)) == ([
        {"file": str(shared), "old": "- harmful shared rule", "new": ""}], None)
    assert retro.target_blocked({**remove, "target": str(agents_local)}, str(repo))
    shared.unlink()
    dot = repo / ".claude"
    dot.mkdir()
    (dot / "CLAUDE.md").write_text("- custom Claude instructions\n")
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/.claude/CLAUDE.md", "~/repo/AGENTS.override.md"]
    (dot / "CLAUDE.md").unlink()
    local.write_text("- private Claude instructions\n")
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/CLAUDE.md", "~/repo/AGENTS.override.md"]
    local.unlink()
    (repo / "AGENTS.md").unlink()
    (dot / "AGENTS.md").write_text("- shared fallback instructions\n")
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/.claude/AGENTS.md", "~/repo/AGENTS.override.md"]
    (repo / "AGENTS.md").write_text("- shared instructions\n")
    (claude / "projects").rmdir()
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/AGENTS.override.md"]
    proposal["target"] = str(override)
    assert retro.planned_changes(proposal, str(repo))[0][0]["file"] == str(override)
    override.unlink()
    assert retro.planned_changes(proposal, str(repo))[0] is None
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/AGENTS.md"]
    del os.environ["CODEX_HOME"]


def test_global_claude_file_does_not_disable_project_fallback(tmp):
    home = Path(tmp).resolve()
    repo, codex, claude = home / "repo", home / "codex", home / ".claude"
    os.environ.update(HOME=str(home), CODEX_HOME=str(codex))
    os.environ.pop("CLAUDE_CONFIG_DIR", None)
    (claude / "projects").mkdir(parents=True)
    (claude / "CLAUDE.md").write_text("- global rules\n")
    codex.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "AGENTS.md").write_text("- shared rules\n")
    local = repo / "CLAUDE.local.md"
    proposal = {"kind": "add", "scope": "project", "target": str(local), "text": "- run make test"}

    changes, error = retro.planned_changes(proposal, str(repo))
    assert error is None and any(c["new"] == "@./AGENTS.md" for c in changes), (changes, error)
    nested = repo / "package"
    nested.mkdir()
    (nested / "AGENTS.md").write_text("- nested rules\n")
    assert retro.planned_changes(proposal, str(repo))[0] is None
    (nested / "AGENTS.md").unlink()

    dependencies = repo / "node_modules/acme"
    dependencies.mkdir(parents=True)
    (dependencies / "AGENTS.md").write_text("- third-party rules\n")
    (repo / ".git/info/exclude").write_text("/node_modules/\n")
    checkout = repo / ".claude/worktrees/fixture"
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    (checkout / "AGENTS.md").write_text("- independent checkout rules\n")
    assert retro.planned_changes(proposal, str(repo))[1] is None

    config = home / ".config/retro/config.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"localMode": false}')
    assert retro.memory_files(str(repo))["write_to"] == ["~/repo/AGENTS.md"]
    del os.environ["CODEX_HOME"]


def test_same_name_skills(tmp):
    home = Path(tmp).resolve()
    repo, codex, claude = home / "repo", home / "codex", home / "claude"
    os.environ.update(HOME=str(home), CODEX_HOME=str(codex), CLAUDE_CONFIG_DIR=str(claude))
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    paths = [repo / folder / "skills/check/SKILL.md" for folder in (".agents", ".claude")]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_text("fixture")
    assert len(retro.skills(str(repo))["check"]["copies"]) == 2
    days = codex / "sessions/2026/12/01"
    days.mkdir(parents=True)
    store = claude / "projects/repo"
    store.mkdir(parents=True)
    quote = "the check missed a broken build"
    write_session(days, "rollout-test", [item({"cwd": str(repo), "id": "test"}, "session_meta"),
                  message("user", f"<skill><name>check</name><path>{paths[0]}</path></skill>"), *said(quote)])
    write_session(store, "claude", [line("user", "<command-name>/check</command-name>" + quote, cwd=str(repo))])
    for path, expected in zip(paths, ["rollout-test", "claude"]):
        proposal = {"kind": "add", "scope": "skill", "project": str(repo), "skill": "check", "target": str(path),
                    "evidence": [{"session": sid, "quote": quote} for sid in ("rollout-test", "claude")]}
        [result] = retro.run_gate([proposal], 1)
        assert result["pass"] and result["verified_sessions"] == [expected], result
        assert not retro.run_gate([proposal], 2)[0]["pass"]
    other = home / ".agents/skills/check/SKILL.md"
    other.parent.mkdir(parents=True)
    other.write_text("fixture")
    write_session(days, "rollout-ambiguous", [item({"cwd": str(repo), "id": "ambiguous"}, "session_meta"),
                  message("user", f"<skill><name>check</name><path>{other}</path></skill>"), *said(quote),
                  message("user", f"<skill><name>check</name><path>{paths[0]}</path></skill>")])
    ambiguous = {**proposal, "target": str(paths[0]), "evidence": [{"session": "rollout-ambiguous", "quote": quote}]}
    assert not retro.run_gate([ambiguous], 1)[0]["pass"]
    other.unlink()
    paths[1].unlink()
    paths[1].parent.rmdir()
    paths[1].parent.symlink_to(paths[0].parent)
    assert set(retro.skills(str(repo))["check"]["agents"]) == {"claude", "codex"}
    assert retro.run_gate([proposal], 2)[0]["pass"]
    del os.environ["CODEX_HOME"]


def test_edits_only_skills_the_user_owns(tmp):
    cfg = os.path.join(tmp, "cfg3")
    store, skill_dir = os.path.join(cfg, "projects", "-x"), os.path.join(cfg, "skills")
    own, market = os.path.realpath(os.path.join(tmp, "own")), os.path.join(cfg, "plugins", "market")
    for repo in (own, market):
        subprocess.run(["git", "init", "-q", repo], check=True)
    for d in (store, os.path.join(tmp, ".agents"), os.path.join(tmp, ".config", "retro")):
        os.makedirs(d, exist_ok=True)

    def skill(name, home, link=True):
        os.makedirs(os.path.join(home, name))
        open(os.path.join(home, name, "SKILL.md"), "w").write(f"# {name}\n")
        if link:
            os.makedirs(skill_dir, exist_ok=True)
            os.symlink(os.path.join(home, name), os.path.join(skill_dir, name))
    vendor = os.path.join(own, "vendor")
    for name in ("mine", "locked", "excluded"):
        skill(name, own)  # all in a git repo, so each denial below has one cause
    skill("bundled", vendor)
    skill("plug", market)
    skill("plain", skill_dir, link=False)
    json.dump({"skills": {"locked": {"source": "someone/skills"}}}, open(os.path.join(tmp, ".agents", ".skill-lock.json"), "w"))
    json.dump({"exclude": ["excluded", vendor]}, open(os.path.join(tmp, ".config", "retro", "config.json"), "w"))
    os.environ.update(HOME=tmp, CLAUDE_CONFIG_DIR=cfg)

    inv = retro.skills(None)
    assert {n for n, s in inv.items() if s["editable"]} == {"mine"}, inv
    assert "someone/skills" in inv["locked"]["why"] and "plugin" in inv["plug"]["why"]
    assert "exclude" in inv["excluded"]["why"] and "exclude" in inv["bundled"]["why"] and "git" in inv["plain"]["why"]
    bad = os.path.join(tmp, ".config", "retro", "config.json")
    good = open(bad).read()
    for broken in ("{not json", "[]", '{"include": "~/own"}', '{"exclude": [1]}'):
        open(bad, "w").write(broken)
        try:
            retro.skills(None)
            raise AssertionError(f"a broken config must stop the script: {broken}")
        except SystemExit:
            pass

    # include replaces the git rule, by folder or name, and never beats the other denials.
    json.dump({"include": [skill_dir, own, market, "locked"], "exclude": ["excluded"]}, open(bad, "w"))
    inv = retro.skills(None)
    assert {n for n, s in inv.items() if s["editable"]} == {"mine", "bundled", "plain"}, inv
    assert inv["plain"]["rule"] == "include" and "undone" in inv["plain"]["warning"] and "warning" not in inv["mine"]
    json.dump({"include": []}, open(bad, "w"))
    assert not any(s["editable"] for s in retro.skills(None).values())
    json.dump({"include": ["mine"]}, open(bad, "w"))
    inv = retro.skills(None)
    assert inv["mine"]["editable"] and "include" in inv["bundled"]["why"], inv
    open(bad, "w").write(good)
    assert retro.skills(None)["mine"]["rule"] == "git"

    used = lambda sid, words, name: write_session(store, sid, [
        line("user", words, cwd=tmp),
        line("assistant", [{"type": "tool_use", "name": "Skill", "input": {"skill": name}}], cwd=tmp)])
    used("u1", "the mine skill skipped the dry run", "mine")
    used("u2", "the mine skill skipped the dry run again", "mine")
    write_session(store, "u3", [line("user", "<command-name>/locked</command-name> the locked skill was wrong", cwd=tmp)])
    write_session(store, "u4", [line("user", "the mine skill skipped the dry run too", cwd=tmp)])
    ev = lambda *sids: [{"session": s, "quote": "skill skipped the dry run"} for s in sids]
    pfile = os.path.join(tmp, "skills.json")
    json.dump({"proposals": [
        {"id": "ok", "kind": "add", "scope": "skill", "skill": "mine", "target": os.path.join(own, "mine", "SKILL.md"),
         "evidence": ev("u1", "u2", "u4")},
        {"id": "locked", "kind": "add", "scope": "skill", "skill": "locked", "target": os.path.join(own, "locked", "SKILL.md"),
         "evidence": [{"session": "u3", "quote": "the locked skill was wrong"}]},
        {"id": "sneak", "kind": "add", "scope": "user", "target": os.path.join(skill_dir, "plug", "SKILL.md"),
         "evidence": ev("u1", "u2")},
        {"id": "cache", "kind": "add", "scope": "user", "target": os.path.join(cfg, "plugins", "cache", "x", "SKILL.md"),
         "evidence": ev("u1", "u2")},
        {"id": "unscoped", "kind": "add", "target": os.path.join(own, "mine", "SKILL.md"), "evidence": ev("u1", "u2")},
        {"id": "astray", "kind": "add", "scope": "skill", "skill": "mine", "target": os.path.join(cfg, "CLAUDE.md"),
         "evidence": ev("u1", "u2")},
    ]}, open(pfile, "w"))
    res = {r["id"]: r for r in run(["gate", pfile, "--min-sessions", "2"])["results"]}
    assert res["ok"]["pass"] and [x["why"] for x in res["ok"]["rejected"]] == ["session never used skill 'mine'"], res["ok"]
    assert not res["locked"]["pass"] and "someone/skills" in res["locked"]["reason"]
    for held in ("sneak", "cache", "unscoped"):  # no scope label reaches a file outside its own set
        assert not res[held]["pass"] and res[held]["reason"], res[held]
    assert not res["astray"]["pass"] and "not inside skill" in res["astray"]["reason"]


if __name__ == "__main__":
    for name in ("CODEX_HOME", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
        os.environ.pop(name, None)
    with tempfile.TemporaryDirectory() as tmp:
        sessions = os.path.join(tmp, "cfg", "projects", "-repo")
        os.makedirs(sessions)
        test_parses_turns_and_drops_injected_text(tmp)
        test_flags_sessions_that_loaded_the_skill(tmp)
        test_marks_failed_tool_calls(tmp)
        test_codex_command_events(tmp)
        test_gate_counts_only_verified_quotes(tmp, sessions)
    with tempfile.TemporaryDirectory() as tmp:
        test_routes_sessions_by_their_own_repository(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_user_lessons_reach_every_installed_agent(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_machine_without_claude_code_gets_only_agents_files(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_review_page_collects_only_the_users_choices(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_project_edits_skip_the_page(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_review_holds_changed_plan(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_reads_codex_sessions(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_project_instruction_routing(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_global_claude_file_does_not_disable_project_fallback(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_same_name_skills(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_edits_only_skills_the_user_owns(tmp)
    print("ok")
