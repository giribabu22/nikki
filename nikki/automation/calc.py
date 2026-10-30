"""Safe spoken-arithmetic calculator: "calculate 47 times 12 plus 3".

Speech recognition transcribes operators as words, not symbols, so the
expression is normalized (plus/minus/times/divided by -> + - * /) before
evaluation. Evaluation walks a parsed `ast` expression tree and only allows
numeric literals and +-*/%** with unary +/- -- no names, no calls, no
attribute access -- so this is safe against arbitrary code execution even
though the input originates from an open microphone. Raw `eval()` on speech
transcript text would not be.
"""
from __future__ import annotations

import ast
import operator
import re

from nikki.interaction import tts

_WORD_TO_OP = [
    (r"\bplus\b", "+"),
    (r"\bminus\b", "-"),
    (r"\btimes\b", "*"),
    (r"\bmultiplied by\b", "*"),
    (r"\bdivided by\b", "/"),
    (r"\bover\b", "/"),
    (r"\bmod\b", "%"),
    (r"\bmodulo\b", "%"),
    (r"\bto the power of\b", "**"),
    (r"\bpoint\b", "."),
]

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARYOPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _normalize(expression: str) -> str:
    text = expression.lower()
    for pattern, symbol in _WORD_TO_OP:
        text = re.sub(pattern, symbol, text)
    # "1 point 5" -> "1 . 5" after the substitution above -- the surrounding
    # spaces (from the original "<digit> point <digit>" phrase) make that
    # invalid syntax (`1 . 5` is not the float literal `1.5`), so a spoken
    # decimal number never actually parsed. Collapse whitespace around a
    # lone "." between two digit groups back into a real decimal literal.
    text = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", text)
    return text


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        return _ALLOWED_BINOPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
        return _ALLOWED_UNARYOPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("expression contains something other than plain arithmetic")


def calculate(expression: str) -> float | None:
    normalized = _normalize(expression)
    try:
        tree = ast.parse(normalized, mode="eval")
        result = _safe_eval(tree)
    except (SyntaxError, ValueError, ZeroDivisionError, TypeError):
        tts.say(f"I couldn't work out {expression}.")
        return None

    text = f"{result:g}"
    tts.say(f"That's {text}")
    return result
