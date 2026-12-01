"""KMS encryption for small secrets stored in the database (for example Gmail refresh tokens)."""

import base64
from functools import cache

import boto3

from .settings import get_settings


@cache
def _kms():
    return boto3.client("kms", region_name=get_settings().region)


def encrypt(plaintext: str, context: dict[str, str]) -> str:
    """Encrypts with the token key; `context` (e.g. {"user_id": ...}) must be given again to decrypt."""
    blob = _kms().encrypt(
        KeyId=get_settings().token_kms_key_arn, Plaintext=plaintext.encode(), EncryptionContext=context
    )["CiphertextBlob"]
    return base64.b64encode(blob).decode()


def decrypt(ciphertext: str, context: dict[str, str]) -> str:
    return _kms().decrypt(CiphertextBlob=base64.b64decode(ciphertext), EncryptionContext=context)["Plaintext"].decode()
