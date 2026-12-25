"""Inventory Python dependency edges and review candidates without importing Nikki."""
import ast
from collections import Counter
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/perf/p6r6/revalidation/static_inventory.json"


def main():
    modules, candidates, errors = [], [], []
    edges = Counter()
    for path in sorted((ROOT / "nikki").rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (SyntaxError, UnicodeError, OSError) as exc:
            errors.append({"path": relative, "error": type(exc).__name__})
            continue
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add("." * node.level + node.module)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.body
                if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                    body = body[1:]
                if body and all(isinstance(item, ast.Pass) for item in body):
                    candidates.append({"path": relative, "line": node.lineno, "name": node.name,
                                       "reason": "pass-only function; may be intentional interface"})
        for target in imports:
            if target.startswith("nikki."):
                edges[(relative.split("/")[1], target.split(".")[1])] += 1
        modules.append({"path": relative, "imports": sorted(imports)})
    result = {"modules": modules, "parse_errors": errors, "review_candidates": candidates,
              "subsystem_edges": [{"from": a, "to": b, "count": n} for (a, b), n in sorted(edges.items())],
              "limits": "Static imports include deferred imports. Cycles are candidates, not proven runtime failures. Pass-only functions may be valid protocols."}
    OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"{len(modules)} modules; {len(errors)} parse errors; {len(candidates)} pass-only review candidates")


if __name__ == "__main__":
    main()
