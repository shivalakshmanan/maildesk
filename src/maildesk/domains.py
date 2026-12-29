"""Domain names: who owns this one, and does it imitate a brand?"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import tldextract

# The bundled public suffix list, never fetched. The extras are registries it does not know, where
# strangers share the ending: trusting "bank.in" would trust every bank in India.
_extract = tldextract.TLDExtract(cache_dir=None, 
    suffix_list_urls=(), include_psl_private_domains=True,
    extra_suffixes=["bank.in", "fin.in", "co.cd", "com.cd", "net.cd", "org.cd", "gouv.cd"])

FREE_MAIL = {
    "aol.com", "duck.com", "gmail.com", "gmx.com", "gmx.net", "googlemail.com", "hotmail.com", "hotmail.fr",
    "icloud.com", "laposte.net", "live.com", "live.fr", "mail.com", "mail.ru", "me.com", "msn.com", "orange.fr",
    "outlook.com", "outlook.fr", "proton.me", "protonmail.com", "rediffmail.com", "yahoo.co.in", "yahoo.co.uk",
    "yahoo.com", "yahoo.fr", "yahoo.in", "yandex.com", "ymail.com", "zoho.com",
}
_LOOKS_LIKE = str.maketrans({"0": "o", "1": "l", "3": "e", "5": "s", "|": "l"})


def host_of(url_or_address: str) -> str:
    text = url_or_address.strip()
    if "@" in text and "://" not in text:
        return text.rsplit("@", 1)[-1].lower()
    try:
        host = urlsplit(text if "://" in text else f"http://{text}").hostname or ""
    except ValueError:
        return ""
    return host.lower().removeprefix("www.")


def owned(domain: str) -> str:
    """The part someone registered: mail.paypal.co.uk -> paypal.co.uk."""
    return _extract(domain).top_domain_under_public_suffix or ".".join(domain.lower().split(".")[-2:])


def _plain(label: str) -> str:
    return label.translate(_LOOKS_LIKE).replace("rn", "m").replace("vv", "w")


def _one_edit_apart(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    swapped = a[:i] + a[i + 1:i + 2] + a[i:i + 1] + a[i + 2:]
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:] or swapped == b


def imitates(domain: str, brands: dict[str, list[str]]) -> str | None:
    """The real domain this one copies (paypa1.com, secure-paypal.net), or None."""
    mine = owned(domain)
    real = {owned(d) for domains in brands.values() for d in domains}
    if not mine or mine in real:
        return None
    label = mine.split(".")[0]
    parts = [p for p in label.split("-") if p]
    for target in sorted(real):
        name = target.split(".")[0]
        if len(name) < 5:                       # short names collide with ordinary words
            continue
        for part in parts:
            if part == name:
                if label != name:               # secure-paypal.net
                    return target
            elif _plain(part) == name or (len(name) >= 6 and _one_edit_apart(part, name)):
                return target                   # paypa1.com, rnicrosoft.com, gogle.com
    return None


def is_bank_registry(domain: str) -> bool:
    """India's bank.in and fin.in are given only to licensed institutions."""
    return domain.endswith((".bank.in", ".fin.in"))


def is_ip(host: str) -> bool:
    return bool(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host)) or ":" in host
