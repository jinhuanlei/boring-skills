#!/usr/bin/env python3
"""Deterministic half of the retro skill: find and distill Claude Code and Codex sessions,
and gate proposed memory edits on verified quotes. The model judges; this script counts.

  retro.py prepare (--root PATH | --all-projects) [--since 7d] [--source all] [--out DIR]
  retro.py gate PROPOSALS.json [--min-sessions 2]
  retro.py review ITEMS.json [--min-sessions 2] [--timeout S] [--no-open] [--plan]
  retro.py files --root PATH

Stdlib only. Reads ~/.claude/projects (and $CLAUDE_CONFIG_DIR/projects) and the sessions
under ~/.codex (or $CODEX_HOME); writes only under --out and next to the file given to
`review`, which also serves a page on 127.0.0.1 until the user submits it. ~/.config/retro/config.json takes
`localMode` (default true: project lessons go to uncommitted local files, false: to the shared
CLAUDE.md and AGENTS.md), `autoApplyProjectEdits` (default true: edits that stay inside a project skip the
review page) and two lists of skill names or folders holding skills: `exclude`
(never editable) and `include` (when set, only these can be editable).
"""
import argparse, functools, glob, http.server, json, os, re, secrets, subprocess, sys, tempfile, threading, time
import shlex, socketserver, webbrowser
from pathlib import Path

# Present in SKILL.md, so any session that loaded the skill is its own run: never analyzed.
SENTINEL = "<!-- retro:self-session -->"
MIN_USER_TURNS = 2
MIN_QUOTE_CHARS = 12
MESSAGE_CHARS = 4000
TOOL_INPUT_CHARS = 160
TOOL_OUTPUT_CHARS = 200
FAILED_OUTPUT_CHARS = 600  # a failure is the evidence, so more of it is kept
TRACE_CHARS = 80000
TMP_PREFIXES = ("/tmp/", "/private/tmp/", "/private/var/folders/", "/var/folders/",
                os.path.expanduser("~/Library/Application Support/Claude/scratch-workspaces/"))
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
COMMAND = re.compile(r"<command-name>/?([^<\s]+)</command-name>")
CODEX_SKILL = re.compile(r"<skill>\s*<name>([^<]+)</name>")
CODEX_SKILL_PATH = re.compile(r"\s*<path>([^<]+)</path>")
# The Codex IDE extension puts the context it adds above this line, what the user typed below.
CODEX_REQUEST = "## My request for Codex:"
CODEX_INTERNAL = ("subagent", "guardian_review", "memory_consolidation")
REVIEW_PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "review.html")
# Codex loads AGENTS.local.md only when its global file says to.
DISCUSS = "discuss"  # every item offers it: nothing is written, and the session asks in chat
NOTE_CHARS = 4000  # a note typed on the page for an item picked as `discuss`
POINTER = ("- Before working in a git repository, read `AGENTS.local.md` in its root and in the main checkout's root "
           "(the first path in `git worktree list`), if they exist and are not already loaded.")


def project_dirs():
    roots = {os.path.expanduser("~/.claude/projects")}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        roots.add(os.path.join(os.path.expanduser(os.environ["CLAUDE_CONFIG_DIR"]), "projects"))
    return [r for r in roots if os.path.isdir(r)]


def session_files(source="all"):
    """(agent, path) for every session transcript of the agents `source` names."""
    if source in ("all", "claude"):
        # Top level only: subagent transcripts live one level down and are not sessions.
        for root in project_dirs():
            for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
                yield "claude", path
    home = codex_home()
    if home and source in ("all", "codex"):
        for folders in (("sessions", "*", "*", "*"), ("archived_sessions",)):
            for path in glob.glob(os.path.join(home, *folders, "rollout-*.jsonl*")):
                if path.endswith((".jsonl", ".jsonl.zst")):
                    yield "codex", path


def session_id(path):
    return os.path.basename(path).split(".jsonl")[0]


def parse_since(value):
    m = re.fullmatch(r"(\d+)([dh])", value)
    if not m:
        raise SystemExit(f"--since must look like 30d or 12h, got {value!r}")
    return int(m.group(1)) * (86400 if m.group(2) == "d" else 3600)


def flat(text, limit):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit] + " ⟦retro: truncated⟧"


def block_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
    return ""


def read_session(path):
    """Normalized events with FULL text, plus metadata. Never raises on a bad line."""
    sid = os.path.splitext(os.path.basename(path))[0]
    events = []
    meta = {"cwd": None, "entrypoint": None, "self": False, "first": None, "last": None, "links": {sid},
            "skills": set()}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind = d.get("type")
            # Fork, resume and compact copy history into a new file; these ids tie the copies together.
            if d.get("sessionId"):
                meta["links"].add(d["sessionId"])
            if kind == "derived-from":
                meta["links"].update(s.get("id") for s in d.get("sessions", []) if isinstance(s, dict) and s.get("id"))
            if kind not in ("user", "assistant"):
                continue
            if kind == "user" and d.get("uuid") and not any(l.startswith("u:") for l in meta["links"]):
                meta["links"].add("u:" + d["uuid"])
            meta["cwd"] = meta["cwd"] or d.get("cwd")
            meta["entrypoint"] = meta["entrypoint"] or d.get("entrypoint")
            ts = d.get("timestamp")
            if ts:
                meta["first"] = meta["first"] or ts
                meta["last"] = ts
            content = (d.get("message") or {}).get("content")
            if kind == "user":
                if isinstance(content, list) and any(isinstance(x, dict) and x.get("type") == "tool_result" for x in content):
                    for x in content:
                        if isinstance(x, dict) and x.get("type") == "tool_result":
                            out = x.get("content")
                            events.append(("tool_error" if x.get("is_error") else "tool_result",
                                           block_text(out) if isinstance(out, list) else str(out or "")))
                    continue
                text = block_text(content)
                if SENTINEL in text:
                    # Everything after the skill loads is the retro itself, including the
                    # quotes it writes out; verifying against it would be circular.
                    meta["self"] = True
                    break
                meta["skills"].update(COMMAND.findall(text))
                if d.get("isMeta") or not text.strip():
                    continue
                text = REMINDER.sub("", text).strip()
                if text and not text.startswith("<local-command-caveat>"):
                    events.append(("user", text))
            else:
                for x in content if isinstance(content, list) else []:
                    if not isinstance(x, dict):
                        continue
                    if x.get("type") == "text" and x.get("text", "").strip():
                        events.append(("assistant", x["text"]))
                    elif x.get("type") == "tool_use":
                        if x.get("name") == "Skill" and isinstance(x.get("input"), dict) and x["input"].get("skill"):
                            meta["skills"].add(x["input"]["skill"])
                        events.append(("tool_use", f"{x.get('name')} {json.dumps(x.get('input'), ensure_ascii=False)}"))
    return events, meta


