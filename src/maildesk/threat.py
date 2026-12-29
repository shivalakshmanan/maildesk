"""The rules. Code sorts every email into safe, bad or unclear, and only "unclear" may go to an AI.

A link or a tracking link is not evidence: ordinary newsletters have both. A first email from a stranger is no
evidence either, but no word list catches every trick, so it gets one AI look. After that the sender has been met."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from .domains import FREE_MAIL, host_of, imitates, is_bank_registry, is_ip, owned
from .mail import Mail

KNOWN_AFTER = timedelta(days=7)
YOUNG_DOMAIN = timedelta(days=30)

_RISKY_FILE = re.compile(
    r"\.(exe|scr|com|pif|msi|js|jse|vbs|vbe|wsf|hta|lnk|url|iso|img|vhd|cmd|bat|ps1|jar|apk|one|docm|xlsm|xlam|pptm|"
    r"s?html?|svg)$", re.I)
_YOURS = r"(your|the|my|votre|vos|le|la)\s+(\S+\s+){0,3}"
_SECRET = re.compile(
    rf"(verify|confirm|validate|update|unlock|restore|reactivate|re-?activate|secure|upgrade)\s+{_YOURS}"
    r"(account|password|identity|mailbox|card|payment|billing|wallet|details|profile|information|storage|pin)\b|"
    r"password\s+(\S+\s+){0,4}expir|(account|mailbox|card|wallet|access|profile)\s+(\S+\s+){0,4}"
    r"(suspended|locked|limited|restricted|deactivated|disabled|blocked|terminated|closed)|"
    r"(mailbox|storage|quota)\s+(\S+\s+){0,4}(full|exceeded|limit)|unusual (sign|login|activity)|"
    r"(share|send|enter|reply with)\s+(\S+\s+){0,3}(otp|pin|password|one[- ]time code)|"
    rf"(v[ée]rifi|confirm|valid|activ|r[ée]activ)(er|ez)\s+{_YOURS}"
    r"(compte|mot de passe|identit[ée]|carte|informations|coordonn[ée]es|acc[èe]s|portefeuille)|"
    r"mettre\s+[àa]\s+jour\s+(votre|vos)|compte\s+(\S+\s+){0,4}(suspendu|bloqu[ée]|limit[ée]|d[ée]sactiv[ée])|"
    r"code\s+(pin|otp|secret)", re.I)
_MONEY = re.compile(
    r"\b(wire transfer|gift ?cards?|western union|moneygram|bitcoin|btc|usdt|overdue invoice|outstanding (payment|invoice)|"
    r"(release|customs|delivery|clearance|handling|processing) (fee|charge)s?|unpaid (fee|toll|invoice)|refund (is )?"
    r"(pending|waiting|available)|tax refund|claim your|you('ve| have) (won|been selected)|lottery|inheritance|next of kin|"
    r"beneficiary|unclaimed (funds?|deposit)|compensation fund|remittance|proforma|purchase order attached|"
    r"virement (urgent|imm[ée]diat)|frais de (douane|livraison|d[ée]douanement|dossier)|facture (impay[ée]e|en attente)|"
    r"vous avez gagn[ée]|remboursement|h[ée]ritage)\b", re.I)
_BANK_CHANGE = re.compile(
    r"(new|changed?|updated?|different|revised)\s+(our\s+|the\s+)?(company\s+)?(bank(ing)?|account|payment|remittance)\s+"
    r"(details|account|information|instructions|coordinates)|"
    r"(bank(ing)?|account|payment|remittance)\s+(details|account|information|instructions)\s+(\S+\s+){0,3}"
    r"(changed|updated|revised)|"
    r"\b(pay|paid|transfer|remit|deposit|send|settle|wire)\b[^.]{0,60}\b(another|new|different|other|alternative"
    r"|following)\s+((bank|\w+)\s+)?account|account\s+instead\b|(old|usual|previous|current)\s+(bank\s+)?account\s+(\S+\s+){0,3}"
    r"(closed|frozen|audit|no longer|not working|blocked)|bank\s+is\s+(under|being|closed|frozen)|"
    r"(nouve(au|lles?)|autre|chang\w+|modif\w+)\s+(\S+\s+){0,3}(coordonn[ée]es bancaires|rib|iban|compte bancaire)", re.I)
_PAY = re.compile(r"\b(pay|paid|payments?|settle|remit|transfers?|deposit|balance|invoice|payer|r[ée]gler|r[èe]glement|virer|"
                  r"virements?|solde|factures?|paiements?)\b", re.I)
_WHERE = re.compile(r"\b(accounts?|bank|iban|swift|rib|compte|banque|hsbc|m-?pesa|wallet|mobile money)\b", re.I)
_SHOWS_ADDRESS = re.compile(r"(https?://)?[\w-]+(\.[\w-]+)*\.[a-z]{2,}(/\S*)?", re.I)

Result = Literal["safe", "bad", "unclear", "blocked"]


class Assessment(BaseModel):
    result: Result
    reasons: list[str] = []
    always_show: bool = False               # too costly to get wrong: shown even if the AI calls it safe
    stranger: bool = False                  # the only reason is that this sender is new


@dataclass
class Context:
    """What the desk remembers. Plain functions, so tests can pass their own."""
    brands: dict[str, list[str]] = field(default_factory=dict)
    first_seen: Callable[[str], date | None] = lambda address: None
    replied_to: Callable[[str], bool] = lambda address: False
    met: Callable[[Mail], bool] = lambda mail: False                   # verified, and already passed an AI look
    contact_named: Callable[[str], set[str]] = lambda name: set()      # addresses you write to under that name
    decision: Callable[[Mail], str | None] = lambda mail: None         # your own Safe or Block
    registered: Callable[[str], date | None] = lambda domain: None     # when a domain was first registered


def _claimed_brand(mail: Mail, brands: dict[str, list[str]]) -> str | None:
    """A brand opens the sender name, but the address is not the brand's."""
    sender = owned(mail.sender_domain)
    if is_bank_registry(sender):
        return None
    for brand, domains in brands.items():
        if re.match(rf"\W*{re.escape(brand)}\b", mail.from_name, re.I) and sender not in {owned(d) for d in domains} \
                and sender.split(".")[0] != brand.lower().replace(" ", ""):      # amazon.fr is still Amazon
            return brand
    return None


