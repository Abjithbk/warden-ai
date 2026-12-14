"""
Symmetric encryption for secrets we must store in Postgres (Slack bot token,
signing secret). Uses Fernet (AES-128-CBC + HMAC, authenticated) from the
`cryptography` package.

The key comes from SLACK_CONFIG_ENCRYPTION_KEY (config.py), generated once
with Fernet.generate_key() and kept OUT of the repo (.env only, gitignored).
"""

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from backend.config import get_settings
from backend.core.errors import WardenError


class EncryptionKeyMissingError(WardenError):
    status_code = 500


@lru_cache
def _fernet() -> Fernet:
    key = get_settings().slack_config_encryption_key
    if not key:
        raise EncryptionKeyMissingError(
            "SLACK_CONFIG_ENCRYPTION_KEY is not set — cannot store/read Slack secrets"
        )
    return Fernet(key.encode("utf-8"))


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise EncryptionKeyMissingError(
            "Stored Slack secret could not be decrypted — "
            "encryption key changed or data corrupted"
        ) from exc