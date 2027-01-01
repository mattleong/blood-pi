"""Replay fixed activity trees through the native and sibling widget renderers."""
import json
import re
from pathlib import Path
import unittest
from footer_cosmic_reference import COSMIC, VERIFY, lines

IMPORTS = r"""
import { readFileSync } from "node:fs";
import { createJiti } from "jiti";
"""

LOADER = r"""
const loader = createJiti(import.meta.url, {fsCache:false});
"""

# vamp uses readable labels and falls back to provider/model when space is
# tight. Offer just those labels to Cosmic before layout, never rewrite its
# rendered rows. Its own code still decides what fits, clips live progress,
# places timers and tree guides, and selects or omits each row. This loader
# transforms the module in memory only. The unmodified loader below pins
# the upstream output separately.
WIDGET_LOADER = r"""
const identities = (row, original) => {
    if (!row.model) return original;
    const {profile, model, modelDetail} = row.entry.row;
    const legacy = route => profile ? profile + " → " + route : route;
    const expected = [legacy(model)];
    if (modelDetail) expected.unshift(legacy(model + ":" + modelDetail));
    if (profile) expected.push(model);
    if (JSON.stringify(original) !== JSON.stringify(expected)) {
        throw new Error("Cosmic identity alternatives changed: " + JSON.stringify({expected, original}));
    }
    const role = profile ? profile + " · " : "";
    const effort = modelDetail ? " · " + modelDetail : "";
    const choices = [role + model];
    if (profile) choices.push(model);
    if (effort) choices.unshift(role + model + effort);
    const slash = model.indexOf("/");
    if (slash > 0 && slash < model.length-1)
        choices.unshift(role + model.slice(slash+1) + " via " + model.slice(0, slash) + effort);
    return choices;
};
const transform = createJiti(import.meta.url, {fsCache:false}).options.transform;
const loader = createJiti(import.meta.url, {fsCache:false, transform(options) {
    if (options.filename?.endsWith("/src/activity/row-render.ts")) {
        const call = "const suffixes = rowSuffixes(row);";
        if (options.source.split(call).length !== 2) throw new Error("Cosmic identity selection changed");
        options.source = options.source.replace(call, `const suffixes = (${identities})(row, rowSuffixes(row));`);
    }
    return transform(options);
}});
"""

ADAPTER = r"""
const { renderActivityWidget } = await loader.import("./src/activity/widget.ts");
const { activityWidgetHeight, activityInspectionKey } = await loader.import("./src/activity/widget-projection.ts");
const { activityKey } = await loader.import("./src/activity/protocol.ts");
const adapt = items => items.map(item => ({
        ...item, key:activityKey(item.owner,item.id), providerId:item.owner, generation:1, revision:String(item.revision),
        status:["parent","user"].includes(item.state) ? "needs-input" : item.state,
        inputTarget:item.state === "parent" ? "parent" : item.state === "user" ? "user" : undefined,
        kind:item.kind === "task" ? "command" : item.kind,
        parent:item.parent ? {providerId:item.owner, itemId:item.parent} : undefined,
        actions:item.actions?.map(a => ({id:a.key === "u"?"resume":"cancel", label:a.label})),
        startedAt:item.started || undefined, endedAt:item.ended || undefined,
        modelDetail:item.extra || undefined,
    }));
"""

WIDGET = r"""
for (const {items, width, height, now, dock, inspected=[]} of JSON.parse(readFileSync(0, "utf8"))) {
    const snapshot = adapt(items);
    const budget = activityWidgetHeight(snapshot, height);
    const seen = new Set(snapshot.filter(row => inspected.includes(row.id)).map(activityInspectionKey));
    const rows = renderActivityWidget(snapshot, width, budget, {now, inputDockVisible:dock, inspected:seen});
    console.log(JSON.stringify(rows.map(s=>s.replaceAll("\x1b[0m","").trimEnd())));
}
"""

REFERENCE = IMPORTS + LOADER + ADAPTER + WIDGET
NATIVE_LABELS = IMPORTS + WIDGET_LOADER + ADAPTER + WIDGET
MANAGER = IMPORTS + LOADER + ADAPTER + r"""
const { mountActivity } = await loader.import("./tests/support/activity.ts");
for (const {items, width, height, focus, keys} of JSON.parse(readFileSync(0,"utf8"))) {
    const snapshot = adapt(items);
    const section = {question:"attention",agent:"subagents",task:"tasks"}[focus];
    const {component, loads} = mountActivity(()=>snapshot,{height, initialSection:section});
    const states = [];
    for (const key of ["", ...keys]) {
        if (key) component.handleInput(({enter:"\r",escape:"\u001b"})[key] ?? key);
        component.render(width);
        if (loads.length) loads.at(-1).deliver("Result");
        component.render(width);
        const {selectedId, pane, arrangement} = component.shell.state;
        states.push({
            id:selectedId?.startsWith("[") ? JSON.parse(selectedId)[1] : selectedId ?? "",
            layout:arrangement,pane,query:component.filterQuery,technical:component.technical,follow:component.follow,
        });
    }
    console.log(JSON.stringify(states));
}
"""

