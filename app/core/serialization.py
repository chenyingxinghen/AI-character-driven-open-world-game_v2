from typing import Any, Dict


def dump_model(value: Any, **kwargs) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(**kwargs)
    if hasattr(value, "dict"):
        return value.dict(**kwargs)
    if hasattr(value, "__dict__"):
        excluded = set(kwargs.get("exclude") or [])
        return {
            key: item
            for key, item in vars(value).items()
            if key not in excluded
        }
    return value


def dump_mapping(value: Any, **kwargs) -> Dict[str, Any]:
    dumped = dump_model(value, **kwargs)
    return dumped if isinstance(dumped, dict) else {}
