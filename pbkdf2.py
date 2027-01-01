"""hashlib.pbkdf2_hmac for Python builds without OpenSSL (the one that runs in browsers). Same result, SHA-256 only."""
import hashlib


def pbkdf2_hmac(name, password, salt, rounds):
    if name != "sha256":
        raise ValueError(name)
    if len(password) > 64:
        password = hashlib.sha256(password).digest()
    key = password.ljust(64, b"\0")
    inner, outer = hashlib.sha256(bytes(b ^ 0x36 for b in key)), hashlib.sha256(bytes(b ^ 0x5C for b in key))
    start_in, start_out, total, block = inner.copy, outer.copy, 0, salt + b"\0\0\0\1"
    for _ in range(rounds):
        h = start_in(); h.update(block)
        o = start_out(); o.update(h.digest())
        block = o.digest()
        total ^= int.from_bytes(block, "big")
    return total.to_bytes(32, "big")


if not hasattr(hashlib, "pbkdf2_hmac"):
    hashlib.pbkdf2_hmac = pbkdf2_hmac
