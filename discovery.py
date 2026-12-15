"""Deterministic, permission-filtered local discovery. Hints never authorize execution."""
from collections import Counter
import hashlib
import math
import re

from transport import encode, Failure

# Bind reviewed examples to both the prose constraints and the schema.
REVIEWED = {
    ("fusion-local", "fusion_mcp_read"): "fd9e51fa9ad37ae2a7938114",
    ("appsandbox", "api_version"): "3e149ff26bb926b58faccc6f",
    ("brw", "catalog"): "f885af373d512bfb7da069b4",
    ("context7", "resolve-library-id"): "6df4a9fc183aaa1fbcb7dfb0",
    ("context7", "query-docs"): "13e27de3d97610e526e93d37",
}
TERMS = {"퓨전":"fusion", "문서":"document", "열린":"open", "버전":"version",
         "블렌더":"blender", "카탈로그":"catalog", "프로필":"profiles", "가상머신":"vm",
         "목록":"list", "검색":"search", "라이브러리":"library", "앱샌드박스":"appsandbox",
         "브라우저":"browser", "스크린샷":"screenshot", "데스크톱":"desktop",
         "documents":"document", "libraries":"library"}


def reviewed(server, item):
    key = REVIEWED.get((server, item["name"]))
    return bool(key and hashlib.sha256(encode([item.get("description"),item["inputSchema"]])).hexdigest()[:24] == key)


def terms(value):
    return [TERMS.get(t,t) for t in re.findall(r"[^\W_]+", value.casefold())]


def unique_library(result, requested):
    """Only follow one unambiguous exact title. Unexpected response formats stop the chain."""
    blocks = result.get("content",[])
    if result.get("isError") or len(blocks)!=1 or blocks[0].get("type")!="text":
        return None
    lines = blocks[0].get("text","").splitlines()
    titles = [line for line in lines if line.startswith("- Title:")]
    ids = [line for line in lines if "library id:" in line.casefold()]
    if len(titles)!=1 or len(ids)!=1 or titles[0][8:].strip().casefold()!=requested.strip().casefold():
        return None
    m = re.fullmatch(r"- Context7-compatible library ID: (/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)",ids[0])
    return m[1] if m and not any(piece in (".","..") for piece in m[1].split("/")) else None


def ranked(chosen, query):
    if not query:
        return sorted((s.name,k) for s,catalog in chosen for k in (catalog or {}))
    words = set(terms(query))
    rows, frequency = [], Counter()
    length = 0
    for server, catalog in chosen:
        for name,t in (catalog or {}).items():
            desc = str(t.get("description") or "")[:4096]
            props = t.get("inputSchema",{}).get("properties") or {}
            label = name.casefold()
            corpus = " ".join([server.name,label,desc,server.cfg.get("description",""),*props])
            counts = Counter(terms(corpus))
            # Weight identifiers more heavily than incidental mentions in long docs.
            counts.update(terms(label)*4 + terms(server.name)*2)
            size = sum(counts.values())
            frequency.update(counts.keys() & words)
            length += size
            rows.append((server.name,name,label,counts,size,corpus.casefold()))
    result = []
    for server,name,label,counts,size,corpus in rows:
        literal = query in corpus
        hits = words & counts.keys()
        if not literal and not hits:
            continue
        rank = 0 if label==query else 1 if label.startswith(query) else 2 if query in label else 3
        score = sum(math.log((len(rows)+1)/(frequency[w]+.5)) * counts[w]*2.2 /
                    (counts[w]+1.2*(.25+.75*size*len(rows)/max(1,length))) for w in sorted(hits))
        result.append((rank,-len(hits),-score,server,name))
    return [(s,k) for *_,s,k in sorted(result)]


def hint(server, t, query):
    name = t["name"]
    summary = " ".join(str(t.get("description") or "").split())
    hit = {"server":server,"name":name,"summary":summary[:120]}
    if not query:
        return hit
    schema = t.get("inputSchema") or {}
    words = set(terms(query))
    if server=="fusion-local" and reviewed(server,t) and {"document","open"} <= words and not (
            words - {"document","open","fusion","local","list","all","show","currently","조회"}):
        hit.update(summary="List all open Fusion documents.",example={"queryType":"document","operation":"open"})
        return hit
    props = schema.get("properties") or {}
    required = schema.get("required") or []
    complex_input = bool(set(schema)-{"type","properties","required","title","additionalProperties","$schema"})
    if schema.get("type")!="object" or not isinstance(props,dict) or not isinstance(required,list):
        return dict(hit, needsDetail=True)
    fields = {}
    for k,v in props.items():
        if not isinstance(v,dict) or not isinstance(v.get("type"),str) or v.get("type") in ("object","array"):
            complex_input = True
            continue
        if set(v)-{"type","enum","title","default"}:
            complex_input = True
        fields[k] = v.get("enum",v["type"])
        if "default" in v:
            fields[k] = {"values":fields[k],"default":v["default"]}
    if len(encode(fields))<=540 and len(fields)<=14:
        hit["inputs"] = fields
        if required:
            hit["required"] = required
    else:
        complex_input = True
    if complex_input or len(summary)>120 or schema.get("additionalProperties") not in (False,None):
        hit["needsDetail"] = True
    return hit


def check_args(item, args):
    """Reject only unambiguous violations. The backend remains the schema authority."""
    schema = item.get("inputSchema") or {}
    if not isinstance(schema,dict):
        return
    required = schema.get("required",[])
    missing = [k for k in required if k not in args]
    if missing:
        raise Failure("Missing required arguments: " + ", ".join(missing)[:200] + ". No call sent.")
    if schema.get("additionalProperties") is False and not schema.get("patternProperties"):
        if args.keys() - (schema.get("properties") or {}).keys():
            raise Failure("Unexpected argument. Check the tool schema. No call sent.")
    for key, spec in (schema.get("properties") or {}).items():
        if key not in args or not isinstance(spec,dict):
            continue
        value = args[key]
        if "enum" in spec and value not in spec["enum"]:
            raise Failure(f"Invalid choice for {key}. Check the tool schema. No call sent.")
        kind = spec.get("type")
        valid = {"string":isinstance(value,str), "integer":type(value) is int or
                 (type(value) is float and value.is_integer()), "number":type(value) in (int,float),
                 "boolean":type(value) is bool, "object":isinstance(value,dict), "array":isinstance(value,list),
                 "null":value is None}
        if isinstance(kind,str) and not valid.get(kind,True):
            raise Failure(f"Expected {kind} for {key}. No call sent.")
