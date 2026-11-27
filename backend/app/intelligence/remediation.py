"""Grounded Remediation Recommendation Engine for AgnoGuard.

Generates actionable code patches, configuration fixes, and verification steps for
findings detected by QA, Security, and DevOps organizations without modifying
production/repository files automatically (recommendation-first).
"""

import logging
import uuid
from pathlib import Path
from typing import Any
from pydantic import BaseModel, Field

from .intelligence_service import intelligence_service
from ..orchestration.schemas.state_schemas import FindingRecord, RemediationRecommendationRecord

log = logging.getLogger(__name__)


def generate_remediation_recommendations(
    findings: list[FindingRecord],
    repo_root: Path | None = None,
    run_id: str | None = None,
    max_recommendations: int = 10,
) -> list[RemediationRecommendationRecord]:
    """Generates evidence-grounded remediation recommendations for a set of findings."""
    recommendations: list[RemediationRecommendationRecord] = []
    if not findings:
        return recommendations

    # Prioritize critical and high severity findings
    sorted_findings = sorted(
        findings,
        key=lambda f: {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}.get(f.severity, 5),
    )[:max_recommendations]

    for fnd in sorted_findings:
        rec_id = f"rem_{uuid.uuid4().hex[:12]}"
        
        # Read file context if location exists and file is in repo
        file_snippet = ""
        file_path_str = ""
        if repo_root and fnd.location and isinstance(fnd.location, dict):
            loc_path = fnd.location.get("path") or fnd.location.get("file")
            if loc_path:
                target_file = (repo_root / loc_path).resolve()
                try:
                    if target_file.is_file() and target_file.is_relative_to(repo_root):
                        file_path_str = str(loc_path)
                        lines = target_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                        line_no = fnd.location.get("line") or 1
                        start_l = max(0, int(line_no) - 10)
                        end_l = min(len(lines), int(line_no) + 15)
                        file_snippet = "\n".join(lines[start_l:end_l])
                except Exception:
                    pass

        # Base heuristic recommendation
        category = getattr(fnd, "category", "general")
        root_cause = f"Identified issue: {fnd.title}. {fnd.description[:300]}"
        patch = (
            f"# Suggested fix for {fnd.title}\n"
            f"# File: {file_path_str or 'configuration'}\n"
            "# Review secure coding or configuration guidelines for remediation."
        )
        if "secret" in fnd.title.lower() or category == "secret":
            root_cause = "Hardcoded sensitive credential or API key found in source code."
            patch = (
                "# Replace plaintext secret with environment variable reference:\n"
                "# In Python: os.environ.get('SECRET_KEY')\n"
                "# Ensure credential is added to secret store and rotated immediately."
            )
        elif "docker" in fnd.source.lower() or "hadolint" in fnd.title.lower():
            root_cause = "Container specification lacks non-root user or pinned base image."
            patch = (
                "# In Dockerfile, pin the base image tag and add non-root user:\n"
                "USER appuser\n"
                "HEALTHCHECK CMD curl -f http://localhost:8000/health || exit 1"
            )

        fallback = RemediationRecommendationRecord(
            recommendation_id=rec_id,
            target_finding_id=fnd.finding_id,
            target_finding_fingerprint=fnd.fingerprint,
            root_cause_explanation=root_cause,
            suggested_patch_or_fix=patch,
            affected_files=[file_path_str] if file_path_str else [],
            verification_instructions=f"Re-run {fnd.source} scan to verify resolution of finding {fnd.finding_id}.",
            potential_side_effects="Verify dependent modules continue functioning after change.",
            confidence_score=0.85,
        )

        try:
            task_prompt = (
                f"Generate a precise, actionable remediation recommendation and code patch for this {fnd.severity} finding. "
                "Explain the root cause, provide a clean patch or fix, affected files, verification steps, and potential side effects. "
                "Output valid JSON conforming to RemediationRecommendationRecord."
            )
            context = {
                "finding_id": fnd.finding_id,
                "title": fnd.title,
                "description": fnd.description,
                "severity": fnd.severity,
                "source": fnd.source,
                "location": fnd.location,
                "code_context": file_snippet,
            }
            rec, _ = intelligence_service.ask_structured(
                task_prompt=task_prompt,
                schema=RemediationRecommendationRecord,
                untrusted_context=context,
                run_id=run_id,
            )
            rec.recommendation_id = rec_id
            rec.target_finding_id = fnd.finding_id
            rec.target_finding_fingerprint = fnd.fingerprint
            recommendations.append(rec)
        except Exception as exc:
            log.warning("Remediation LLM generation fell back to heuristic for finding %s: %s", fnd.finding_id, exc)
            recommendations.append(fallback)

    return recommendations
