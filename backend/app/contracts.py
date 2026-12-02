"""All API, tool and agent contracts (single schema source for the LLM, OpenAPI and TypeScript).

M0 contains only the health contract; the analytical contracts (Matrix, AgentAnswer, RunView)
arrive in M1 (docs/architecture.md §5).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    model_id: str
    api_key_configured: bool
