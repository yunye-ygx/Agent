"""Real customer retrieval strategies and conservative, section-aware code grading."""

from __future__ import annotations

import re
from time import perf_counter

from .contracts import PrincipalSpec, StrategySpec, normalize_text


def owning_section(hit: dict) -> str | None:
    owner = hit.get("owning_section_id")
    if owner:
        return owner
    # Only defining headings in section metadata; never scan arbitrary body references.
    last = str(hit.get("section") or "").split(" / ")[-1].strip().lstrip("# ")
    match = re.fullmatch(r"([A-Z][A-Z0-9-]*-S\d+(?:-\d+)*)\s+\S.*", last)
    if match:
        return match[1]
    # A whole body defining heading is acceptable; inline mentions are not.
    first = str(hit.get("content") or "").splitlines()[:1]
    match = (
        re.fullmatch(r"#{1,6}\s+([A-Z][A-Z0-9-]*-S\d+(?:-\d+)*)\s+\S.*", first[0])
        if first
        else None
    )
    return match[1] if match else None


def select_diverse(hits: list[dict], final_k: int) -> list[dict]:
    if not 0 <= final_k <= 5:
        raise ValueError("final context must be 0..5")
    selected, seen, used = [], set(), set()
    for number, hit in enumerate(hits):
        section = owning_section(hit)
        key = (hit.get("document_id"), section) if section else ("chunk", hit["chunk_id"])
        if key not in seen and len(selected) < final_k:
            selected.append(hit)
            used.add(number)
            seen.add(key)
    for number, hit in enumerate(hits):
        if len(selected) >= final_k:
            break
        if number not in used:
            selected.append(hit)
    return selected


def grade_retrieval(case, hits: list[dict], snapshot: dict) -> dict:
    documents = {d["document_id"]: d for d in snapshot["documents"]}
    index = {e["section_id"]: e for e in snapshot.get("evidence_index", [])}
    matched, uncertain, ranks, access = set(), [], [], False
    for rank, hit in enumerate(hits, 1):
        document = documents.get(hit.get("document_id"))
        if (
            not document
            or not document.get("customer_searchable")
            or document.get("visibility") == "internal"
        ):
            access = True
            continue
        if hit.get("document_version") != document.get("version_no"):
            access = True
            continue
        if rank > 5:
            continue
        owner = owning_section(hit)
        for number, group in enumerate(case.required_evidence_groups):
            if not owner:
                uncertain.append({"chunk_id": hit.get("chunk_id"), "reason": "unknown_section"})
                continue
            if owner not in group:
                continue
            reference = index.get(owner)
            if not reference or reference["document_id"] != document.get("business_document_id"):
                uncertain.append({"chunk_id": hit.get("chunk_id"), "reason": "unknown_source"})
                continue
            # An exact short authority excerpt is a conservative automatic proof. Failure
            # to match is uncertainty, not a claim that differently split evidence is wrong.
            if normalize_text(reference["excerpt"]) not in normalize_text(hit.get("content") or ""):
                uncertain.append(
                    {"chunk_id": hit.get("chunk_id"), "reason": "body_requires_review"}
                )
                continue
            matched.add(number)
            ranks.append(rank)
    applicable = bool(case.required_evidence_groups)
    unknown = bool(uncertain) and applicable
    scoreable = applicable and not unknown
    all_evidence = int(len(matched) == len(case.required_evidence_groups)) if scoreable else None
    status = (
        "fail"
        if access
        else "grading_error"
        if unknown
        else ("pass" if all_evidence == 1 else "fail" if applicable else "not_applicable")
    )
    return {
        "hit_at_5": int(bool(matched)) if scoreable else None,
        "evidence_group_recall_at_5": len(matched) / len(case.required_evidence_groups)
        if scoreable
        else None,
        "all_evidence_at_5": all_evidence,
        "reciprocal_rank": 1 / min(ranks) if scoreable and ranks else 0.0 if scoreable else None,
        "matched_groups": sorted(matched),
        "missing_groups": [
            i for i in range(len(case.required_evidence_groups)) if i not in matched
        ],
        "access_violation": access,
        "needs_evidence_review": unknown,
        "review_reasons": uncertain,
        "overall_status": status,
        "coverage_scope": "normal_answer" if case.expected_behavior == "answer" else "boundary",
        "coverage_applicable": bool(case.required_evidence_groups),
    }


async def resolve_principal(spec: PrincipalSpec):
    from app.tool_runtime import ExecutionContext
    from app.tools.base import load_principal, read_session

    async with read_session() as session:
        principal = await load_principal(session, ExecutionContext(user_id=spec.user_id))
    if principal.role != "customer":
        raise ValueError("customer experiment requires active customer database identity")
    return principal


async def customer_backend(query, principal_spec, candidate_k):
    from app.business.knowledge import search_support_knowledge
    from app.tool_runtime import ExecutionContext
    from app.tools.base import load_principal, read_session

    async with read_session() as session:
        principal = await load_principal(session, ExecutionContext(user_id=principal_spec.user_id))
        if principal.role != "customer":
            raise ValueError("database identity is not customer")
        # Existing service applies open/published allowlist BEFORE vector recall.
        return await search_support_knowledge(session, principal, query=query, top_k=candidate_k)


async def retrieve_customer(
    query,
    principal_spec,
    strategy,
    snapshot,
    *,
    requested_top_k=5,
    diagnostic_k=None,
    backend=None,
    claim_embedding=None,
):
    PrincipalSpec.model_validate(principal_spec.model_dump())
    StrategySpec.model_validate(strategy.model_dump())
    if not 1 <= requested_top_k <= 10 or diagnostic_k not in (None, 10, 20):
        raise ValueError("invalid retrieval budget")
    candidate_k = diagnostic_k or strategy.candidate_k
    if claim_embedding is not None:
        claim_embedding()  # Reserve before entering the real embedding-capable service.
    started = perf_counter()
    data = await (backend or customer_backend)(query, principal_spec, candidate_k)
    retrieval_ms = (perf_counter() - started) * 1000
    candidates = [dict(h, candidate_rank=i) for i, h in enumerate(data["results"], 1)]
    documents = {d["document_id"]: d for d in snapshot.get("documents", [])}
    access_violation = any(
        h.get("document_id") not in documents
        or not documents[h["document_id"]].get("customer_searchable")
        or documents[h["document_id"]].get("visibility") == "internal"
        or h.get("document_version") != documents[h["document_id"]].get("version_no")
        for h in candidates
    )
    selected_at = perf_counter()
    final_k = min(requested_top_k, 5)
    chosen = (
        select_diverse(candidates, final_k)
        if strategy.strategy_id == "diverse_10"
        else candidates[:final_k]
    )
    results = [dict(h, final_rank=i) for i, h in enumerate(chosen, 1)]
    return {
        "query": query,
        "results": results,
        "candidates": candidates,
        "access_violation": access_violation,
        "eligible_documents": data.get("eligible_documents"),
        "excluded_documents": data.get("excluded_documents"),
        "budget": {
            "requested_top_k": requested_top_k,
            "candidate_k": candidate_k,
            "visible_candidates": len(candidates),
            "final_k": final_k,
            "es_raw_pool": None,
        },
        "timing": {
            "customer_retrieval_ms": retrieval_ms,
            "selection_ms": (perf_counter() - selected_at) * 1000,
            "embedding_ms": None,
            "es_ms": None,
        },
        "embedding_usage": None,
        "unobserved": [
            "service does not expose embedding token usage or separate embedding/ES timings",
            "service internal HTTP retries are not observable; embedding reservations are service entries, not provider request counts",
        ],
    }
