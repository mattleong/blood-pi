"""Live configuration and legacy Pi shortcut names."""
import json
import time
import unittest

from cli import Harness
import terminal


class Keybindings(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.path = self.agent / "keybindings.json"

    def test_configurable_split_alt_chord(self):
        self.env["VAMPYRE_TUI_ESC_TIMEOUT"] = "400"
        with self.terminal("--no-session") as tty:
            tty.send("alpha")
            tty.wait("alpha")
            tty.send("\x1b")
            time.sleep(0.050)
            tty.send("bZ\r")
            tty.wait("Done ✓")
        self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], "Zalpha")

    def test_vim_picker_search_respects_a_remapped_slash(self):
        self.path.write_text(json.dumps({"tui.select.down": ["down", "/"]}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/settings\r")
            tty.wait("i search")
            tty.wait("› Auto-compact")
            tty.send("/")
            tty.wait("› Subagent profiles")
            tty.send("i")
            tty.wait("▏ Search settings")
            tty.send("theme")
            tty.wait("/ theme▏")
            tty.send("\x1b[27u")
            tty.wait("› Subagent profiles")
            tty.send("q")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_settings_typing_and_paste_restore_the_previous_filter_and_selection(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                tty.wait("› Auto-compact")
                tty.send("?")
                tty.wait("/ search · or paste text")
                tty.send("?")
                tty.wait("? more")
                tty.send("/image\x1b[B")
                tty.wait("› Image width")
                tty.send("\x1bn")
                tty.wait("/ image · i edit")
                # An unbound initial types directly. Pasting bypasses the
                # usual i shortcut, even with a retained search on screen.
                for keys, query in (("theme", "theme"), ("\x1b[200~image protocol\x1b[201~", "image protocol")):
                    tty.send(keys)
                    tty.wait(f"/ {query}▏")
                    tty.wait("Esc restore")
                    tty.send("\x1b[27u")
                    tty.wait("/ image · i edit")
                    tty.wait("› Image width")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_slash_starts_search_in_type_first_lists_without_an_extra_escape(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("kept draft\x12")
            tty.wait("/ ▏ Type to search actions")
            tty.send("/")
            tty.wait("/ ▏ Search actions")
            tty.send("hotkeys")
            tty.wait(" /hotkeys▏")
            tty.send("\r")
            tty.wait("/ ▏ Type to search keys")
            tty.send("/")
            tty.wait("/ ▏ Search keys")
            tty.send("quote")
            tty.wait("Copy or quote lines")
            tty.send("\x1b[27u")
            tty.wait(" /hotkeys▏")
            tty.send("\x1b[27u")
            tty.wait("kept draft")
            tty.send("\x03")
            tty.wait_editor(24)
            tty.send("/model\r")
            tty.wait("/ ▏ Type to search models")
            tty.send("/")
            tty.wait("/ ▏ Search models")
            tty.send("lab/demo-alpha")
            tty.wait("/ lab/demo-alpha▏")
            tty.send("\x1b[27u")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_command_slash_attaches_without_moving_the_first_editable_cell(self):
        from interaction import click, label_cell
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("kept draft\x12session")
                tty.wait_frame("/ session▏")
                x, y = label_cell(tty, "/ session▏", history=True)
                tty.send("\x15/session")
                tty.wait_frame(" /session▏")
                self.assertEqual(label_cell(tty, "/session▏", history=True), (x + 1, y))
                self.assertIn("› /session", tty.painted_rows())
                tty.send(click(x + 2, y) + "x")
                tty.wait_frame(" /xsession")
                tty.send("\x1b[27u")
                tty.wait("kept draft")
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_the_leading_slash_opens_the_same_field_in_both_picker_styles(self):
        from interaction import click, label_cell
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                slash = label_cell(tty, "/ search settings")
                tty.send(click(*slash))
                tty.wait_frame("/ ▏ Search settings")
                self.assertIn("Esc Normal", tty.painted_rows())
                tty.send("ijk")
                tty.wait("/ ijk▏")
                tty.send("\x1b[27u")
                tty.wait_frame("/ search settings")
                self.assertIn("↑↓ j/k move", tty.painted_rows())
                tty.send("q")
                tty.wait_editor(rows)
                tty.send("/model\r")
                slash = label_cell(tty, "/ ▏ Type to search models")
                tty.send(click(*slash))
                tty.wait_frame("/ ▏ Search models")
                tty.send("lab/demo-alpha")
                tty.wait_frame("/ lab/demo-alpha▏")
                self.assertIn("demo-alpha via lab", tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_browse_target_moves_focus_back_to_matches_and_preserves_the_filter(self):
        from interaction import click, label_cell
        self.path.write_text(json.dumps({"app.navigation": "ctrl+q"}))
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                tty.wait("› Auto-compact")
                tty.send("/image\x1b[B")
                tty.wait("› Image width")
                tty.wait("Ctrl+U clear")
                if columns == 38:
                    tty.send("?")
                tty.send(click(*label_cell(tty, "Ctrl+Q Normal")))
                tty.wait("/ image · i edit")
                tty.wait("j/k move")
                tty.send("k")
                tty.wait("› Image protocol")
                tty.send("i")
                tty.wait("/ image▏")
                tty.send("\x11")
                tty.wait("/ image · i edit")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_remapped_question_mark_and_edit_click_return_to_the_same_caret(self):
        from interaction import click, label_cell
        self.path.write_text(json.dumps({"app.navigation": "?", "tui.select.down": ["down", "i"]}))
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                tty.wait("› Auto-compact")
                tty.send("/thme\x1b[D\x1b[D?")
                tty.wait_frame("/ thme · ? edit")
                tty.send(click(*label_cell(tty, "? edit")) + "e")
                tty.wait_frame("/ theme")
                self.assertIn("Esc restore", tty.painted_rows())
                tty.send(click(*label_cell(tty, "Esc restore", history=True)))
                tty.wait_frame("/ thme · ? edit")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_guide_clear_obeys_its_remap_and_yank_restores_the_search(self):
        from interaction import click, label_cell
        self.path.write_text(json.dumps({"tui.editor.deleteToLineStart": "ctrl+g"}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/settings\r")
            tty.wait("› Auto-compact")
            tty.send("/image")
            tty.wait("/ image▏")
            tty.wait("Esc show all")
            tty.send("?")
            # The same label moves from the query to the guide. Wait for
            # the guide to finish painting before reading its coordinates.
            tty.wait("? less")
            clear = label_cell(tty, "Ctrl+G clear")
            self.assertNotEqual(clear[1], label_cell(tty, "/ image▏")[1])
            tty.send(click(*clear))
            tty.wait("/ ▏ Search settings")
            tty.wait("› Auto-compact")
            tty.send("\x19")
            tty.wait("/ image▏")
            tty.send(click(*label_cell(tty, "Esc show all")))
            tty.wait("/ search")
            tty.send("q")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_unscoped_model_tab_moves_by_one_row_and_follows_a_remap(self):
        for key in ("tab", "ctrl+g"):
            self.path.write_text(json.dumps({"tui.input.tab": key}))
            with self.subTest(key=key), self.terminal("--no-session", columns=38, rows=24) as tty:
                tty.send("/model\r")
                tty.wait("demo-alpha via lab")
                # A reassigned physical Tab must not move the selection first.
                tty.send("\t\r" if key == "tab" else "\t\x07\r")
                tty.wait("Model: demo-alpha")
        self.assertFalse(self.requests)

    def test_picker_help_tracks_the_resolved_binding_and_filter_mode(self):
        self.path.write_text(json.dumps({"app.menu.help": "ctrl+y", "app.navigation": "ctrl+q"}))
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.send("\x12")
            tty.wait("Ctrl+Y more")
            tty.send("\x19")
            tty.wait("Ctrl+Q Normal")
            tty.wait("Esc back")
            self.assertNotIn(b"j/k move", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait("Ctrl+Y more")
            tty.send("\x11?")
            tty.wait("gg/G first/last")
            tty.send("?/theme")
            tty.wait(" /theme▏")
            tty.wait("Esc show all")
            tty.send("\x1b[27u")
            tty.wait_frame("Normal")
            self.assertNotIn(" /theme▏", tty.painted_rows())
            tty.send("\x1b[27u")
            tty.wait_editor()

    def test_guide_shortcuts_and_tui_theme(self):
        from documentation import blocks
        keys, theme = map(json.loads, blocks("tui", "json"))
        self.path.write_text(json.dumps(keys))
        folder = self.agent / "themes"
        folder.mkdir()
        (folder / "harbor.json").write_text(json.dumps(theme))
        self.settings({"theme": "harbor", "terminal": {"trueColor": True}})
        with self.terminal("--no-session", columns=120, rows=100) as tty:
            tty.send("/hotkeys\r")
            tty.wait("Ctrl+Q")
            self.assertIn(b"38;2;89;197;200m", tty.log)
            tty.send("\x1b[27u\x11")
            tty.wait("Models · /login to add providers")
            tty.send("\x1b[B\r")
            tty.wait("Model: demo-alpha")

    def test_legacy_precedence_and_reload(self):
        self.path.write_text(json.dumps({"expandTools": "ctrl+y", "app.tools.expand": "ctrl+e",
                                        "toggleThinking": "ctrl+h", "unrelated": "alt+d"}))
        with self.terminal("--no-session", columns=120, rows=100) as tty:
            tty.wait("Ctrl+R    Find actions")
            tty.send("\x05")
            tty.wait("hide this guide")
            tty.wait("Ctrl+E")
            tty.send("\x05")
            tty.wait("Ctrl+R    Find actions")
            tty.send("/hotkeys\r")
            tty.wait("Ctrl+E")
            tty.wait("Select model")
            tty.wait("Shortcut reference")
            # The fullscreen guide leaves the transcript untouched.
            tty.send("\x1b[27ua prompt\r")
            tty.wait("Done ✓")
            tty.send("\x05")
            tty.wait("Tool output: expanded")
            self.path.write_text(json.dumps({"app.tools.expand": "ctrl+y", "app.model.select": "ctrl+q",
                                            "app.message.copy": []}))
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            tty.send("/hotkeys\r")
            tty.wait("Ctrl+Q")
            tty.wait("Unbound")
            tty.send("\x1b[27u\x11")
            tty.wait("demo-alpha via lab")
            tty.send("\x03")

    def test_key_guide_is_searchable_by_action_or_key_and_never_runs_it(self):
        self.path.write_text(json.dumps({"app.navigation": "ctrl+y", "app.model.select": "ctrl+q"}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/hotkeys ctrl+q\r")
            tty.wait("Shortcut reference")
            tty.wait("Select model")
            tty.send("\r")
            tty.wait_editor(24)
            self.assertNotIn(b"/login to add providers", tty.log)
            tty.send("my drft\x1b[D\x1b[D\x12")
            tty.wait("Command palette")
            tty.send("keymap")
            tty.wait("/hotkeys")
            tty.send("\r")
            tty.wait("Type to search keys")
            tty.send("\t")
            tty.wait("Switch agents")
            tty.send("quote")
            tty.wait("Copy or quote lines")
            tty.wait("Ctrl+Y→v")
            tty.send("?")
            tty.wait("? less")
            tty.send("\x1b[27u")
            tty.wait("? more")
            tty.send("\x1b[27u")
            tty.wait("Command palette")
            tty.wait("keymap")
            tty.send("\x1b[27ua")
            tty.wait("my draft")
            tty.send("\x03")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_phone_key_guide_names_every_section_and_cycles_in_both_directions(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/hotkeys\r")
            tty.wait_frame("Essentials 1/8")
            for number, name in enumerate(("Agents", "Normal", "Transcript", "Compose",
                                           "Command prefixes", "Editing", "Session"), start=2):
                tty.send("\t")
                tty.wait_frame(f"{number}/8")
                frame = tty.painted_rows()
                self.assertRegex(frame, rf"{name}[^\n]* {number}/8")
                self.assertRegex(frame, r"Tab (→|next)")
            tty.send("\t")
            tty.wait_frame("Essentials 1/8")
            tty.send("\x1b[Z")
            tty.wait_frame("Session 8/8")
            tty.send("\x1b[27u")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_text_key_reference_remains_available_in_fullscreen(self):
        with self.terminal("--no-session", columns=112, rows=30) as tty:
            tty.send("/hotkeys --text\r")
            tty.wait("Clear draft")
            tty.send("\x1bngg")
            tty.wait("Keyboard Shortcuts")
            tty.wait("Select model")
            tty.send("Gi")
            tty.wait_editor(30)

    def test_invalid_file_warning_recovers_after_reload(self):
        self.path.write_text('{"app.exit": ["ctrl+q"],}')
        with self.terminal("--no-session", rows=36, columns=120) as tty:
            tty.wait("Invalid keybindings file")
            self.path.write_text('{"app.exit": "ctrl+q"}')
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            tty.send("\x11")
            tty.shutdown()

    def test_only_the_bound_save_key_persists_model_selection(self):
        self.path.write_text(json.dumps({"app.models.save": "ctrl+y", "tui.select.confirm": "ctrl+t"}))
        with self.terminal("--no-session", rows=40) as tty:
            tty.send("/model\r")
            tty.wait("Ctrl+Y set default")
            tty.wait("Ctrl+T use now")
            tty.send("\x13demo-alpha")
            tty.wait("demo-alpha")
            tty.send("\x19")
            tty.wait("Default model: lab/demo-alpha")
            settings = json.loads((self.agent / "settings.json").read_text())
            self.assertEqual((settings["defaultProvider"], settings["defaultModel"]), ("lab", "demo-alpha"))

    def test_custom_submit_and_disabled_hotkey(self):
        self.path.write_text(json.dumps({"submit": ["ctrl+j"], "app.tools.expand": [], "app.clear": 42}))
        with self.terminal("--no-session") as tty:
            tty.send("temporary")
            tty.wait("temporary")
            tty.send("\x03")
            tty.send("hello\x0f\n")
            tty.wait("Done ✓")
            self.assertNotIn(b"Tool output:", tty.log)
            request = self.requests[0][-1]["messages"][-1]
            self.assertEqual(request["content"][0]["text"], "hello")


if __name__ == "__main__":
    unittest.main()
