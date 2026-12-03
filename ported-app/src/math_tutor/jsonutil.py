from __future__ import annotations

from policy_port.adapter import observe_validation as policy_observe_validation

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

ModelT = TypeVar("ModelT", bound=BaseModel)

_FENCE = re.compile(r"```\s*(?:json)?\s*(\{.*\})\s*```", re.DOTALL | re.IGNORECASE)
# LaTeX commands whose first letter is also a valid JSON escape (\frac -> form feed + "rac").
_BACKSLASH = re.compile(
    r"\\(?:(?P<latex>(?:frac|times|text|tfrac|theta|therefore|triangle|tan|neq|ne|right|"
    r"rightarrow|beta|bar|boxed|begin|binom)(?![a-z]))"
    r"|(?P<valid>u[0-9a-fA-F]{4}|[\"\\/bfnrt]))?"
)
_NULL_WORDS = {"", "null", "none", "n/a", "none specified", "no misconception"}


@policy_observe_validation
def parse_model(raw: Any, model: type[ModelT]) -> ModelT:
    """Parse and validate an agent's output. Raises ValueError with a short reason."""
    if isinstance(raw, model):
        return raw
    if isinstance(raw, dict):
        payload = raw
    else:
        payload = _extract_json(getattr(raw, "raw", None) or str(raw))
    try:
        return model.model_validate(_clean(payload))
    except ValidationError as exc:
        reasons = "; ".join(
            f"{'.'.join(map(str, error['loc'])) or model.__name__}: {error['msg']}"
            for error in exc.errors()
        )
        raise ValueError(f"Invalid {model.__name__}: {reasons}") from exc
    except (TypeError, AttributeError) as exc:
        raise ValueError(f"Invalid {model.__name__}: {exc}") from exc


def _clean(payload: dict[str, Any]) -> dict[str, Any]:
    # Only top-level fields can be null; a choice that reads "None" is a real choice.
    return {
        key: None
        if isinstance(value, str) and value.strip().casefold() in _NULL_WORDS
        else _plain(value)
        for key, value in payload.items()
    }


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {_plain(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return plain_math(value) if isinstance(value, str) else value


def plain_math(text: str) -> str:
    """Turn the LaTeX a model slips in despite instructions into plain-text math."""
    if "\\" not in text:
        return text
    text = re.sub(r"\$([^$]*\\[A-Za-z][^$]*)\$", r"\1", text)
    text = re.sub(r"\\[dt]?frac\{(\w+)\}\{(\w+)\}", r"\1/\2", text)
    text = re.sub(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", text)
    text = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", text)
    text = re.sub(r"\\(?:text|mathrm|boxed)\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\^\{?\\circ\}?", "°", text)
    symbols = {"times": "×", "cdot": "×", "div": "÷", "pi": "π", "neq": "≠", "ne": "≠",
               "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "left": "", "right": ""}
    text = re.sub(r"\\([A-Za-z]+)", lambda m: symbols.get(m.group(1), m.group(0)), text)
    return re.sub(r"\\([()\[\]$%])", lambda m: m.group(1) if m.group(1) in "$%" else "", text)


def _extract_json(text: str) -> dict[str, Any]:
    fenced = _FENCE.search(text)
    blob = fenced.group(1) if fenced else text
    start = blob.find("{")
    if start < 0:
        raise ValueError("The output contained no JSON object")
    blob = _BACKSLASH.sub(_repair_backslash, blob[start:])
    try:
        # strict=False accepts raw line breaks inside strings, which models often emit.
        payload, _end = json.JSONDecoder(strict=False).raw_decode(blob)
    except json.JSONDecodeError as exc:
        raise ValueError(f"The output was not valid JSON: {exc}") from exc
    return payload


def _repair_backslash(match: re.Match[str]) -> str:
    return match.group(0) if match.group("valid") else "\\" + match.group(0)
