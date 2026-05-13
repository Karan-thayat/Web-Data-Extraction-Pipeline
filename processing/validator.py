import ipaddress
import math
import re
from datetime import datetime
from urllib.parse import urlsplit

import phonenumbers
import pycountry
from email_validator import EmailNotValidError, validate_email

from .cleaner import DECIMALS, INTEGERS
from .normalizer import region_for

REQUIRED = {
    "products": ("product_name", "price", "product_url"),
    "businesses": ("business_name",),
    "quotes": ("quote", "author"),
    "countries": ("country",),
    "hockey": ("team", "year"),
    "films": ("title", "year"),
}


def valid_url(value):
    try:
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or re.search(r"[\s\\]", value)
            or parts.port == 0
        ):
            return False
        host = parts.hostname.encode("idna").decode()
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return bool(
                re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host)
            )
    except (ValueError, TypeError, UnicodeError):
        return False


def valid_phone(value, region):
    if not re.fullmatch(r"[+\d\s().-]+", str(value)):
        return False
    try:
        number = phonenumbers.parse(value, region)
        if region:
            return phonenumbers.is_valid_number_for_region(number, region)
        return phonenumbers.is_valid_number(number)
    except phonenumbers.NumberParseException:
        return False


def validate(row, source):
    mandatory = (*REQUIRED[source.dataset], "source_url", "scraped_at")
    missing = [key for key in mandatory if row.get(key) is None or not str(row[key]).strip()]
    errors = []
    for field in ("product_url", "source_url", "image_url", "website"):
        if row.get(field) and not valid_url(row[field]):
            errors.append("invalid " + field)
    if row.get("scraped_at"):
        try:
            if datetime.fromisoformat(row["scraped_at"]).tzinfo is None:
                errors.append("timestamp needs a timezone")
        except (TypeError, ValueError):
            errors.append("invalid timestamp")
    if row.get("email"):
        try:
            validate_email(row["email"], check_deliverability=False)
        except EmailNotValidError:
            errors.append("invalid email")
    if row.get("phone") and not valid_phone(row["phone"], region_for(row.get("country"), source.region)):
        errors.append("invalid phone")
    if row.get("currency") and not pycountry.currencies.get(alpha_3=row["currency"]):
        errors.append("invalid currency")
    for key in ["price", "rating", *DECIMALS, *INTEGERS]:
        value = row.get(key)
        if value is None:
            continue
        ceiling = {"win_pct": 1, "rating": source.rating_max}.get(key, math.inf)
        floor = {"goal_diff": -math.inf, "rating": source.rating_min}.get(key, 0)
        if (
            type(value) not in (float, int)
            or not math.isfinite(value)
            or (key in INTEGERS and type(value) is not int)
            or value < floor
            or value > ceiling
        ):
            errors.append("invalid " + key)
    if missing:
        errors.insert(0, "missing " + ", ".join(missing))
    status = "incomplete" if missing else "invalid" if errors else "valid"
    return status, " | ".join(errors) or None
