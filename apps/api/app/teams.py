"""Teams: a name for a set of clusters and namespaces. People in teams see and touch only what their teams cover.

The role says what someone may do, the teams say where. An administrator is never limited. A team that no longer exists covers
nothing, so a mistake closes a door instead of opening one.
"""
from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .clusters import LABEL

KIND, ALL = "team", "*"


class Team(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$")
    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\r\n<>]+$")
    description: str = Field(default="", max_length=200)
    scopes: dict[str, list[str]] = Field(max_length=100)

    @field_validator("scopes")
    @classmethod
    def places(cls, value):
        for cluster, names in value.items():
            if not re.fullmatch(LABEL, cluster) or not names or len(names) > 500: raise ValueError("invalid scope")
            if ALL in names and len(names) > 1 or any(n != ALL and not re.fullmatch(LABEL, n) for n in names) or len(set(names)) != len(names): raise ValueError("invalid namespace")
        return value


def load(documents) -> dict[str, Team]: return {key: Team.model_validate(d) for key, d in documents.list(KIND)}


def scopes_of(documents, names) -> dict[str, list[str]]:
    """What several teams cover together."""
    found = {}
    for name in names:
        document = documents.get(KIND, name)
        for cluster, places in (document or {}).get("scopes", {}).items(): found.setdefault(cluster, set()).update(places)
    return {cluster: [ALL] if ALL in places else sorted(places) for cluster, places in found.items()}
