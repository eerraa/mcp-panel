"""Bounded, FIFO dispatch per upstream. The input reader never waits on an RPC."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import threading

from transport import encode, Cancellation, current_request


def error(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


class Scheduler:
    def __init__(self, dispatch, output, workers=8, aliases=None):
        self.aliases = aliases or {}
        self.dispatch = dispatch
        self.output = output
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="panel")
        self.guard = threading.RLock()
        self.writing = threading.Lock()
        self.lanes = {}
        self.pending = {}
        self.closed = False

    def emit(self, obj):
        with self.writing:
            if not self.closed:
                self.output.write(encode(obj) + b"\n")
                self.output.flush()

    def accept(self, line):
        ident = None
        try:
            req = json.loads(line)
            if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
                raise TypeError
            method = req.get("method")
            params = req.get("params") or {}
            if not isinstance(params, dict):
                raise TypeError
            if "id" not in req:
                if method == "notifications/cancelled":
                    with self.guard:
                        token = self.pending.get(params.get("requestId"))
                    if token:
                        token.stop()
                return
            if not method:
                return
            if type(req["id"]) not in (str, int):
                raise TypeError
            ident = req["id"]
            if method != "tools/call":
                result = self.dispatch(method, params)
                self.emit({"jsonrpc": "2.0", "id": ident, "result": result})
                return
            args = params.get("arguments", {})
            lane = self.aliases.get(params.get("name"),args.get("server", "") if isinstance(args, dict) else "")
            if not isinstance(lane, str):
                raise TypeError
            with self.guard:
                if ident in self.pending:
                    raise TypeError
                if len(self.pending) >= 128:
                    self.emit(error(ident, -32000, "Too many pending requests"))
                    return
                token = self.pending[ident] = Cancellation()
                queue = self.lanes.setdefault(lane, deque())
                queue.append((ident, params, token))
                if len(queue) == 1:
                    self.pool.submit(self.run, lane)
        except (ValueError, UnicodeError):
            self.emit(error(ident, -32700, "Invalid JSON"))
        except (KeyError, TypeError, AttributeError):
            self.emit(error(ident, -32602, "Invalid request parameters"))
        except LookupError:
            self.emit(error(ident, -32601, "Method not found"))
        except Exception:
            self.emit(error(ident, -32603, "Check the MCP Panel profile"))

    def run(self, lane):
        with self.guard:
            ident, params, token = self.lanes[lane][0]
        handle = current_request.set(token)
        try:
            if not token.cancelled:
                try:
                    result = self.dispatch("tools/call", params)
                    reply = {"jsonrpc": "2.0", "id": ident, "result": result}
                except (TypeError, KeyError):
                    reply = error(ident, -32602, "Invalid tool arguments")
                except Exception:
                    reply = error(ident, -32603, "Tool dispatch failed")
                if not token.cancelled:
                    self.emit(reply)
        finally:
            current_request.reset(handle)
            with self.guard:
                self.pending.pop(ident, None)
                self.lanes[lane].popleft()
                if not self.lanes[lane] or self.closed:
                    del self.lanes[lane]
                else:
                    self.pool.submit(self.run, lane)

    def close(self):
        with self.guard:
            self.closed = True
            tokens = list(self.pending.values())
        for token in tokens:
            token.stop()
        self.pool.shutdown(wait=True)
        self.pending.clear()
