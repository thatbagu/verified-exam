"""drand: the public random seed.

The exam's questions are picked with a drand round that comes out *after*
the rules are published, so nobody, the candidate included, can know them in
advance. Every round is signed by the drand network (a threshold BLS
signature), and anyone can check it against the network's public key, which
is pinned here. No drand software is needed: the check is a BLS pairing
(py_ecc).

The chain is quicknet: a round every 3 seconds, signatures on G1
(scheme "bls-unchained-g1-rfc9380").
"""

import hashlib
import json
import urllib.request
from dataclasses import dataclass

from py_ecc.bls.hash_to_curve import hash_to_G1
from py_ecc.bls.point_compression import decompress_G1, decompress_G2
from py_ecc.optimized_bls12_381 import FQ12, G2, final_exponentiate, neg, pairing


@dataclass(frozen=True)
class Chain:
    name: str
    hash: str
    public_key: str
    period: int
    genesis_time: int
    scheme: str
    dst: bytes


QUICKNET = Chain(
    name="quicknet",
    hash="52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971",
    public_key=(
        "83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c"
        "8c4b450b6a0a6c3ac6a5776a2d1064510d1fec758c921cc22b0e17e63aaf4bcb"
        "5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a"
    ),
    period=3,
    genesis_time=1692803367,
    scheme="bls-unchained-g1-rfc9380",
    dst=b"BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_",
)

CHAINS = {QUICKNET.name: QUICKNET}

# Independent relays serving the same chain: a round is only accepted when
# its signature verifies, so a relay can't feed a fake one.
RELAYS = [
    "https://api.drand.sh",
    "https://drand.cloudflare.com",
    "https://api2.drand.sh",
]


class BeaconError(Exception):
    pass


def round_at(chain: Chain, unix_time: int) -> int:
    """The first round published at or after unix_time."""
    if unix_time <= chain.genesis_time:
        return 1
    elapsed = unix_time - chain.genesis_time
    return -(-elapsed // chain.period) + 1


def round_time(chain: Chain, round_: int) -> int:
    """When a round is published (unix time)."""
    return chain.genesis_time + (round_ - 1) * chain.period


def verify(chain: Chain, round_: int, signature_hex: str, randomness_hex: str) -> None:
    """Raise BeaconError unless the round's signature and randomness are genuine."""
    if chain.scheme != "bls-unchained-g1-rfc9380":
        raise BeaconError(f"unsupported scheme {chain.scheme}")
    try:
        sig = bytes.fromhex(signature_hex)
        pk = bytes.fromhex(chain.public_key)
        sig_point = decompress_G1(int.from_bytes(sig, "big"))
        pk_point = decompress_G2(
            (int.from_bytes(pk[:48], "big"), int.from_bytes(pk[48:], "big"))
        )
    except Exception as e:  # malformed or off-curve point
        raise BeaconError(f"round {round_}: malformed signature ({e})") from e
    message = hashlib.sha256(round_.to_bytes(8, "big")).digest()
    h = hash_to_G1(message, chain.dst, hashlib.sha256)
    # e(pk, H(m)) == e(g2, sig)  <=>  e(pk, H(m)) * e(-g2, sig) == 1
    product = pairing(pk_point, h, final_exponentiate=False) * pairing(
        neg(G2), sig_point, final_exponentiate=False
    )
    if final_exponentiate(product) != FQ12.one():
        raise BeaconError(f"round {round_}: the signature doesn't verify")
    if hashlib.sha256(sig).hexdigest() != randomness_hex.lower():
        raise BeaconError(f"round {round_}: randomness isn't sha256(signature)")


def check_beacon(chain: Chain, beacon: dict, expected_round: int | None = None) -> bytes:
    """Verify a beacon dict ({round, randomness, signature}); return the seed (32 bytes)."""
    try:
        round_ = int(beacon["round"])
        signature = beacon["signature"]
        randomness = beacon["randomness"]
    except (KeyError, TypeError, ValueError) as e:
        raise BeaconError(f"not a drand beacon: {e}") from e
    if expected_round is not None and round_ != expected_round:
        raise BeaconError(f"beacon is round {round_}, expected {expected_round}")
    verify(chain, round_, signature, randomness)
    return bytes.fromhex(randomness)


def fetch(chain: Chain, round_: int, relays: list[str] = RELAYS, timeout: float = 10) -> dict:
    """Fetch a round from the first relay that serves a verifying beacon."""
    errors = []
    for relay in relays:
        url = f"{relay}/{chain.hash}/public/{round_}"
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                beacon = json.load(r)
            check_beacon(chain, beacon, round_)
            return {
                "chain": chain.name,
                "chain_hash": chain.hash,
                "round": round_,
                "randomness": beacon["randomness"],
                "signature": beacon["signature"],
                "relay": relay,
            }
        except Exception as e:  # network, HTTP or verification errors: try the next
            errors.append(f"{relay}: {e}")
    raise BeaconError(f"no relay served a valid round {round_}:\n  " + "\n  ".join(errors))
