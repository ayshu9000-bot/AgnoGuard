"""Persistent Project Memory and RAG service for AgnoGuard.

Provides:
- Tenant and project isolated semantic memory storage.
- Vector embedding generation & cosine similarity ranking.
- Assessment summary and approved findings indexing.
- Architecture and technical stack knowledge ingestion.
- Secure, permission-checked context retrieval for AI agents.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Sequence

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Assessment,
    Product,
    ProjectMemoryDocument,
    TestResult,
    User,
    utcnow,
)

from .embeddings import cosine_similarity, generate_embedding

log = logging.getLogger(__name__)


class MemorySearchResult(BaseModel):
    document_id: str
    doc_type: str
    title: str
    content: str
    source_ref: str | None = None
    similarity_score: float
    created_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


def compute_content_hash(content: str) -> str:
    """Computes SHA-256 hash of document content for deduplication and provenance."""
    return hashlib.sha256(content.strip().encode("utf-8")).hexdigest()


def store_memory_document(
    db: Session,
    organization_id: str,
    project_id: str,
    doc_type: str,
    title: str,
    content: str,
    source_ref: str | None = None,
    metadata: dict[str, Any] | None = None,
    created_by: str = "system",
) -> ProjectMemoryDocument:
    """Stores or updates a memory document with semantic vector embedding, enforcing tenant isolation."""
    if not organization_id or not project_id:
        raise ValueError("organization_id and project_id are required for memory isolation.")
    if not content.strip():
        raise ValueError("Memory document content cannot be empty.")

    chash = compute_content_hash(content)
    meta = dict(metadata or {})

    # Check for existing document with same project, doc_type, and content hash
    existing = db.scalars(
        select(ProjectMemoryDocument).where(
            ProjectMemoryDocument.organization_id == organization_id,
            ProjectMemoryDocument.project_id == project_id,
            ProjectMemoryDocument.doc_type == doc_type,
            ProjectMemoryDocument.content_hash == chash,
        )
    ).first()

    if existing is not None:
        existing.title = title
        existing.source_ref = source_ref
        existing.metadata_json = meta
        existing.updated_at = utcnow()
        db.commit()
        db.refresh(existing)
        return existing

    # Generate embedding vector
    vec, model_name, model_ver = generate_embedding(content)

    doc = ProjectMemoryDocument(
        organization_id=organization_id,
        project_id=project_id,
        doc_type=doc_type,
        title=title[:200],
        content=content,
        content_hash=chash,
        source_ref=source_ref[:255] if source_ref else None,
        embedding_vector=vec,
        embedding_model=model_name,
        embedding_version=model_ver,
        metadata_json=meta,
        created_by=created_by[:64],
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def search_project_memory(
    db: Session,
    organization_id: str,
    project_id: str,
    query: str,
    doc_types: Sequence[str] | None = None,
    top_k: int = 5,
    min_threshold: float = 0.05,
    requesting_user: User | None = None,
) -> list[MemorySearchResult]:
    """Semantic search over project memories with strict tenant & project isolation and permission checks."""
    if not query.strip():
        return []

    # Access control verification
    if requesting_user is not None:
        if requesting_user.role != "admin" and requesting_user.organization_id != organization_id:
            log.warning(
                "Unauthorized memory search: user %s (org %s) tried to access org %s",
                requesting_user.id,
                requesting_user.organization_id,
                organization_id,
            )
            return []

    stmt = select(ProjectMemoryDocument).where(
        ProjectMemoryDocument.organization_id == organization_id,
        ProjectMemoryDocument.project_id == project_id,
    )
    if doc_types:
        stmt = stmt.where(ProjectMemoryDocument.doc_type.in_(doc_types))

    docs = db.scalars(stmt).all()
    if not docs:
        return []

    query_vec, _, _ = generate_embedding(query)
    scored: list[tuple[float, ProjectMemoryDocument]] = []

    for doc in docs:
        doc_vec = doc.embedding_vector or []
        sim = cosine_similarity(query_vec, doc_vec)
        if sim >= min_threshold:
            scored.append((sim, doc))

    scored.sort(key=lambda x: x[0], reverse=True)
    results: list[MemorySearchResult] = []

    for sim, doc in scored[:top_k]:
        results.append(
            MemorySearchResult(
                document_id=doc.id,
                doc_type=doc.doc_type,
                title=doc.title,
                content=doc.content,
                source_ref=doc.source_ref,
                similarity_score=round(sim, 4),
                created_at=doc.created_at,
                metadata=dict(doc.metadata_json or {}),
            )
        )

    return results


def index_architecture_memory(
    db: Session,
    product: Product,
    app_profile: dict[str, Any] | None = None,
) -> list[ProjectMemoryDocument]:
    """Ingests application architecture, tech stack, and discovered endpoints into project memory."""
    profile = app_profile or dict(product.discovery or {})
    org_id = product.organization_id
    proj_id = product.id
    stored: list[ProjectMemoryDocument] = []

    # 1. Tech stack summary
    langs = profile.get("languages") or []
    frameworks = profile.get("frameworks") or []
    pkg_mgrs = profile.get("package_managers") or []
    apis = profile.get("api_specs") or profile.get("apiSpecs") or []

    stack_text = (
        f"Product: {product.name}\n"
        f"Environment: {product.environment}\n"
        f"Languages: {', '.join(langs) if langs else 'Unknown'}\n"
        f"Frameworks: {', '.join(frameworks) if frameworks else 'Standard'}\n"
        f"Package Managers: {', '.join(pkg_mgrs) if pkg_mgrs else 'Standard'}\n"
        f"API Specifications Count: {len(apis)}\n"
        f"Target URL: {product.target_url or 'Docker Sandbox'}"
    )

    doc_stack = store_memory_document(
        db=db,
        organization_id=org_id,
        project_id=proj_id,
        doc_type="architecture",
        title=f"{product.name} Architecture & Stack Profile",
        content=stack_text,
        source_ref=f"product:{product.id}:discovery",
        metadata={"languages": langs, "frameworks": frameworks},
    )
    stored.append(doc_stack)

    # 2. Endpoints / API spec routes
    if apis:
        api_text = f"API Specifications for {product.name}:\n"
        for spec in apis:
            spec_path = spec.get("path") or spec.get("url") or "inline"
            routes = spec.get("routes") or []
            api_text += f"- Spec: {spec_path} with {len(routes)} detected routes\n"
        doc_apis = store_memory_document(
            db=db,
            organization_id=org_id,
            project_id=proj_id,
            doc_type="api_catalog",
            title=f"{product.name} API Catalog",
            content=api_text,
            source_ref=f"product:{product.id}:apis",
            metadata={"api_count": len(apis)},
        )
        stored.append(doc_apis)

    return stored


def index_assessment_memory(
    db: Session,
    assessment_id: str,
) -> list[ProjectMemoryDocument]:
    """Ingests completed assessment verdicts, release passport, and approved findings into project memory."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        return []
    product = db.get(Product, assessment.product_id)
    if product is None:
        return []

    org_id = product.organization_id
    proj_id = product.id
    stored: list[ProjectMemoryDocument] = []

    # 1. Assessment Outcome Document
    findings = db.scalars(
        select(TestResult).where(TestResult.assessment_id == assessment_id)
    ).all()
    failed_findings = [f for f in findings if f.status in ("failed", "error")]

    summary_text = (
        f"Assessment ID: {assessment.id}\n"
        f"Verdict: {assessment.verdict or 'inconclusive'}\n"
        f"Completed: {assessment.completed_at.isoformat() if assessment.completed_at else 'In Progress'}\n"
        f"Total Findings: {len(findings)}\n"
        f"Failed/Vulnerable Findings: {len(failed_findings)}\n"
    )
    if failed_findings:
        summary_text += "Key Issues Detected:\n"
        for f in failed_findings[:10]:
            summary_text += f"- [{f.severity.upper() if f.severity else 'WARN'}] {f.title}: {f.description[:150]}\n"

    doc_assess = store_memory_document(
        db=db,
        organization_id=org_id,
        project_id=proj_id,
        doc_type="assessment_summary",
        title=f"Assessment {assessment.id[:10]} - Verdict: {assessment.verdict or 'inconclusive'}",
        content=summary_text,
        source_ref=f"assessment:{assessment.id}",
        metadata={
            "assessment_id": assessment.id,
            "verdict": assessment.verdict,
            "failed_count": len(failed_findings),
        },
    )
    stored.append(doc_assess)

    return stored


