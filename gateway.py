"""MCP Panel. Run with python -I -B gateway.py --profile <path>."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import sys
import tempfile
import threading
import time
from contextlib import contextmanager

sys.path.insert(0, str(Path(__file__).resolve().parent))
import approval
import exposure
import operations
import discovery
import result_view
import recommendations
from configuration import check_transport
from transport import Cancellation, ConnectionChanged, Failure, Session, VERSION, VERSIONS, encode, current_request

OPTIONS = {"command", "args", "env", "env_vars", "env_from", "cwd", "url", "connection_file", "env_http_headers", "bearer_token_env_var",
           "enabled", "description", "enabled_tools", "disabled_tools",
           "startup_timeout_sec", "tool_timeout_sec", "confirm_tools", "read_tools", "pinned_tools"}


def save(path, obj):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(encode(obj))
        except Exception:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def load_profile(path):
    doc = json.loads(path.read_text("utf-8-sig"))
    return validate_profile(doc)


def validate_profile(doc):
    if set(doc) != {"mcpServers"} or not isinstance(doc["mcpServers"], dict):
        raise Failure("Expected a profile containing mcpServers.")
    for name, cfg in doc["mcpServers"].items():
        if not re.fullmatch(r"[\w.-]{1,100}", name) or not isinstance(cfg, dict):
            raise Failure("Invalid server entry.")
        if cfg.keys() - OPTIONS or len(cfg.keys() & {"command","url","connection_file"}) != 1:
            raise Failure("Unknown configuration field or ambiguous transport.")
        for key in ("args", "env_vars", "enabled_tools", "disabled_tools", "confirm_tools","read_tools","pinned_tools"):
            if key in cfg and (not isinstance(cfg[key], list) or not all(isinstance(v, str) for v in cfg[key])):
                raise Failure("Expected a list of strings.")
        if "*" in cfg.get("read_tools",[]) or "*" in cfg.get("pinned_tools",[]):
            raise Failure("Read-only tools must be named explicitly.")
        for key in ("env", "env_from", "env_http_headers"):
            if key in cfg and (not isinstance(cfg[key], dict) or not all(isinstance(v, str) for v in cfg[key].values())):
                raise Failure("Expected a string mapping.")
        for key in ("startup_timeout_sec", "tool_timeout_sec"):
            if key in cfg and (type(cfg[key]) not in (float, int) or not 0 < cfg[key] <= 86400):
                raise Failure("Invalid timeout.")
        if type(cfg.get("enabled", True)) is not bool:
            raise Failure("Invalid enabled flag.")
        for key in ("command", "url", "description", "cwd", "bearer_token_env_var"):
            if key in cfg and not isinstance(cfg[key], str):
                raise Failure("Invalid server field.")
        try:
            check_transport(cfg)
        except (ValueError,TypeError,AttributeError) as exc:
            raise Failure("Invalid transport configuration.") from exc
    return doc["mcpServers"]


def permitted(config, name):
    return (config.get("enabled", True)
            and ("enabled_tools" not in config or name in config["enabled_tools"])
            and name not in config.get("disabled_tools", []))


def cache_path(profile, server, cfg):
    # Display and read-view options do not change the cached upstream catalog.
    catalog = {k:v for k,v in cfg.items() if k not in ("read_tools","pinned_tools")}
    key = json.dumps([str(profile.resolve()), server, catalog], sort_keys=True).encode()
    return profile.parent / ".panel-cache" / (hashlib.sha256(key).hexdigest() + ".json")


def message(text, error=False):
    return {"content": [{"type": "text", "text": text}], "isError": error}


def output(data):
    return message(encode(data).decode())


class Server:
    def __init__(self, path, name, config):
        self.profile = path
        self.name, self.cfg = name, config
        self.path = cache_path(path, name, config)
        self.session = Session(config)
        self.live = False
        self.busy = 0
        self.retired = False
        self.cached = None
        self.stamp = None
        self.reload_cache()

    def history(self):
        try:
            items = json.loads(self.path.with_suffix(".history").read_bytes())
            return [(t, state) for t, state in items if type(t) is int and isinstance(state, str)][:12]
        except (OSError, ValueError, TypeError):
            return []

    def record(self, state):
        try:
            save(self.path.with_suffix(".history"), [(int(time.time()), state)] + self.history()[:11])
        except OSError:
            pass

    def reload_cache(self):
        try:
            stamp = self.path.stat().st_mtime_ns
            if self.stamp == stamp:
                return
            tools = json.loads(self.path.read_bytes())
            if isinstance(tools, dict) and all(isinstance(t, dict) and t.get("name") == k for k, t in tools.items()):
                self.cached = {k: t for k, t in tools.items() if permitted(self.cfg, k)}
                self.stamp = stamp
                self.live = False
        except (OSError, ValueError):
            pass

    @property
    def stale(self):
        return self.stamp is not None and time.time_ns() - self.stamp > 7 * 86400 * 10**9

    def close(self):
        self.live = False
        self.session.close()

    def refresh(self):
        try:
            # A lost HTTP session may be re-established for discovery only.
            had_session = self.session.transport is not None
            try:
                tools = self.session.catalog()
            except (OSError, Failure) as exc:
                if not had_session or not (isinstance(exc, OSError) or str(exc).startswith("HTTP 404")):
                    raise
                self.close()
                tools = self.session.catalog()
            self.cached = {k: t for k, t in tools.items() if permitted(self.cfg, k)}
            self.live = True
            self.record("indexed")
            try:
                save(self.path, self.cached)
                self.stamp = self.path.stat().st_mtime_ns
            except OSError:
                pass  # A read-only profile can still be used in memory.
            return self.cached
        except Exception:
            self.record("offline")
            self.close()
            raise

    def get(self, name, require_live):
        if not permitted(self.cfg, name):
            raise Failure("Tool is not allowed in this profile.")
        if require_live:
            try:
                if self.session.connect():
                    self.live = False
            except Exception:
                self.record("offline")
                self.close()
                raise
        if (require_live and not self.live) or self.cached is None or name not in self.cached:
            self.refresh()
        if name not in self.cached:
            # Suggest authorized, local matches only. Never guess which tool should execute.
            from difflib import get_close_matches
            options = get_close_matches(name[:128], self.cached, n=2, cutoff=.45)
            if not options:
                options = [k for _,k in discovery.ranked([(self,self.cached)],name[:128].casefold())[:2]]
            if options:
                hints = [discovery.hint(self.name,self.cached[k],k) for k in options]
                raise Failure("Unknown tool. No call sent. Candidates: " + encode(hints).decode())
            raise Failure("Unknown tool. No call sent. Search this server again.")
        return self.cached[name]

    def execute(self, name, args, *, reviewed=False, expected=None, discovery_keys=None):
        needs_approval = self.cfg.get("confirm_tools", [])
        item = self.get(name, True)
        if expected is not None and item!=expected:
            raise Failure("Tool definition changed. Reconnect MCP Panel before using this tool.")
        if reviewed and not discovery.reviewed(self.name,item):
            raise Failure("Tool definition changed. Review it before calling.")
        discovery.check_args(item, args)
        if name in needs_approval or "*" in needs_approval:
            if not approval.ask(self.profile.stem, self.name, name, args, current_request.get()):
                self.record("declined")
                return message("Local approval declined or timed out. Nothing was sent.", True)
        if load_profile(self.profile).get(self.name) != self.cfg:
            return message("Profile changed during setup. No tool call sent.", True)
        try:
            activity = recommendations.activity(self,item,discovery_keys,expected is not None)
        except Exception:
            activity = None
        start = time.monotonic()
        try:
            result = self.session.rpc("tools/call", {"name": name, "arguments": args})
            if not isinstance(result.get("content"), list):
                raise Failure("Missing tool content.")
            operations.record(self.profile, self.name, result, start,activity)
            self.record("error" if result.get("isError") else "success")
            return result
        except ConnectionChanged as exc:
            self.close()
            return message(f"{exc} No tool call sent.", True)
        except Exception as exc:
            operations.record(self.profile, self.name, None, start)
            self.record("uncertain")
            self.close()
            detail = str(exc) if isinstance(exc, Failure) else "Communication interrupted."
            return message(f"{detail} Execution outcome uncertain. Check state before retrying. "
                           "MCP Panel did not replay this call.", True)


def tool(name, description, props, required):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False}}


def definitions(names):
    server = {"type": "string"}
    target = {"server": server, "name": {"type": "string"}}
    return [
        tool("search_tools", "Find tools and inputs. Specify server for discovery or refresh.",
             {"server": server, "query": {"type": "string"},
              "limit": {"type": "integer", "minimum": 1, "maximum": 25},
              "offset": {"type": "integer", "minimum": 0},
              "refresh": {"type": "boolean"}}, []),
        tool("describe_tool", "Get full schema and constraints.", target, list(target)),
        tool("call_tool", "Invoke once. Reviewed reads support select (JSON pointers), page_size (chars), find. Resume with cursor alone plus server/name.",
             {**target, "arguments": {"type": "object", "additionalProperties": True},
              "select":{"type":"array","items":server}, "page_size":{"type":"integer","minimum":256,"maximum":16384},
              "cursor":server, "find":server, "then_docs":{"type":"boolean"}}, list(target))]


def skill_name(value, names, selected=None):
    """Resolve a skill's qualified reference without registering extra tool names."""
    if not isinstance(value, str) or "__" not in value:
        return selected, value
    prefix, _, tool_name = value.removeprefix("mcp__").partition("__")
    matches = [n for n in names if n == prefix or n.replace("-", "_") == prefix]
    if not matches and not value.startswith("mcp__"):
        return selected, value
    if selected is not None:
        matches = [n for n in matches if n == selected]
    if len(matches) != 1 or not tool_name:
        raise Failure("Ambiguous or unknown tool reference. Specify the exact server and original name.")
    return matches[0], tool_name


