"""Compare complete loopback request/response traces with the installed Pi release."""

import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import bedrock
import cli
import cloud
import compat
import grammar
import models
import providers
import updates
import websocket


# The individual scenarios also check provider-specific headers, accounting,
# resolved model IDs and options before we compare request bodies and events.
SCENARIOS = {
    providers.Providers: "pi_messages interactions mistral responses anthropic google anthropic_budget google_budget",
    updates.Updates: "responses search chat anthropic mistral",
    compat.Compatibility: "responses chat short_only anthropic",
    grammar.Grammar: "chat responses",
    bedrock.Bedrock: "stream claude bedrock_budget",
    cloud.Clouds: "azure azure_chat gateway workers vertex",
    models.Models: "classifiers images llama invalid_result_keeps_usage model_resolution_and_option_guard",
    websocket.WebSockets: ("continuation missing_continuation_retries_full_history limit_reconnects_once "
                           "sse_fallback_once no_retry_after_start provider_error_blocks_fallback "
                           "malformed_response_is_never_reissued_over_http "
                           "websocket_close_keeps_diagnostics_and_never_falls_back_after_output"),
}


def capture(binary, directory):
    directory.mkdir()
    with patch.dict(os.environ, VAMPYRE_CAPTURE=str(directory)), patch("cli.BIN", binary), patch("cloud.BIN", binary):
        for suite, names in SCENARIOS.items():
            for name in names.split():
                # The same adapter has several scenarios. Preserve each one.
                dst = directory / f"{suite.__name__}-{name}"
                dst.mkdir()
                os.environ["VAMPYRE_CAPTURE"] = str(dst)
                case = suite("test_" + name)
                case.pi_compat = True
                case.debug()
                if not list(dst.glob("*.json")):
                    raise AssertionError(f"No traces produced by {dst.name}")


def canonical(value):
    if isinstance(value, list):
        return [canonical(item) for item in value]
    if isinstance(value, dict):
        skip = {"timestamp", "durationMs", "wall_time_seconds", "stack"}
        if value.get("type") == "session":
            skip.add("id")
        return {k: canonical(v) for k, v in value.items() if k not in skip}
    if isinstance(value, str):
        value = value.replace("You are a coding assistant running inside Vampyre, a coding agent harness.",
                              "You are a coding assistant running inside pi, a coding agent harness.")
        value = re.sub(r"vampyre-[a-z0-9_-]{6,12}/", "vampyre-SCRATCH/", value)
        value = re.sub(r"/vampyre-codemode-[a-f0-9-]{16,36}\.", "/vampyre-codemode-IMAGE.", value)
        if value.startswith("Invalid Codex WebSocket JSON: "):
            # JS and Blood parsers render the offending token differently.
            return "Invalid Codex WebSocket JSON"
        if value == "WebSocket upgrade failed (HTTP 426).":
            return "WebSocket error"
        value = re.sub(r"<docs>.*?</docs>", "<docs/>", value, flags=re.S)
        value = re.sub(r"/[^\n]+?/docs/codemode.md", "/docs/codemode.md", value)
        value = re.sub(r'("timestamp":)\d{13}', r"\g<1>0", value)
        value = re.sub(r"Wall time [\d.]+ seconds", "Wall time TIME seconds", value)
    return value


def trace(path, *, upstream=False):
    capture = json.loads(path.read_text())
    # Headers contain credentials, dynamic endpoint ports and client identities.
    capture["requests"] = [[p, body] for p, headers, body in capture["requests"]]
    if path.name == "script-llama-cpp-classify.json":
        # Pi tokenizes each label alongside the template request. Only these
        # independent calls can arrive out of order. Keep every duplicate and
        # require their entire group before its corresponding completion.
        calls = capture["requests"]
        start = 0
        for i, (endpoint, _) in enumerate(calls):
            if endpoint in {"/tokenize", "/apply-template"}:
                continue
            calls[start:i] = sorted(calls[start:i], key=lambda item: json.dumps(item, sort_keys=True))
            start = i + 1
    for event in capture["events"]:
        if event["type"] == "session":
            session = event["id"]
            capture = json.loads(json.dumps(capture).replace(session, "SESSION"))
            break
    normalize_pending(capture["events"], upstream=upstream)
    return canonical(capture)


