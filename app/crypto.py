"""Encryption at rest for sellers' Trendyol API credentials (Fernet: AES-128-CBC + HMAC)."""
from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class Vault:
    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        except (ValueError, TypeError):
            raise ValueError("ENCRYPTION_KEY geçersiz. Üretmek için: python -m app.cli keygen") from None

    def seal(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def open(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken:
            raise ValueError("Şifreli veri çözülemedi (ENCRYPTION_KEY değişmiş olabilir)") from None


def new_key() -> str:
    return Fernet.generate_key().decode()
