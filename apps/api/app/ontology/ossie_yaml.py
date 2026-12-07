"""Apache Ossie YAML round-trip serializer & importer (NVIDIA Auto-Ontology compatible)."""

from __future__ import annotations

from typing import Any

import yaml
from pydantic import BaseModel, Field

from app.exceptions import ValidationDomainError
from app.ontology.auto_drafter import (
    DraftedBusinessRule,
    DraftedConcept,
    DraftedRelationship,
    DraftedSqlAttribute,
    DraftedTerm,
)
from app.sql_engine.guard import TenantPolicySpec

__all__ = ["OssieOntologyDocument", "export_ossie_yaml", "parse_ossie_yaml"]


class OssieOntologyDocument(BaseModel):
    schema_version: str = "ossie/v1"
    name: str
    dialect: str
    ontology_version: int = 1
    embedding_model: str = "gemini-embedding-2"
    embedding_dim: int = 1024
    entities: list[DraftedConcept] = Field(default_factory=list)
    terms: list[DraftedTerm] = Field(default_factory=list)
    sql_attributes: list[DraftedSqlAttribute] = Field(default_factory=list)
    business_rules: list[DraftedBusinessRule] = Field(default_factory=list)
    relationships: list[DraftedRelationship] = Field(default_factory=list)
    tenant_isolation_policy: TenantPolicySpec | None = None


def export_ossie_yaml(doc: OssieOntologyDocument) -> str:
    """Serialize an ontology version + B2B2B tenant policy to portable Apache Ossie YAML."""
    payload: dict[str, Any] = doc.model_dump(mode="json", exclude_none=True)
    return yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)


def parse_ossie_yaml(raw_yaml: str) -> OssieOntologyDocument:
    """Parse and validate an Apache Ossie YAML document."""
    try:
        loaded = yaml.safe_load(raw_yaml)
    except yaml.YAMLError as exc:
        raise ValidationDomainError(f"Invalid Ossie YAML syntax: {exc}") from exc

    if not isinstance(loaded, dict):
        raise ValidationDomainError("Invalid Ossie YAML: top-level document must be a mapping.")
    return OssieOntologyDocument.model_validate(loaded)
