"""Explicitly opt in to one billed provider call, outside the local benchmark suite."""
import argparse
import datetime
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from pty_session import CLOCK, environment

ROOT = Path(__file__).resolve().parents[1]
PROMPT = "Respond with exactly the word READY."


def run(binary, project, env, provider, model):
    argv = [binary, "--model", model, "--provider", provider, "--mode", "json",
            "--no-tools", "--no-extensions", "--no-context-files", "--no-skills",
            "--no-prompt-templates", "--no-themes", "--no-session", "--offline",
            "--system-prompt", "You are testing a client. Follow the user's formatting precisely.",
            PROMPT]
    start = CLOCK()
    # Never forward process output: even a provider diagnostic could contain
    # credentials. Only fixed fields from a verified reply reach the report.
    proc = subprocess.run(argv, cwd=project, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=120)
    elapsed = (CLOCK() - start) / 1e6
    if proc.returncode:
        raise RuntimeError(f"Client exited with status {proc.returncode}")
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    replies = [event["message"] for event in events if event["type"] == "message_end" and
               event["message"]["role"] == "assistant"]
    if len(replies) != 1 or not any(e["type"] == "agent_end" for e in events):
        raise RuntimeError("Expected one complete assistant response")
    reply, = replies
    if (reply.get("model"), reply.get("provider")) != (model, provider):
        raise RuntimeError("Model or provider mismatch. Use the exact model ID.")
    if reply["stopReason"] != "stop" or any(e["type"] == "tool_execution_start" for e in events):
        raise RuntimeError("The provider did not complete a normal text turn")
    answer = "".join(v["text"] for v in reply["content"] if v["type"] == "text")
    if answer.strip() != "READY":
        raise RuntimeError("Unexpected completion marker")
    usage = reply["usage"]
    return dict(schema=1, utc=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                provider=provider, model=model, end_to_end_ms=elapsed,
                usage={k: int(usage.get(k, 0)) for k in ("input", "output", "cacheRead", "cacheWrite", "totalTokens")})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live", action="store_true", help="permit a real provider request and its cost")
    cli.add_argument("--provider", required=True)
    cli.add_argument("--model", required=True, help="exact model ID, without provider prefix")
    cli.add_argument("--key-env", required=True, help="name of the provider's API key environment variable")
    cli.add_argument("--binary", type=Path, default=ROOT / "vamp")
    cli.add_argument("--out", type=Path)
    opt = cli.parse_args()
    if not opt.live:
        cli.error("Live usage is disabled. Pass --live only if you accept provider charges.")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*_(?:KEY|TOKEN)", opt.key_env) or not os.environ.get(opt.key_env):
        cli.error("Set a provider key and pass the variable NAME with --key-env")
    with tempfile.TemporaryDirectory(prefix="vamp-live-") as tmp:
        project, env = environment(Path(tmp).resolve())
        # Remove the synthetic model and leave retries disabled.
        (Path(env["VAMPYRE_AGENT_DIR"]) / "models.json").unlink()
        env[opt.key_env] = os.environ[opt.key_env]
        try:
            result = run(opt.binary.resolve(strict=True), project, env, opt.provider, opt.model)
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.TimeoutExpired) as exc:
            cli.error(str(exc) if isinstance(exc, RuntimeError) else "Invalid or incomplete client response")
    report = json.dumps(result, indent=2) + "\n"
    if opt.out:
        opt.out.write_text(report)
    print(report, end="")


if __name__ == "__main__":
    main()