NOW = 1_800_000_000_000


def agent(name, state="running", **overrides):
    row = dict(id=name, title=name, kind="agent", owner="session", revision=1, state=state)
    row.update(overrides)
    return row


# Literal cells from an awaited agent, independent of the label adapter.
# Exercise the first width of each fallback, live work displacing effort,
# the ellipsis, and the first complete summary with the longer timer.
IDENTITY_ROWS = {
    39: ("◎ ⠋ Inspector · explorer → lab/demo  1m",
         "◎ ● Inspector · explorer · lab/demo  1m"),
    44: ("◎ ⠋ Inspector · explorer → lab/demo:high  1m",
         "◎ ● Inspector · explorer · lab/demo       1m"),
    46: ("◎ ⠋ Inspector · explorer → lab/demo:high    1m",
         "◎ ● Inspector · explorer · lab/demo · high  1m"),
    50: ("◎ ⠋ Inspector · explorer → lab/demo:high        1m",
         "◎ ● Inspector · explorer · demo via lab · high  1m"),
    51: ("◎ ⠋ Inspector · explorer → lab/demo · Checkin…   1m",
         "◎ ● Inspector · explorer · lab/demo · Checkin…   1m"),
    57: ("◎ ⠋ Inspector · explorer → lab/demo:high · Checking…   1m",
         "◎ ● Inspector · explorer · lab/demo · Checking modu…   1m"),
    58: ("◎ ⠋ Inspector · explorer → lab/demo:high · Checking…    1m",
         "◎ ● Inspector · explorer · lab/demo · high · Checkin…   1m"),
    66: ("◎ ⠋ Inspector · explorer → lab/demo:high · Checking modu…   1m 32s",
         "◎ ● Inspector · explorer · demo via lab · high · Checkin…   1m 32s"),
    74: ("◎ ⠋ Inspector · explorer → lab/demo:high · Checking modules         1m 32s",
         "◎ ● Inspector · explorer · demo via lab · high · Checking modules   1m 32s"),
}


def identity_cases():
    probe = agent("Inspector", profile="explorer", model="lab/demo", extra="high", summary="Checking modules",
                  started=NOW-92000, awaited=True)
    return json.dumps([dict(items=[probe], now=NOW, width=width, height=28, dock=False) for width in IDENTITY_ROWS])


class WidgetIdentity(unittest.TestCase):
    @unittest.skipUnless(COSMIC, "set VAMPYRE_COSMIC_REFERENCE_DIR")
    def test_cosmic_widget_identity(self):
        rows = lines(["node", "--input-type=module", "-e", REFERENCE], identity_cases(),
                     Path(COSMIC) / "packages" / "pi-cosmic-ui")
        self.assertEqual([[legacy] for legacy, _ in IDENTITY_ROWS.values()], rows)

    @unittest.skipUnless(VERIFY, "set VAMPYRE_CONTRACT_CHECK")
    def test_native_widget_identity(self):
        rows = lines([VERIFY, "--activity"], identity_cases())
        self.assertEqual([[native] for _, native in IDENTITY_ROWS.values()], rows)


def samples():
    first = agent("Inspector", profile="explorer", model="lab/demo", extra="high", summary="Checking modules", started=NOW-92000)
    parent = agent("Writer", "parent", profile="worker", model="provider/r1", started=NOW-321000)
    task = agent("Compile", kind="task", summary="Resolving dependencies", started=NOW-92000)
    child = agent("Analyze", parent="Inspector", profile="code", model="lab/stable", started=NOW-132000)
    failed = agent("Tests", "failed", kind="task", summary="Process failed", started=NOW-92000, ended=NOW-61000)
    question = agent("Deploy", "user", kind="question")
    hidden = dict(question, summary="Resume from Activity", actions=[dict(key="u", label="Resume")])
    fixtures = {
        "starting": [agent("Worker", "pending", started=NOW-17000), dict(first, awaited=True)],
        "skew": [dict(parent, started=NOW+1000), dict(task, started=NOW-900000000)],
        "held": [dict(first, state="done", awaited=True, ended=NOW-2000),
                 dict(parent, state="cancelled", ended=NOW-5000), dict(task, parent="Writer")],
        "read": [failed, task],
        "archived": [dict(failed, ended=NOW-600000), dict(child, state="done", ended=NOW-16000), task],
        "chain": [agent("Deep worker", "user", parent="Analyze"), child, first, parent],
        "simple": [first, parent, task],
        "nested": [first, child, dict(parent, parent="Analyze"), dict(task, parent="Inspector")],
        "docked": [question, first, task],
        "hidden": [hidden, agent("Database", "pending", kind="question"), task],
        "failures": [first, failed],
        "owners": [dict(first, state="done", ended=NOW-1000), child, dict(task, parent="Analyze"), failed],
        "states": [agent("Queued", "pending"), agent("Paused", "paused"), agent("Review", "blocked"), agent("Stopping", "stopping")],
        "overflow": [first, child, parent, failed, task, question] + [agent(f"Worker {i}", "running") for i in range(7)],
    }
    for label, items in fixtures.items():
        for width in [24, 41, 57, 80, 120, 180]:
            for height in ([6, 10, 28] if label == "overflow" else [28]):
                yield label, dict(items=items, width=width, height=height, now=NOW, dock=label in ["docked", "hidden"],
                              inspected=["Tests"] if label == "read" else [])