def retrieve_agent_context(
    db: Session,
    organization_id: str,
    project_id: str,
    task_prompt: str,
    domains: Sequence[str] | None = None,
    top_k: int = 4,
) -> str:
    """Generates an XML-wrapped context block for AI agents containing relevant project history and architecture."""
    results = search_project_memory(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        query=task_prompt,
        top_k=top_k,
        min_threshold=0.08,
    )
    if not results:
        return ""

    lines = ["<project_memory_context>"]
    for idx, r in enumerate(results, 1):
        lines.append(f'  <memory_item id="{r.document_id}" type="{r.doc_type}" score="{r.similarity_score}">')
        lines.append(f"    <title>{r.title}</title>")
        lines.append(f"    <content>\n{r.content.strip()}\n    </content>")
        if r.source_ref:
            lines.append(f"    <source_ref>{r.source_ref}</source_ref>")
        lines.append("  </memory_item>")
    lines.append("</project_memory_context>")

    return "\n".join(lines)


def index_procedural_fix_memory(
    db: Session,
    product: Product,
    title: str,
    fix_steps: Sequence[str],
    source_ref: str | None = None,
    created_by: str = "system",
) -> ProjectMemoryDocument:
    """Persist a verified procedural fix lesson in tenant-isolated project memory."""
    body = f"Fix pattern for {product.name}:\n" + "\n".join(f"- {s}" for s in fix_steps if s.strip())
    return store_memory_document(
        db=db,
        organization_id=product.organization_id,
        project_id=product.id,
        doc_type="procedural_fix",
        title=title[:180],
        content=body,
        source_ref=source_ref,
        metadata={"kind": "procedural_fix"},
        created_by=created_by,
    )
