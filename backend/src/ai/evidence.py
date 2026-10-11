"""Workspace evidence helpers used by AI features.

Evidence is assembled by trusted backend code from persisted records. Model output must never
create or modify these references.
"""
import json
import re


def entry(source_type, source_id, source_name, *, excerpt=None, fields=None):
    item = {
        "sourceType": str(source_type)[:40],
        "sourceId": str(source_id)[:100],
        "sourceName": str(source_name)[:160],
    }
    if excerpt:
        item["excerpt"] = str(excerpt)[:1200]
    if fields:
        item["fields"] = {str(k)[:60]: (v if isinstance(v, (int, float, bool)) or v is None else str(v)[:300])
                          for k, v in list(fields.items())[:20]}
    return item


def clean(items):
    """Validate and deduplicate evidence before persistence or returning it to a client."""
    found, out = set(), []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        typ, sid, name = item.get("sourceType"), item.get("sourceId"), item.get("sourceName")
        if not all(isinstance(v, str) and v.strip() for v in (typ, sid, name)):
            continue
        key = (typ, sid)
        if key in found:
            continue
        found.add(key)
        out.append(entry(typ, sid, name, excerpt=item.get("excerpt"), fields=item.get("fields")))
    return out


def encode(items):
    return json.dumps(clean(items), ensure_ascii=False)


def decode(value):
    try:
        return clean(json.loads(value or "[]"))
    except (TypeError, ValueError):
        return []


_STOP = {"about", "after", "again", "also", "among", "and", "are", "because", "been", "before", "being", "between",
         "could", "does", "from", "have", "into", "just", "more", "most", "other", "should", "that", "their", "them",
         "there", "these", "they", "this", "those", "through", "under", "using", "what", "when", "where", "which",
         "while", "with", "would", "your", "you", "ours", "company", "workspace", "nexus"}


def knowledge_evidence(db, query, limit=3):
    """Return exact, relevant sentence excerpts from approved knowledge sources.

    A zero-overlap query deliberately returns no evidence; callers must abstain in that case.
    """
    terms = {w for w in re.findall(r"[a-z0-9]{3,}", str(query or "").lower()) if w not in _STOP}
    if not terms:
        return []
    required_hits = 1 if len(terms) == 1 else max(2, (len(terms) + 1) // 2)
    candidates = []
    for row in db.execute("SELECT id, name, content FROM knowledge_sources WHERE content != '' AND lower(status) LIKE 'approved%' ORDER BY id"):
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", row["content"]) if s.strip()]
        selected = []
        score = 0
        for sentence in sentences:
            words = set(re.findall(r"[a-z0-9]{3,}", sentence.lower()))
            overlap = terms & words
            if len(overlap) >= required_hits:
                selected.append(sentence)
                score += len(overlap)
        if score and len(terms & set(re.findall(r"[a-z0-9]{3,}", (row["name"] + " " + row["content"]).lower()))) >= required_hits:
            excerpt = " ".join(selected[:4])[:1200]
            candidates.append((score, row["id"], row["name"], excerpt))
    candidates.sort(key=lambda x: (-x[0], x[1]))
    return [entry("knowledge_base", sid, name, excerpt=excerpt)
            for _, sid, name, excerpt in candidates[:max(1, min(int(limit), 5))]]


def display_fields(source_type, source_id, source_name, fields):
    return entry(source_type, source_id, source_name, fields=fields)
