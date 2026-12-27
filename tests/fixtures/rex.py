#!/usr/bin/env python3
"""The subset of Rex commands used by the isolated two-terminal test."""
import json
from pathlib import Path
import sys
import time

root = Path(__file__).parent
args = sys.argv[1:]
detached = root / "detached"
if args[:3] == ["block", "inspect", "root"]:
    print(json.dumps({"session_id": "test"}))
elif args[0] == "split":
    assert args[1:7] == ["-s", "test", "-b", "root", "--split=right", "--shell=none"]
    (root / "launching").write_text(json.dumps(args))
    (root / "launching").replace(root / "split")
    print(json.dumps({"block_ids": ["view"]}))
elif args == ["block", "call", "-b", "view", "process"]:
    pid = root / "pid"
    for _ in range(200):
        if pid.exists() and pid.read_text():
            break
        time.sleep(0.01)
    print(json.dumps({"child": {"pid": int(pid.read_text())}}))
elif args[:2] == ["api", "call"]:
    cmd, data = args[2], json.loads(args[3])
    assert data["session_id"] == "test"
    if cmd == "session.detach_block":
        assert data["block_id"] == "view"
        detached.touch()
        print("{}")
    elif cmd == "session.move_block":
        assert data["block_id"] == "view" and data["anchor_block_id"] == "root"
        detached.unlink()
        print("{}")
    elif cmd == "session.list_blocks":
        print(json.dumps({"blocks": [{"block_id": "view", "placement": "detached" if detached.exists() else "placed"}]}))
    else:
        raise AssertionError(cmd)
elif args == ["block", "focus", "-s", "test", "view"]:
    print("{}")
else:
    raise AssertionError(args)
