"""One structured-output call to the OpenAI Responses API, timed.

temperature=0 and a strict JSON schema: the model can only reply in the given
shape, which keeps untrusted text in the prompt from steering the output format.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class JsonResponse:
    output: dict
    ms: float
    input_tokens: int
    output_tokens: int


def json_response(
    client: Any, *, model: str, instructions: str, input: str, name: str, schema: dict
) -> JsonResponse:
    start = time.perf_counter()
    response = client.responses.create(
        model=model,
        instructions=instructions,
        input=input,
        temperature=0,
        text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
    )
    return JsonResponse(
        output=json.loads(response.output_text),
        ms=(time.perf_counter() - start) * 1000,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )
