"""Exercise metrics on temporary captures. No terminal, renderer or provider needed."""
from contextlib import redirect_stdout
from html import escape
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import metrics


PREFIX = "chat-dark-rounded-phone-width-"
DRAFT = "Add a test for a timeout."
SCREEN = "\nlab/demo in history\n\n\n\n│  › " + DRAFT + "\n╰─ demo via lab · ctx 1% ─╯"


class MetricsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def capture(self, states, grid=(38, 7)):
        manifest = dict(complete=True, sha256="0" * 64,
                        cases=[["chat", "dark", "rounded", "phone-width"]], frames=[])
        if grid:
            manifest["sizes"] = {"phone-width": grid}
        for state, text in states.items():
            name = PREFIX + state
            manifest["frames"].append(name)
            trimmed = "\n".join(line.rstrip() for line in text.splitlines()).rstrip()
            (self.folder / f"{name}.txt").write_text(trimmed + "\n")
            (self.folder / f"{name}.html").write_text(
                '<style>body {background:#000000;color:#ffffff}</style>'
                f'<div style="white-space:pre;">{escape(text)}</div>')
            (self.folder / f"{name}.png").touch()
        (self.folder / "manifest.json").write_text(json.dumps(manifest))
        return metrics.inspect(self.folder)

    def test_fixture_observations_and_draft_continuity(self):
        moved = SCREEN.replace("› ", " › ")
        report = self.capture({"tools": SCREEN, "expanded": moved, "palette": "lab / demo   1% used",
                               "notification": SCREEN.replace(DRAFT, "").replace("demo via lab", "")})
        frames = report["frames"]
        self.assertEqual(frames[PREFIX + "tools"]["draft"], [6, 6])
        self.assertEqual(frames[PREFIX + "tools"]["provider"], [7, 13])
        self.assertFalse(frames[PREFIX + "palette"]["draft_expected"])
        self.assertIsNone(frames[PREFIX + "notification"]["provider"])  # History is not the footer.
        output = StringIO()
        with redirect_stdout(output):
            metrics.describe(report)
        self.assertIn("draft moved to [6, 7]", output.getvalue())
        self.assertIn("draft not visible", output.getvalue())
        self.assertIn("draft visible 2/3", output.getvalue())

    def test_custom_anchors_are_literal_and_report_every_occurrence(self):
        self.capture({"tools": "界 a.b axb a.b\n\n\n\n\n" + DRAFT + "\ndemo-coder"})
        frame = metrics.inspect(self.folder, ["a.b", "absent"])["frames"][PREFIX + "tools"]
        self.assertEqual(frame["anchors"], {"a.b": [[1, 4], [1, 12]], "absent": []})
        self.assertIsNone(frame["model"])  # A related model is not a match.
        self.assertIsNone(frame["draft"])  # Quoted text outside the editor.

    def test_reader_rails_report_folded_drafts_separately(self):
        def rail(gap):
            return SCREEN.replace("│  › " + DRAFT, "╭─ Draft" + gap + DRAFT + " ──╮")

        result = self.capture({"browse": rail(" "), "selection": rail("  "),
                               "tools": SCREEN, "more": "╭─ Draft " + DRAFT + " ──╮\njust text"})
        frames = result["frames"]
        self.assertEqual(frames[PREFIX + "browse"]["parked_draft"], [6, 10])
        self.assertEqual(frames[PREFIX + "selection"]["parked_draft"], [6, 11])
        self.assertIsNone(frames[PREFIX + "browse"]["draft"])
        self.assertIsNone(frames[PREFIX + "more"]["parked_draft"])
        output = StringIO()
        with redirect_stdout(output):
            metrics.describe(result)
        self.assertIn("draft visible 3/4 (2 folded)", output.getvalue())
        self.assertNotIn("draft moved", output.getvalue())
        self.assertIn("draft not visible", output.getvalue())

    def test_estimated_width_markers_and_repeated_hints(self):
        text = "/…/project\ncut…\nEnter select · Enter select\n" + "界" * 20 + "\n👩‍💻\nlab/demo 8% used"
        frame = self.capture({"palette": text})["frames"][PREFIX + "palette"]
        self.assertEqual(frame["ellipsis_rows"], [2])
        self.assertEqual(frame["path_elision_rows"], [1])
        self.assertEqual(frame["repeated_hints"], ["Enter select"])
        self.assertEqual(frame["wide_rows"], [4])
        self.assertEqual(frame["unchecked_width_rows"], [5])
        self.assertEqual(frame["context"], [6, 10])
        self.assertEqual(metrics.cells("e\u0301界│"), 4)

    def test_contrast_inherits_background_and_skips_rules_and_filters(self):
        page = """<style>body {background:#ffffff;color:#000000}</style><div>abc
<div style="color:rgb(255, 255, 255)">──</div>
<div style="background-color:rgb(0, 0, 0)"><div style="color: #777777;">&#65;</div></div>
<div style="filter: invert(100%)">cursor</div>
<div style="color: rgba(0,0,0,.2)">alpha</div></div>"""
        screen = metrics.Screen(page)
        self.assertAlmostEqual(screen.minimum["ratio"], 4.69, places=2)
        self.assertEqual(screen.minimum["row"], 3)
        self.assertEqual(screen.skipped, {4, 5})
        self.assertIsNone(metrics.Screen("<style></style><div>unknown</div>").minimum)

    def test_deltas_match_exact_case_and_hyphenated_state(self):
        a = self.capture({"tools": SCREEN, "with-details": SCREEN, "old": SCREEN})
        b = self.capture({"new": SCREEN, "with-details": SCREEN, "tools": SCREEN.replace(DRAFT, "")})
        delta = metrics.compare(a, b)
        self.assertEqual(delta["matched"], 2)
        self.assertEqual(delta["removed"], [PREFIX + "old"])
        self.assertEqual(delta["added"], [PREFIX + "new"])
        self.assertEqual(delta["changes"], {PREFIX + "tools": {"draft": [[6, 6], None]}})
        c = self.capture({"tools": SCREEN}, grid=(80, 24))
        self.assertEqual(metrics.compare(a, c)["incompatible"], [PREFIX + "tools"])
        self.assertEqual(metrics.compare(a, a)["changes"], {})

    def test_legacy_manifest_does_not_assume_dimensions(self):
        frame = self.capture({"tools": SCREEN}, grid=None)["frames"][PREFIX + "tools"]
        self.assertIsNone(frame["wide_rows"])
        self.assertEqual(frame["draft"], [6, 6])

    def test_incomplete_or_inconsistent_evidence_is_an_error(self):
        self.capture({"tools": SCREEN})
        path = self.folder / "manifest.json"
        original = json.loads(path.read_text())
        for change in ({"complete": False}, {"frames": original["frames"] * 2},
                       {"cases": [["other", "dark", "rounded", "phone-width"]]},
                       {"sizes": {"phone-width": [0, 7]}}):
            path.write_text(json.dumps({**original, **change}))
            with self.subTest(change=change), self.assertRaises(ValueError):
                metrics.inspect(self.folder)
        path.write_text(json.dumps(original))
        (self.folder / f"{PREFIX}tools.txt").write_text("different frame\n")
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            metrics.inspect(self.folder)
        (self.folder / f"{PREFIX}tools.html").unlink()
        with self.assertRaises(FileNotFoundError):
            metrics.inspect(self.folder)


if __name__ == "__main__":
    unittest.main()
