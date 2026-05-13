import html
import math
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import phonenumbers
import pycountry
from bs4 import BeautifulSoup
from ftfy import fix_text

NULLS = {"", "not available", "n/a", "null", "none", "nan", "—"}
RATINGS = {word: n for n, word in enumerate(("zero", "one", "two", "three", "four", "five"))}
CURRENCIES = {"₹": "INR", "$": "USD", "£": "GBP", "€": "EUR"}


def clean_text(value):
    if isinstance(value, list):
        return [v for v in map(clean_text, value) if v is not None]
    if not isinstance(value, str):
        return value
    value = html.unescape(fix_text(value, uncurl_quotes=False))
    if re.search(r"</?[a-zA-Z][^>]*>", value):
        value = BeautifulSoup(value, "html.parser").get_text(" ")
    value = " ".join(value.split())
    return None if value.casefold() in NULLS else value


def number(value, integer=False):
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", value):
        value = value.replace(",", "")
    try:
        result = float(value)
        if math.isfinite(result):
            if not integer:
                return result
            if result.is_integer() and -(2**63) <= result < 2**63:
                return int(result)
    except (ValueError, TypeError, OverflowError):
        pass
    return str(value)  # Preserve malformed values so validation can distinguish them from null.


def price(value, currency=None):
    if value is None:
        return None, currency
    text = str(value).strip()
    match = re.fullmatch(r"([+-]?)\s*(₹|\$|£|€|[A-Za-z]{3})?\s*([+-]?[0-9,.]+)\s*([A-Za-z]{3})?", text)
    if not match:
        return text, currency
    sign, prefix, amount, suffix = match.groups()
    symbol = CURRENCIES.get(prefix, prefix)
    codes = {v.upper() for v in (currency, symbol, suffix) if v}
    if len(codes) > 1:
        return text, currency
    return number(sign + amount), next(iter(codes), None)


def timestamp(value):
    if not isinstance(value, str):
        return value
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is not None:
            return date.astimezone(timezone.utc).isoformat(timespec="milliseconds")
    except (ValueError, OverflowError):
        pass
    return value


def url_text(value):
    if not isinstance(value, str):
        return value
    value = value.strip()
    return None if value.casefold() in NULLS else value


def normalize_url(value):
    if not value:
        return None
    try:
        url = urlsplit(value)
        netloc = url.netloc.lower()
        if (url.scheme, url.port) in (("https", 443), ("http", 80)):
            netloc = netloc.rsplit(":", 1)[0]
        return urlunsplit((url.scheme, netloc, url.path or "/", url.query, ""))
    except ValueError:
        return value


def region_for(country, default=None):
    if not country:
        return default
    try:
        return pycountry.countries.lookup(country).alpha_2
    except LookupError:
        return default


def phone(value, region):
    if not value:
        return None
    try:
        if re.fullmatch(r"[+\d\s().-]+", str(value)):
            parsed = phonenumbers.parse(str(value), region)
            if phonenumbers.is_valid_number(parsed):
                return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    return str(value)
