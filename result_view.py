"""Opt-in result selection for reviewed reads. No disk cache, background RPC or replay."""
from collections import OrderedDict
import json
import re
import secrets
import threading
import time

from transport import encode, Failure

OPTIONS = {"select","page_size","cursor","find"}
MAX_BYTES = 32 * 1024 * 1024


def validate(opts):
    if "select" in opts:
        pointers = opts["select"]
        if not isinstance(pointers,list) or not 1 <= len(pointers) <= 32 or any(
                not isinstance(p,str) or len(p)>512 or not p.startswith("/") or re.search("~(?![01])",p)
                for p in pointers):
            raise Failure("Use 1–32 JSON pointers, e.g. ['/version']. No call sent.")
    if "page_size" in opts:
        size = opts["page_size"]
        if type(size) is not int or not 256 <= size <= 16384:
            raise Failure("page_size must be 256–16384 characters. No call sent.")
    if "find" in opts and (not isinstance(opts["find"],str) or not 1 <= len(opts["find"]) <= 160):
        raise Failure("Expected a short literal search string. No call sent.")
    if "cursor" in opts and (not isinstance(opts["cursor"],str) or len(opts["cursor"])>100):
        raise Failure("Invalid cursor. No call sent.")


def pick(value, pointer):
    for part in pointer[1:].split("/"):
        part = part.replace("~1","/").replace("~0","~")
        if isinstance(value,dict):
            value = value[part]
        elif isinstance(value,list) and re.fullmatch("0|[1-9][0-9]*",part):
            value = value[int(part)]
        else:
            raise KeyError
    return value


def protected(value):
    if isinstance(value,dict):
        return any(k.casefold() in {"error","errors","warning","warnings","units","unit","source",
                                   "sources","citations","iserror","truncated","nextcursor"}
                   or protected(v) for k,v in value.items())
    return isinstance(value,list) and any(protected(v) for v in value)


def extract(result):
    # Keep all non-text blocks, annotations, metadata and conflicting representations intact.
    if result.get("isError") or set(result)-{"content","isError","structuredContent"}:
        return None
    blocks = result["content"]
    if len(blocks)!=1 or set(blocks[0])!={"type","text"} or blocks[0]["type"]!="text":
        return None
    raw = blocks[0]["text"]
    if not isinstance(raw,str) or len(raw)>MAX_BYTES:
        return None
    if re.search(r"(?im)^\s*(warning|error|경고|오류)\s*[:：]",raw):
        return None
    def unique(pairs):
        if len(dict(pairs))!=len(pairs):
            raise Failure("Ambiguous JSON keys.")
        return dict(pairs)
    def exact(number):
        from decimal import Decimal
        if Decimal(number)!=Decimal(str(float(number))):
            raise Failure("Cannot represent this number precisely.")
        return float(number)
    try:
        obj = json.loads(raw,object_pairs_hook=unique,parse_float=exact)
    except ValueError:
        if "structuredContent" in result:
            return None
        return raw,False
    if "structuredContent" in result and encode(obj)!=encode(result["structuredContent"]):
        return None
    if protected(obj):
        return None
    return raw,True


class Pages:
    def __init__(self, ttl=300, capacity=MAX_BYTES):
        self.ttl,self.capacity = ttl,capacity
        self.items = OrderedDict()
        self.lock = threading.RLock()
        self.used = 0
        self.timer = None

    def _remove(self,key):
        self.used -= len(self.items.pop(key)[2])

    def expire(self):
        with self.lock:
            self.timer = None
            now = time.monotonic()
            while self.items and next(iter(self.items.values()))[0]<=now:
                self._remove(next(iter(self.items)))
            if self.items:
                delay = max(.01,next(iter(self.items.values()))[0]-now)
                self.timer = threading.Timer(delay,self.expire)
                self.timer.daemon = True
                self.timer.start()

    def clear(self,server=None):
        with self.lock:
            for key,(_,scope,*_) in list(self.items.items()):
                if server is None or scope[0] is server:
                    self._remove(key)
            if not self.items and self.timer:
                self.timer.cancel()
                self.timer = None

    def save(self,scope,raw,is_json,size):
        data = raw.encode("utf8")
        if len(data)>self.capacity:
            return None
        with self.lock:
            while self.items and (self.used+len(data)>self.capacity or len(self.items)>=64):
                self._remove(next(iter(self.items)))
            key = secrets.token_urlsafe(18)
            self.items[key] = (time.monotonic()+self.ttl,scope,data,is_json,size)
            self.used += len(data)
            if not self.timer:
                self.expire()
            return key

    def read(self,scope,opts):
        key,_,position = opts["cursor"].partition(".")
        with self.lock:
            item = self.items.get(key)
            if not item or item[1]!=scope or item[0]<=time.monotonic():
                raise Failure("Result expired or unavailable. No tool was called.")
            _,_,data,is_json,size = item
        if not re.fullmatch("[0-9]{1,9}",position):
            raise Failure("Invalid result position. No tool was called.")
        raw = data.decode("utf8")
        if "select" in opts or "find" in opts:
            return self.render(scope,raw,is_json,opts,size=size)
        return self.render(scope,raw,is_json,opts,key,int(position),size)

    def render(self,scope,raw,is_json,opts,key=None,position=0,size=4096):
        size = opts.get("page_size",size)
        if "select" in opts:
            if not is_json:
                raise Failure("Result is not JSON.")
            obj = json.loads(raw)
            try:
                fields = {p:pick(obj,p) for p in opts["select"]}
            except (KeyError,IndexError,ValueError):
                raise Failure("Field missing. Use the original result.")
            raw = encode({"selected":fields}).decode()
        if "find" in opts:
            needle = opts["find"].casefold()
            lines = [line for line in raw.splitlines() if needle in line.casefold()]
            raw = encode({"matchingLines":len(lines),"lines":lines}).decode()
        if len(raw)<=size and not key and "page_size" not in opts:
            return json.loads(raw)
        if not key and len(raw)>size:
            key = self.save(scope,raw,is_json or "select" in opts or "find" in opts,size)
            if not key:
                raise Failure("Result exceeds memory limit.")
        if position>len(raw):
            raise Failure("Invalid result position.")
        end = min(len(raw),position+size)
        page = {"text":raw[position:end],"offset":position,"totalChars":len(raw),"more":end<len(raw)}
        if end<len(raw):
            page["cursor"] = f"{key}.{end}"
        return page
