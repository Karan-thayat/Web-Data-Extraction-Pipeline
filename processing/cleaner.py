from collections import defaultdict

import pandas as pd

from . import normalizer as norm

FIELDS = {
    "products": "product_id product_name category price currency rating availability description product_url image_url",
    "businesses": "business_id business_name category website email phone address city country",
    "quotes": "quote_id quote author tags",
    "countries": "country_id country capital population area_km2",
    "hockey": "team_id team year wins losses ot_losses win_pct goals_for goals_against goal_diff",
    "films": "film_id title year nominations awards best_picture",
}
COLUMNS = {
    key: fields.split() + ["source", "source_url", "scraped_at"] for key, fields in FIELDS.items()
}
INTEGERS = (
    "year population wins losses ot_losses goals_for goals_against goal_diff nominations awards".split()
)
DECIMALS = ["area_km2", "win_pct"]


def clean_row(row, source):
    row["scraped_at"] = norm.timestamp(row.get("scraped_at"))
    # Preserve the exact acquisition URL including the selected AJAX year.
    for key in ("product_url", "image_url", "website"):
        if key in row:
            row[key] = norm.normalize_url(row[key])
    if row.get("category"):
        row["category"] = row["category"].title()
    if source.dataset == "products":
        row["price"], row["currency"] = norm.price(row.get("price"), row.get("currency"))
        rating = row.get("rating")
        row["rating"] = norm.number(norm.RATINGS.get(str(rating).lower(), rating))
        if row.get("availability"):
            row["availability"] = row["availability"].title()
    if source.dataset == "businesses":
        if row.get("email"):
            row["email"] = row["email"].lower()
        row["phone"] = norm.phone(row.get("phone"), norm.region_for(row.get("country"), source.region))
    for key in INTEGERS + DECIMALS:
        if key in row:
            row[key] = norm.number(row[key], integer=key in INTEGERS)
    return row


def clean_records(records, sources):
    # Group heterogeneous rows before applying Pandas operations. Preserve extraction order.
    groups = defaultdict(list)
    for position, record in enumerate(records):
        groups[record["source"]].append((position, record))
    result = [None] * sum(map(len, groups.values()))
    for name, group in groups.items():
        frame = pd.DataFrame([row for _, row in group], dtype=object)
        frame = frame.where(frame.notna(), None)
        # Unescaping HTML entities can alter query parameters in provenance URLs.
        for key in frame:
            cleaner = (
                norm.url_text
                if key in ("source_url", "product_url", "website", "image_url")
                else norm.clean_text
            )
            frame[key] = frame[key].map(cleaner)
        frame = frame.astype(object).where(frame.notna(), None)
        for (position, _), row in zip(group, frame.to_dict("records"), strict=True):
            result[position] = clean_row(row, sources[name])
    return result
