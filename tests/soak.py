"""Exercise a private gateway subprocess with inert local servers. Run via uv with psutil."""
import argparse
import collections
import json
from pathlib import Path
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import operations


def exercise(seconds, gateway):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        config = folder/"profile.json"
        names = [f"local-{n}" for n in range(8)]
        # Measure the stdlib-only gateway itself, not uv's Windows redirector.
        python = getattr(sys, "_base_executable", sys.executable)
        config.write_text(json.dumps({"mcpServers":{
            name:{"command":python,"args":["-I","-B","-u",str(ROOT/"tests/fixture.py"),str(folder/name)],
                  "read_tools":["read"]}
            for name in names}}), encoding="utf8")
        proc = subprocess.Popen([python,"-I","-B","-u",str(gateway),"--profile",str(config)],
                                stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        monitor = psutil.Process(proc.pid)
        events = queue.Queue()
        def reader():
            for line in proc.stdout:
                events.put(json.loads(line))
        threading.Thread(target=reader, daemon=True).start()
        def send(method, ident, args):
            obj = {"jsonrpc":"2.0","method":method,"params":args}
            if ident is not None:
                obj["id"]=ident
            proc.stdin.write(json.dumps(obj).encode()+b"\n")
        start = time.monotonic()
        batch = tasks = failed = 0
        stats, children = [], set()
        try:
            send("initialize",0,{"protocolVersion":"2025-06-18"})
            send("notifications/initialized",None,{})
            proc.stdin.flush()
            assert events.get(timeout=10)["result"]["serverInfo"]["name"] == "mcp-panel"
            while time.monotonic() - start < seconds:
                expected = {}
                for i in range(32):
                    tasks += 1
                    mode = "drop" if i==0 and batch%30==0 else "normal"
                    expected[tasks] = mode == "drop"
                    send("tools/call",tasks,{"name":"call_tool","arguments":{
                        "server":names[i%8],"name":"read","arguments":{"action":mode}}})
                proc.stdin.flush()
                while expected:
                    event = events.get(timeout=20)
                    failure = expected.pop(event["id"])
                    assert bool(event["result"].get("isError")) == failure
                    failed += failure
                if batch%5 == 0:
                    live = monitor.children(recursive=True)
                    children.update(live)
                    stats.append((monitor.memory_info().rss/1048576, len(live),monitor.num_threads(),
                                  monitor.num_handles() if sys.platform=="win32" else monitor.num_fds()))
                batch += 1
                time.sleep(.25)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            proc.stdout.close()
        # A PID may already belong to an unrelated process after the soak.
        # is_running checks creation time as well as the Windows PID.
        _, pending = psutil.wait_procs([child for child in children if child.is_running()],timeout=5)
        survivors = [child for child in pending if child.is_running()]
        received = collections.Counter(line for name in names for line in (folder/name).read_text().splitlines())
        assert received["normal"] + received["drop"] == tasks
        assert not survivors and proc.returncode == 0, (len(survivors), proc.returncode)
        totals = operations.summary(config)
        logged = sum(t["calls"] for t in totals.values())
        assert sum(t["uncertain"] for t in totals.values()) == failed, (totals, failed)
        assert logged == tasks, (logged, tasks)
        reads = sum(row[0] for row in operations.read_activity(config,30).values())
        assert reads == tasks-failed, (reads,tasks-failed)
        print(json.dumps(dict(seconds=round(time.monotonic()-start,1),requests=tasks,
             logged=logged,tracked_reads=reads,
             injected_failures=failed, received=received, orphaned=len(survivors),
             rss_start_mib=round(statistics.median(r[0] for r in stats[:5]),2),
             rss_end_mib=round(statistics.median(r[0] for r in stats[-5:]),2),
             peak_processes=max(r[1] for r in stats),peak_threads=max(r[2] for r in stats),
             handles_start=stats[0][3],handles_end=stats[-1][3])))


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("--seconds", type=int, default=300)
    arg.add_argument("--gateway",type=Path,default=ROOT/"gateway.py")
    opt = arg.parse_args()
    exercise(opt.seconds,opt.gateway)
