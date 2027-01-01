"""Run the sibling's real layout with the exact state fed to the Blood renderer."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


COSMIC = os.environ.get("VAMPYRE_COSMIC_REFERENCE_DIR")
VERIFY = os.environ.get("VAMPYRE_CONTRACT_CHECK")

# Keep this adapter narrow. Geometry, clipping, placement, ordering, compact
# density and coloring decisions must come from the reference checkout.
REFERENCE = r"""
import { readFileSync } from "node:fs";
import { createJiti } from "jiti";
const loader = createJiti(import.meta.url, {fsCache:false});
const { footerLines } = await loader.import("./src/footer/component.ts");
const { builtinContributions, orderedContributions, applyTextDecorations } = await loader.import("./src/footer/builtin-contributions.ts");
const { DEFAULT_CONFIG } = await loader.import("./src/config/schema.ts");
const theme = {fg: (_, text) => text};
for(const {data, repository:r = {}, width, footer = {}} of JSON.parse(readFileSync(0, "utf8"))) {
    const settings = {...DEFAULT_CONFIG.footer, ...footer};
    const compact = settings.density === "compact" || (settings.density === "auto" && width < 72);
    const context = data.usage;
    const host = {
        cwd:data.location, model:data.model ? {id:data.model, provider:data.provider, reasoning:!!data.effort} : undefined,
        branch:r.branch ?? null, sessionName:data.name, thinking:data.effort, subscription:data.billing === "(sub)",
        providerCount:data.provider ? 2 : 1, extensionStatuses:[],
    };
    const inputs = {totals:{...data.tokens, cost:data.cost ?? 0},
                    gitStatus:{...r, linesAdded:r.added, linesRemoved:r.removed},
                    pullRequestNumber:r.number};
    // Compact vamp routes include the provider. Give Cosmic that same label
    // before it measures, sorts, clips and chooses which fields to omit.
    const values = builtinContributions(host, inputs, new Map()).map(entry => {
        if (entry.id !== "model" || !host.model?.provider) return entry;
        if (entry.compactText !== host.model.id) throw new Error("Unexpected Cosmic compact model");
        return {...entry, compactText:host.model.provider + "/" + entry.compactText};
    });
    if(data.fast) values.push({kind:"text",id:"openai.fast",region:"identity",text:data.fast,priority:80,decorates:"effort"});
    if(data.routes) values.push({kind:"text",id:"subagents",region:"identity",text:"subagents: "+data.routes,
                                compactText:"⧉ "+data.routes,priority:70});
    for (const group of data.quotas ?? []) {
        const parts = [];
        for (const w of group.windows) {
            parts.push(w.label + ": " + (w.left == null ? "--" : w.left + "%"));
            if (w.reset) parts.push(w.label + " ↺ " + w.countdown + " - " + w.reset);
        }
        values.push({kind:"text",id:group.key,region:"details",label:group.provider,text:"Usage: "+(parts.join(" | ") || "--")});
    }
    const ordered = applyTextDecorations(orderedContributions(values, {footer:settings}));
    const omitted = new Set();
    const rows = footerLines(ordered, width, theme, compact, context, undefined, omitted);
    console.log(JSON.stringify({rows:rows.map(line => line.replaceAll("\x1b[0m","")), omitted:[...omitted].sort()}));
}
"""


def samples():
    usage = dict(tokens=43520, contextWindow=128000, percent=34)
    model = dict(model="demo", location="~/dev/vampyre", effort="medium", usage=usage)
    git = dict(branch="develop", added=12, removed=2, staged=6, modified=2, untracked=3,
               ahead=2, behind=1, conflicts=1, number=48)
    counts = dict(input=5000, output=46, cacheRead=55555, cacheWrite=145)
    complex_model = dict(model, provider="cloud", model="gpt-5.6", fast="⚡", routes="built-in", tokens=counts)
    limits = [dict(key="openai.usage", provider="OpenAI", windows=[
        dict(label="5h", left=75, countdown="3h 15m", reset="12:34 PM"),
        dict(label="7d", left=21, countdown="6d", reset="Dec 31, 3:07 PM")])]
    cases = {
        "limits": (dict(model, quotas=limits), {}, {}),
        "partial": (dict(model, quotas=[dict(key="openai.usage", provider="OpenAI",
                    windows=[dict(label="7d", left=None, countdown="9m", reset="7:06 PM")])]), {}, {}),
        "reordered": (dict(complex_model, name="work", location="~/dev/项目"),
                      dict(git, branch="feature/résumé"), dict(order=["branch", "location", "effort", "model"])),
        "large": (dict(model, tokens=dict(input=84114433, output=1422), cost=0.001, location="~/🌙/moon",
                       usage=dict(tokens=456000, contextWindow=400000, percent=114)), {}, {}),
        "fresh": (model, {}, {}),
        "unknown": (dict(model, usage=dict(tokens=None, contextWindow=128000, percent=None)), {}, {}),
        "occupied": (dict(complex_model, name="Fix the build", cost=0.004), git, {}),
        "dirty": (dict(complex_model, routes="QA* · delegate", cost=0.201), git, dict(hidden=["location"])),
        "short": (dict(model, tokens=counts, cost=0.00001), {}, dict(density="compact")),
        "quiet": (dict(complex_model, billing="(sub)"), git, dict(hidden=["context", "git", "metrics", "effort"])),
        "subscription": (dict(model, billing="(sub)", routes="built-in"), dict(branch="main"), {}),
        "comfortable": (dict(complex_model, name="Checkpoint", billing="(sub)", cost=1.7),
                        dict(git, branch="feature/compact-footers"), dict(density="comfortable")),
    }
    for label, (data, repo, settings) in cases.items():
        for width in (19, 24, 32, 41, 48, 57, 64, 71, 72, 80, 93, 110, 132, 180):
            yield label, dict(data=data, repository=repo, width=width, footer=settings)


def lines(command, payload, cwd=None):
    # Node's readFileSync(0) can fail with EAGAIN for a large, piped fixture.
    with tempfile.TemporaryFile("w+", encoding="utf-8") as source:
        source.write(payload)
        source.seek(0)
        out = subprocess.run(command, stdin=source, text=True, capture_output=True, cwd=cwd, timeout=45)
    if out.returncode:
        raise AssertionError(f"{command[0]} failed ({out.returncode})\n{out.stderr[-1600:]}")
    return [json.loads(row) for row in out.stdout.splitlines()]


@unittest.skipUnless(COSMIC and VERIFY, "set VAMPYRE_COSMIC_REFERENCE_DIR and VAMPYRE_CONTRACT_CHECK")
class CosmicFooter(unittest.TestCase):
    def test_cosmic_footer(self):
        scenarios = list(samples())
        payload = json.dumps([params for _, params in scenarios])
        want = lines(["node", "--input-type=module", "-e", REFERENCE], payload,
                     Path(COSMIC) / "packages" / "pi-cosmic-ui")
        have = lines([VERIFY, "--footer"], payload)
        self.assertEqual(len(scenarios), len(want))
        self.assertEqual(len(scenarios), len(have))
        for (label, sample), expected, actual in zip(scenarios, want, have):
            with self.subTest(case=label, columns=sample["width"]):
                self.assertEqual(expected, actual)
