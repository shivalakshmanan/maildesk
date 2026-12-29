"""Sign-in with a passkey: the phone's fingerprint or face check. There is no password to steal or guess.

A new device needs a one-time code. The first comes from the server's command line, the rest are the recovery codes
shown once at first setup. Codes and sessions are stored only as hashes."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .store import Store, now, stamp

SESSION = timedelta(days=180)
SETUP_CODE = timedelta(minutes=15)
CHALLENGE = timedelta(minutes=5)
MAX_ATTEMPTS = 10                           # wrong codes per hour, from everyone together
_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"


class Refused(Exception):
    """Shown to the visitor as is."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()          # inputs are long and random, so no slow hash is needed


def _code() -> str:
    return "-".join("".join(secrets.choice(_ALPHABET) for _ in range(4)) for _ in range(4))


def new_setup_code(store: Store) -> str:
    code = _code()
    store.run("DELETE FROM codes WHERE kind='setup'")
    store.run("INSERT INTO codes VALUES(?,'setup',?)", _hash(code), stamp(now() + SETUP_CODE))
    return code


def new_recovery_codes(store: Store, count: int = 6) -> list[str]:
    codes = [_code() for _ in range(count)]
    store.run("DELETE FROM codes WHERE kind='recovery'")
    for code in codes:
        store.run("INSERT INTO codes VALUES(?,'recovery',?)", _hash(code), "9999")
    return codes


def _use_code(store: Store, typed: str) -> None:
    if store.one("SELECT count(*) FROM attempts WHERE at>?", stamp(now() - timedelta(hours=1)))[0] >= MAX_ATTEMPTS:
        raise Refused("Too many wrong codes. Try again in an hour.")
    letters = "".join(c for c in typed.upper() if c in _ALPHABET)
    code = "-".join(letters[i:i + 4] for i in range(0, len(letters), 4))
    if not store.run("DELETE FROM codes WHERE hash=? AND expires_at>?", _hash(code), stamp()):   # works once
        store.run("INSERT INTO attempts VALUES(?)", stamp())
        raise Refused("That code is wrong, used or expired.")


class Passkeys:
    def __init__(self, store: Store, site_url: str):
        parts = urlsplit(site_url)
        self.store, self.origin, self.host = store, f"{parts.scheme}://{parts.netloc}", parts.hostname or ""

    def _challenge(self, purpose: str, challenge: bytes) -> str:
        if self.store.one("SELECT count(*) FROM challenges WHERE expires_at>?", stamp())[0] > 200:
            raise Refused("Too many sign-ins at once. Try again in a few minutes.")
        ticket = secrets.token_urlsafe(32)
        self.store.run("INSERT INTO challenges VALUES(?,?,?,?)", _hash(ticket), challenge, purpose, stamp(now() + CHALLENGE))
        return ticket

    def _redeem(self, ticket: str, purpose: str) -> bytes:
        row = self.store.one("DELETE FROM challenges WHERE hash=? AND purpose=? AND expires_at>? RETURNING challenge",
                             _hash(ticket), purpose, stamp())
        if row is None:
            raise Refused("That took too long. Please start again.")
        return row[0]

    def begin_setup(self, code: str) -> tuple[dict, str]:
        """A valid code opens one five-minute chance to add this device."""
        _use_code(self.store, code)
        options = generate_registration_options(
            rp_id=self.host, rp_name="Maildesk", user_name="owner", user_id=b"owner",
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=r[0]) for r in self.store.all("SELECT id FROM passkeys")])
        return json.loads(options_to_json(options)), self._challenge("setup", options.challenge)

    def finish_setup(self, ticket: str, credential: dict) -> list[str]:
        """Returns recovery codes when this is the first device, or when few are left."""
        challenge = self._redeem(ticket, "setup")
        try:
            done = verify_registration_response(credential=credential, expected_challenge=challenge, expected_rp_id=self.host,
                                                expected_origin=self.origin, require_user_verification=True)
        except Exception as e:
            raise Refused("This device could not be added.") from e
        self.store.run("INSERT INTO passkeys VALUES(?,?,?,?)", done.credential_id, done.credential_public_key,
                       done.sign_count, stamp())
        left = self.store.one("SELECT count(*) FROM codes WHERE kind='recovery'")[0]
        return new_recovery_codes(self.store) if left < 2 else []

    def begin_signin(self) -> tuple[dict, str]:
        options = generate_authentication_options(rp_id=self.host, user_verification=UserVerificationRequirement.REQUIRED)
        return json.loads(options_to_json(options)), self._challenge("signin", options.challenge)

    def finish_signin(self, ticket: str, credential: dict) -> None:
        challenge = self._redeem(ticket, "signin")
        try:
            key = self.store.one("SELECT * FROM passkeys WHERE id=?", base64url_to_bytes(str(credential.get("id", ""))))
            done = verify_authentication_response(
                credential=credential, expected_challenge=challenge, expected_rp_id=self.host, expected_origin=self.origin,
                credential_public_key=key["public_key"], credential_current_sign_count=key["sign_count"],
                require_user_verification=True)
        except Exception as e:
            raise Refused("This device is not known here.") from e
        self.store.run("UPDATE passkeys SET sign_count=? WHERE id=?", done.new_sign_count, key["id"])


def open_session(store: Store) -> str:
    token = secrets.token_urlsafe(32)
    store.run("INSERT INTO sessions VALUES(?,?)", _hash(token), stamp(now() + SESSION))
    return token


def signed_in(store: Store, token: str | None) -> bool:
    return bool(token) and store.one("SELECT 1 FROM sessions WHERE hash=? AND expires_at>?", _hash(token), stamp()) is not None


def close_session(store: Store, token: str | None) -> None:
    store.run("DELETE FROM sessions WHERE hash=?", _hash(token or ""))
