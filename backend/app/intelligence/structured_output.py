"""Structured output extraction and validation for Pydantic models."""

import json
import logging
import re
from typing import TypeVar
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_JSON_BLOCK = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```")


class StructuredOutputError(ValueError):
    """Raised when model completion cannot be parsed or validated against target Pydantic schema."""

    pass


def extract_json(raw_text: str) -> str:
    """Extracts raw JSON string from potentially markdown-fenced text."""
    text = raw_text.strip()
    match = _JSON_BLOCK.search(text)
    if match:
        return match.group(1).strip()
    
    # Try finding first { and last }
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace : last_brace + 1].strip()
        
    return text


def parse_structured_output(raw_text: str, schema: type[T]) -> T:
    """Parses and validates LLM completion into target Pydantic model.
    
    Raises StructuredOutputError on JSON syntax error or schema mismatch.
    """
    clean_json = extract_json(raw_text)
    try:
        data = json.loads(clean_json)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(f"Model output is not valid JSON: {exc}. Raw text: {raw_text[:300]}") from exc

    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        raise StructuredOutputError(f"Model output failed schema validation for {schema.__name__}: {exc}") from exc