def native_status(row, items):
    # Only adapt the status glyph. Agents use static marks in the widget
    # and sidebar, while tasks keep the live spinner. Leave titles, routes,
    # tree guides, action labels, spacing and elapsed times under comparison.
    match = re.match(r"^[│ ]*(?:[├└]─ )?(?:◎ )?([⠋◌‖⊘⚠✗]) (.*)$", row)
    if not match:
        return row
    mark, label = match.groups()
    if mark != "✗" and not any(item["kind"] == "agent" and label.split(" · ", 1)[0].rstrip() == item["title"]
                              for item in items):
        return row
    native = {"⠋": "●", "◌": "○", "‖": "○", "⊘": "–", "⚠": "!", "✗": "!"}
    return row[:match.start(1)] + native[mark] + row[match.end(1):]


def transitions():
    inspector = agent("Inspector", profile="reviewer", model="lab/demo", extra="high", started=NOW-18000)
    child = agent("Verify", parent="Inspector", kind="task", summary="Running tests")
    ask = agent("Deploy", "user", kind="question", parent="Verify")
    user = agent("Question", "user", kind="question")
    build = agent("Build", kind="task", started=NOW-10000)
    failed = agent("Tests", "failed", parent="Inspector", ended=NOW-3000)
    rows = [inspector, child, ask, user, build, failed]
    sequences = [
        ("user", rows, None, ["w", "w", "j", "k", "enter", "enter"]),
        ("agent", rows, "agent", ["k", "k", "k", "enter", "enter", "j", "h", "l", "j"]),
        ("task", rows, "task", ["enter", "t", "t", "f", "f", "escape", "k", "enter", "enter"]),
        ("urgent", [user, inspector, build, dict(ask, parent="Build")], "task", ["h", "z", "h", "w", "w", "z", "z"]),
        ("nested", [build, user, dict(ask, parent="Build")], "task", ["k", "z", "j", "z", "h"]),
        ("inspect", [inspector, failed, build], None, ["enter", "f", "f", "escape", "j", "enter", "t", "escape"]),
        ("filter", [inspector, failed, build], None, ["/", *"failed", "enter", "j", "escape"]),
        ("clear", [inspector, failed, build], None, ["/", *"tests", "escape", "k", "j"]),
        ("fold", [inspector, child, build], None, ["h", "l", "h", "h", "enter", "enter", "j"]),
        ("history", [dict(inspector, state="done"), failed, build], "agent", ["l", "j", "k", "l"]),
    ]
    for name, items, focus, keys in sequences:
        for width, height in [(57, 20), (57, 46), (80, 24), (120, 30), (180, 56)]:
            yield name, dict(items=items, width=width, height=height, now=NOW, keys=keys, focus=focus)


@unittest.skipUnless(COSMIC and VERIFY, "set VAMPYRE_COSMIC_REFERENCE_DIR and VAMPYRE_CONTRACT_CHECK")
class CosmicActivity(unittest.TestCase):
    def test_cosmic_widget(self):
        scenarios = list(samples())
        payload = json.dumps([params for _, params in scenarios])
        want = lines(["node", "--input-type=module", "-e", NATIVE_LABELS], payload,
                     Path(COSMIC) / "packages" / "pi-cosmic-ui")
        have = lines([VERIFY, "--activity"], payload)
        self.assertEqual(len(scenarios), len(want))
        self.assertEqual(len(scenarios), len(have))
        for (label, sample), expected, actual in zip(scenarios, want, have):
            with self.subTest(case=label, columns=sample["width"], height=sample["height"]):
                self.assertEqual([native_status(row, sample["items"]) for row in expected], actual)

    def test_activity_navigation(self):
        scenarios = list(transitions())
        payload = json.dumps([params for _, params in scenarios])
        want = lines(["node", "--input-type=module", "-e", MANAGER], payload,
                     Path(COSMIC) / "packages" / "pi-cosmic-ui")
        have = lines([VERIFY, "--manager"], payload)
        self.assertEqual(len(scenarios), len(want))
        self.assertEqual(len(scenarios), len(have))
        for (label, sample), expected, actual in zip(scenarios, want, have):
            with self.subTest(case=label, columns=sample["width"], height=sample["height"]):
                self.assertEqual(len(sample["keys"]) + 1, len(expected))
                self.assertEqual(len(expected), len(actual))
                for index, (before, after) in enumerate(zip(expected, actual)):
                    self.assertEqual(before, after, f"after {sample['keys'][:index]}")