def dicts(value):
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def codex_failed(out):
    """Legacy shell output and JSON envelopes used by Codex command tools."""
    text = str(out or "")
    try:
        data = json.loads(text)
    except ValueError:
        header = re.match(r"\s*(?:Chunk ID:[^\n]*\n)?(?:Wall time:[^\n]*\n)?"
                          r"(?:Exit code:|Process exited with code)[ \t]+(-?\d+)\b", text)
        return bool(header and int(header[1]) != 0)
    if not isinstance(data, dict):
        return False
    metadata = data.get("metadata")
    code = data.get("exit_code")
    if code is None and isinstance(metadata, dict):
        code = metadata.get("exit_code")
    return type(code) is int and code != 0


def read_codex_session(path):
    """`read_session` for a Codex rollout. The user's words come only from the user-message
    events: what Codex injects (AGENTS.md, environment, skill bodies) is only in response
    items, so none of it can be quoted as something the user said."""
    sid = session_id(path)
    events = []
    meta = {"cwd": None, "entrypoint": None, "self": False, "first": None, "last": None, "links": {sid},
            "skills": set(), "skill_paths": {}, "thread": None, "internal": False}
    failed_commands, responses = {}, {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
                kind, p = d["type"], d["payload"]
                what = p.get("type")
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            ts = d.get("timestamp")
            if ts:
                meta["first"] = meta["first"] or ts
                meta["last"] = ts
            if kind == "session_meta":
                # A fork carries its parent's id (and may copy its history). Never link on
                # `session_id`: a spawned thread shares that with its root.
                meta["links"].update(i for i in (p.get("id"), p.get("forked_from_id")) if i)
                if meta["thread"] is None:
                    start = p.get("source")
                    meta.update(thread=p.get("id"), cwd=p.get("cwd"),
                                # `codex exec` is a scripted run, like `claude -p`.
                                entrypoint="sdk" if start in ("exec", "mcp") else "cli",
                                internal=p.get("thread_source") in CODEX_INTERNAL or
                                isinstance(start, dict) and ("subagent" in start or "internal" in start))
            elif kind == "event_msg":
                # Older rollouts save `user_message`, paginated ones a `UserMessage` item.
                item = p["item"] if isinstance(p.get("item"), dict) else {}
                if what == "user_message":
                    text = str(p.get("message") or "")
                elif what == "item_completed" and item.get("type") == "UserMessage":
                    text = "".join(c.get("text", "") for c in dicts(item.get("content")) if c.get("type") == "text")
                elif what == "item_completed" and item.get("type") == "CommandExecution":
                    code = item.get("exit_code")
                    if item.get("status") == "failed" or (type(code) is int and code != 0):
                        # One code-mode tool can run several commands, each with its own id.
                        command = item.get("command") or []
                        if isinstance(command, list):
                            command = shlex.join(map(str, command))
                        output = item.get("aggregated_output") or f"⟦retro: failed, exit {code}, no output⟧"
                        events.extend([("tool_use", str(command)), ("tool_error", str(output))])
                        if isinstance(item.get("id"), str):
                            failed_commands[item["id"]] = len(events) - 1
                    continue
                else:
                    continue
                text = text.split(CODEX_REQUEST, 1)[-1].strip()
                if text:
                    events.append(("user", text))
            elif kind != "response_item":
                continue
            elif what == "message":
                texts = [c.get("text", "") for c in dicts(p.get("content"))
                         if c.get("type") in ("input_text", "output_text")]
                if p.get("role") == "assistant" and "".join(texts).strip():
                    events.append(("assistant", "\n".join(texts)))
                elif p.get("role") == "user":
                    # A loaded skill arrives as an injected user message.
                    if any(SENTINEL in t for t in texts):
                        meta["self"] = True
                        break
                    for text in texts:
                        text = text.lstrip()
                        skill = CODEX_SKILL.match(text)
                        if skill:
                            name = skill.group(1)
                            meta["skills"].add(name)
                            path_match = CODEX_SKILL_PATH.match(text, skill.end())
                            if path_match:
                                source = os.path.realpath(os.path.expanduser(path_match.group(1)))
                                meta["skill_paths"].setdefault(name, set()).add(source)
            elif what in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
                args = p.get("arguments", p.get("input", p.get("action")))
                if not isinstance(args, str):
                    args = json.dumps(args, ensure_ascii=False)
                events.append(("tool_use", f"{p.get('name') or what} {args}"))
            elif what in ("function_call_output", "custom_tool_call_output"):
                out = p.get("output")
                if isinstance(out, list):
                    out = "\n".join(x.get("text", "") for x in dicts(out))
                if isinstance(p.get("call_id"), str):
                    responses[p["call_id"]] = len(events)
                events.append(("tool_error" if codex_failed(out) else "tool_result", str(out or "")))
    # Keep both versions searchable, but show one failure in the trace when the IDs match.
    for call_id, index in failed_commands.items():
        response = responses.get(call_id)
        if response is not None:
            out = events[response][1]
            if out and events[index][1].startswith("⟦retro:"):
                events[index] = ("tool_error", out)
            events[response] = ("tool_evidence", out)
    return events, meta


READERS = {"claude": read_session, "codex": read_codex_session}


def full_text(events):
    return " ".join(re.sub(r"\s+", " ", t) for _, t in events)


def distill(events, sid, meta):
    lines = [f"# session {sid} ({meta['agent']})", f"cwd: {meta['cwd']}  span: {meta['first']} .. {meta['last']}", ""]
    for role, text in events:
        if role == "tool_evidence":
            continue
        elif role == "user":
            lines.append(f"## USER\n{text[:MESSAGE_CHARS]}" + (" ⟦retro: truncated⟧" if len(text) > MESSAGE_CHARS else ""))
        elif role == "assistant":
            lines.append(f"## ASSISTANT\n{text[:MESSAGE_CHARS]}" + (" ⟦retro: truncated⟧" if len(text) > MESSAGE_CHARS else ""))
        elif role == "tool_use":
            lines.append(f"- tool: {flat(text, TOOL_INPUT_CHARS)}")
        elif role == "tool_error":
            lines.append(f"  -> ⟦retro: failed⟧ {flat(text, FAILED_OUTPUT_CHARS)}")
        else:
            lines.append(f"  -> {flat(text, TOOL_OUTPUT_CHARS)}")
    trace = "\n".join(lines)
    if len(trace) > TRACE_CHARS:
        half = TRACE_CHARS // 2
        head, tail = trace[:half], trace[-half:]
        # Failed calls are evidence: keep each one from the elided middle, with the call that
        # failed and the next call and its result, while they fit in a quarter of the budget.
        starts = [0]
        for line in lines:
            starts.append(starts[-1] + len(line) + 1)
        # Lines wholly inside the elided middle: they start after the head and end before the tail.
        first = next(j for j, at in enumerate(starts) if at >= half)
        last = next(j for j in range(first, len(lines)) if starts[j + 1] - 1 > len(trace) - half)
        kept, size = [], 0
        for i in range(first, last):
            if lines[i].startswith("  -> ⟦retro: failed⟧"):
                for j in range(max(i - 1, first, kept[-1] + 1 if kept else first), min(i + 3, last)):
                    size += len(lines[j]) + 1
                    if size > TRACE_CHARS // 4:
                        break
                    kept.append(j)
        gap = f"⟦retro: middle elided, ~{len(trace) - TRACE_CHARS} chars⟧"
        middle = [gap]
        for k, j in enumerate(kept):
            if k and j != kept[k - 1] + 1:
                middle.append("⟦retro: elided⟧")
            middle.append(lines[j])
        trace = head + "\n\n" + "\n".join(middle + ([gap] if kept else [])) + "\n\n" + tail
    return trace


def families(metas):
    """Union-find over shared ids: every session file -> one family id. A family is one
    observer, so a fork of a session can never corroborate the session it came from."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for links in metas.values():
        links = sorted(links)
        for other in links[1:]:
            a, b = find(links[0]), find(other)
            if a != b:
                parent[max(a, b)] = min(a, b)
    return {sid: find(sid) for sid in metas}


@functools.lru_cache(maxsize=None)
def git_root(path):
    """The repository a directory belongs to. A deleted directory is asked about through its
    nearest surviving ancestor, so a removed subfolder still maps to its repository. A
    directory outside git is its own project, so it never merges into a parent's."""
    probe = path
    while probe and not os.path.isdir(probe) and os.path.dirname(probe) != probe:
        probe = os.path.dirname(probe)
    try:
        out = subprocess.run(["git", "-C", probe, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            return os.path.realpath(out.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return os.path.realpath(path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def read_config():
    """The user's config. One that cannot be read as written stops the script: guessing could
    make a skill editable or put lessons in a committed file."""
    config = os.path.expanduser("~/.config/retro/config.json")
    try:
        with open(config, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except ValueError as e:
        raise SystemExit(f"{config}: {e}")
    if not isinstance(data, dict):
        raise SystemExit(f"{config}: must be a JSON object")
    for key in ("localMode", "autoApplyProjectEdits"):
        if not isinstance(data.get(key, True), bool):
            raise SystemExit(f"{config}: {key} must be true or false")
    for key in ("exclude", "include"):
        value = data.get(key)
        # A bare string would be read letter by letter, and its "/" would match every skill.
        if value is not None and not (isinstance(value, list) and all(isinstance(e, str) for e in value)):
            raise SystemExit(f"{config}: {key} must be a list of strings")
    return data


def skill_filters():
    """`exclude` and `include` from the config; a missing `include` is None."""
    data = read_config()
    return data.get("exclude") or [], data.get("include")


def matches(entries, name, real):
    """An entry is a skill name, or (with a `/` or a leading `~`) a folder holding skills."""
    return any(inside(real, os.path.expanduser(e)) if os.sep in e or e.startswith("~") else e == name
               for e in entries)


def skills(root, user=True):
    """Skills a Claude Code or Codex session here loads, by name. Editable only with proof the
    user owns the source: not installed from a registry or a plugin, not excluded, and matched by
    `include` or, when that is not set, inside a git working tree. Anything else is
    someone else's or unknown, so its lessons stay notes."""
    claude_dir = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
    dirs = []
    if user:
        dirs.append(("codex", os.path.expanduser("~/.agents/skills")))
        dirs.append(("claude", os.path.join(claude_dir, "skills")))
    if root:
        dirs.append(("codex", os.path.join(root, ".agents", "skills")))
        dirs.append(("claude", os.path.join(root, ".claude", "skills")))
    lock = read_json(os.path.expanduser("~/.agents/.skill-lock.json")).get("skills") or {}
    exclude, include = skill_filters()
    copies = {}
    for agent, d in dirs:
        for skill_md in sorted(glob.glob(os.path.join(d, "*", "SKILL.md"))):
            name, real = os.path.basename(os.path.dirname(skill_md)), os.path.realpath(os.path.dirname(skill_md))
            paths = copies.setdefault(name, {})
            if real in paths:
                if agent not in paths[real]["agents"]:
                    paths[real]["agents"].append(agent)
                continue
            in_git = git_root(real) != real or os.path.exists(os.path.join(real, ".git"))
            if matches(exclude, name, real):
                why = "matched by exclude in ~/.config/retro/config.json"
            elif name in lock:
                why = f"installed from {(lock[name] or {}).get('source') or 'a registry'} (~/.agents/.skill-lock.json)"
            elif inside(real, os.path.join(claude_dir, "plugins")):
                why = "comes from a plugin"
            elif include is not None and not matches(include, name, real):
                why = "not matched by include in ~/.config/retro/config.json"
            elif include is None and not in_git:
                why = "not in a git repository, so its owner is unknown"
            else:
                why = None
            info = {"path": shown(real), "agents": [agent], "editable": why is None}
            if why:
                info["why"] = why
            else:
                info["rule"] = "git" if include is None else "include"
                if not in_git:
                    info["warning"] = "not in git: this edit cannot be undone with git"
            paths[real] = info
    out = {}
    for name, paths in copies.items():
        if len(paths) == 1:
            out[name] = next(iter(paths.values()))
        else:
            out[name] = {"copies": list(paths.values())}
    return out


def skill_copy(proposal, inventory, meta=None):
    """Match a proposal to a real installation, using the source session when checking evidence."""
    name = proposal.get("skill")
    found = inventory.get(name)
    if not found:
        return None, f"no skill named {name!r}"
    copies = found.get("copies", [found])
    if meta is not None:
        copies = [c for c in copies if meta["agent"] in c["agents"]]
        paths = meta.get("skill_paths", {}).get(name, set())
        if len(paths) > 1:
            return None, f"cannot identify which copy of {name!r} the session used"
        if paths:
            copies = [c for c in copies if os.path.join(os.path.expanduser(c["path"]), "SKILL.md") in paths]
        if len(copies) != 1:
            return None, f"cannot identify which copy of {name!r} the session used"
    target = os.path.expanduser(proposal["target"])
    for copy in copies:
        if inside(target, os.path.expanduser(copy["path"])):
            if not copy["editable"]:
                return None, f"skill {name!r} is not editable: {copy['why']}"
            return copy, None
    return None, f"target is not inside skill {name!r} for this session"


def shown(path):
    home = os.path.expanduser("~")
    return path.replace(home, "~", 1) if path.startswith(home + os.sep) else path


def inside(child, parent):
    try:
        child, parent = os.path.realpath(child), os.path.realpath(parent)
        return os.path.commonpath([child, parent]) == parent
    except ValueError:
        return False


def cmd_prepare(args):
    cutoff = time.time() - parse_since(args.since)
    if not args.all_projects and not args.root:
        raise SystemExit("prepare: pass --root <repository root>, or --all-projects")
    root = None if args.all_projects else git_root(args.root)
    out = args.out or tempfile.mkdtemp(prefix="retro-")
    os.makedirs(out, exist_ok=True)
    sessions, skipped = [], {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    candidates = {}
    for agent, path in session_files(args.source):
        if os.path.getmtime(path) < cutoff:
            continue
        if path.endswith(".zst"):  # shortcut: stdlib reads zstd only from Python 3.14.
            skip("compressed Codex session, not read")
            continue
        events, meta = READERS[agent](path)
        cwd = meta["cwd"] or ""
        if not cwd:
            continue
        if root and not inside(cwd, root):
            continue
        if not root and cwd.startswith(TMP_PREFIXES):
            skip("temp-dir cwd")
            continue
        project = git_root(cwd)
        if root and project != root:
            skip("belongs to a nested project")
            continue
        if meta.get("internal"):
            skip("Codex subagent or internal session")
            continue
        user_turns = sum(1 for r, _ in events if r == "user")
        if user_turns < MIN_USER_TURNS:
            skip(f"fewer than {MIN_USER_TURNS} user turns")
            continue
        meta.update(project=project, agent=agent)
        candidates[session_id(path)] = (events, meta, user_turns)

    # One trace per family: copies share their history, so analyzing each would bill and
    # count the same turns twice. shortcut: keeps the copy with the most user turns, so turns
    # unique to a shorter fork branch go unread; analyze every branch if forks diverge a lot.
    fam = families({sid: c[1]["links"] for sid, c in candidates.items()})
    keep = {}
    for sid, (_, _, turns) in candidates.items():
        best = keep.get(fam[sid])
        if best is None or turns > candidates[best][2]:
            keep[fam[sid]] = sid
    if len(candidates) > len(keep):
        skipped["fork/resume/compact copy"] = len(candidates) - len(keep)
    user, projects = memory_files(None), {}
    for family, sid in keep.items():
        events, meta, user_turns = candidates[sid]
        trace_path = os.path.join(out, f"{sid}.md")
        with open(trace_path, "w", encoding="utf-8") as f:
            f.write(distill(events, sid, meta))
        projects.setdefault(meta["project"], {**memory_files(meta["project"], user=False),
                                              "skills": skills(meta["project"], user=False)})
        own = projects[meta["project"]]
        sessions.append({
            "session": sid, "source": meta["agent"], "family": family, "project": shown(meta["project"]), "cwd": meta["cwd"],
            "last": meta["last"], "user_turns": user_turns, "skills_used": sorted(meta["skills"]),
            "interactive": not str(meta["entrypoint"] or "").startswith("sdk"),
            "trace": trace_path, "trace_chars": os.path.getsize(trace_path),
            # The project inventory also lists Codex-only files for planning edits.
            "memory_files": codex_memory_files(meta["project"], meta["cwd"]) if meta["agent"] == "codex" else
            [*user["targets"], *user["context"], *own["targets"],
             *(p for p in own["context"] if os.path.basename(p) != "AGENTS.override.md")],
        })
    sessions.sort(key=lambda s: s["last"] or "")
    json.dump({"root": shown(root) if root else "all projects", "since": args.since, "out": out,
               "user": {**user, "skills": skills(None)}, "projects": {shown(k): v for k, v in projects.items()},
               "sessions": sessions, "skipped": skipped}, sys.stdout, indent=2, ensure_ascii=False)
    print()


def imports(path):
    """The files `path` imports with an `@` line of their own."""
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as f:
        return [os.path.realpath(os.path.join(os.path.dirname(path), os.path.expanduser(x.strip()[1:])))
                for x in f if x.startswith("@")]


def codex_dir():
    return os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex")


def codex_home():
    """Codex's config folder, or None when Codex is not installed."""
    return codex_dir() if os.path.isdir(codex_dir()) else None


def once(claude, codex):
    """Both files, or only Codex's when Claude's already hands it over (symlink or `@` import)."""
    shared = os.path.realpath(codex) in (os.path.realpath(claude), *imports(claude))
    return [codex] if shared else [claude, codex]


def codex_global(home):
    """Codex reads only the first non-empty of these two."""
    override = os.path.join(home, "AGENTS.override.md")
    return override if read_text(override).strip() else os.path.join(home, "AGENTS.md")


def codex_project(directory):
    # Unlike a global override, even an empty project override shadows its sibling.
    override = os.path.join(directory, "AGENTS.override.md")
    return override if os.path.isfile(override) else os.path.join(directory, "AGENTS.md")


def codex_memory_files(root, cwd=None):
    """Reconstruct the default Codex instruction chain down to the session's starting directory."""
    root = os.path.realpath(root)
    directory = os.path.realpath(cwd) if cwd and inside(cwd, root) else root
    chain = []
    while True:
        chain.append(codex_project(directory))
        if directory == root:
            break
        directory = os.path.dirname(directory)
    files = [codex_global(codex_dir()), *reversed(chain)]
    if "AGENTS.local.md" in read_text(files[0]):
        files.append(os.path.join(root, "AGENTS.local.md"))
    return [shown(p) for p in files if os.path.isfile(p)]


def user_files():
    """The global instruction file of each installed agent: a user lesson goes to all of them.
    Claude Code counts as installed once it has a `projects` folder here. Without it the lesson
    goes to Codex's AGENTS.md, which is also the fallback when neither agent is found."""
    claude = os.path.join(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")), "CLAUDE.md")
    if not project_dirs():
        return [codex_global(codex_dir())]
    home = codex_home()
    return once(claude, codex_global(home)) if home else [claude]


def ignored(path):
    """False only when git would pick `path` up. Outside git there is nothing to commit."""
    return subprocess.run(["git", "-C", os.path.dirname(path), "check-ignore", "-q", path],
                          capture_output=True, timeout=10).returncode != 1


def claude_instructions(directory):
    return [directory / name for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")
            if (directory / name).is_file()]


def agents_instructions(directory):
    return [directory / name for name in ("AGENTS.md", ".claude/AGENTS.md") if (directory / name).is_file()]


def claude_uses_fallback(root):
    home = Path.home().resolve()
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser().resolve()
    global_files = {home / ".claude/CLAUDE.md", config / "CLAUDE.md"}
    return not any(path not in global_files for d in (root, *root.parents) for path in claude_instructions(d))


def memory_files(root, user=True):
    """Memory files a session loads, as `targets` (writable) and `context` (read-only: the
    retro must see it so it never proposes a rule the user already has). With a root, also
    `local_mode`, `write_to`: every file a project lesson goes to, and `not_ignored`: the
    local ones git would pick up.
    With `user`, also `user_write_to`: every file a user lesson goes to."""
    claude_dir = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
    targets, context, out = [], [], {}
    if user:
        write = user_files()
        claude_md = os.path.join(claude_dir, "CLAUDE.md")
        # A Claude Code session loaded the Codex file only when Claude's own file hands over to it.
        if not project_dirs():
            targets += write
        else:
            targets += [claude_md] if claude_md in write else [claude_md, *write]
        out["user_write_to"] = [shown(p) for p in write]
        context += sorted(glob.glob(os.path.join(claude_dir, "rules", "*.md")))
    if root:
        # localMode (default) keeps project lessons in the user's own uncommitted files and
        # only reads the shared ones. Codex does not load AGENTS.local.md by itself: SKILL.md
        # has the retro point its global file at it.
        local_mode = read_config().get("localMode", True)
        directory = Path(root)
        shared_agents = agents_instructions(directory)
        shared_claude = [str(p) for p in claude_instructions(directory) if p.name == "CLAUDE.md"]
        claude_local = os.path.join(root, "CLAUDE.local.md")
        claude_shared = next(iter(shared_claude), os.path.join(root, "CLAUDE.md"))
        claude = claude_local if local_mode else claude_shared
        agents = os.path.join(root, "AGENTS.local.md") if local_mode else codex_project(root)
        has_claude = bool(project_dirs())
        if not has_claude:
            write = [agents]
        else:
            if not local_mode and shared_agents and claude_uses_fallback(directory):
                claude = str(shared_agents[0])
            has_codex = codex_home() or (not local_mode and os.path.isfile(agents))
            write = once(claude, agents) if has_codex else [claude]
        shared = [*map(str, shared_agents), *shared_claude]
        if not has_claude:
            targets += write
        elif local_mode:
            targets += [claude] if claude in write else [claude, *write]
        else:
            targets += [*shared, claude_local]
        if local_mode:
            context += shared
        override = os.path.join(root, "AGENTS.override.md")
        if override not in write:
            context.append(override)
        context += sorted(glob.glob(os.path.join(root, ".claude", "rules", "*.md")))
        # Claude Code's per-project auto memory: its index loads into every session here.
        context.append(os.path.join(claude_dir, "projects", re.sub(r"[^A-Za-z0-9]", "-", root), "memory", "MEMORY.md"))
        local_files = dict.fromkeys([*write, claude] if has_claude else write) if local_mode else ()
        out.update(local_mode=local_mode, write_to=[shown(p) for p in write],
                   not_ignored=[shown(p) for p in local_files if not ignored(p)])
    return {"targets": [shown(p) for p in targets if os.path.isfile(p)],
            "context": [shown(p) for p in context if os.path.isfile(p)], **out}


def cmd_files(args):
    root = git_root(args.root)
    json.dump({**memory_files(root), "codex_context": codex_memory_files(root, args.root),
               "skills": skills(root)}, sys.stdout, indent=2)
    print()


def project_write_files(project, proposal):
    files = memory_files(project, user=False)
    write = [os.path.expanduser(f) for f in files["write_to"]]
    # A Claude instruction file can add rules of its own alongside an import.
    # Rewrite or remove only when it belongs to the active mode and was named as the target.
    target = os.path.realpath(os.path.expanduser(proposal["target"]))
    names = ("CLAUDE.local.md",) if files["local_mode"] else ("CLAUDE.md", ".claude/CLAUDE.md")
    if proposal.get("kind") in ("rewrite", "remove") and target not in map(os.path.realpath, write):
        for name in names:
            claude = os.path.join(project, name)
            if shown(claude) in files["targets"] and os.path.realpath(claude) == target:
                write.append(claude)
                break
    return write


def target_blocked(p, project, inventory=None):
    """Why a proposal may not write its target, or None. Deny by default: each scope has a
    fixed set of writable files, so no scope label can reach a file someone else owns."""
    scope, raw = p.get("scope"), p.get("target")
    if not raw:
        return "no target"
    target = os.path.realpath(os.path.expanduser(raw))
    if scope == "user":
        allowed = user_files()
    elif scope == "project":
        if not project:
            return "project scope needs a project"
        allowed = project_write_files(project, p)
    elif scope == "skill":
        return skill_copy(p, inventory if inventory is not None else skills(project))[1]
    else:
        return "scope must be user, project, or skill"
    return None if target in {os.path.realpath(a) for a in allowed} else f"target is not a {scope} memory file"


def run_gate(proposals, min_sessions):
    """One result per proposal, with the verified quotes behind it."""
    # Every agent's sessions, whatever --source `prepare` had: a quote must be found.
    loaded = {}
    for agent, path in session_files():
        if path.endswith(".zst"):
            continue
        events, meta = READERS[agent](path)
        if not meta.get("internal"):
            meta["agent"] = agent
            loaded[session_id(path)] = events, meta
    fam = families({sid: meta["links"] for sid, (_, meta) in loaded.items()})
    current = None
    if any(ev.get("session") == "current" for p in proposals for ev in p.get("evidence", [])):
        thread = os.environ.get("CODEX_THREAD_ID")
        claude = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if thread and claude:
            raise SystemExit("gate: ambiguous current session. Run with only the invoking agent's session ID.")
        running = []
        for sid, (_, meta) in loaded.items():
            if not meta["self"]:
                continue
            if meta["agent"] == "codex" and thread and meta["thread"] == thread:
                running.append(sid)
            if meta["agent"] == "claude" and claude and sid == claude:
                running.append(sid)
        if len(running) != 1:
            raise SystemExit("gate: cannot verify the current session. Check the host session id and saved transcript.")
        current = running[0]
    results = []
    for p in proposals:
        verified, rejected, quotes = set(), [], []
        harmful = set()
        # A project lesson must come from that project's own sessions.
        project = p.get("project") and git_root(os.path.expanduser(p["project"]))
        inventory = skills(project) if p.get("scope") == "skill" else None
        blocked = target_blocked(p, project, inventory)
        for ev in p.get("evidence", []):
            sid, quote = ev.get("session", ""), re.sub(r"\s+", " ", ev.get("quote", "")).strip()
            sid = current if sid == "current" else sid
            text = full_text(loaded[sid][0]) if sid in loaded else None
            if text is None:
                rejected.append({"session": sid, "quote": quote, "why": "session not found"})
            elif project and not (loaded[sid][1]["cwd"] and git_root(loaded[sid][1]["cwd"]) == project):
                rejected.append({"session": sid, "quote": quote, "why": "session belongs to another project"})
            elif p.get("scope") == "skill" and p.get("skill") not in loaded[sid][1]["skills"]:
                rejected.append({"session": sid, "quote": quote, "why": f"session never used skill {p.get('skill')!r}"})
            elif len(quote) < MIN_QUOTE_CHARS:
                rejected.append({"session": sid, "quote": quote, "why": f"quote under {MIN_QUOTE_CHARS} chars"})
            elif "⟦retro:" in quote or quote not in text:
                rejected.append({"session": sid, "quote": quote, "why": "quote not in session"})
            else:
                if inventory is not None and not blocked:
                    _, reason = skill_copy(p, inventory, loaded[sid][1])
                    if reason:
                        rejected.append({"session": sid, "quote": quote, "why": reason})
                        continue
                verified.add(fam[sid])
                said = {"tool_result" if role in ("tool_error", "tool_evidence") else role
                        for role, t in loaded[sid][0] if quote in re.sub(r"\s+", " ", t)}
                who = next((r for r in ("user", "assistant", "tool_result") if r in said), None)
                quotes.append({"date": (loaded[sid][1]["first"] or "")[:10], "quote": quote, "who": who})
                if ev.get("class") == "harmful":
                    harmful.add(fam[sid])
        need = min_sessions
        if blocked:
            ok, why = False, blocked
        elif p.get("kind") == "remove":
            ok, why = len(harmful) >= need, f"remove needs {need} session(s) with harmful evidence, has {len(harmful)}"
        else:
            ok, why = len(verified) >= need, f"needs {need} session(s) with verified quotes, has {len(verified)}"
        results.append({"id": p.get("id"), "kind": p.get("kind"), "pass": ok,
                        "verified_sessions": sorted(verified), "reason": None if ok else why, "rejected": rejected,
                        "quotes": quotes})
    return results


def cmd_gate(args):
    with open(args.proposals, encoding="utf-8") as f:
        proposals = json.load(f).get("proposals", [])
    results = run_gate(proposals, args.min_sessions)
    for r in results:
        del r["quotes"]
    json.dump({"min_sessions": args.min_sessions, "results": results}, sys.stdout, indent=2, ensure_ascii=False)
    print()


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def fallback_conflict(root):
    """A fallback instruction file that a root import cannot preserve in place."""
    for parent in root.parents:
        for path in agents_instructions(parent):
            return str(path)
    errors = []
    for directory, subdirs, files in os.walk(root, onerror=errors.append):
        directory = Path(directory)
        if directory != root and (".git" in files or ".git" in subdirs):
            subdirs.clear()
            continue
        if ".git" in subdirs:
            subdirs.remove(".git")
        if "node_modules" in subdirs and ignored(str(directory / "node_modules")):
            subdirs.remove("node_modules")
        if directory == root or ("AGENTS.md" not in files and ".claude" not in subdirs):
            continue
        for path in agents_instructions(directory):
            if not claude_instructions(directory):
                return str(path)
    if errors:
        return errors[0].filename
    return None


def wire_project_instructions(edits, project):
    """Include the imports and pointers that let both agents see the planned changes."""
    changes = list(edits)
    for edit in edits:
        path = os.path.expanduser(edit["file"])
        if not edit["new"]:
            continue
        if os.path.basename(path) == "AGENTS.local.md":
            pointer = codex_global(codex_dir())
            if "AGENTS.local.md" not in read_text(pointer):
                changes.append({"file": pointer, "old": "", "new": POINTER, "note": "So Codex reads the local file"})
        if os.path.basename(path) not in ("CLAUDE.md", "CLAUDE.local.md") or os.path.exists(path):
            continue
        root = Path(project)
        if not claude_uses_fallback(root):
            continue
        conflict = fallback_conflict(root)
        if conflict:
            return None, f"creating {os.path.basename(path)} could hide Claude instructions at {shown(conflict)}"
        for existing in agents_instructions(root):
            import_path = os.path.relpath(existing, os.path.dirname(path))
            changes.append({"file": path, "old": "", "new": "@./" + import_path,
                            "note": "Keep Claude Code reading the existing project instructions"})
    return changes, None


def planned_changes(p, project):
    """(changes, None): every file accepting `p` edits, or (None, why) when it cannot be done
    as written. `p` has passed the gate, so its scope and target are allowed."""
    kind, scope = p.get("kind"), p.get("scope")
    old = "" if kind == "add" else p.get("old") or ""
    new = "" if kind == "remove" else p.get("text") or ""
    if kind not in ("add", "rewrite", "remove"):
        return None, "kind must be add, rewrite, or remove"
    if kind != "remove" and not new.strip():
        return None, f"{kind} needs text"
    if kind != "add" and not old.strip():
        return None, f"{kind} needs old: the exact line(s) it replaces"
    target = os.path.realpath(os.path.expanduser(p["target"]))
    if scope == "user":
        files = user_files()
    elif scope == "project":
        files = project_write_files(project, p)
    else:
        files = [target]
    if target not in [os.path.realpath(f) for f in files]:
        return None, "the active instruction file changed during review"

    def said(text):  # `new` is there already; `old` may be part of it, when a rewrite extends a line
        return bool(new) and new in (text if old in new else text.replace(old, ""))

    texts = {f: read_text(f) for f in files}
    files = [f for f, text in texts.items() if old in text and not said(text)]
    if not files:
        return None, ("every file already says it" if any(map(said, texts.values()))
                      else "old text is not in the file(s) it would change")
    changes = [{"file": f, "old": old, "new": new} for f in files]
    if scope == "project":
        return wire_project_instructions(changes, project)
    return changes, None


def described(change, p, project):
    """`change` as the page shows it, with anything to weigh about the file it goes to."""
    path = change["file"]
    flags = [] if os.path.isfile(path) else ["new file"]
    if p.get("scope") == "project" and project and inside(path, project):
        if not read_config().get("localMode", True):
            flags.append("committed, so others will see it")
        elif not ignored(path):
            flags.append("git does not ignore it yet; it will be kept out of commits")
    return {**change, "file": shown(os.path.realpath(path)), "flags": flags}


def review_items(data, min_sessions):
    """(items the user decides on, proposals held back with the reason).
    Every item carries `edits`: per choice, the exact changes it makes."""
    proposals, items, held = data.get("proposals") or [], [], []
    silent = [p.get("id") for p in proposals if not str(p.get("why") or "").strip()]
    if silent:
        raise SystemExit(f"review: {silent} need `why`, one plain sentence on what went wrong")
    for p, r in zip(proposals, run_gate(proposals, min_sessions) if proposals else []):
        project = p.get("project") and git_root(os.path.expanduser(p["project"]))
        changes, blocked = planned_changes(p, project) if r["pass"] else (None, r["reason"])
        heading = {"user": "For every project", "project": f"For {os.path.basename(project or '')} only",
                   "skill": f"For the {p.get('skill')} skill"}.get(p.get("scope"), str(p.get("scope")))
        if blocked:
            held.append({"id": p.get("id"), "heading": heading, "why": p["why"],
                         "text": p.get("text") or p.get("old") or "", "reason": blocked})
            continue
        warning = None
        if p.get("scope") == "skill":
            copy, reason = skill_copy(p, skills(project))
            warning = copy.get("warning") if copy else reason
        seen = len(r["verified_sessions"])
        items.append({
            "id": p.get("id"), "heading": heading, "why": p["why"],
            "badges": ["seen in 1 session" if seen == 1 else f"seen in {seen} sessions"],
            "warnings": [warning] if warning else [],
            "edits": {"accept": [described(c, p, project) for c in changes], "reject": [], DISCUSS: []},
            "quotes": r["quotes"], "choices": ["accept", "reject", DISCUSS], "default": "reject", "suggest": "accept"})
    ids = [i["id"] for i in items + held]
    if not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
        raise SystemExit(f"review: every item needs its own `id`, got {ids}")
    return items, held


def project_only(edits, proposal):
    """True when the proposal and every edit stay inside one project, so `autoApplyProjectEdits`
    may decide it. A file the user's agents load everywhere is never a project file."""
    root = proposal.get("project") and git_root(os.path.expanduser(proposal["project"]))
    if proposal.get("scope") not in ("project", "skill") or not root:
        return False
    paths = [os.path.expanduser(c["file"]) for c in edits]
    homes = [os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude", codex_dir(), "~/.agents"]
    everywhere = {os.path.realpath(f) for f in user_files()}
    return all(inside(p, root) and os.path.realpath(p) not in everywhere
               and not any(inside(p, os.path.expanduser(h)) for h in homes) for p in paths)


class LoopbackServer(http.server.ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer's reverse DNS lookup can stall even for the numeric loopback address.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


def serve_review(page, stem, timeout, open_browser):  # -> (choices, notes)
    """Show `page` on a one-off local server until the user submits; returns their choice per
    item. Approvals lead to file edits, so only this run's page may send them: the server
    listens on loopback, the URL holds a random token, and Host and Origin must be its own."""
    token = secrets.token_urlsafe(16)
    allowed = {i["id"]: i["choices"] for i in page["items"]}
    chosen, notes = {}, {}
    with open(REVIEW_PAGE, "rb") as f:
        html = f.read()

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *args):
            pass

        def reply(self, code, body=b"", kind="text/plain"):
            self.send_response(code)
            for name, value in (
                    ("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                    ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                                                "style-src 'unsafe-inline'; connect-src 'self'")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.reply(403)
            if self.path == f"/{token}/":
                return self.reply(200, html, "text/html")
            if self.path == f"/{token}/data":
                return self.reply(200, json.dumps(page).encode(), "application/json")
            self.reply(404)

        def do_POST(self):
            got = (self.headers.get("Host"), self.headers.get("Origin"), self.path)
            if got != (host, f"http://{host}", f"/{token}/submit"):
                return self.reply(403)
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                sent, typed = body["choices"], body.get("notes") or {}
                valid = all(choice in allowed[i] for i, choice in sent.items()) and all(
                    sent.get(i) == DISCUSS and isinstance(text, str) and len(text) <= NOTE_CHARS
                    for i, text in typed.items())
            except (ValueError, KeyError, TypeError, AttributeError):
                valid = False
            if not valid:
                return self.reply(400)
            chosen.update({i["id"]: sent.get(i["id"], i["default"]) for i in page["items"]})
            notes.update({i: text.strip() for i, text in typed.items() if text.strip()})
            self.reply(200)
            # shutdown() waits for serve_forever to return, so it cannot run on this thread.
            threading.Thread(target=server.shutdown).start()

    try:
        server = LoopbackServer(("127.0.0.1", 0), Handler)
    except OSError as e:
        raise SystemExit(f"review: cannot serve on 127.0.0.1 ({e}); run it outside the sandbox, or review in chat")
    host = f"127.0.0.1:{server.server_address[1]}"
    url = f"http://{host}/{token}/"
    with open(stem + ".url", "w", encoding="utf-8") as f:
        f.write(url + "\n")
    print(f"review: {url}", file=sys.stderr, flush=True)
    if open_browser and not webbrowser.open(url):
        print("review: no browser opened; give the user that address", file=sys.stderr, flush=True)
    timer = threading.Timer(timeout, server.shutdown)
    timer.daemon = True
    timer.start()
    server.serve_forever()
    timer.cancel()
    server.server_close()
    if not chosen:
        raise SystemExit(f"review: nothing submitted within {timeout}s, so nothing is accepted")
    return chosen, notes


def cmd_review(args):
    with open(args.items, encoding="utf-8") as f:
        data = json.load(f)
    stem = os.path.splitext(os.path.abspath(args.items))[0]
    decisions = stem + ".decisions.json"
    if not args.plan:
        for stale in (decisions, stem + ".url"):  # an earlier run's answers must never be applied again
            if os.path.exists(stale):
                os.remove(stale)
    items, held = review_items(data, args.min_sessions)
    proposals = {p.get("id"): p for p in data.get("proposals") or []}
    def edit_key(edit):
        return (os.path.expanduser(edit["file"]), edit["old"], edit["new"])

    reviewed = {i["id"]: {edit_key(c) for c in i["edits"][i["suggest"]]} for i in items}
    auto = {i["id"]: i["suggest"] for i in items
            if read_config().get("autoApplyProjectEdits", True)
            and project_only(i["edits"][i["suggest"]], proposals[i["id"]])}
    if args.plan:
        print(json.dumps({"items": items, "held": held, "auto": list(auto)}, indent=2, ensure_ascii=False))
        return
    asked = [i for i in items if i["id"] not in auto]
    page = {"title": data.get("title") or "retro", "items": asked, "held": held}
    choices, notes = serve_review(page, stem, args.timeout, not args.no_open) if asked else ({}, {})
    choices.update(auto)
    result = {"choices": choices, "auto": list(auto), "changes": {}, "held": [{"id": h["id"], "reason": h["reason"]} for h in held],
              DISCUSS: [i["id"] for i in items if choices[i["id"]] == DISCUSS],
              # The user's own words, typed on the page: a question to answer or an instruction to follow.
              "notes": notes}
    included = set()
    for i in items:
        choice = choices[i["id"]]
        if choice in (i["default"], DISCUSS):
            continue
        # The page may have waited for hours, and another retro may have written meanwhile:
        # plan again from the files as they are now.
        p = proposals[i["id"]]
        project = p.get("project") and git_root(os.path.expanduser(p["project"]))
        why = target_blocked(p, project)
        if not why:
            changes, why = planned_changes(p, project)
        if why:
            result["held"].append({"id": i["id"], "reason": why})
            continue
        changes = [{**c, "file": os.path.realpath(c["file"])} for c in changes]
        if any(edit_key(c) not in reviewed[i["id"]] for c in changes):
            why = "the target files or required instructions changed during review"
        elif i["id"] in auto and not project_only(changes, p):
            why = "the proposal now needs explicit review"
        if why:
            result["held"].append({"id": i["id"], "reason": why})
            continue
        selected = []
        for change in changes:
            key = edit_key(change)
            if key not in included:
                selected.append({"file": shown(change["file"]), "old": change["old"], "new": change["new"]})
                included.add(key)
        result["changes"][i["id"]] = selected
    with open(decisions, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    json.dump(result, sys.stdout, indent=2, ensure_ascii=False)
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="find and distill sessions, print a JSON manifest")
    p.add_argument("--since", default="7d")
    p.add_argument("--all-projects", action="store_true")
    p.add_argument("--source", choices=("all", "claude", "codex"), default="all", help="whose sessions to read")
    p.add_argument("--root", help="repository root; required unless --all-projects")
    p.add_argument("--out")
    g = sub.add_parser("gate", help="verify quotes and count distinct sessions per proposal")
    g.add_argument("proposals")
    g.add_argument("--min-sessions", type=int, default=2)
    r = sub.add_parser("review", help="show proposals on a local page and wait for the user's choices")
    r.add_argument("items")
    r.add_argument("--min-sessions", type=int, default=2)
    r.add_argument("--timeout", type=int, default=86400, help="seconds to wait for a submit")
    r.add_argument("--no-open", action="store_true", help="do not open a browser")
    r.add_argument("--plan", action="store_true", help="print the review plan for chat without accepting or saving decisions")
    m = sub.add_parser("files", help="list target and read-only context memory files")
    m.add_argument("--root", required=True)
    args = ap.parse_args()
    {"prepare": cmd_prepare, "gate": cmd_gate, "review": cmd_review, "files": cmd_files}[args.cmd](args)


if __name__ == "__main__":
    main()
