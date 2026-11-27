"""Structured output schemas for the LLM judge. Enums carry the meaning; free text is secondary."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Responsibility = Literal[
    "orchestration",
    "persistence",
    "validation",
    "mapping",
    "presentation",
    "integration",
    "authorization",
    "configuration",
    "state management",
    "computation",
    "messaging",
    "scheduling",
]


class Claim(BaseModel):
    claim: str = Field(description="One sentence supported by the cited lines")
    file: str = Field(description="Repository-relative path exactly as shown in the excerpt header")
    start: int = Field(description="First cited line number (as shown in the excerpt)")
    end: int = Field(description="Last cited line number (as shown in the excerpt)")
    quote: str = Field(description="A short verbatim snippet copied exactly from the cited lines")


class Judgment(BaseModel):
    assessment: str = Field(description="2-3 sentences built on the facts and the code")
    responsibilities: list[Responsibility] = Field(description="1-4 responsibilities the code in focus mixes")
    root_cause: str = Field(description="One sentence")
    suggestion: str = Field(description="One concrete refactoring step, 1-2 sentences")
    claims: list[Claim] = Field(description="1-4 claims, each grounded in cited excerpt lines")


class ModulePurpose(BaseModel):
    id: str
    purpose: str = Field(description="At most 16 words: what the module is responsible for")


class ModulePurposes(BaseModel):
    modules: list[ModulePurpose]
