"""Domain models for RBAC documents and their citable provisions."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class DocumentVersion(BaseModel):
    """One amendment of one RBAC, as declared in the manifest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rbac: str  # "121"
    amendment: int  # 25
    resolution: str  # "Resolução nº 801, de 04.05.2026"
    issued_on: date  # "Data de emissão" on the cover
    effective_date: date | None = None  # only when the cover states a plain date
    source_url: HttpUrl
    file_name: str  # "rbac-121-em-25.pdf", inside data/raw/
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class AmendmentAction(StrEnum):
    AMENDED = "amended"  # "redação dada"
    INSERTED = "inserted"  # "incluído/incluída"
    REVOKED = "revoked"  # "revogado"


class NoteScope(StrEnum):
    PROVISION = "provision"  # no explicit scope: the paragraph itself
    SECTION = "section"
    SUBPART = "subpart"
    SUBPART_TITLE = "subpart_title"
    TITLE = "title"


class AmendmentNote(BaseModel):
    """An inline note stating which resolution changed a piece of text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: AmendmentAction
    scope: NoteScope
    resolution: str  # "Resolução nº 526, de 06.08.2019"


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
    amended_by: tuple[AmendmentNote, ...] = ()  # ("Resolução nº 526, de 06.08.2019",)
    page: int  # page where the provision starts

    @property
    def citation(self) -> str:
        markers = "".join(f"({part})" for part in self.path)
        if self.section.startswith(f"{self.rbac}."):
            return f"RBAC {self.section}{markers}"  # "RBAC 121.135(a)(2)"
        return f"RBAC {self.rbac}, {self.section}{markers}"  # appendix: "RBAC 135, A135.1(a)"
