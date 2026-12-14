import re
from typing import Any

from sqlalchemy.orm import Session

from app.repositories import assistant as assistant_repo

_WORD_RE = re.compile(r"[a-z0-9]{3,}|[\u4e00-\u9fff]+")


def _tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for chunk in _WORD_RE.findall((text or "").lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", chunk):
            if len(chunk) == 1:
                tokens.add(chunk)
            else:
                tokens.update(chunk[i : i + 2] for i in range(len(chunk) - 1))
        else:
            tokens.add(chunk)
    return tokens


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def related_commitments(
    db: Session,
    tenant_id: str,
    text: str,
    threshold: float = 0.2,
    limit: int = 5,
    exclude_id: str | None = None,
) -> list[dict[str, Any]]:
    commitments = assistant_repo.list_commitments(db, tenant_id, "open", 200)
    scored = []
    for commitment in commitments:
        if exclude_id and commitment.id == exclude_id:
            continue
        score = similarity(text, commitment.what)
        if score >= threshold:
            scored.append((score, commitment))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {"id": commitment.id, "what": commitment.what, "score": round(score, 3)}
        for score, commitment in scored[:limit]
    ]
