"""Run the same live-turn assertions against the unmodified Pi executable."""

import os
import unittest
from unittest.mock import patch

import concurrent_shell
import mcp
import mcp_changes
import mcp_http
import provider_failures
import queueing
import turns


@unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY to a Pi 1.12.0 executable")
class ReferenceTests(unittest.TestCase):
    def test_mcp_tool_refresh_and_retry_boundaries(self):
        cases = [
            mcp.McpTests("test_commands_report_status_and_resolve_ambiguous_servers"),
            mcp.McpTests("test_reconnect_after_pipe_failure_without_replaying_the_failed_call"),
            mcp_changes.Changes("test_unambiguous_reconnect_restores_watch"),
            mcp_changes.Changes("test_refresh_during_idle_and_recover_from_transient_failure"),
            mcp_changes.Changes("test_subscribed_tools_are_callable_and_removed_from_scripts"),
            mcp_http.HttpTests("test_subscription_uses_server_method_and_refreshes_idle_catalog"),
            mcp_http.HttpTests("test_never_repeat_tool_after_ambiguous_http_failure"),
            mcp_http.HttpTests("test_reconnect_once_only_after_explicit_session_expiry"),
        ]
        with patch("cli.BIN", os.environ["VAMPYRE_REFERENCE_BINARY"]):
            for case in cases:
                with self.subTest(case=case.id()):
                    case.debug()

    def test_queue_and_shell_behaviors(self):
        cases = [
            queueing.QueuedInput("test_rpc_queue_expands_templates_and_skills_once"),
            provider_failures.ProviderFailures("test_retry_guidance_and_hard_limits"),
            provider_failures.ProviderFailures("test_summary_retry_is_visible_without_starting_another_turn"),
            turns.TurnTests("test_compaction_blocks_another_prompt_before_preflight"),
            turns.TurnTests("test_manual_compact_interrupts_response_and_saves_it_before_summary"),
            turns.TurnTests("test_latest_normal_answer_and_newlines_in_session_label"),
            turns.TurnTests("test_copy_skips_empty_unfinished_answers_but_honors_empty_normal_reply"),
            concurrent_shell.ConcurrentShell("test_commit_user_shell_after_all_tool_results"),
            concurrent_shell.ConcurrentShell("test_parallel_shell_requests_preserve_ids_and_allow_independent_abort"),
            concurrent_shell.ConcurrentShell("test_shell_can_outlive_the_model_request"),
            concurrent_shell.ConcurrentShell("test_disconnect_cancels_and_reaps_shell_without_waiting_for_the_deadline"),
        ]
        with patch("cli.BIN", os.environ["VAMPYRE_REFERENCE_BINARY"]):
            for case in cases:
                with self.subTest(case=case.id()):
                    case.debug()
