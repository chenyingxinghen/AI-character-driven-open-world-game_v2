import json
from typing import Any, Dict, Optional


def strip_json_code_fence(text: str) -> str:
    stripped = (text or "").strip()
    if not stripped.startswith("```"):
        return stripped

    lines = stripped.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def extract_json_object(text: str, default: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    stripped = strip_json_code_fence(text)
    fallback = default if default is not None else {}
    if not stripped:
        return fallback

    try:
        data = json.loads(stripped)
        return data if isinstance(data, dict) else fallback
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for index, character in enumerate(stripped):
        if character != "{":
            continue
        try:
            data, _end = decoder.raw_decode(stripped[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data

    return fallback
