import base64
import hashlib
from functools import lru_cache

from django.conf import settings
from cryptography.fernet import Fernet, MultiFernet

from plane.utils.exception_logger import log_exception


@lru_cache(maxsize=8)
def derive_key(secret_key):
    # Use a key derivation function to get a suitable encryption key
    dk = hashlib.pbkdf2_hmac("sha256", secret_key.encode(), b"salt", 100000)
    return base64.urlsafe_b64encode(dk)


def get_cipher():
    """
    Encrypts with SECRET_KEY; decrypts with SECRET_KEY or any key in
    SECRET_KEY_FALLBACKS, so values encrypted before a rotation still read.
    """
    keys = [settings.SECRET_KEY, *getattr(settings, "SECRET_KEY_FALLBACKS", [])]
    return MultiFernet([Fernet(derive_key(key)) for key in keys])


# Encrypt data
def encrypt_data(data):
    try:
        if data:
            encrypted_data = get_cipher().encrypt(data.encode())
            return encrypted_data.decode()  # Convert bytes to string
        else:
            return ""
    except Exception as e:
        log_exception(e)
        return ""


# Decrypt data
def decrypt_data(encrypted_data):
    try:
        if encrypted_data:
            decrypted_data = get_cipher().decrypt(
                encrypted_data.encode()
            )  # Convert string back to bytes
            return decrypted_data.decode()
        else:
            return ""
    except Exception as e:
        log_exception(e)
        return ""


def reencrypt_data(encrypted_data):
    """
    Re-encrypt a value with the current SECRET_KEY. Raises if no known key
    can decrypt it, so a rotation never silently blanks a setting.
    """
    return get_cipher().rotate(encrypted_data.encode()).decode()
