"""Typed view of config/projects.yaml: the only source of repos, assignees and thresholds."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

DEFAULT_PATH = Path("config/projects.yaml")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Project(_Strict):
    repo: str = Field(pattern=r"^[\w.-]+/[\w.-]+$")
    assignee: str
    description: str
    aliases: list[str] = []


class Thresholds(_Strict):
    actionable: float = Field(ge=0, le=1)
    project: float = Field(ge=0, le=1)
    duplicate: float = Field(ge=0, le=1)


class Price(_Strict):
    input: float
    output: float
    cache_read: float
    cache_write: float


class Config(_Strict):
    projects: dict[str, Project]
    thresholds: Thresholds
    max_clarification_rounds: int
    model: str
    pricing: dict[str, Price]


def load_config(path: Path = DEFAULT_PATH) -> Config:
    return Config.model_validate(yaml.safe_load(path.read_text()))
