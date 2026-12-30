"""Private customer queue key validation."""

import base64
import binascii
import hmac
import os

from cryptography.fernet import Fernet


def load_customer_keys():
    try:
        encryption = os.environ["HC_ECOLE_CUSTOMER_ENCRYPTION_KEY"].encode("ascii")

        digest_encoded = os.environ["HC_ECOLE_CUSTOMER_DIGEST_KEY"].encode("ascii")

        raw_encryption = base64.b64decode(encryption, altchars=b"-_", validate=True)
        digest = base64.b64decode(digest_encoded, altchars=b"-_", validate=True)

        if len(raw_encryption) != 32 or len(digest) != 32:
            raise ValueError()

        if hmac.compare_digest(raw_encryption, digest):
            raise ValueError()

        Fernet(encryption)

    except (KeyError, ValueError, UnicodeError, binascii.Error):
        raise ValueError("CUSTOMER_KEYS_UNAVAILABLE") from None

    return encryption, digest
