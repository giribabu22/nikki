import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
PKG = ROOT / "nikki"


def modname(path):
    rel = path.relative_to(ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


modules = {}
for p in sorted(PKG.rglob("*.py")):
    try:
        modules[modname(p)] = (p, ast.parse(p.read_text(encoding="utf-8-sig")))
    except (SyntaxError, UnicodeError) as exc:
        print("parse error", p, exc)


def resolve(mod, node):
    base = mod.split(".")
    is_pkg = modules[mod][0].name == "__init__.py"
    if node.level:
        anchor = base if is_pkg else base[:-1]
        anchor = anchor[: len(anchor) - (node.level - 1)]
        target = ".".join(anchor + ([node.module] if node.module else []))
    else:
        target = node.module or ""
    return target


def top_level_imports(mod, tree):
    out = set()
    for node in tree.body:
        stack = [node]
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == "TYPE_CHECKING":
                continue
            if isinstance(n, ast.Import):
                for a in n.names:
                    out.add(a.name)
            elif isinstance(n, ast.ImportFrom):
                t = resolve(mod, n)
                out.add(t)
                for a in n.names:
                    if f"{t}.{a.name}" in modules:
                        out.add(f"{t}.{a.name}")
            stack.extend(ast.iter_child_nodes(n))
    return {i for i in out if i.split(".")[0] == "nikki" and i in modules}


graph = {m: top_level_imports(m, t) - {m} for m, (p, t) in modules.items()}

index, low, onstack, stack, sccs = {}, {}, set(), [], []
counter = [0]
sys.setrecursionlimit(20000)


def strong(v):
    index[v] = low[v] = counter[0]
    counter[0] += 1
    stack.append(v)
    onstack.add(v)
    for w in graph[v]:
        if w not in index:
            strong(w)
            low[v] = min(low[v], low[w])
        elif w in onstack:
            low[v] = min(low[v], index[w])
    if low[v] == index[v]:
        comp = []
        while True:
            w = stack.pop()
            onstack.discard(w)
            comp.append(w)
            if w == v:
                break
        if len(comp) > 1:
            sccs.append(sorted(comp))


for m in graph:
    if m not in index:
        strong(m)

layers = defaultdict(lambda: defaultdict(int))
for m, deps in graph.items():
    a = ".".join(m.split(".")[:2])
    for d in deps:
        b = ".".join(d.split(".")[:2])
        if a != b:
            layers[a][b] += 1

placeholders, swallowed, notimpl = [], [], []
for m, (p, tree) in modules.items():
    rel = p.relative_to(ROOT).as_posix()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = [b for b in node.body if not (isinstance(b, ast.Expr) and isinstance(getattr(b, "value", None), ast.Constant) and isinstance(b.value.value, str))]
            if len(body) == 1:
                b = body[0]
                if isinstance(b, ast.Pass) or (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and b.value.value is Ellipsis):
                    decos = [ast.unparse(d) for d in node.decorator_list]
                    if not any("abstract" in d or "overload" in d for d in decos):
                        placeholders.append(f"{rel}:{node.lineno} {node.name}")
                if isinstance(b, ast.Raise) and b.exc is not None and "NotImplementedError" in ast.unparse(b.exc):
                    notimpl.append(f"{rel}:{node.lineno} {node.name}")
        if isinstance(node, ast.ExceptHandler):
            broad = node.type is None or ast.unparse(node.type) in ("Exception", "BaseException")
            if broad and len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue)):
                swallowed.append(f"{rel}:{node.lineno}")

example = (ROOT / ".env.example").read_text(encoding="utf-8-sig")
keys = sorted(set(re.findall(r"^#?\s*(NIKKI_[A-Z0-9_]+)\s*=", example, re.M)))
code = "\n".join(p.read_text(encoding="utf-8-sig") for p, _ in modules.values())
extra = "\n".join(p.read_text(encoding="utf-8-sig", errors="ignore") for p in [ROOT / "main.py", *ROOT.glob("scripts/*.py")] if p.exists())
unused_keys = [k for k in keys if k not in code and k not in extra]
code_keys = sorted(set(re.findall(r"[\"'](NIKKI_[A-Z0-9_]+)[\"']", code)))
undocumented = [k for k in code_keys if k not in example]

per_dir = defaultdict(int)
for s in swallowed:
    per_dir["/".join(s.split("/")[:2])] += 1

result = {
    "modules": len(modules),
    "edges": sum(len(v) for v in graph.values()),
    "import_cycles": sccs,
    "layer_edges": {a: dict(sorted(b.items(), key=lambda x: -x[1])) for a, b in sorted(layers.items())},
    "placeholder_functions": placeholders,
    "not_implemented": notimpl,
    "broad_except_pass_count": len(swallowed),
    "broad_except_pass_by_dir": dict(sorted(per_dir.items(), key=lambda x: -x[1])),
    "broad_except_pass_sample": swallowed[:400],
    "env_example_keys": len(keys),
    "env_example_unused_in_code": unused_keys,
    "code_keys": len(code_keys),
    "code_keys_undocumented": undocumented,
}
OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
print("modules", result["modules"], "edges", result["edges"])
print("cycles", len(sccs), [len(c) for c in sccs])
for c in sccs:
    print("  cycle:", c[:12], "..." if len(c) > 12 else "")
print("placeholders", len(placeholders))
for x in placeholders[:40]:
    print("  ", x)
print("notimpl", len(notimpl), notimpl[:10])
print("broad except/pass", len(swallowed), dict(list(result["broad_except_pass_by_dir"].items())[:10]))
print("env.example keys", len(keys), "unused in code", len(unused_keys), unused_keys[:40])
print("code keys", len(code_keys), "undocumented", len(undocumented), undocumented[:60])
