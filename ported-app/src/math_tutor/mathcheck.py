"""Deterministic arithmetic checks for generated items.

Small local models regularly mark the wrong choice as correct. These helpers
recompute what can be recomputed exactly (plain arithmetic, percentages,
one-variable equations). They answer "don't know" (None) rather than guess.
"""

from __future__ import annotations

import ast
import re
from fractions import Fraction

_NUMBER = r"\d+(?:\.\d+)?"
_MATH_CHARS = r"0-9+\-*/^().% \t"
# Words that may surround a calculation without changing what it asks for.
_FILLER = re.compile(
    r"\b(?:what|is|are|the|value|result|of|following|expression|equation|evaluate|"
    r"calculate|compute|find|simplify|solve|for|if|when|given|that|in|this)\b",
    re.IGNORECASE,
)
_OPERAND = rf"-?{_NUMBER}(?:/\d+)?"
_WORDED = {"sum": "+", "product": "*", "difference": "-", "quotient": "÷"}
_WORDED_CALCULATION = re.compile(
    rf"\b({'|'.join(_WORDED)})\s+(?:of|between)\s+({_OPERAND})\s+and\s+({_OPERAND})(?![\d.]*\s*(?:,|and))",
    re.IGNORECASE,
)
_CONVERSION = re.compile(
    rf"(?:what is|convert|write|express)\s+(?:the\s+)?(?:(?:decimal|percent(?:age)?)\s+equivalent\s+of\s+)?"
    rf"(?:the\s+)?(?:fraction\s+|decimal\s+)?({_OPERAND}%?)"
    rf"(?:\s+(?:to|as|into)\s+an?\s+(?:decimal|percent(?:age)?|fraction))?\s*[?.]?",
    re.IGNORECASE,
)
_CHAIN = re.compile(rf"[{_MATH_CHARS}]*\d[{_MATH_CHARS}]*(?:=[{_MATH_CHARS}]*\d[{_MATH_CHARS}]*)+")


