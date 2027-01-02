import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import blind


class BlindTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "sample"
        self.plan = {
            "variants": {"red": "", "blue": "private A", "yellow": "private B"},
            "model": "fixed", "rule": "No regressions", "repeats": 2,
            "cases": {
                "x": {"request": "Question", "checks": ["A", "B"], "forbid": ["TRIP"]},
                "y": {"request": "Other", "checks": ["C"]},
            },
        }
        blind.prepare(self.root, self.plan)
        self.names = blind.read(self.root / "private/assignments.json")
        for slot, name in self.names.items():
            blind.write(self.root / slot / "answers.json",
                        {"x": "TRIP" if name == "red" else "答 案", "y": "two"})

    def reviews(self):
        blind.blind(self.root)
        for i in range(1, 4):
            dest = self.root / f"review-{i}"
            packet = blind.read(dest / "packet.json")
            ratings = {}
            for row, value in packet.items():
                ratings[row] = {k: ([int(v != "TRIP"), int(i != 2)] if row.endswith("/x") else [1])
                                for k, v in value["answers"].items()}
            blind.write(dest / "grades.json", ratings)

    def test_balanced_and_anonymous(self):
        self.reviews()
        snapshot = blind.read(self.root / "private/frozen.json")
        for rep in [1, 2]:
            slots = {s for s in self.names if s.startswith(f"r{rep}-")}
            for case in self.plan["cases"]:
                for label in "ABC":
                    self.assertEqual({k[f"{rep}/{case}"][label] for k in snapshot["keys"]}, slots)
        for f in self.root.glob("review-*/packet.json"):
            for secret in ("red", "blue", "yellow", "private", "regressions", "fixed"):
                self.assertNotIn(secret, f.read_text())
        for s in self.names:
            self.assertEqual(blind.read(self.root / s / "requests.json"), {"x": "Question", "y": "Other"})

    def test_unblind_and_disputes(self):
        self.reviews()
        blind.reveal(self.root)
        results = blind.read(self.root / "report.json")["results"]
        for name, result in results.items():
            red = name == "red"
            self.assertEqual(result["forbidden_rows"], ["1/x", "2/x"] if red else [])
            self.assertEqual(result["passed"], 2 if red else 4)
            self.assertEqual(result["failed"], 2 if red else 0)
            self.assertEqual(result["disputed"], 2)
            self.assertEqual(result["median_chars"], 3.5 if red else 2.5)
        with self.assertRaises(FileExistsError):
            blind.reveal(self.root)

    def test_incomplete_or_changed_inputs(self):
        file = self.root / "r1-1/answers.json"
        file.write_text('{"x":"a"}')
        with self.assertRaises(ValueError):
            blind.blind(self.root)
        self.assertFalse((self.root / "private/frozen.json").exists())
        file.write_text('{"x":"a","y":"b"}')
        self.reviews()
        file.write_text('{"x":"changed","y":"b"}')
        with self.assertRaises(ValueError):
            blind.reveal(self.root)

    def test_missing_or_invalid_votes(self):
        self.reviews()
        file = self.root / "review-2/grades.json"
        grades = blind.read(file)
        file.unlink()
        with self.assertRaises(FileNotFoundError):
            blind.reveal(self.root)
        for invalid in ([], [1], [True, 0], [2, 0], "11"):
            grades["2/x"]["C"] = invalid
            file.write_text(json.dumps(grades))
            with self.assertRaises(ValueError):
                blind.reveal(self.root)
        self.assertFalse((self.root / "report.json").exists())

    def test_edited_packet(self):
        self.reviews()
        (self.root / "review-1/packet.json").write_text("{}")
        with self.assertRaises(ValueError):
            blind.reveal(self.root)

    def test_reordered_answers(self):
        self.reviews()
        path = self.root / "review-1/packet.json"
        packet = blind.read(path)
        row = packet["1/x"]
        row["answers"] = dict(reversed(list(row["answers"].items())))
        path.write_text(json.dumps(packet))
        with self.assertRaises(ValueError):
            blind.reveal(self.root)

    def test_two_models_same_instructions(self):
        self.plan["variants"] = {"first": "", "second": ""}
        self.root = self.root / "pair"
        blind.prepare(self.root, self.plan)
        for slot in blind.read(self.root / "private/assignments.json"):
            blind.write(self.root / slot / "answers.json", {"x": "a", "y": "b"})
        blind.blind(self.root)
        for i in (1, 2):
            dest = self.root / f"review-{i}"
            packet = blind.read(dest / "packet.json")
            blind.write(dest / "grades.json", {row: {tag: [int(i == 1)] * len(v["checks"])
                                                    for tag in v["answers"]} for row, v in packet.items()})
        blind.reveal(self.root)
        for r in blind.read(self.root / "report.json")["results"].values():
            self.assertEqual((r["passed"], r["failed"], r["disputed"]), (0, 0, 6))

    def test_duplicate_key(self):
        (self.root / "r2-1/answers.json").write_text('{"x":"a","y":"b","x":"c"}')
        with self.assertRaises(ValueError):
            blind.blind(self.root)


if __name__ == "__main__":
    unittest.main()
