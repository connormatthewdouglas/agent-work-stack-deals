"""Lean tools/list profile (P125): lossless $defs/$ref dedupe of repeated outputSchema subschemas.

Only the advertised schema text changes. Replacing a repeated subschema S with {"$ref": "#/$defs/<name>"} and
storing S once in the same schema's $defs is equivalent under JSON Schema 2019-09/2020-12 (a $ref is resolved
in place). expand() reverses it, so callers and tests can check equality with the default outputSchema.
"""
import json

MIN_LEN = 40  # smaller repeats cost more in $ref text than they save


def _dump(o) -> str:
    return json.dumps(o, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def dedupe(schema: dict) -> dict:
    """Return an equivalent schema with repeated dict subschemas factored into $defs (deterministic names)."""
    if not isinstance(schema, dict) or "$defs" in schema or "$ref" in json.dumps(schema):
        return schema  # never rewrite a schema that already uses references
    root = json.loads(json.dumps(schema))
    defs = {}
    n = 0
    while True:
        counts = {}

        def count(o):
            if isinstance(o, dict):
                if "$ref" not in o:
                    s = _dump(o)
                    if len(s) >= MIN_LEN:
                        counts[s] = counts.get(s, 0) + 1
                for v in o.values():
                    count(v)
            elif isinstance(o, list):
                for v in o:
                    count(v)

        count(root)
        for v in defs.values():
            count(v)
        best = None
        for s in sorted(counts):
            c = counts[s]
            if c < 2:
                continue
            gain = (c - 1) * len(s) - (len(s) + 24)
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, s)
        if best is None:
            break
        s = best[1]
        name = f"d{n}"
        n += 1

        def rep(o):
            if isinstance(o, dict):
                if "$ref" not in o and _dump(o) == s:
                    return {"$ref": "#/$defs/" + name}
                return {k: rep(v) for k, v in o.items()}
            if isinstance(o, list):
                return [rep(v) for v in o]
            return o

        root = rep(root)
        for k in list(defs):
            defs[k] = rep(defs[k])
        defs[name] = json.loads(s)
    if defs:
        root["$defs"] = defs
    return root


def expand(schema: dict) -> dict:
    """Inline every #/$defs/ reference produced by dedupe() and drop $defs."""
    if not isinstance(schema, dict) or "$defs" not in schema:
        return schema
    defs = schema["$defs"]

    def ex(o):
        if isinstance(o, dict):
            ref = o.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/") and len(o) == 1:
                return ex(defs[ref[len("#/$defs/"):]])
            return {k: ex(v) for k, v in o.items()}
        if isinstance(o, list):
            return [ex(v) for v in o]
        return o

    out = ex({k: v for k, v in schema.items() if k != "$defs"})
    return out


def lean_tools(rows: list) -> list:
    out = []
    for r in rows:
        r = dict(r)
        if isinstance(r.get("outputSchema"), dict):
            r["outputSchema"] = dedupe(r["outputSchema"])
        out.append(r)
    return out
