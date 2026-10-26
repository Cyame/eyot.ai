"""Knowledge credentials are encrypted at rest and never prompt content."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.errors import ValidationError


def _cipher() -> Fernet:
    if not settings.ENCRYPTION_KEY:
        raise ValidationError("knowledge.encryption_unavailable", "errors.knowledge.encryption_unavailable",
                              "Configure the encryption key before storing credentials")
    key = hashlib.sha256(("eyot-knowledge-v1:" + settings.ENCRYPTION_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_knowledge(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt_knowledge(value: str) -> str:
    try:
        return _cipher().decrypt(value.encode()).decode()
    except InvalidToken:
        raise ValidationError("knowledge.credential_unavailable", "errors.knowledge.credential_unavailable",
                              "Credential cannot be decrypted; bind it again") from None
