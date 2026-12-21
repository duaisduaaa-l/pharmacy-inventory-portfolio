"""Encrypt and decrypt the backup file that is e-mailed (a backup holds patient names and password hashes).

How it works, in plain words:
  * The passphrase from .env (BACKUP_PASSPHRASE) is turned into a 256-bit key with scrypt, which is slow on purpose so that
    guessing a passphrase is expensive. A fresh random salt is used for every file.
  * The file is then locked with AES-256-GCM. GCM also notices if even one byte of the file was changed, so a damaged or
    tampered file is refused instead of being restored.
  * File layout:  8 bytes "STOREBK1"  |  16 bytes salt  |  12 bytes nonce  |  the locked data (with its check value at the end).
Without the passphrase the file cannot be opened by anybody, including the developer. See docs/BACKUP_AND_RESTORE.md.
"""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"STOREBK1"
SALT_BYTES, NONCE_BYTES = 16, 12
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1  # about 32 MB of memory and a fraction of a second per try
MIN_PASSPHRASE_LENGTH = 16
HOW_TO_MAKE_A_PASSPHRASE = 'python -c "import secrets; print(secrets.token_urlsafe(24))"'


class BackupCryptoError(Exception):
    """The file cannot be opened: wrong passphrase, or the file is damaged or not an encrypted backup."""


def passphrase_problem(passphrase):
    """A plain sentence that says what is wrong with the passphrase, or None when it is long enough."""
    if not passphrase:
        return "BACKUP_PASSPHRASE is not set in .env."
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        return f"BACKUP_PASSPHRASE is too short ({len(passphrase)} characters; at least {MIN_PASSPHRASE_LENGTH} are needed)."
    return None


def _key(passphrase, salt):
    return Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P).derive(passphrase.encode("utf-8"))


def encrypt_bytes(data, passphrase):
    problem = passphrase_problem(passphrase)
    if problem:
        raise BackupCryptoError(problem)
    salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
    header = MAGIC + salt
    return header + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, header)


def is_encrypted(blob_start):
    """True if these first bytes of a file are those of an encrypted backup."""
    return blob_start[:len(MAGIC)] == MAGIC


def decrypt_bytes(blob, passphrase):
    if not is_encrypted(blob) or len(blob) < len(MAGIC) + SALT_BYTES + NONCE_BYTES + 16:
        raise BackupCryptoError("This is not an encrypted backup made by this app.")
    header = blob[:len(MAGIC) + SALT_BYTES]
    salt = header[len(MAGIC):]
    nonce = blob[len(header):len(header) + NONCE_BYTES]
    try:
        return AESGCM(_key(passphrase or "", salt)).decrypt(nonce, blob[len(header) + NONCE_BYTES:], header)
    except InvalidTag:
        raise BackupCryptoError("The passphrase is wrong, or the file is damaged. Nothing was changed.") from None


def file_is_encrypted(path):
    with open(path, "rb") as f:
        return is_encrypted(f.read(len(MAGIC)))
