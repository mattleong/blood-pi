"""Pinned Pi math examples and a live cross-product of independent inputs."""

from itertools import product
import json
import os
import random
from pathlib import Path
import subprocess
import unittest

VERIFY = os.getenv("VAMPYRE_CONTRACT_CHECK")
FIXTURE = Path(__file__).parent / "fixtures" / "latex.json"


def upstream():
    cli = Path(os.environ.get("VAMPYRE_REFERENCE_BINARY", "")).resolve()
    for parent in cli.parents:
        renderer = parent / "@earendil-works/pi-tui/dist/latex.js"
        if parent.name == "node_modules" and renderer.is_file():
            return renderer


def render(items, mode="latex"):
    run = subprocess.run([VERIFY, "--" + mode], input=json.dumps(items), text=True, timeout=15,
                         capture_output=True, check=True)
    values = list(map(json.loads, run.stdout.splitlines()))
    if len(values) != len(items):
        raise AssertionError(f"Got {len(values)} rows for {len(items)} inputs")
    return values


def composed_samples():
    """Nest unrelated features with a stable seed, especially one box inside a denominator."""
    rng = random.Random(1892)
    atoms = ["a", "2", r"\omega", r"\cos{t}", r"\log x", r"\sqrt{8}", r"\aleph", r"\mathbb{R}",
             r"\sum_{i=1}^2 i", r"\int_0^1", "β", r"\hat A", "⭐", "星"]

    def term(depth=0):
        if depth > 3 or rng.random() < .36:
            return rng.choice(atoms)
        if rng.random() < .38:
            op = rng.choice([r"\frac", r"\binom", r"\tfrac", r"\dfrac"])
            return op + "{" + term(depth+1) + "}{" + term(depth+1) + "}"
        if rng.random() < .35:
            return term(depth+1) + rng.choice(["_", "^"]) + "{" + term(depth+1) + "}"
        return term(depth+1) + rng.choice([" + ", "-", r" \times ", r" \cdot ", "=", " < ", r"\,"]) + term(depth+1)

    return [dict(source=term(), display=rng.choice([True, False])) for _ in range(3000)]


def comparable():
    operators = [
        r"\lim_{n\to\infty}", r"\sum_{i=0}^n", r"\int_{a}^{b}", r"\oint\nolimits_1^2",
        r"\sin", r"\operatorname*{arg\,max}_{i}", r"\mathbb{R}\ni", r"\hat{X}\to",
        r"\frac{a}{b} +", r"\sqrt[3]{x}\cdot", r"\begin{bmatrix}1 & 3\\4 & 56\end{bmatrix} =",
        r"\begin{cases}1 & x>0\\0&\text{otherwise}\end{cases} +",
    ]
    bodies = [
        r"x_i", r"\frac{1}{n^2}", r"x^2 + y^2", r"\cos(x)", r"x\notin\mathbb{Z}",
        r"\sqrt[5]{n+3}", r"\sum_{j=1}^n 2^j", r"\frac{\sqrt{\xi}}{2\pi}",
        r"\left(x^Y + x_i\right)^2", r"\begin{pmatrix}x & y\\z & w\end{pmatrix}.",
        r"\log_{10}2", r"x_i^2 + \infty", r"\unknown{q}", r"f(t) = 1 \pmod 3",
    ]
    return [dict(source=prefix + " " + body, display=display)
            for display, prefix, body in product((False, True), operators, bodies)]


