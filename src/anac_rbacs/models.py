"""Domain models for RBAC documents and their citable provisions."""

from datetime import date

from pydantic import BaseModel, ConfigDict, HttpUrl


class DocumentVersion(BaseModel):
    """One amendment of one RBAC, as declared in the manifest."""

    model_config = ConfigDict(frozen=True)

    rbac: str  # "121"
    amendment: int  # 25
    resolution: str  # "Resolução nº 801, de 04.05.2026"
    effective_date: date
    source_url: HttpUrl


class Provision(BaseModel):
    """The smallest citable unit: a section's text or one of its paragraphs."""

    model_config = ConfigDict(frozen=True)

    rbac: str
    amendment: int
    subpart: str | None  # "G"
    section: str  # "121.135"
    section_title: str  # "Conteúdo do sistema de manuais"
    path: tuple[str, ...]  # ("a", "2"); empty for section-level text
    text: str  # own text only, without ancestors or amendment notes
    amended_by: tuple[str, ...] = ()  # ("Resolução nº 526, de 06.08.2019",)
    page: int  # page where the provision starts

    @property
    def citation(self) -> str:
        markers = "".join(f"({part})" for part in self.path)
        return f"RBAC {self.section}{markers}"