def check_prefix(early, final):
    """A Pi pending event may alias the provider's in-progress block list."""
    if len(early) > len(final):
        raise AssertionError("Unexpected pending content")
    for block, result in zip(early, final):
        if not isinstance(block, dict) or not isinstance(result, dict):
            raise AssertionError("Non-object content block")
        if any(block.get(k) != result.get(k) for k in ("type", "id", "name")):
            raise AssertionError("Streaming block identity changed")
        for key, value in block.items():
            if key in ("text", "thinking") and isinstance(value, str):
                if isinstance(result.get(key), str) and result[key].startswith(value):
                    continue
            if key == "arguments" and value == {} and result.get("type") == "toolCall":
                continue
            if key not in result or result[key] != value:
                raise AssertionError(f"Pending block differs from final {key}")


def check_anthropic_snapshots(first, deltas, final, *, upstream):
    # All three Anthropic cases replay Providers.anthropic. Pi queues the
    # mutable output before reading the header. If the header wins the race,
    # the initial snapshot already includes both its ID and token counts.
    empty = dict(input=0, output=0, cacheRead=0, cacheWrite=0, totalTokens=0,
                 cost=dict(input=0, output=0, cacheRead=0, cacheWrite=0, total=0))
    early = upstream and "responseId" in first
    header = first["usage"] if early else deltas[0]["usage"]
    # Keep the full cost object on the updates for cross-client comparison.
    # The compatibility fixture has custom prices.
    counts = {k: v for k, v in header.items() if k != "cost"}
    if counts != dict(input=60, output=1, cacheRead=40, cacheWrite=10, cacheWrite1h=0, totalTokens=111):
        raise AssertionError("Unexpected Anthropic header token counts")
    if not isinstance(header.get("cost"), dict):
        raise AssertionError("Missing Anthropic header cost")
    if early:
        if not first["responseId"] or first["responseId"] != final.get("responseId"):
            raise AssertionError("Anthropic response ID changed")
        del first["responseId"]
        first["usage"] = empty
    elif "responseId" in first or first["usage"] != empty:
        raise AssertionError("Unexpected Anthropic metadata before the header")

    # Pi can also read the final counts before queued updates drain. Only
    # a suffix can carry them. Never rewrite vamp or the completed message.
    settled = False
    for delta in deltas:
        if upstream and delta["usage"] == final["usage"]:
            settled = True
            delta["usage"] = header
        elif settled or delta["usage"] != header:
            raise AssertionError("Unexpected Anthropic usage transition")


def check_completion_snapshots(first, deltas, final, *, upstream):
    # Pi queues a mutable message. The Mistral header can reach the start
    # snapshot before it drains, but its ID must match the completed turn.
    api = first["api"]
    if api == "mistral-conversations" and "responseId" in first:
        if not upstream or not first["responseId"] or first["responseId"] != final.get("responseId"):
            raise AssertionError("Unexpected pending Mistral response ID")
        del first["responseId"]

    # The fixtures send usage after the last text/tool delta. Completions
    # closes all blocks after that packet, Mistral only the last block and
    # Responses none. Only a suffix of upstream snapshots can settle early.
    start, end = first["usage"], final["usage"]
    settled = False
    for i, delta in enumerate(deltas):
        closes = delta["assistantMessageEvent"]["type"].endswith("_end")
        after_usage = api == "openai-completions" or (api == "mistral-conversations" and i == len(deltas) - 1)
        expected = end if closes and after_usage else start
        if upstream and delta["usage"] == end:
            settled = True
            delta["usage"] = expected
        elif settled or delta["usage"] != expected:
            raise AssertionError(f"Unexpected {api} usage transition")


def normalize_pending(events, *, upstream=False):
    # Pi's agent-loop.ts shallow-copies the pending message. An SSE read
    # can populate its block list before the event reaches the JSON writer.
    # Keep all updates, their order and the final message under comparison.
    pending = []
    for event in events:
        message = event.get("message", {})
        if event["type"] == "message_start" and message.get("stopReason") == "pending":
            if pending:
                raise AssertionError("Overlapping pending messages")
            if not isinstance(message.get("content"), list):
                raise AssertionError("Missing initial blocks")
            if not upstream and message["content"]:
                raise AssertionError("vamp must snapshot the start before the first delta")
            pending = [message]
        elif event["type"] == "message_update" and pending:
            pending.append(event)
        elif event["type"] == "message_end" and pending:
            first, *deltas = pending
            if upstream:
                check_prefix(first["content"], message["content"])
                first["content"] = []
            if first.get("api") == "anthropic-messages" and deltas:
                check_anthropic_snapshots(first, deltas, message, upstream=upstream)
            if first.get("api") in ("openai-completions", "openai-responses", "mistral-conversations") and deltas:
                check_completion_snapshots(first, deltas, message, upstream=upstream)
            # A WebSocket burst can publish final usage before the queued
            # deltas drain. Both snapshots still have to match the endpoints.
            if first.get("api") == "openai-codex-responses":
                for delta in deltas:
                    if delta["usage"] not in (first["usage"], message["usage"]):
                        raise AssertionError("Unexpected interim usage")
                    delta["usage"] = first["usage"]
            pending = []
    if pending:
        raise AssertionError("Unterminated streaming message")


