"""Validate visual matrices without starting a terminal or a provider."""
from types import SimpleNamespace
import unittest

from capture import LAYOUTS, SCENARIOS, SIZES, THEMES, align_wide_text, cases, kitty_images, synchronized_capture


def plan(scenario="all", size="pair", theme="cosmic", layout="rounded"):
    return list(cases(SimpleNamespace(scenario=scenario, theme=theme, size=size, layout=layout)))


class MatrixTest(unittest.TestCase):
    def test_moving_avatar_never_uses_earlier_rex_text_even_on_an_empty_gutter(self):
        for indent, header, body in [
            (4, " ╭─    Scout · Finding", " │ Two requests can refresh"),
            (1, "    Scout · Finding", "    Two requests can refresh"),
        ]:
            with self.subTest(indent=indent):
                # The working row vanishes. The sender and message both
                # move down one row, with the same visible marker.
                data = (f"\x1b[?2026h\x1b[2;1H\x1b[2K\x1b[35m{header}\x1b[0m"
                        f"\x1b[3;1H\x1b[2K{body}\x1b[0m"
                        "\x1b_Ga=t,i=1,m=0;YWJj\x1b\\"
                        f"\x1b[2;{indent+1}H\x1b_Ga=p,i=1,p=1,c=2,r=1;\x1b\\\x1b[?2026l").encode()
                log = SimpleNamespace(stat=lambda: SimpleNamespace(st_size=len(data)), read_bytes=lambda: data)
                earlier = f"<div>{header}\n{body}\nResponding</div>"
                current = f"<div>\n<span>{header}</span>\n{body}</div>"
                with self.assertRaisesRegex(RuntimeError, "avatar row 2"):
                    synchronized_capture(log, lambda: earlier, "Scout · Finding", None, timeout=0)
                frames = iter([earlier, current])
                source, images = synchronized_capture(log, lambda: next(frames), "Scout · Finding", None)
                self.assertEqual(source, current)
                self.assertEqual(images.count("<img "), 1)
                self.assertIn(f"left:{24+indent*12}px;top:44px", images)

    def test_html_is_recaptured_when_a_complete_paint_arrives_during_snapshot(self):
        log = SimpleNamespace(data=b"\x1b[?2026h\x1b[?2026l")
        log.stat = lambda: SimpleNamespace(st_size=len(log.data))
        log.read_bytes = lambda: log.data
        snapshots = iter(["older", "newer"])

        def capture():
            state = next(snapshots)
            if state == "older":
                log.data += (b"\x1b[?2026h\x1b_Ga=t,i=2,m=0;YWJj\x1b\\"
                             b"\x1b[3;2H\x1b_Ga=p,i=2,p=2,c=8,r=4;\x1b\\\x1b[?2026l")
            return f"<div>Image 1 {state}</div>"

        source, images = synchronized_capture(log, capture, "Image 1", 1)
        self.assertIn("newer", source)
        self.assertIn("top:68px", images)
        with self.assertRaisesRegex(RuntimeError, "Expected 0"):
            synchronized_capture(log, lambda: source, "Image 1", 0, timeout=0)
        log.data += b"\x1b[?2026h\x1b_Ga=d,d=I,i=2;\x1b\\"
        with self.assertRaisesRegex(RuntimeError, "Incomplete terminal paint"):
            synchronized_capture(log, lambda: source, "Image 1", 0, timeout=0)
        log.data += b"\x1b[?2026l"
        self.assertEqual(synchronized_capture(log, lambda: source, "Image 1", 0), (source, ""))

    def test_graphics_replay_retains_the_standby_upload_but_only_draws_live_placements(self):
        def packet(s):
            return b"\x1b_G" + s + b"\x1b\\"

        first = b"\x1b[1;2H" + packet(b"a=t,i=1,m=0;YWJj") + packet(b"a=p,i=1,p=1,c=2,r=1;")
        again = b"\x1b[2;5H" + packet(b"a=p,i=1,p=2,c=2,r=1;")
        self.assertEqual(kitty_images(first + again, None).count("<img "), 2)
        hidden = first + again + packet(b"a=d,d=i,i=1,p=1;") + packet(b"a=d,d=i,i=1,p=2;")
        self.assertEqual(kitty_images(hidden, 0), "")
        with self.assertRaises(RuntimeError):
            kitty_images(hidden, None)
        restored = kitty_images(hidden + again, 1)
        self.assertIn("base64,YWJj", restored)
        self.assertIn("left:72px;top:44px", restored)
        self.assertEqual(kitty_images(hidden + again + packet(b"a=d,d=I,i=1;"), 0), "")

    def test_wide_text_keeps_two_cells_without_interpreting_markup_as_text(self):
        link = '<a href="file:///src/界/&#30028;">'
        for glyph in ("界", "&#30028;", "&#x754C;"):
            self.assertEqual(align_wide_text(link + glyph + " @se</a>"),
                             link + f'<span class="wide">{glyph}</span> @se</a>')
        normal = "a\u0301 &lt; ─ &#9474; 👩‍💻"
        self.assertEqual(align_wide_text(normal), normal)

    def test_pairs_keep_the_same_scenario_theme_and_layout(self):
        runs = plan()
        self.assertEqual(len(runs), 2 * len(SCENARIOS))
        for scenario in SCENARIOS:
            self.assertEqual([case[-1] for case in runs if case[0] == scenario], ["mobile", "desktop"])
        self.assertEqual(SIZES["mobile"], (38, 24))
        self.assertEqual(SIZES["desktop"], (104, 28))

    def test_portrait_uses_the_compact_width_with_more_space_above_the_editor(self):
        self.assertEqual(plan("long", "portrait"), [("long", "cosmic", "rounded", "portrait")])
        self.assertEqual(SIZES["portrait"], (SIZES["mobile"][0], 44))

    def test_all_does_not_repeat_the_two_names_for_the_compact_grid(self):
        runs = plan("long", "all", "all", "all")
        cells = {(theme, layout, SIZES[size]) for _, theme, layout, size in runs}
        self.assertEqual(len(cells), len(runs))
        self.assertEqual(len(runs), len(THEMES) * len(LAYOUTS) * len(set(SIZES.values())))

    def test_gallery_varies_one_axis_at_a_time(self):
        runs = plan("gallery")
        baseline = ("overview", "system", "rounded", "standard")
        self.assertIn(baseline, runs)
        self.assertEqual(len(runs), len(set(runs)))
        for case in runs:
            self.assertLessEqual(sum(a != b for a, b in zip(case, baseline)), 1)
        self.assertEqual({case[1] for case in runs}, set(THEMES))
        self.assertEqual({case[2] for case in runs}, set(LAYOUTS))
        self.assertEqual({SIZES[case[3]] for case in runs}, set(SIZES.values()))
