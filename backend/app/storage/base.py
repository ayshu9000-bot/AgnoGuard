"""Enterprise Evidence & Artifact Storage Abstraction for AgnoGuard.

Supports dual-mode storage:
1. FilesystemStorageProvider (Local dev & test isolation)
2. S3StorageProvider (MinIO & AWS S3-compatible enterprise object storage)
"""

from abc import ABC, abstractmethod
from datetime import UTC, datetime
import hashlib
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class EvidenceMetadata(BaseModel):
    """Complete enterprise audit metadata bound to every evidence artifact."""

    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    organization_id: str = "org_default"
    project_id: str | None = None
    assessment_id: str
    workflow_execution_id: str
    source_revision: str | None = None
    originating_tool: str
    originating_tool_version: str
    timestamp: str
    file_size_bytes: int
    sha256_digest: str
    redaction_status: str = "unredacted"  # unredacted | scrubbed | secret_redacted
    storage_backend: str = "filesystem"  # filesystem | minio_s3
    storage_reference: str  # Path or S3 URI (s3://bucket/key)
    content_type: str = "application/json"
    verification_status: str = "verified"  # verified | unverified | tampered


class BaseStorageProvider(ABC):
    """Abstract storage interface for enterprise evidence artifacts."""

    @abstractmethod
    def save(
        self,
        artifact_id: str,
        data: bytes | str,
        metadata: EvidenceMetadata,
    ) -> EvidenceMetadata:
        """Stores evidence artifact and returns enriched metadata."""
        pass

    @abstractmethod
    def retrieve(self, artifact_id: str) -> tuple[bytes, EvidenceMetadata]:
        """Retrieves raw evidence artifact bytes and associated metadata."""
        pass

    @abstractmethod
    def verify_integrity(self, artifact_id: str) -> tuple[bool, str]:
        """Verifies stored bytes match the registered SHA-256 digest."""
        pass

    @abstractmethod
    def list_artifacts(
        self,
        organization_id: str | None = None,
        assessment_id: str | None = None,
    ) -> list[EvidenceMetadata]:
        """Queries stored artifacts filtered by tenant and assessment."""
        pass


def compute_sha256(data: bytes | str) -> str:
    """Computes deterministic SHA-256 digest."""
    b = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(b).hexdigest()
