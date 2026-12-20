"""Make the instance's Web Push key (ADR F0018).

    python -m app.services.web_push_key

Prints a new VAPID private key, base64url, for WEB_PUSH_VAPID_PRIVATE_KEY.
Make it once and keep it: a new key makes every device turned on with the old
one stop receiving until it is turned on again.
"""
import base64

from cryptography.hazmat.primitives.asymmetric import ec


def new_key() -> str:
    number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    return base64.urlsafe_b64encode(number.to_bytes(32, "big")).rstrip(b"=").decode()


if __name__ == "__main__":
    print(new_key())
