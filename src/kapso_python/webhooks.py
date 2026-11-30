import hmac
import hashlib

def verify(raw_bytes: bytes, signature_header: str | None, secret: str) -> bool:
    if signature_header == None:
        return False
    
    secret_bytes = bytes(secret, "utf-8")
    expected = hmac.new(secret_bytes, raw_bytes, hashlib.sha256).hexdigest()

    # Convert to bytes so compare_digest doesn't fail for non-ascii chars
    b_signature_header = bytes(signature_header, "utf-8")
    b_expected = bytes(expected, "utf-8")

    return hmac.compare_digest(b_signature_header, b_expected)
    