def _link_signs(mail: Mail, brands: dict[str, list[str]]) -> list[str]:
    owner = {owned(d): brand for brand, domains in brands.items() for d in domains}
    sender, signs = owned(mail.sender_domain), []
    for link in mail.links:
        target = host_of(link.href)
        if not target:
            continue
        real = owned(target)
        if is_ip(target):
            signs.append("has a link to a bare number address instead of a website name")
        elif any(p.startswith("xn--") for p in target.split(".")) and (real != sender or not mail.verified):
            signs.append("has a link that uses look-alike letters")
        elif (copy := imitates(target, brands)) and not (mail.verified and real == sender):
            signs.append(f"has a link to {real}, which imitates {copy}")
        shown = link.text.strip()
        if _SHOWS_ADDRESS.fullmatch(shown):
            claimed = owned(host_of(shown))
            same_owner = owner.get(claimed) == owner.get(real)          # amazon.com and amazon.in
            own_link = mail.verified and real == sender                 # a verified sender's own click counter
            if claimed in owner and claimed != sender and not same_owner and not own_link:
                signs.append(f"a link shows {claimed} but goes to {real}")
    return list(dict.fromkeys(signs))


def assess(mail: Mail, context: Context) -> Assessment:
    decision = context.decision(mail)
    if decision == "block":
        return Assessment(result="blocked", reasons=["you blocked this sender"])

    text = f"{mail.subject}\n{mail.text}"
    today = mail.received_at.date()
    first = context.first_seen(mail.from_addr)
    known = context.replied_to(mail.from_addr) or bool(first and first <= today - KNOWN_AFTER)
    copy = imitates(mail.sender_domain, context.brands)
    brand = _claimed_brand(mail, context.brands)
    asks = bool(_SECRET.search(text) or _MONEY.search(text))

    if copy and (not mail.verified or asks):
        return Assessment(result="bad", reasons=[f"the sender's address imitates {copy}"])
    if brand and (mail.dmarc == "fail" or (asks and not known)):
        why = "fails the identity check" if mail.dmarc == "fail" else "asks for account details or money"
        return Assessment(result="bad", reasons=[f"calls itself {brand} but is not sent from a {brand} address", why])

    signs = _link_signs(mail, context.brands)
    if copy:
        signs.append(f"the sender's address resembles {copy}")
    if brand and not known:
        signs.append(f"calls itself {brand} but is not sent from a {brand} address")
    if mail.dmarc == "fail":
        signs.append("fails the identity check, so the sender may be forged")
    if risky := next((a for a in mail.attachments if _RISKY_FILE.search(a)), None):
        signs.append(f"has a risky attachment type (.{risky.rsplit('.', 1)[-1].lower()})")
    if not known and " " in mail.from_name and (others := context.contact_named(mail.from_name)) \
            and mail.from_addr not in others:
        signs.append(f"uses the name of someone you write to ({mail.from_name}) from a different address")
    reply = mail.reply_to.rsplit("@", 1)[-1] if "@" in mail.reply_to else ""
    if asks and reply in FREE_MAIL and owned(reply) != owned(mail.sender_domain):
        signs.append("asks for something and sends your reply to a free mailbox")

    if _BANK_CHANGE.search(text) and not (mail.verified and mail.bulk):
        return Assessment(result="unclear", reasons=["mentions changed bank details: confirm by phone", *signs], always_show=True)
    if signs:
        return Assessment(result="unclear", reasons=signs)
    if context.replied_to(mail.from_addr) and not mail.bulk and _PAY.search(text) and _WHERE.search(text):
        # A hacked partner passes every technical check. No word list is enough here, so the AI reads it.
        return Assessment(result="unclear", reasons=["someone you know writes about where to pay"])
    if (known and (mail.verified or mail.forwarded or not asks)) or (decision == "safe" and mail.verified):
        return Assessment(result="safe")

    # From here on: a stranger with nothing technically wrong.
    if asks:
        return Assessment(result="unclear", reasons=["new sender asking about an account, a password or money"])
    registered = context.registered(owned(mail.sender_domain))
    if registered and registered > today - YOUNG_DOMAIN:
        return Assessment(result="unclear", reasons=[f"new sender whose website name was registered on {registered}"])
    if context.met(mail):
        return Assessment(result="safe")
    return Assessment(result="unclear", reasons=["first email from this sender"], stranger=True)
