"""Commitments and signatures.

A commitment fixes a file's content without revealing it: the examiner
publishes sha256(salt || file) before the exam, and the file and its salt
after. The salt (32 random bytes) stops anyone guessing a short or predictable
file from its hash. If the revealed file and salt hash to the published
commitment, the file is the one that existed before the exam.

Signatures are SSH signatures (ssh-keygen -Y) made with a key on the
signer's GitHub account, so anyone can check them against
https://github.com/<user>.keys without trusting a key server.
"""

import hashlib
import os
import secrets
import subprocess
import tempfile
import urllib.request

NAMESPACE = "vexam"


class SealError(Exception):
    pass


def commitment(content: bytes, salt: bytes) -> str:
    if len(salt) != 32:
        raise SealError("the salt must be 32 bytes")
    return hashlib.sha256(salt + content).hexdigest()


def commit_file(path: str) -> tuple[str, str]:
    """Commit to a file: write <path>.salt (keep it secret until the reveal), return (commitment, salt path)."""
    salt_path = path + ".salt"
    if os.path.exists(salt_path):
        raise SealError(f"{salt_path} exists: a file is committed once")
    salt = secrets.token_bytes(32)
    with open(path, "rb") as f:
        c = commitment(f.read(), salt)
    with open(salt_path, "w") as f:
        f.write(salt.hex() + "\n")
    os.chmod(salt_path, 0o600)
    return c, salt_path


def check_reveal(path: str, salt_path: str, expected: str) -> None:
    with open(path, "rb") as f:
        content = f.read()
    with open(salt_path) as f:
        salt = bytes.fromhex(f.read().strip())
    if commitment(content, salt) != expected.lower():
        raise SealError(f"{path} doesn't match its commitment {expected}")


def github_keys(user: str, timeout: float = 10) -> list[str]:
    with urllib.request.urlopen(f"https://github.com/{user}.keys", timeout=timeout) as r:
        keys = [k.strip() for k in r.read().decode().splitlines() if k.strip()]
    if not keys:
        raise SealError(f"{user} has no SSH keys on GitHub")
    return keys


def allowed_signers(users: list[str]) -> str:
    """An allowed_signers file (ssh-keygen -Y verify) from the users' GitHub keys."""
    return "".join(f"{u} {k}\n" for u in users for k in github_keys(u))


def sign(path: str, key: str) -> str:
    """Sign a file with an SSH private key: writes and returns <path>.sig."""
    subprocess.run(
        ["ssh-keygen", "-q", "-Y", "sign", "-n", NAMESPACE, "-f", key, path],
        check=True,
        capture_output=True,
    )
    return path + ".sig"


def verify_signature(path: str, sig_path: str, signer: str, signers_file: str) -> None:
    with open(path, "rb") as f:
        r = subprocess.run(
            [
                "ssh-keygen", "-Y", "verify", "-f", signers_file, "-I", signer,
                "-n", NAMESPACE, "-s", sig_path,
            ],
            stdin=f,
            capture_output=True,
        )
    if r.returncode != 0:
        raise SealError(
            f"{sig_path}: not a valid signature of {path} by {signer} "
            f"({r.stderr.decode(errors='replace').strip() or r.stdout.decode().strip()})"
        )


def signers_file_for(users: list[str], snapshot: str | None) -> str:
    """A path to an allowed_signers file: the given snapshot, or one made from GitHub now."""
    if snapshot:
        return snapshot
    fd, path = tempfile.mkstemp(prefix="vexam-signers-")
    with os.fdopen(fd, "w") as f:
        f.write(allowed_signers(users))
    return path
