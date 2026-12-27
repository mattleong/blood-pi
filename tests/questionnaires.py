"""Questionnaire contracts exercised over stdio, without a provider account."""
import json
import unittest

from subagents import Tree, batch, launch, content, tools


def question(kind="single", key="branch", **fields):
    q = {"key": key, "mode": kind, "title": "Branch", "prompt": "Which branch?"}
    if kind != "text":
        q["choices"] = [
            {"value": "main", "label": "Main", "description": "The default", "preview": "**Main branch**"},
            {"value": "dev", "label": "Dev", "description": "Experiment", "preview": None},
        ]
    q.update(fields)
    return q


def request(*qs, **fields):
    return {"questions": list(qs) or [question()], **fields}


def asynchronous(*qs, **fields):
    return request(*qs, independentWork="Read docs", blockedWork="Write code", **fields)


class Questions(Tree):
    def ask(self, r, *qs, **fields):
        self.scripts.append(("ask_user", request(*qs, **fields)))
        r.call("prompt", message="plan the release")

    def reply(self, r, expected, choice, method="select"):
        event = r.until(lambda e: e["type"] == "extension_ui_request" and e["method"] != "notify")
        self.assertEqual(event["method"], method)
        self.assertIn(expected, event["title"])
        value = event["options"][choice] if isinstance(choice, int) else choice
        if value is None:
            r.send("extension_ui_response", id=event["id"], cancelled=True)
        else:
            r.send("extension_ui_response", id=event["id"], value=value)
        return event

    def result(self, r):
        end = r.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "ask_user")
        self.settled(r)
        self.assertFalse(end["isError"], end)
        return end["result"]

    def test_review_values_notes_and_custom(self):
        with self.rpc("--approve") as r:
            self.ask(r, question(), question("multiple", "bases"), question("text", "reason", choices=[]), askedBy="Steve")
            offered = self.reply(r, "Steve asks: [Branch]", 1)
            self.assertIn("Main branch", offered["title"])
            self.assertNotIn("ask_user_async", tools(self.roots[0]))
            self.reply(r, "Optional note", 1)
            self.reply(r, "Leave blank", " active branch ", "input")
            self.reply(r, "How would you like", 0)
            self.reply(r, "Enter choice", "1,apple", "input")
            self.reply(r, "Enter choice", "2,1,2", "input")
            self.reply(r, "Optional note", 0)
            self.reply(r, "Which branch", " ", "input")
            self.reply(r, "Which branch", "👌" * 2001, "input")
            edit = self.reply(r, "4,000", " do this last ", "editor")
            self.assertEqual(edit["prefill"], "👌" * 2001)
            self.reply(r, "Optional note", 0)
            self.reply(r, "Review answers", 1)
            self.reply(r, "Which branch", 2)
            self.reply(r, "Write your answer", " custom ", "input")
            self.reply(r, "active branch", 0)
            self.reply(r, "Review answers", 0)
            result = self.result(r)
            self.assertEqual(result["details"], {"outcome": "submitted", "answers": [
                {"key": "branch", "kind": "custom", "text": "custom", "note": "active branch"},
                {"key": "bases", "kind": "choices", "values": ["dev", "main"], "labels": ["Dev", "Main"]},
                {"key": "reason", "kind": "text", "text": "do this last"},
            ]})
            self.assertNotIn("structuredContent", result)
            self.assertIn("dev (Dev), main (Main)", content(self.roots[-1]))

    def test_dismiss_custom_then_cancel(self):
        with self.rpc() as r:
            self.ask(r, askedBy=" ")
            self.reply(r, "Which branch", 2)
            self.reply(r, "Write your answer", None, "input")
            self.reply(r, "Which branch", 0)
            self.reply(r, "Optional note", 0)
            self.reply(r, "Review answers", 2)
            result = self.result(r)
            self.assertEqual(result["details"], {"outcome": "cancelled", "answers": []})
            self.assertIn("cancelled", result["content"][0]["text"])

    def test_validation_is_local(self):
        with self.rpc() as r:
            for field, val in (("label", " MAIN "), ("value", " main "), ("label", "WRITE A CUSTOM ANSWER")):
                q = question()
                q["choices"][1][field] = val
                event = self.prompt(r, "ask_user", request(q))
                self.settled(r)
                self.assertTrue(event["isError"])
                self.assertIn("choice 2", json.dumps(event))
            event = self.prompt(r, "ask_user", request(question(), question()))
            self.settled(r)
            self.assertTrue(event["isError"])
            self.assertIn("duplicate key", json.dumps(event))

    def test_selected_shape_validation(self):
        with self.rpc() as r:
            missing = question()
            missing["choices"] = [{"value": "secret-test", "label": "never-echo"}]
            event = self.prompt(r, "ask_user", request(
                question("text", "one", choices=" "), missing, question("text", "three", mode="choice")))
            self.settled(r)
            self.assertTrue(event["isError"])
            message = event["result"]["content"][0]["text"]
            self.assertIn("[invalid_arguments]", message)
            self.assertIn("questions[1].choices[0].description", message)
            self.assertIn("questions[2].mode", message)
            self.assertNotIn("questions[0]", message)
            self.assertNotIn("secret-test", message)
            self.assertNotIn("never-echo", message)

    def test_resume_checks_receipts_against_the_active_branch_for_parent_and_fork(self):
        self.cli("--session-id", "receipts", "previous")
        path = next(self.agent.rglob("*_receipts.jsonl"))
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        parent = rows[-1]["id"]

        def entry(kind, **fields):
            item = dict(id=f"{len(rows):08x}", type=kind, timestamp=rows[-1]["timestamp"],
                        parentId=fields.pop("parentId", rows[-1]["id"]), **fields)
            rows.append(item)
            return item["id"]

        good = dict(generation="old", deliveryId="valid")
        sibling = dict(generation="old", deliveryId="other")
        entry("custom", customType="pi-ask-user-async-delivery", data=dict(version=1, **sibling))
        entry("custom", parentId=parent, customType="pi-ask-user-async-delivery", data=dict(version=1, **good))
        for label, details in (("Valid decision", good), ("Sibling reply", sibling),
                               ("Old reply", dict(good, generation="wrong")), ("No id reply", {})):
            entry("custom_message", display=True, customType="pi-ask-user-async-answer",
                  content=label, details=dict(outcome={"outcome": "submitted"}, **details))
        entry("custom_message", display=True, customType="independent", content="Unrelated note")
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))

        with self.rpc("--session", str(path)) as rpc:
            # Keep all source records available to transcript readers.
            history = rpc.call("get_messages")["messages"]
            self.assertEqual(sum(m.get("customType") == "pi-ask-user-async-answer" for m in history), 4)
        self.roots.clear()
        _, waited = self.code(batch([launch("oracle")]), "--session", str(path))
        self.assertEqual(waited["targets"][0]["state"], "completed")
        self.assertTrue(self.children)
        for request in self.roots + self.children:
            history = content(request)
            self.assertEqual(history.count("Valid decision"), 1)
            self.assertIn("Unrelated note", history)
            for phrase in ("Sibling reply", "Old reply", "No id reply"):
                self.assertNotIn(phrase, history)

    def test_relay_returns_only_to_caller(self):
        self.wait_children = True
        with self.rpc() as r:
            agent, = self.call_start(r, launch(name="Inspector"))
            self.assertTrue(self.arrived.wait(3))
            self.assertNotIn("ask_user", tools(self.children[0]))
            self.ask(r, askedBy=agent["runId"])
            self.reply(r, "Inspector asks:", 0)
            self.reply(r, "Optional note", 0)
            self.reply(r, "Review answers", 0)
            self.assertEqual(self.result(r)["details"]["answers"][0]["values"], ["main"])
            self.assertEqual(len(self.children), 1)
            self.release.set()
            self.notice(r, "pi-subagents-completed")
            self.settled(r)

    def test_disabled_surfaces(self):
        for args in (["--mode", "json"], ["-p"], ["--no-plugin", "ask-user", "-p"]):
            self.cli(*args, "hello")
            self.assertNotIn("ask_user", tools(self.roots[-1]))
        with self.rpc("--no-plugin", "ask-user") as r:
            r.call("prompt", message="hello")
            self.settled(r)
            self.assertNotIn("ask_user", tools(self.roots[-1]))


if __name__ == "__main__":
    unittest.main()