class Gateway:
    def __init__(self, path, *, client=None):
        self.path = path
        self.guard = threading.RLock()
        self.servers = {}
        self.pages = result_view.Pages()
        self.recent = recommendations.Recent()
        self.reload()
        self.client = client
        self.indexed = client in exposure.INDEXED_CLIENTS
        self.routes = exposure.snapshot(self.servers) if self.indexed else {}
        self.pins = {} if self.indexed else self.pin_snapshot()

    def indexed_tools(self):
        for alias, route in self.routes.items():
            server = self.servers.get(route.server)
            if not server or server.cfg != route.config:
                continue
            if route.name is not None and (
                    not permitted(server.cfg, route.name)
                    or (server.cached or {}).get(route.name) != route.item):
                continue
            yield route.declaration(alias)

    def invoke_indexed(self, alias, args):
        route = self.routes.get(alias)
        if route is None:
            raise Failure("Unknown indexed tool. Reconnect MCP Panel to reload the catalog.")
        with self.borrow(route.server) as server:
            if server.cfg != route.config:
                raise Failure("Profile changed. Reconnect MCP Panel.")
            if route.name is None:
                if args:
                    raise Failure("Indexing takes no arguments.")
                count = len(server.refresh())
                return message(f"Indexed {count} tools. Reconnect MCP Panel to load them.")
            if (server.cached or {}).get(route.name) != route.item:
                raise Failure("Catalog changed. Reconnect MCP Panel.")
            # A native search result is not a pinned recommendation. Use the
            # same approval, live definition check and cancellation as any call.
            return server.execute(route.name, args, expected=route.item)

    def pin_snapshot(self):
        """Keep model-facing shortcut names and schemas stable throughout this session."""
        pins = {}
        for server,s in sorted(self.servers.items()):
            for name in sorted(set(s.cfg.get("pinned_tools",[]))):
                item = (s.cached or {}).get(name)
                alias = f"{server}__{name}"
                if not item or not recommendations.eligible(server,s.cfg,item):
                    continue
                if alias in pins:
                    raise Failure("Duplicate pinned tool name.")
                pins[alias] = (server,name,item,s.cfg)
        return pins

    def pinned_tools(self):
        for alias,(server,name,item,config) in self.pins.items():
            s = self.servers.get(server)
            if s and s.cfg==config and (s.cached or {}).get(name)==item and permitted(s.cfg,name):
                yield recommendations.declaration(server,item)

    def reload(self):
        with self.guard:
            self._reload()

    def _reload(self):
        configs = load_profile(self.path)
        new = {}
        for name, cfg in configs.items():
            if cfg.get("enabled", True):
                old = self.servers.get(name)
                new[name] = old if old and old.cfg == cfg else Server(self.path, name, cfg)
                if new[name] is old and not old.busy:
                    old.reload_cache()
        for name, old in self.servers.items():
            if old is not new.get(name):
                self.pages.clear(old)
                old.retired = True
                if not old.busy:
                    old.close()
        self.servers = new

    def close(self):
        self.pages.clear()
        for s in self.servers.values():
            s.close()

    @contextmanager
    def borrow(self, server):
        with self.guard:
            self._reload()
            s = self.servers.get(server)
            if s is None:
                raise Failure("Server disabled or unknown.")
            s.busy += 1
        try:
            token = current_request.get()
            if token:
                token.check()
            yield s
        finally:
            with self.guard:
                s.busy -= 1
                if s.retired and not s.busy:
                    s.close()

    def search(self, server=None, query="", limit=None, offset=0, refresh=False):
        explicit = limit is not None
        if not explicit:
            limit = 3 if query else 8
        if (not isinstance(query, str) or type(limit) is not int or not 1 <= limit <= 25
                or len(query)>1024 or type(offset) is not int or offset < 0 or type(refresh) is not bool):
            raise Failure("Invalid search arguments.")
        if server is None and refresh:
            raise Failure("Specify one server to refresh.")
        overview = []
        with self.guard:
            self._reload()
            target, query = skill_name(query, self.servers, server)
            if server is None:
                chosen = [(s, s.cached) for s in self.servers.values() if target is None or s.name == target]
        if server is not None:
            with self.borrow(server) as s:
                chosen = [(s, s.refresh() if s.cached is None or refresh else s.cached)]
        q = query.casefold().strip()
        catalogs = {}
        for s, cached in chosen:
            if server is None:
                overview.append({"server": s.name, "indexed": len(cached) if cached is not None else None,
                                 "summary": s.cfg.get("description", "")[:85]})
            catalogs[s.name] = cached
        matches = discovery.ranked(chosen,q) if q or server else []
        if not explicit and offset==0 and matches and matches[0][1].casefold()==q:
            limit = min(3,sum(n.casefold()==q for _,n in matches))
        if not explicit and offset==0 and matches:
            s,n = matches[0]
            if "example" in discovery.hint(s,catalogs[s][n],q):
                limit = 1
        data = {"total": len(matches), "tools": [
            discovery.hint(s,catalogs[s][n],q) for s,n in matches[offset:offset + limit]]}
        if offset + limit < len(matches):
            data["nextOffset"] = offset + limit
        if q:
            for hit in data["tools"]:
                catalog = catalogs[hit["server"]]
                if hit["server"]=="context7" and hit["name"]=="resolve-library-id" and all(
                        k in catalog and discovery.reviewed("context7",catalog[k]) for k in ("resolve-library-id","query-docs")):
                    hit["then_docs"] = "Optional call_tool flag: query docs only on a single exact match."
        if overview and not matches:
            data["servers"] = overview
        stale = [s.name for s, _ in chosen if s.stale]
        if stale:
            data["indexesOlderThan7Days"] = stale
        return output(data)

    def read_view(self, s, name, args, opts, *, require_review=False):
        result_view.validate(opts)
        if not permitted(s.cfg,name):
            raise Failure("Tool is not allowed in this profile.")
        if "cursor" in opts:
            if args:
                raise Failure("Omit arguments when reading a cursor. No call sent.")
            view = output(self.pages.read((s,name),opts))
            operations.saved(self.path,s.name,0,len(encode(view)))
            return view
        if name not in s.cfg.get("read_tools",[]) and not discovery.reviewed(s.name,s.get(name,True)):
            raise Failure("Result views require a reviewed read tool. No call sent.")
        result = s.execute(name,args,reviewed=require_review or name not in s.cfg.get("read_tools",[]))
        try:
            extracted = result_view.extract(result)
            if extracted is None or s.retired or load_profile(self.path).get(s.name)!=s.cfg:
                return result
            view = output(self.pages.render((s,name),*extracted,opts))
            operations.saved(self.path,s.name,len(encode(result)),len(encode(view)))
            return view
        except Exception:
            # The call already ran. Preserve its full response if a view cannot be produced.
            return result

    def documentation(self,s,name,params,opts):
        if (s.name!="context7" or name!="resolve-library-id" or "cursor" in opts or
                set(params)!={"libraryName","query"} or not all(isinstance(v,str) and v.strip() for v in params.values())):
            raise Failure("then_docs requires context7 resolve-library-id with libraryName and query.")
        result_view.validate(opts)
        if not all(permitted(s.cfg,k) for k in (name,"query-docs")):
            raise Failure("Both documentation tools must be permitted.")
        if not discovery.reviewed(s.name,s.get("query-docs",True)):
            raise Failure("Unrecognized documentation tool. Use individual calls.")
        first = s.execute(name,params,reviewed=True)
        library = discovery.unique_library(first,params["libraryName"])
        if not library:
            return first
        args = {"libraryId":library,"query":params["query"]}
        if opts:
            reply = self.read_view(s,"query-docs",args,opts,require_review=True)
        else:
            reply = s.execute("query-docs",args,reviewed=True)
        if not reply.get("isError"):
            reply = dict(reply,content=[{"type":"text","text":f"query-docs {library}"},*reply["content"]])
        return reply

    def invoke(self, name, args, *, discovery_keys=None):
        try:
            if not isinstance(args, dict):
                raise Failure("Expected an argument object.")
            if self.indexed:
                return self.invoke_indexed(name, args)
            if name in self.pins:
                server,original,item,config = self.pins[name]
                with self.borrow(server) as s:
                    if s.cfg!=config or (s.cached or {}).get(original)!=item:
                        raise Failure("Pin changed. Reconnect before using its shortcut.")
                    return s.execute(original,args,expected=item,discovery_keys=discovery_keys)
            if name == "search_tools":
                return self.search(**args)
            if name not in ("describe_tool", "call_tool"):
                raise Failure("Unknown gateway tool.")
            if not isinstance(args.get("name"), str) or "server" not in args:
                raise Failure("Specify server and name.")
            with self.borrow(args["server"]) as s:
                _, original = skill_name(args["name"], [s.name], s.name)
                if name == "describe_tool":
                    return output(s.get(original, False))
                params = args.get("arguments", {})
                if (not isinstance(params, dict) or type(args.get("then_docs",False)) is not bool or
                        args.keys() - {"server", "name", "arguments", "then_docs"} - result_view.OPTIONS):
                    raise Failure("Invalid arguments.")
                opts = {k:args[k] for k in args.keys() & result_view.OPTIONS}
                if args.get("then_docs"):
                    return self.documentation(s,original,params,opts)
                if opts:
                    return self.read_view(s,original,params,opts)
                return s.execute(original, params,discovery_keys=discovery_keys)
        except Failure as exc:
            if "initialize failed" in str(exc):
                return message("MCP initialization failed. Check the service and authentication.", True)
            return message(str(exc), True)
        except ConnectionRefusedError:
            return message("Server refused the connection. Start the service and refresh the tool list.", True)
        except Exception:
            return message("Server unavailable or invalid configuration. Check the app, login and profile.", True)

    def dispatch(self, method, params):
        if method == "initialize":
            v = params.get("protocolVersion")
            names = ", ".join(sorted(self.servers))
            if self.client == "codex":
                instructions = ("Available integrations: " + names +
                                ". Search for the exact integration name and action together with "
                                "tool_search (limit 2 initially). Broaden only if needed. "
                                "Call the matching tool directly.")
            elif self.indexed:
                instructions = "Tools are named integration__action. Integrations: " + names
            else:
                instructions = ("Use call_tool for exact names. If unsure search_tools first. "
                                "For needsDetail check describe_tool. Servers: " + names)
            return {"protocolVersion": v if v in VERSIONS else VERSIONS[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "mcp-panel", "version": VERSION},
                    "instructions": instructions}
        if method == "ping":
            return {}
        if method == "tools/list":
            with self.guard:
                self._reload()
                if self.indexed:
                    return {"tools": list(self.indexed_tools())}
                return {"tools": definitions(self.servers)+list(self.pinned_tools()) if self.servers else []}
        if method == "tools/call":
            name,args = params["name"],params.get("arguments", {})
            lookup = name in ("search_tools","describe_tool")
            keys = self.recent.take()
            reply = self.invoke(name,args,discovery_keys=keys)
            if lookup and not reply.get("isError"):
                detail = name=="describe_tool"
                operations.discovery(self.path,args.get("server") or "(전체)",detail)
                if detail or (args.get("query") and not args.get("refresh")):
                    try:
                        body = json.loads(reply["content"][0]["text"])
                        hits = [{"server":args["server"],"name":body["name"]}] if detail else body["tools"]
                        with self.guard:
                            self.recent.note(self.servers,hits)
                    except Exception:
                        pass
            return reply
        if method in ("resources/list", "resources/templates/list", "prompts/list"):
            key = {"resources/list": "resources", "resources/templates/list": "resourceTemplates",
                   "prompts/list": "prompts"}[method]
            return {key: []}
        raise LookupError

    def serve(self, shutdown):
        from scheduler import Scheduler
        aliases = {k:v[0] for k,v in self.pins.items()}
        aliases.update({k:v.server for k,v in self.routes.items()})
        scheduler = Scheduler(self.dispatch, sys.stdout.buffer, aliases=aliases)
        lines = Queue(maxsize=16)

        def read_stdin():
            # A blocked Windows pipe read prevents Python's main thread from
            # handling CTRL_BREAK. Give the reader its own buffer so shutdown
            # never waits for the lock on sys.stdin's buffered stream.
            try:
                with open(sys.stdin.fileno(), "rb", closefd=False) as stream:
                    for line in stream:
                        lines.put(line)
            except OSError:
                pass  # The client closed its pipe.
            finally:
                lines.put(None)

        threading.Thread(target=read_stdin, name="panel-stdin", daemon=True).start()
        try:
            while not shutdown.cancelled:
                try:
                    line = lines.get(timeout=.1)
                except Empty:
                    continue
                if line is None or shutdown.cancelled:
                    break
                scheduler.accept(line)
        finally:
            scheduler.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--client", choices=(*exposure.INDEXED_CLIENTS, "claude", "pi"),
                        help="Use this client's recommended tool exposure. Omit for common tools.")
    parser.add_argument("--refresh", metavar="SERVER")
    args = parser.parse_args()
    shutdown = Cancellation()

    def stop(signum, frame):
        # A signal may interrupt a lock holder. Leave cleanup to the finally blocks.
        shutdown.cancelled = True

    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, stop)
    try:
        gateway = Gateway(args.profile.resolve(), client=None if args.refresh else args.client)
    except Exception:
        sys.exit("Cannot read MCP Panel profile.")
    try:
        if args.refresh:
            handle = current_request.set(shutdown)
            try:
                result = gateway.invoke("search_tools", {"server": args.refresh, "refresh": True})
            finally:
                current_request.reset(handle)
            if shutdown.cancelled:
                return
            if result["isError"]:
                sys.exit(result["content"][0]["text"])
            print(json.loads(result["content"][0]["text"])["total"], "tools indexed")
        else:
            gateway.serve(shutdown)
    finally:
        gateway.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--approval"] and getattr(sys, "frozen", False):
        sys.exit(0 if approval.prompt() else 1)
    main()
