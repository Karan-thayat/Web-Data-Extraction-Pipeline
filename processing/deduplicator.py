"""Deterministic identity keys and run-local duplicate decisions."""

import hashlib
import json
import re

from rapidfuzz import fuzz, process

from .cleaner import COLUMNS
from .validator import validate


def folded(value):
    return value.casefold() if isinstance(value, str) else value


def business_name(value):
    words = re.findall(r"\w+", value.casefold())
    return " ".join({"pvt": "private", "ltd": "limited"}.get(w, w) for w in words)


def content(row):
    return {k: v for k, v in row.items() if k not in ("source", "source_url", "scraped_at")}


def identity(dataset, row):
    if dataset == "products":
        return row["product_url"]
    if dataset == "businesses":
        if row.get("address"):
            return [folded(row.get(k)) for k in ("business_name", "address", "city", "country")]
        if row.get("native_id"):
            return [row["source"], row["native_id"]]
        return content(row)
    keys = {
        "quotes": ("quote", "author"),
        "countries": ("country",),
        "hockey": ("team", "year"),
        "films": ("title", "year"),
    }
    return [row[k] for k in keys[dataset]]


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


def classify(records, sources, threshold=90):
    seen, exact, names = set(), {}, {}
    for position, row in enumerate(records, 1):
        source = sources[row["source"]]
        dataset = source.dataset
        status, reason = validate(row, source)
        record = {key: row.get(key) for key in COLUMNS[dataset]}
        match_id = score = None
        if status == "valid":
            fingerprint = digest([dataset, content(row)])
            key = digest([dataset, identity(dataset, row)])
            record[COLUMNS[dataset][0]] = key
            if fingerprint in exact:
                status, reason, match_id = "duplicate", "exact match", exact[fingerprint]
            elif key in seen:
                status, reason, match_id = "duplicate", "identity key match", key
            elif dataset == "businesses":
                name = business_name(row["business_name"])
                hit = process.extractOne(name, names, scorer=fuzz.ratio, score_cutoff=threshold)
                if hit:
                    _, score, match_id = hit
                    status, reason = "review", "similar business name"
                else:
                    names[key] = name
            seen.add(key)
            exact[fingerprint] = key
        yield {
            "position": position,
            "dataset": dataset,
            "status": status,
            "reason": reason,
            "match_id": match_id,
            "similarity": score,
            "record": record,
        }
