"""Configuration migration deals with secrets. Never log input or validation details."""

from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel
from referencing import Registry

from .errors import PluginError


def _with_defaults(value: Any, defaults: Any) -> Any:
    # Pydantic may ignore unknown keys or mask SecretStr during serialization.
    # Use the serialized model for missing keys only, including in nested objects.
    if isinstance(value, dict) and isinstance(defaults, dict):
        return defaults | {
            k: _with_defaults(v, defaults.get(k)) for k, v in value.items()
        }
    if isinstance(value, list) and isinstance(defaults, list):
        return [
            _with_defaults(v, defaults[i]) if i < len(defaults) else v
            for i, v in enumerate(value)
        ]
    return value


def validate_config(model: type[BaseModel], schema: dict, config: dict) -> dict:
    if not isinstance(config, dict):
        raise PluginError("invalid_config", "Migration must return an object")
    try:
        validated = model.model_validate(config)
        defaults = validated.model_dump(
            mode="json", by_alias=True, round_trip=True, warnings="error"
        )
        result = _with_defaults(config, defaults)
        # Pydantic accepts coercions that the manifest's validation schema may
        # reject. Check the actual response, without fetching remote references.
        if Draft202012Validator(schema, registry=Registry()).is_valid(result):
            return result
    except (ValueError, TypeError):
        pass
    raise PluginError(
        "invalid_config", "Migrated configuration does not match the current schema"
    )