def first_difference(left, right, path="trace"):
    if isinstance(left, dict) and isinstance(right, dict):
        if left.keys() != right.keys():
            return f"{path} keys differ at {sorted(left.keys() ^ right.keys())}"
        for key in left:
            if left[key] != right[key]:
                return first_difference(left[key], right[key], f"{path}.{key}")
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return f"{path} lengths {len(left)} (vamp) and {len(right)} (Pi)"
        for i, (x, y) in enumerate(zip(left, right)):
            if x != y:
                return first_difference(x, y, f"{path}[{i}]")
    return f"{path} differs between vamp and Pi"


class PendingSnapshots(unittest.TestCase):
    def events(self, early):
        return [
            dict(type="message_start", message=dict(stopReason="pending", content=early, api="pi-messages")),
            dict(type="message_update", assistantMessageEvent=dict(type="text_delta", delta="Done")),
            dict(type="message_end", message=dict(stopReason="stop", content=[dict(type="text", text="Done")])),
        ]

    def test_only_upstream_permits_a_matching_pending_prefix(self):
        for text in ("", "Do", "Done"):
            early = [dict(type="text", text=text)]
            events = self.events(early)
            normalize_pending(events, upstream=True)
            self.assertEqual(events, self.events([]))
            with self.assertRaises(AssertionError):
                normalize_pending(self.events(early))
        for bad in ([dict(type="text", text="wrong")], [dict(type="thinking", thinking="")],
                    [dict(type="text", text="", extra=True)], [dict(type="text", text="")] * 2):
            with self.assertRaises(AssertionError):
                normalize_pending(self.events(bad), upstream=True)

    def anthropic(self):
        first = dict(input=0, output=0, cacheRead=0, cacheWrite=0, totalTokens=0,
                     cost=dict(input=0, output=0, cacheRead=0, cacheWrite=0, total=0))
        header = dict(input=60, output=1, cacheRead=40, cacheWrite=10, cacheWrite1h=0,
                      totalTokens=111, cost={"total": 0.5})
        end = dict(header, output=9, totalTokens=119, cost={"total": 0.6})
        start, update, finish = self.events([])
        start["message"].update(api="anthropic-messages", usage=first)
        finish["message"].update(api="anthropic-messages", usage=end, responseId="msg_4")
        return [start, dict(update, usage=header), dict(update, usage=header), finish]

    def test_only_pi_may_publish_the_matching_anthropic_header_early(self):
        events = self.anthropic()
        events[0]["message"].update(responseId="msg_4", usage=events[1]["usage"])
        with self.assertRaises(AssertionError):
            normalize_pending(events)
        normalize_pending(events, upstream=True)
        self.assertEqual(events, self.anthropic())

        header = events[1]["usage"]
        for bad in [dict(responseId="msg_5", usage=header), dict(responseId="msg_4"), dict(usage=header)]:
            events = self.anthropic()
            events[0]["message"].update(bad)
            with self.assertRaises(AssertionError):
                normalize_pending(events, upstream=True)

    def test_only_a_suffix_of_pi_updates_can_carry_final_anthropic_usage(self):
        events = self.anthropic()
        events[2]["usage"] = events[-1]["message"]["usage"]
        with self.assertRaises(AssertionError):
            normalize_pending(events)
        normalize_pending(events, upstream=True)
        self.assertEqual(events, self.anthropic())
        for change in (dict(output=2), dict(cost={"total": 0.7})):
            events = self.anthropic()
            events[2]["usage"] = dict(events[2]["usage"], **change)
            with self.assertRaises(AssertionError):
                normalize_pending(events, upstream=True)

        events = self.anthropic()
        events[0]["message"].update(responseId="msg_4", usage=events[1]["usage"])
        events[1]["usage"] = events[-1]["message"]["usage"]
        with self.assertRaises(AssertionError):
            normalize_pending(events, upstream=True)

    def test_openai_accepts_only_an_exact_settled_suffix_from_pi(self):
        start = dict(input=0, output=0, totalTokens=0, cost={"total": 0})
        end = dict(input=100, output=9, totalTokens=109, reasoning=0, cost={"total": 0.01})

        def events(api, snapshots):
            types = ["text_start", "text_delta", "text_end"]
            self.assertEqual(len(types), len(snapshots))
            return [
                dict(type="message_start", message=dict(stopReason="pending", content=[], api=api, usage=start)),
                *(dict(type="message_update", assistantMessageEvent=dict(type=kind), usage=value)
                  for kind, value in zip(types, snapshots)),
                dict(type="message_end", message=dict(stopReason="stop", content=[], usage=end)),
            ]

        for api in ("openai-completions", "openai-responses"):
            normal = [start, start, end if api == "openai-completions" else start]
            normalize_pending(events(api, normal))
            for i in range(3):
                actual = events(api, normal[:i] + [end] * (3 - i))
                normalize_pending(actual, upstream=True)
                self.assertEqual(actual, events(api, normal))
            with self.assertRaises(AssertionError):
                normalize_pending(events(api, [start, end, end]))
            for bad in (start, dict(end, reasoning=1), dict(end, cost={"total": 0.02}), dict(end, totalTokens=108)):
                with self.assertRaises(AssertionError):
                    normalize_pending(events(api, [end, bad, end]), upstream=True)
        with self.assertRaises(AssertionError):
            normalize_pending(events("openai-completions", [start] * 3), upstream=True)

    def test_mistral_accepts_only_the_upstream_final_id_and_usage_suffix(self):
        start = dict(input=0, output=0, totalTokens=0, cost={"total": 0})
        end = dict(input=100, output=19, totalTokens=119, cost={"total": 0.01})

        def events(usage, **early):
            types = ("thinking_end", "text_start", "text_delta", "text_end")
            self.assertEqual(len(usage), len(types))
            return [
                dict(type="message_start", message=dict(stopReason="pending", content=[], api="mistral-conversations",
                                                        usage=start, **early)),
                *(dict(type="message_update", assistantMessageEvent=dict(type=kind), usage=value)
                  for kind, value in zip(types, usage)),
                dict(type="message_end", message=dict(stopReason="stop", content=[], usage=end, responseId="resp_4")),
            ]

        normal = [start, start, start, end]
        normalize_pending(events(normal))
        for n in range(4):
            early = events([start] * n + [end] * (4 - n), responseId="resp_4")
            normalize_pending(early, upstream=True)
            self.assertEqual(early, events(normal))
        for wrong in ("", "resp_5", None):
            with self.assertRaises(AssertionError):
                normalize_pending(events(normal, responseId=wrong), upstream=True)
        for invalid in ([start] * 4, [start, end, start, end], [start, start, dict(end, cost={"total": 0.02}), end]):
            with self.assertRaises(AssertionError):
                normalize_pending(events(invalid), upstream=True)
        with self.assertRaises(AssertionError):
            normalize_pending(events(normal, responseId="resp_4"))
        with self.assertRaises(AssertionError):
            normalize_pending(events([start, start, end, end]))

    def test_pending_tool_identity_and_output_are_checked(self):
        tool = dict(type="toolCall", id="c", name="read", arguments={"path": "a"})
        check_prefix([{**tool, "arguments": {}}], [tool])
        for change in [dict(arguments={"path": "b"}), dict(id="other"), dict(name="write")]:
            with self.assertRaises(AssertionError):
                check_prefix([{**tool, **change}], [tool])


@unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY to a Pi 1.12.0 executable")
class ProviderReference(unittest.TestCase):
    def compare(self, ours, official):
        paths = {p.relative_to(official) for p in official.rglob("*.json")}
        self.assertEqual(paths, {p.relative_to(ours) for p in ours.rglob("*.json")})
        for path in sorted(paths):
            with self.subTest(scenario=str(path)):
                actual, expected = trace(ours / path), trace(official / path, upstream=True)
                if actual != expected:
                    self.fail(first_difference(actual, expected))

    def test_request_and_event_compatibility(self):
        with TemporaryDirectory() as temp:
            ours, official = Path(temp) / "vamp", Path(temp) / "pi"
            capture(cli.BIN, ours)
            capture(os.environ["VAMPYRE_REFERENCE_BINARY"], official)
            self.compare(ours, official)


if __name__ == "__main__":
    unittest.main()