@unittest.skipUnless(VERIFY, "run make integration for the compiled renderer")
class Equations(unittest.TestCase):
    def test_pinned_pi_expressions(self):
        cases = json.loads(FIXTURE.read_text())
        self.assertEqual(len(cases), 149)
        for item, actual in zip(cases, render(cases)):
            with self.subTest(source=item["source"], display=item["display"]):
                self.assertEqual(actual, item["expected"])

    @unittest.skipUnless(upstream(), "set VAMPYRE_REFERENCE_BINARY to the Pi package executable")
    def test_running_pi(self):
        cases = comparable() + composed_samples()
        adapter = """
import {readFileSync} from 'node:fs';
const {renderLatex} = await import(process.argv[1]);
const input = JSON.parse(readFileSync(0,"utf8"));
console.log(JSON.stringify(input.map(row => renderLatex(row.source, row))));
"""
        result = subprocess.run(["node", "--input-type=module", "-e", adapter, upstream()],
                                check=True, timeout=12, text=True, capture_output=True, input=json.dumps(cases))
        expected = json.loads(result.stdout)
        self.assertEqual(len(expected), len(cases))
        for item, pi, vamp in zip(cases, expected, render(cases)):
            with self.subTest(**item):
                self.assertEqual(vamp, pi)

    def test_a_layout_in_a_denominator_is_a_compound_term(self):
        self.assertEqual(render([dict(source=r"\tfrac{\hat A}{\int_0^1}", display=True)]),
                         ["     1\n(Â)/(∫ )\n     0"])

    def test_delimiters_shell_currency_and_incomplete_streams(self):
        strings = [
            (r"Map $\mathbb{C}^3$ and \(\sqrt{q}\)", "Map ℂ³ and √q"),
            ("Cost $5 and $10 or $8k–$12k, $HOME and ${PATH}", "Cost $5 and $10 or $8k–$12k, $HOME and ${PATH}"),
            (r"Costs +$50 for **this** option.", "Costs +$50 for this option."),
            (r"Use $HOME/$USER or $XDG_CONFIG_HOME/$APP_CONFIG", "Use $HOME/$USER or $XDG_CONFIG_HOME/$APP_CONFIG"),
            (r"Escaped \$x-y\$ and `$x^2$`", "Escaped $x-y$ and $x^2$"),
            (r"Unknown $y \bad{x}$", r"Unknown $y \bad{x}$"),
            (r"Map $\mathbb{C}^3", r"Map $\mathbb{C}^3"),
            (r"Map \(\mathbb{C}^3", r"Map \(\mathbb{C}^3"),
            (r"- Example $x^2$ and $$x_2$$", "- Example x² and x₂"),
        ]
        rows = render([dict(source=source) for source, _ in strings], "markdown")
        for (source, expected), result in zip(strings, rows):
            with self.subTest(source=source):
                self.assertEqual(result, [expected])

    def test_display_limits_and_orphaned_opener(self):
        expression = r"\frac{\partial^2 u}{\partial x^2} + \frac{\partial^2 u}{\partial y^2} = \sum_{i=1}^{n} \frac{1}{i^2} + \int_0^1 f(x)\,dx"
        source = "\\[\n" + expression + "\n\\]"
        orphan = "$$\nx_i\n\n| Body | Cost |\n| --- | --- |\n| $x^2$ | $5 |"
        large, small, table, pending, fence = render([
            dict(source=source, width=40), dict(source=source, width=20), dict(source=orphan),
            dict(source="\\[\nx^2"), dict(source="```text\n$x^2$\n```\n$x^2$")], "markdown")
        self.assertEqual(large, ["∂² u   ∂² u   n   1   1", "──── + ──── = ∑   ── +∫ f(x) dx", "∂ x²   ∂ y²  i=1  i²  0"])
        self.assertEqual(small[0], "\\[")
        self.assertEqual("".join(small[1:-1]), expression)
        self.assertEqual(small[-1], "\\]")
        self.assertIn("x²", "\n".join(table))
        self.assertIn("┌", "\n".join(table))
        self.assertEqual(pending, ["\\[", "x^2"])
        # A styled answer uses the language as its heading. Math stays literal
        # inside the block and resumes immediately beyond its closing fence.
        self.assertEqual(fence, ["  text", "  $x^2$", "", "x²"])

    def test_resource_limits_fall_back_instead_of_breaking_rendering(self):
        rejected = ["{" * 2048 + "a" + "}" * 2048, r"\sqrt" * 1000, r"\frac12" * 1024, "x" * 18000,
                    "\U000f0000", "a\x01b", r"\begin{matrix}" + "a&" * 1024 + r"\end{matrix}"]
        self.assertEqual(render([dict(source=s, display=True) for s in rejected]), [None] * len(rejected))
