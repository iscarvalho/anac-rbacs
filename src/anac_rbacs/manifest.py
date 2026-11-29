"""Load the corpus manifest: which RBAC amendments exist and where they come from."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from anac_rbacs.models import DocumentVersion

DEFAULT_MANIFEST = Path("data/manifest.yaml")


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: list[DocumentVersion]


def load_manifest(path: Path = DEFAULT_MANIFEST) -> Manifest:
    return Manifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
