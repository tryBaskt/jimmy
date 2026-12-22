"""Encrypt and decrypt users' plug-in API keys with KMS.

KMS ties each encrypted key to its user and plug-in: it won't decrypt if either is different.
"""

import os

import boto3


def _context(user_id: str, plugin_id: str) -> dict[str, str]:
    return {"user_id": user_id, "plugin_id": plugin_id}


def encrypt(api_key: str, user_id: str, plugin_id: str) -> bytes:
    response = boto3.client("kms").encrypt(
        KeyId=os.environ["KMS_KEY_ID"],
        Plaintext=api_key.encode(),
        EncryptionContext=_context(user_id, plugin_id),
    )
    return response["CiphertextBlob"]


def decrypt(encrypted_key: bytes, user_id: str, plugin_id: str) -> str:
    response = boto3.client("kms").decrypt(
        KeyId=os.environ["KMS_KEY_ID"],
        CiphertextBlob=encrypted_key,
        EncryptionContext=_context(user_id, plugin_id),
    )
    return response["Plaintext"].decode()
