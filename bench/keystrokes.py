"""Time actual PTY keystrokes without sharing the mock provider's interpreter."""
import json
import subprocess
import sys
import time
from pathlib import Path

from pty_session import CLOCK, Session


def measure(proc, strokes):
    # Only the reader touches the master while timing. Pass on pending bytes
    # at both ends, including any data after the last synchronized frame.
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(proc.fd), str(strokes)],
                            pass_fds=(proc.fd,), input=proc.pending, stdout=subprocess.PIPE,
                            check=True, timeout=5 + strokes * 3.1)
    data = json.loads(result.stdout)
    proc.pending = bytes.fromhex(data["pending"])
    return data["latencies"]


def type_draft(proc, strokes):
    # One physical byte in flight. Spinner-only frames and previous draft
    # prefixes cannot satisfy the next measurement.
    edit = b""
    latencies = []
    for i in range(strokes):
        char = bytes([ord("Z") - i % 9])
        edit += char
        start = CLOCK()
        proc.send(char)
        end, _ = proc.frames(edit, 3)
        latencies.append((end - start) / 1e6)
        # Vary cadence to avoid phase locking with a spinner.
        time.sleep((3 + (i * 7) % 11) / 1000)
    return latencies


if __name__ == "__main__":
    # The launcher owns the session and is responsible for child cleanup.
    terminal = Session(None, int(sys.argv[1]))
    terminal.pending = sys.stdin.buffer.read()
    samples = type_draft(terminal, int(sys.argv[2]))
    print(json.dumps(dict(latencies=samples, pending=terminal.pending.hex())))