def _normalize(text: str) -> str:
    for old, new in {"−": "-", "–": "-", "×": "*", "·": "*", "÷": " ÷ ", "$": ""}.items():
        text = text.replace(old, new)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=[\d)])\s*[xX]\s+(?=[\d(-])|(?<=\d)[xX](?=\d)", " * ", text)
    return text


def evaluate(expression: str, variables: dict[str, Fraction] | None = None) -> Fraction | None:
    """Exactly evaluate an arithmetic expression, or return None if it isn't one."""
    text = _normalize(expression).strip()
    text = re.sub(rf"({_NUMBER})\s*%", r"(\1/100)", text)
    text = re.sub(r"(?<![\d./])(\d+)\s+(\d+)/(\d+)(?![\d./])", r"(\1 + (\2/\3))", text)
    if "^" not in text:
        # "1/2 ÷ 1/4" divides two fractions; it is not 1/2/1/4.
        text = re.sub(r"(?<![\d./])(\d+)/(\d+)(?![\d./])", r"(\1/\2)", text)
    elif "÷" in text and re.search(r"\d/\d", text):
        return None
    text = text.replace("÷", "/").replace("^", "**")
    text = re.sub(r"(?<=[\d)])\s*(?=[A-Za-z(])", "*", text)
    text = re.sub(r"(?<=\))\s*(?=\d)", "*", text)
    try:
        return _walk(ast.parse(text.strip(), mode="eval").body, variables or {}, text.strip())
    except (SyntaxError, ValueError, ZeroDivisionError, RecursionError, MemoryError):
        return None


def _walk(node: ast.AST, variables: dict[str, Fraction], source: str) -> Fraction:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        # Read the literal's text so that 0.1 stays exactly 1/10.
        return Fraction(ast.get_source_segment(source, node) or "")
    if isinstance(node, ast.Name) and node.id in variables:
        return variables[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _walk(node.operand, variables, source)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left = _walk(node.left, variables, source)
        right = _walk(node.right, variables, source)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow) and right.denominator == 1 and abs(right) <= 12:
            return left ** int(right)
    raise ValueError("unsupported expression")


def choice_value(choice: str) -> tuple[Fraction, str] | None:
    """Split a choice such as '$5.50', 'x = 4' or '96 square meters' into (value, unit)."""
    text = re.sub(r"^\s*[A-Za-z]\s*=\s*", "", _normalize(choice)).strip().rstrip(".")
    match = re.fullmatch(
        rf"(-?\s*(?:\d+\s+\d+/\d+|\d+\s*/\s*\d+|{_NUMBER})\s*%?)\s*([A-Za-z°][A-Za-z°²³^\d ]*)?",
        text,
    )
    if not match:
        return None
    value = evaluate(match.group(1))
    return None if value is None else (value, (match.group(2) or "").strip().casefold())


def answer_satisfies(stem: str, choice: str) -> bool | None:
    """True/False if the stem can be computed exactly, otherwise None."""
    parsed = choice_value(choice)
    if parsed is None:
        return None
    value, _unit = parsed
    text = _normalize(stem).strip()
    conversion = _CONVERSION.fullmatch(text)
    if conversion:
        return evaluate(conversion.group(1)) == value
    text = _WORDED_CALCULATION.sub(
        lambda m: f"({m.group(2)}) {_WORDED[m.group(1).lower()]} ({m.group(3)})", text
    )
    text = re.sub(r"(%|\d/\d+)\s+of\s+(?=\d)", r"\1 * ", text)
    text = re.sub(r"\b(for|of|find|is)\s+([a-z])\b(?!\s*[=+\-*/^(])", r"\1", text)
    text = _FILLER.sub(" ", text)
    text = re.sub(r"[?:,]|\.(?!\d)", " ", text).strip()

    letters = set(re.findall(r"[A-Za-z]+", text))
    if not letters:
        text = re.sub(r"=\s*$", "", text).strip()
        # A bare number or a lone fraction ("simplify 6/8") asks for a form, not a value.
        if not re.search(r"\d.*[-+*÷/^%].*\d", text) or re.fullmatch(r"-?\d+\s*/\s*\d+", text):
            return None
        expected = evaluate(text)
        return None if expected is None else expected == value
    if len(letters) == 1 and len(variable := letters.pop()) == 1 and text.count("=") == 1:
        left, right = (evaluate(side, {variable: value}) for side in text.split("="))
        return None if left is None or right is None else left == right
    return None


def false_equation(text: str) -> str | None:
    """Return the first purely numeric equation in the text that is untrue, if any."""
    for sentence in re.split(r"[.,;:]\s+|\n", _normalize(text)):
        for match in _CHAIN.finditer(sentence):
            before = sentence[: match.start()]
            after = sentence[match.end():]
            terms = [term.strip().rstrip(".").strip() for term in match.group(0).split("=")]
            # Skip fragments of something larger: "x + 3 = 7", "half of 10 + 2 = 7", "... = 2x".
            if (
                re.match(r"[+*/^÷)%]|-\s", terms[0])
                or re.search(r"(?:\b[A-Za-z]|\bof|[)°√÷])\s*$", before)
            ):
                terms = terms[1:]
            if re.match(r"\s*(?:[A-Za-z]\b|[√÷]|remainder\b|r\s?\d)", after, re.IGNORECASE):
                terms = terms[:-1]
            for left, right in zip(terms, terms[1:]):
                if not equal_enough(left, right):
                    return f"{left} = {right}"
    return None


def equal_enough(left: str, right: str) -> bool:
    a, b = evaluate(left), evaluate(right)
    if a is None or b is None or a == b:
        return True
    if ("%" in left) != ("%" in right) and (a == b * 100 or a * 100 == b):
        return True  # "0.25 * 100 = 25%" is sloppy notation, not bad arithmetic.
    places = max((len(d) for d in re.findall(r"\d\.(\d+)", right)), default=0)
    return places > 0 and abs(a - b) < Fraction(1, 10**places)  # rounded result
