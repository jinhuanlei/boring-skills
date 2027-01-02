"""Stage a paired text comparison and score balanced, anonymous review passes."""
import argparse
import json
import random
import statistics
from pathlib import Path

rng = random.SystemRandom()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate JSON key")
    return obj


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def validate(plan):
    arms, cases = plan["variants"], plan["cases"]
    require(isinstance(arms, dict) and 2 <= len(arms) <= 6, "Need 2-6 variants")
    require(all(text(k) and isinstance(v, str) for k, v in arms.items()), "Invalid variant")
    require(type(plan["repeats"]) is int and plan["repeats"] > 0, "Invalid repeats")
    require(text(plan["rule"]) and text(plan["model"]), "Missing decision rule or model")
    require(isinstance(cases, dict) and cases, "No cases")
    for key, case in cases.items():
        require(text(key) and text(case["request"]), "Empty case")
        for field in ("checks", "forbid"):
            values = case.get(field, [])
            require(isinstance(values, list) and all(map(text, values)), "Invalid " + field)
        require(case.get("checks"), "Missing checks")


def prepare(root, plan):
    validate(plan)
    root.mkdir(mode=0o700)
    private = root / "private"
    private.mkdir()
    write(private / "plan.json", plan)
    requests = {k: c["request"] for k, c in plan["cases"].items()}
    assignments = {}
    for i in range(plan["repeats"]):
        names = list(plan["variants"])
        rng.shuffle(names)
        for j, name in enumerate(names):
            slot = f"r{i+1}-{j+1}"
            assignments[slot] = name
            worker = root / slot
            worker.mkdir()
            write(worker / "requests.json", requests)
            (worker / "instructions.md").write_text(plan["variants"][name], encoding="utf-8")
    write(private / "assignments.json", assignments)


def collect(root, plan):
    private = root / "private"
    assignments = read(private / "assignments.json")
    answers = {}
    for slot, name in assignments.items():
        worker = root / slot
        require((worker / "instructions.md").read_text(encoding="utf-8") == plan["variants"][name],
                f"Changed instructions in {slot}")
        require(read(worker / "requests.json") == {k: c["request"] for k, c in plan["cases"].items()},
                f"Changed requests in {slot}")
        responses = read(worker / "answers.json")
        require(isinstance(responses, dict) and responses.keys() == plan["cases"].keys(),
                f"Missing or extra cases in {slot}")
        require(all(map(text, responses.values())), f"Empty response in {slot}")
        answers[slot] = responses
    return assignments, answers


def packets(plan, assignments, answers):
    """Each answer appears once at each position. Relabel independently per pass."""
    n = len(plan["variants"])
    passes = [{} for _ in range(n)]
    keys = [{} for _ in range(n)]
    for i in range(plan["repeats"]):
        slots = [s for s in assignments if s.startswith(f"r{i+1}-")]
        require(sorted(assignments[s] for s in slots) == sorted(plan["variants"]), "Unpaired arms")
        for case_id, case in plan["cases"].items():
            rng.shuffle(slots)
            row = f"{i+1}/{case_id}"
            for j in range(n):
                order = slots[j:] + slots[:j]
                mapping = {chr(65+k): s for k, s in enumerate(order)}
                keys[j][row] = mapping
                passes[j][row] = {
                    "request": case["request"], "checks": case["checks"],
                    "answers": {tag: answers[s][case_id] for tag, s in mapping.items()},
                }
    return passes, keys


def blind(root):
    private = root / "private"
    plan = read(private / "plan.json")
    assignments, answers = collect(root, plan)
    passes, keys = packets(plan, assignments, answers)
    write(private / "frozen.json", dict(plan=plan, assignments=assignments, answers=answers, keys=keys))
    for j, packet in enumerate(passes, 1):
        dest = root / f"review-{j}"
        dest.mkdir()
        write(dest / "packet.json", packet)


def score(snapshot, grades):
    plan, names, answers, keys = (snapshot[k] for k in ("plan", "assignments", "answers", "keys"))
    require(len(grades) == len(keys), "Incomplete review passes")
    votes = {slot: {k: [] for k in plan["cases"]} for slot in names}
    for key, grade in zip(keys, grades):
        require(isinstance(grade, dict) and grade.keys() == key.keys(), "Incorrect review rows")
        for row, mapping in key.items():
            case = row.split("/", 1)[1]
            require(isinstance(grade[row], dict) and grade[row].keys() == mapping.keys(),
                    f"Wrong labels in {row}")
            for label, slot in mapping.items():
                bits = grade[row][label]
                require(isinstance(bits, list) and len(bits) == len(plan["cases"][case]["checks"])
                        and all(type(b) is int and b in (0, 1) for b in bits), f"Invalid ratings in {row}")
                votes[slot][case].append(bits)

    results = {}
    for name in plan["variants"]:
        rows = {}
        for slot, variant in names.items():
            if variant != name:
                continue
            for case, ratings in votes[slot].items():
                response = answers[slot][case]
                row = slot.split("-")[0][1:] + "/" + case
                totals = [sum(column) for column in zip(*ratings)]
                rows[row] = {
                    "votes": totals,
                    "chars": len("".join(response.split())),
                    "forbidden": any(token in response for token in plan["cases"][case].get("forbid", [])),
                }
        counts = [v for r in rows.values() for v in r["votes"]]
        n = len(keys)
        results[name] = {
            "passed": sum(v == n for v in counts), "failed": counts.count(0),
            "disputed": sum(0 < v < n for v in counts),
            "forbidden_rows": [k for k, r in rows.items() if r["forbidden"]],
            "median_chars": statistics.median(r["chars"] for r in rows.values()),
            "rows": rows,
        }
    return results


def reveal(root):
    private = root / "private"
    frozen = read(private / "frozen.json")
    plan = read(private / "plan.json")
    assignments, answers = collect(root, plan)
    require((plan, assignments, answers) == (frozen["plan"], frozen["assignments"], frozen["answers"]),
            "Inputs changed after blinding")
    grades = []
    for j, key in enumerate(frozen["keys"], 1):
        dest = root / f"review-{j}"
        packet = read(dest / "packet.json")
        expected = {}
        for row, mapping in key.items():
            k = row.split("/", 1)[1]
            expected[row] = {"request": plan["cases"][k]["request"], "checks": plan["cases"][k]["checks"],
                             "answers": {tag: answers[s][k] for tag, s in mapping.items()}}
        require(packet == expected and all(list(packet[r]["answers"]) == list(expected[r]["answers"])
                                           for r in expected), "Review packet changed")
        grades.append(read(dest / "grades.json"))
    results = score(frozen, grades)
    write(root / "report.json", dict(rule=plan["rule"], model=plan["model"], passes=len(grades),
                                     results=results, grades=grades, assignments=assignments))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "blind", "reveal"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--plan", type=Path)
    args = parser.parse_args()
    try:
        if args.step == "prepare":
            require(args.plan, "Pass --plan PLAN.json")
            prepare(args.directory, read(args.plan))
        elif args.step == "blind":
            blind(args.directory)
        else:
            reveal(args.directory)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
