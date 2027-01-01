"""Interactive model selection and live session scope with local providers."""

import json
import unittest

import terminal
from cli import Harness


def pasted(text):
    return "\x1b[200~" + text + "\x1b[201~\r"


class ModelPicker(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.lab = {
            "baseUrl": self.url, "apiKey": "test-fixture", "api": "openai-completions",
            "models": [
                {"id": "demo", "name": "Demo", "reasoning": True},
                {"id": "demo-alpha", "name": "Alpha Display", "label": "preview", "rank": 1},
                {"id": "demo-beta", "name": "Demo Beta"},
                {"id": "shared", "name": "Shared"},
            ],
        }
        self.provider(self.lab)
        self.config = self.agent / "settings.json"
        self.settings(dict(defaultProvider="lab", defaultModel="demo-beta"))

    def ui(self, *args):
        return self.terminal("--no-session", "--approve", *args, rows=46, columns=115)

    def test_narrow_list_shows_provider_and_selected_alias_across_resize(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/model\r")
            tty.wait("Models · /login")
            tty.wait("Enter use now")
            tty.wait("Ctrl+S set default")
            tty.wait("demo-alpha via lab")
            tty.send("alpha")
            tty.wait("Alpha Display · preview")
            tty.resize(104, 28)
            tty.wait("demo-alpha via lab")
            tty.wait("Alpha Display · preview")
            tty.send("\r")
            tty.wait("Model: demo-alpha via lab")

    def test_per_model_thinking_marks_the_saved_global_level_without_changing_it(self):
        self.settings({"modelThinkingLevels": {"lab/demo": "high"}})
        local = self.cwd / ".blood-pi/settings.json"
        local.parent.mkdir(exist_ok=True)
        local.write_text(json.dumps({"modelThinkingLevels": {"lab/demo": "low"}}))
        project = local.read_bytes()
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            # The first launch records its changelog marker. Measure only
            # the effect of inspecting and dismissing the role-independent setting.
            original = self.config.read_bytes()
            self.assertEqual(json.loads(original)["modelThinkingLevels"], {"lab/demo": "high"})
            tty.send("/settings thinking per model\r")
            tty.wait("Thinking per model")
            tty.send("\r")
            tty.wait("Models · /login")
            tty.wait("Enter choose")
            self.assertNotIn(b"set default", tty.log[tty.start:])
            tty.send("lab/demo\r")
            tty.wait("demo via lab · Global")
            tty.wait("✓ high")
            tty.wait("Also sets this session.")
            tty.wait("default stays low.")
            tty.send("\x1b")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor(24)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(local.read_bytes(), project)

    def test_direct_reference_requires_exact_available_id(self):
        with self.ui() as tty:
            tty.send(pasted("/model DEMO-BETA"))
            tty.wait("Model: demo-beta")
            tty.send(pasted("/model demo-a"))
            tty.wait("demo-alpha via lab")
            tty.wait("Alpha Display · preview")
            tty.send("\r")
            tty.wait("Model: demo-alpha")
        self.assertEqual(json.loads(self.config.read_text())["defaultModel"], "demo-beta")

    def test_out_of_scope_query_can_switch_to_all_without_losing_filter(self):
        with self.ui("--models", "lab/demo") as tty:
            tty.send(pasted("/model lab/demo-alpha"))
            tty.wait("Scope: scoped")
            tty.wait("No matching models")
            tty.send("\t")
            tty.wait("Scope: all")
            tty.wait("Alpha Display · preview")
            tty.send("\r")
            tty.wait("Model: demo-alpha")

    def test_ambiguous_name_prompts_and_qualified_name_selects(self):
        mirror = dict(self.lab, models=[{"id": "shared", "name": "Mirror Model"}])
        (self.agent / "models.json").write_text(json.dumps({"providers": {"lab": self.lab, "mirror": mirror}}))
        with self.ui() as tty:
            tty.send(pasted("/model shared"))
            tty.wait("shared via mirror")
            tty.wait("Mirror Model")
            tty.wait("shared via lab")
            tty.send("\x1b[27u")
            tty.send(pasted("/model mirror/shared"))
            tty.wait("Model: shared via mirror")
            tty.send("/model\r")
            tty.wait("› ✓ shared via mirror")
            tty.wait("Mirror Model")
            tty.send("\x1b[27u")

    def test_default_prefix_highlights_the_saved_choice(self):
        with self.ui() as tty:
            tty.send("/model\r")
            tty.wait("› ✓ demo via lab")
            tty.wait("128k context · reasoning")
            tty.wait("demo-beta via lab")
            tty.wait("default")
            tty.send("def")
            tty.wait("›   demo-beta via lab")
            tty.send("\r")
            tty.wait("Model: demo-beta")

    def test_save_replaces_both_fields_and_the_live_default(self):
        self.settings({"defaultProvider": "lab", "defaultModel": "demo-beta", "other": 37})
        with self.ui() as tty:
            tty.send(pasted("/model preview"))
            tty.wait("Alpha Display · preview")
            tty.send("\x13")
            tty.wait("Default model: lab/demo-alpha")
            tty.send("/model\r")
            tty.wait("Alpha Display · preview · default")
            tty.send("\x1b[27u")
        saved = json.loads(self.config.read_text())
        self.assertEqual((saved["defaultProvider"], saved["defaultModel"], saved["other"]), ("lab", "demo-alpha", 37))

    def test_cycles_outside_the_list_and_into_a_single_allowed_model(self):
        with self.ui("--models", "lab/demo-alpha,lab/demo-beta") as tty:
            tty.send("\x1b[112;6u")
            tty.wait("Model: demo-beta")
            tty.send("\x10")
            tty.wait("Model: demo-alpha")
        with self.ui("--models", "lab/demo-beta") as tty:
            tty.send("\x10")
            tty.wait("Model: demo-beta")
            tty.send("\x10")
            tty.wait("No other models available.")

    def test_selection_applies_on_escape_and_search_clear_does_not_cancel(self):
        with self.ui() as tty:
            tty.send("/scoped-models\r")
            tty.wait("Session-only")
            tty.send("\x18")
            tty.wait("0/4 enabled (unsaved)")
            tty.send("preview")
            tty.wait("Alpha Display · preview")
            tty.send("\x01")
            tty.wait("1/4 enabled (unsaved)")
            tty.send("\x03")
            tty.wait("demo-beta")
            tty.send("\x1b[27u\x10")
            tty.wait("Model: demo-alpha")
            self.assertNotIn("enabledModels", json.loads(self.config.read_text()))
            tty.send("/model\r")
            tty.wait("Scope: scoped")
            tty.send("\x1b[27u")
        self.assertNotIn("enabledModels", json.loads(self.config.read_text()))

    def test_persist_outside_scope_keeps_wildcards_and_reenables_cycle(self):
        self.settings({"enabledModels": ["lab/demo:high", "missing/other*"], "foreign": 42})
        with self.ui() as tty:
            tty.send(pasted("/model lab/demo-beta"))
            tty.wait("No matching models")
            tty.send("\t")
            tty.wait("›   demo-beta via lab")
            tty.send("\x13")
            tty.wait("Default model: lab/demo-beta")
            tty.send("\x10")
            tty.wait("Model: demo")
            tty.send("\x10")
            tty.wait("Model: demo-beta")
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved["enabledModels"], ["lab/demo:high", "missing/other*", "lab/demo-beta"])
        self.assertEqual(saved["foreign"], 42)

    def test_scope_save_preserves_raw_references_and_live_reasoning_after_reorder(self):
        previous = ["lab/demo:high", "demo-beta", "missing/other*", "lab/demo-a*"]
        self.settings({"enabledModels": previous})
        with self.ui() as tty:
            tty.send("/scoped-models\r")
            tty.wait("3/4 enabled · 1 unavailable")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            self.assertEqual(json.loads(self.config.read_text())["enabledModels"], previous)
            tty.send("\x1b[1;3B")
            tty.wait("(unsaved)")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            self.assertEqual(json.loads(self.config.read_text())["enabledModels"],
                             ["demo-beta", "lab/demo:high", "missing/other*", "lab/demo-a*"])
            tty.send("\x1b[27u\x1b[112;6u")
            tty.wait("Model: demo-beta via lab")
            tty.send("\x10")
            tty.wait("Model: demo via lab")
            tty.send("/thinking\r")
            tty.wait("✓ high")
            tty.send("\x1b[27u")

    def test_scope_removing_a_glob_member_keeps_effort_on_remaining_models(self):
        self.settings({"enabledModels": ["lab/demo*:high", "shared"]})
        with self.ui() as tty:
            tty.send("/scoped-models\r")
            tty.wait("4/4 enabled")
            tty.send("demo-beta\r")
            tty.wait("3/4 enabled (unsaved)")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            tty.send("\x1b[27u")
        self.assertEqual(json.loads(self.config.read_text())["enabledModels"],
                         ["lab/demo:high", "lab/demo-alpha:high", "shared"])

    def test_unavailable_entries_can_be_saved_reordered_and_removed(self):
        self.settings({"enabledModels": ["lab/demo", "lab/demo-beta", "gone/missing"]})
        with self.ui() as tty:
            tty.send("/scoped-models\r")
            tty.wait("2/4 enabled · 1 unavailable")
            tty.wait("gone/missing [unavailable]")
            tty.send("\x1b[1;3B")
            tty.wait("(unsaved)")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            self.assertEqual(json.loads(self.config.read_text())["enabledModels"],
                             ["lab/demo-beta", "lab/demo", "gone/missing"])
            tty.send("gone")
            tty.wait("Model unavailable")
            tty.send("\r")
            tty.wait("No matching models")
            tty.send("\x03")
            tty.wait("demo-beta")
            tty.send("\x01")
            tty.wait("all enabled (unsaved)")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            tty.send("\x1b[27u")
        self.assertNotIn("enabledModels", json.loads(self.config.read_text()))

    def test_provider_toggle_under_a_filter_applies_to_whole_provider_only(self):
        mirror = dict(self.lab, models=[{"id": "shared", "name": "Mirror Model"}])
        (self.agent / "models.json").write_text(json.dumps({"providers": {"lab": self.lab, "mirror": mirror}}))
        with self.ui() as tty:
            tty.send("/scoped-models\r")
            tty.wait("all enabled")
            tty.send("demo-beta")
            tty.wait("› ✓ demo-beta via lab")
            tty.send("\x10")
            tty.wait("1/5 enabled (unsaved)")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            tty.send("\x1b[27u")
        self.assertEqual(json.loads(self.config.read_text())["enabledModels"], ["mirror/shared"])


if __name__ == "__main__":
    unittest.main()
