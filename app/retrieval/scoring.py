"""RAGFlow-inspired query coverage + cosine; explicit field weighting.

No corpus/batch min-max normalization. The deterministic tokenizer is a local
baseline, not a claim to reproduce RAGFlow's dictionary-based tokenizer.
"""

import math
import re
import unicodedata

from app.retrieval.schemas import ExperimentRequest

TOKENIZER_VERSION = "cjk-char-alnum-v1"
SCORING_VERSION = "field-coverage-doc-section-v2"
DOCUMENT_TITLE_SHARE = 0.2
SECTION_TITLE_SHARE = 0.8
_TOKEN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*|[\u3400-\u9fff]", re.IGNORECASE)


def tokenize(text: str) -> list[str]:
    return list(dict.fromkeys(_TOKEN.findall(unicodedata.normalize("NFKC", text).lower())))


def token_scores(
    query_tokens, section_title, content, title_weight=2, content_weight=1, *, document_title=""
):
    """Score document and owning-section titles independently, then combine them."""
    query = set(query_tokens)
    document_tokens = tokenize(document_title)
    section_tokens = tokenize(section_title)
    content_tokens = tokenize(content)
    document_matches = sorted(query & set(document_tokens))
    section_matches = sorted(query & set(section_tokens))
    content_matches = sorted(query & set(content_tokens))
    document_score = len(document_matches) / len(query) if query else 0.0
    section_score = len(section_matches) / len(query) if query else 0.0
    if document_tokens and section_tokens:
        title_score = DOCUMENT_TITLE_SHARE * document_score + SECTION_TITLE_SHARE * section_score
        title_source = "document_and_section"
    elif document_tokens:
        title_score, title_source = document_score, "document"
    elif section_tokens:
        title_score, title_source = section_score, "section"
    else:
        title_score, title_source = 0.0, "none"
    content_score = len(content_matches) / len(query) if query else 0.0
    return {
        "document_title_score": document_score,
        "section_title_score": section_score,
        "title_score": title_score,
        "title_score_source": title_source,
        "content_score": content_score,
        "token_score": (title_weight * title_score + content_weight * content_score)
        / (title_weight + content_weight),
        "document_title_tokens": document_tokens,
        "section_title_tokens": section_tokens,
        "title_tokens": list(dict.fromkeys([*document_tokens, *section_tokens])),
        "content_tokens": content_tokens,
        "document_title_matches": document_matches,
        "section_title_matches": section_matches,
        "title_matches": sorted(set(document_matches) | set(section_matches)),
        "content_matches": content_matches,
    }


def cosine(query, candidate) -> float:
    if not query or len(query) != len(candidate):
        raise ValueError("向量缺失或维度不兼容")
    if any(
        isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)
        for x in [*query, *candidate]
    ):
        raise ValueError("向量包含无效数值")
    qnorm, cnorm = math.hypot(*query), math.hypot(*candidate)
    if not qnorm or not cnorm or not math.isfinite(qnorm + cnorm):
        raise ValueError("向量范数无效")
    value = math.fsum((q / qnorm) * (c / cnorm) for q, c in zip(query, candidate, strict=True))
    return max(-1.0, min(1.0, value))


def finish_scores(candidates, scores, request: ExperimentRequest, mode):
    if len(candidates) != len(scores):
        raise ValueError("候选与评分数量不一致")
    rows = []
    for candidate, score in zip(candidates, scores, strict=True):
        if not math.isfinite(score):
            raise ValueError("模型评分不是有限数值")
        row = {k: v for k, v in candidate.items() if k != "embedding"}
        row.update(
            cosine_score=score if mode == "vector" else None,
            rerank_score=score if mode == "rerank" else None,
            keyword_contribution=(1 - request.model_weight) * row["token_score"],
            model_contribution=request.model_weight * score,
        )
        row["final_score"] = row["keyword_contribution"] + row["model_contribution"]
        rows.append(row)
    rows.sort(key=lambda row: (-row["final_score"], row["initial_rank"], row["chunk_id"]))
    selected = 0
    for row in rows:
        row["final_rank"] = None
        if row["final_score"] < request.threshold:
            row["disposition"] = "BELOW_THRESHOLD"
        elif selected < request.top_n:
            selected += 1
            row.update(disposition="FINAL_SELECTED", final_rank=selected)
        else:
            row["disposition"] = "OUTSIDE_TOP_N"
    return rows
