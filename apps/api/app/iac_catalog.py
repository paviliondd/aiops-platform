"""Read the bundled, versioned template catalog and render data-only variable files."""

import io
import ipaddress
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from zipfile import ZipFile, ZipInfo

from aiops_actions import content_hash
from pydantic import BaseModel, ConfigDict, Field, model_validator

SOURCE_ROOT = Path(__file__).resolve().parent.parent
ROOT = (SOURCE_ROOT if (SOURCE_ROOT / "templates").is_dir() else SOURCE_ROOT.parent.parent) / "templates"
PROVIDERS = ("aws", "azure", "gcp")
FILES = ("main.tf", "variables.tf", "outputs.tf", "manifest.yaml")
SLUG = r"[a-z][a-z0-9-]{1,46}[a-z0-9]"
PARAMETER = {
    "name": SLUG,
    "region": r"[a-z]{2}(?:-[a-z]+){1,3}-[1-9][0-9]?",
    "location": r"[a-z][a-z0-9]{1,31}",
    "resource_group": SLUG,
    "project": r"[a-z][a-z0-9-]{4,28}[a-z0-9]",
}
PRIVATE_NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def validate_value(key: str, value: str) -> None:
    if key == "cidr":
        network = ipaddress.IPv4Network(value)
        if value == str(network) and 16 <= network.prefixlen <= 28 and any(network.subnet_of(parent) for parent in PRIVATE_NETWORKS):
            return
    elif key in PARAMETER and re.fullmatch(PARAMETER[key], value):
        return
    raise ValueError("invalid parameter")


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    version: str = Field(pattern=r"^\d+\.\d+\.\d+$", max_length=20)
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=400)
    parameters: dict[str, str] = Field(min_length=1, max_length=8)
    permissions: list[str] = Field(min_length=1, max_length=50)
    resource_types: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def check(self):
        for key, value in self.parameters.items():
            validate_value(key, value)
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9.:/_]{2,127}", permission) for permission in self.permissions):
            raise ValueError("invalid or wildcard permission")
        if any(not re.fullmatch(r"(?:[a-z][a-z0-9_]{2,79}|AWS::[A-Za-z0-9]+::[A-Za-z0-9]+)", resource) for resource in self.resource_types):
            raise ValueError("invalid resource type")
        return self


@dataclass(frozen=True)
class Template:
    provider: Literal["aws", "azure", "gcp"]
    slug: str
    manifest: Manifest
    files: dict[str, str]

    @property
    def digest(self) -> str:
        return content_hash({"provider": self.provider, "slug": self.slug, "files": self.files})

    def summary(self) -> dict:
        return {"provider": self.provider, "slug": self.slug, "digest": self.digest, **self.manifest.model_dump()}

    def resolve_parameters(self, overrides: dict[str, str]) -> dict[str, str]:
        if not overrides.keys() <= self.manifest.parameters.keys():
            raise ValueError("unknown parameter")
        values = self.manifest.parameters | overrides
        for key, value in values.items():
            validate_value(key, value)
        return values

    def bundle(self, overrides: dict[str, str]) -> bytes:
        values = self.resolve_parameters(overrides)
        files = self.files | {"terraform.tfvars.json": json.dumps(values, sort_keys=True, indent=2) + "\n"}
        output = io.BytesIO()
        with ZipFile(output, "w") as archive:
            for name, text in sorted(files.items()):
                archive.writestr(ZipInfo(name), text)
        return output.getvalue()


def catalog(root: Path | None = None) -> dict[tuple[str, str], Template]:
    root = ROOT if root is None else root
    result = {}
    for provider in PROVIDERS:
        folder = root / provider
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("missing provider directory")
        for path in sorted(folder.iterdir()):
            if path.name == ".gitkeep" and path.is_file() and not path.is_symlink() and path.stat().st_size == 0:
                continue
            if not re.fullmatch(SLUG, path.name) or not path.is_dir() or path.is_symlink():
                raise ValueError("invalid template directory")
            files = {}
            for name in FILES:
                file = path / name
                if file.is_symlink() or not file.is_file() or not 0 < file.stat().st_size <= 32_768:
                    raise ValueError("missing or invalid template file")
                files[name] = file.read_text(encoding="utf-8")
            # The manifest uses JSON, a YAML 1.2 subset, to avoid YAML tags and aliases.
            manifest = Manifest.model_validate_json(files["manifest.yaml"])
            result[provider, path.name] = Template(provider, path.name, manifest, files)
    return result
