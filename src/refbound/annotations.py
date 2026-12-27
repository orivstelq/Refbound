"""Narrow type-expression equivalence, without importing the indexed package."""

import ast
import re
from collections import Counter

_BUILTINS = {"int", "str", "bytes", "float", "bool", "complex", "object"}
_OPTIONAL = re.compile(r"(?:(\w+)\.)?(\w+)\[(\w+)\]")
_UNION = re.compile(r"(?:(\w+)\s*\|\s*None|None\s*\|\s*(\w+))")


def _bindings(module: ast.Module) -> Counter[str]:
    # Over-approximate shadowing across scopes. False negatives here preserve
    # the original annotation change, while false positives could hide one.
    names: Counter[str] = Counter()
    local_targets = {
        id(v)
        for comp in ast.walk(module)
        if isinstance(comp, ast.comprehension)
        for v in ast.walk(comp.target)
    }
    for node in ast.walk(module):
        if id(node) in local_targets:
            continue
        if isinstance(node, ast.alias):
            names[node.asname or node.name.split(".")[0]] += 1
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            names[node.id] += 1
        elif isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            names[node.name] += 1
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            names[node.name] += 1
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "Optional"
            and not isinstance(node.ctx, ast.Load)
        ):
            names["*"] += 1
    return names


def optional_equivalent(left: str, right: str, old: bytes, new: bytes) -> bool:
    if _UNION.fullmatch(left):
        left, right, old, new = right, left, new, old
    optional = _OPTIONAL.fullmatch(left)
    union = _UNION.fullmatch(right)
    if not optional or not union:
        return False
    prefix, name, base = optional.groups()
    if base not in _BUILTINS or base != (union[1] or union[2]):
        return False
    try:
        module = ast.parse(old)
        bindings = _bindings(module)
        target = _bindings(ast.parse(new))
    except (SyntaxError, ValueError, RecursionError):
        return False
    if (
        bindings[base]
        or target[base]
        or bindings["*"]
        or target["*"]
        or bindings[prefix or name] != 1
    ):
        return False
    for statement in module.body:
        if prefix and name == "Optional" and isinstance(statement, ast.Import):
            if any(a.name == "typing" and (a.asname or a.name) == prefix for a in statement.names):
                return True
        if (
            not prefix
            and isinstance(statement, ast.ImportFrom)
            and not statement.level
            and statement.module == "typing"
        ):
            if any(a.name == "Optional" and (a.asname or a.name) == name for a in statement.names):
                return True
    return False
