"""Bounded diagnostic client. No DLL loading, retries, or automatic game launch.

Protocol reference: locally supplied TW3SE 1.1.0 tools/tw3se.py and manual.
The isolated worker is killed on timeout; command outcome then remains UNKNOWN.
This is a diagnostic transport, not the production polling loop.
"""
import argparse
import json
import re
import subprocess
import sys


def command(kind, run=None, value=None, seq=None):
    if kind in ("ping", "version"):
        return kind
    if kind == "events":
        if seq is None:
            return "events"
        if type(seq) is not int or not 0 <= seq <= 2**63 - 1:
            raise ValueError("invalid event cursor")
        return f"events {seq}"
    if kind == "probe":
        if type(run) is not int or not 1 <= run <= 2**31 - 1 or value not in (17, 29):
            raise ValueError("probe needs positive int32 run and value 17 or 29")
        return f"exec w3tts_probe({run},{value})"
    raise ValueError("unsupported diagnostic command")


def parse_events(reply):
    lines = reply.splitlines()
    match = re.fullmatch(r"seq (\d+)(?: lost (\d+))?", lines[0] if lines else "")
    if not match:
        raise ValueError("invalid events header")
    return {"seq": int(match[1]), "lost": int(match[2] or 0), "lines": lines[1:]}


def run_bounded(argv, timeout):
    if not 0 < timeout <= 10:
        raise ValueError("timeout must be in (0, 10] seconds")
    try:
        result = subprocess.run(argv, capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("No reply in time; outcome UNKNOWN. Do not replay automatically.") from exc
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
    return result.stdout.decode("utf-8", errors="strict").rstrip("\r\n")


def send(cmd, pipe="tw3se", timeout=3):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pipe):
        raise ValueError("invalid local pipe name")
    if len(cmd) > 256 or "\n" in cmd or "\r" in cmd or "\x1f" in cmd:
        raise ValueError("invalid diagnostic command")
    return run_bounded([sys.executable, __file__, "_worker", pipe, cmd], timeout)


def worker(pipe, cmd):
    # Same single-request transport shape as SDK; deliberately no OSError retry.
    with open("\\\\.\\pipe\\" + pipe, "r+b", buffering=0) as stream:
        data = cmd.encode("utf-8") + b"\n"
        if stream.write(data) != len(data):
            raise OSError("short write; outcome UNKNOWN")
        reply = stream.read(4096)
    if not reply or len(reply) == 4096:
        raise OSError("empty or possibly truncated response; outcome UNKNOWN")
    sys.stdout.buffer.write(reply)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "_worker":
        worker(sys.argv[2], sys.argv[3])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("ping", "version", "events", "probe"))
    parser.add_argument("--pipe", default="tw3se")
    parser.add_argument("--timeout", type=float, default=3)
    parser.add_argument("--run", type=int)
    parser.add_argument("--value", type=int, choices=(17, 29))
    parser.add_argument("--seq", type=int)
    args = parser.parse_args()
    cmd = command(args.kind, args.run, args.value, args.seq)
    reply = send(cmd, args.pipe, args.timeout)
    if reply.startswith("error "):
        raise RuntimeError(reply)
    output = {"command": cmd, "reply": reply}
    if args.kind == "events":
        output["events"] = parse_events(reply)
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
