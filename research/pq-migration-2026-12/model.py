"""PQM-1208 deterministic Bitcoin transaction size/weight model (MODEL, not observation).

Weight = 4 * non-witness bytes + witness bytes (incl. segwit marker+flag = 2 WU); vsize = ceil(weight/4).
Everything is built from serialization rules; no fitted constants.
P2MR (BIP-360, status DRAFT, v0.12.1): scriptPubKey = OP_2 PUSH32 <root> (34 B); spend witness =
[stack items..., leaf script, control block (1 + 32*m bytes)].
"""
import math

BLOCK_WU = 4_000_000
BLOCK_SECONDS = 600

# ECDSA DER signature incl. 1 sighash byte: DER = 6 + len(r) + len(s); r,s in {32,33} (low-S: s<=32).
# min 71 (r32,s32), typical 72 (r33,s32: median of the valid range), max 73 (r33,s33, pre-2015 high-S).
ECDSA_SIG = {"min": 71, "typical": 72, "max": 73}
SCHNORR_SIG = {"min": 64, "typical": 64, "max": 65}   # 65 with explicit sighash byte
PUBKEY = {"compressed": 33, "uncompressed": 65}

OUT_SCRIPT_LEN = {"p2pk_compressed": 35, "p2pk_uncompressed": 67, "p2pkh": 25, "p2sh": 23, "p2wpkh": 22,
                  "p2wsh": 34, "p2tr": 34, "p2mr": 34}


def varint(n):
    return 1 if n < 0xfd else 3 if n <= 0xffff else 5 if n <= 0xffffffff else 9


def push(n):
    """bytes of a minimal data push of n bytes (opcode + data); n>=2 assumed (sigs/keys/scripts)."""
    if n <= 75:
        return 1 + n
    if n <= 255:
        return 2 + n
    if n <= 65535:
        return 3 + n
    return 5 + n


def witness_bytes(items):
    """items = list of item byte-lengths; includes the item-count varint."""
    return varint(len(items)) + sum(varint(i) + i for i in items)


def multisig_script_len(key_lens, m):  # OP_m <push key>*n OP_n OP_CHECKMULTISIG
    return 1 + sum(push(k) for k in key_lens) + 1 + 1


def input_size(spec, mode="typical"):
    """Return (non_witness_bytes, witness_bytes) of one input. witness_bytes=0 means no witness at all
    (the caller adds the 1-byte empty-witness in a segwit tx)."""
    t = spec["type"]
    base = 32 + 4 + 4  # outpoint + sequence (scriptSig length varint added below)
    if t == "p2pk":
        s = spec["sigs"][0] if mode == "exact" else ECDSA_SIG[mode]
        ss = push(s); return base + varint(ss) + ss, 0
    if t == "p2pkh":
        s = spec["sigs"][0] if mode == "exact" else ECDSA_SIG[mode]
        ss = push(s) + push(spec["pubkey"]); return base + varint(ss) + ss, 0
    if t in ("p2wpkh", "p2sh_p2wpkh"):
        s = spec["sigs"][0] if mode == "exact" else ECDSA_SIG[mode]
        ss = 0 if t == "p2wpkh" else push(22)
        return base + varint(ss) + ss, witness_bytes([s, spec.get("pubkey", 33)])
    if t == "p2sh_multisig":
        m, kl = spec["m"], spec["key_lens"]
        sl = spec["sigs"] if mode == "exact" else [ECDSA_SIG[mode]] * m
        red = multisig_script_len(kl, m)
        ss = 1 + sum(push(x) for x in sl) + push(red)
        return base + varint(ss) + ss, 0
    if t in ("p2wsh_multisig", "p2sh_p2wsh_multisig"):
        m, kl = spec["m"], spec["key_lens"]
        sl = spec["sigs"] if mode == "exact" else [ECDSA_SIG[mode]] * m
        red = multisig_script_len(kl, m)
        ss = 0 if t == "p2wsh_multisig" else push(34)   # P2SH-P2WSH: scriptSig = push of 0x00 0x20 <32-byte hash>
        return base + varint(ss) + ss, witness_bytes([0] + sl + [red])
    if t == "p2tr_key":
        s = spec["sigs"][0] if mode == "exact" else SCHNORR_SIG[mode]
        return base + 1, witness_bytes([s])
    if t == "p2mr":
        # generic script-path spend: stack items (sig S), leaf script, control block 1+32*m
        S = spec["sig_len"]
        P = spec["pk_len"]
        leaf = spec.get("leaf_len", push(P) + 1)         # push(P) + OP_CHECKSIG-like opcode
        cb = 1 + 32 * spec.get("depth", 1)
        extra = spec.get("extra_stack", [])
        return base + 1, witness_bytes(extra + [S, leaf, cb])
    raise ValueError("unsupported input type " + t)


def output_size(o):
    if isinstance(o, int):
        sl = o
    elif isinstance(o, str):
        sl = OUT_SCRIPT_LEN[o]
    else:
        sl = o["script_len"]
    return 8 + varint(sl) + sl


def tx_size(inputs, outputs, mode="typical"):
    """inputs: list of spec dicts, outputs: list of type names/script lengths. Returns dict."""
    sizes = [input_size(i, mode) for i in inputs]
    segwit = any(w > 0 for _, w in sizes)
    nonwit = 4 + varint(len(inputs)) + sum(n for n, _ in sizes) + varint(len(outputs)) + \
        sum(output_size(o) for o in outputs) + 4
    wit = 0
    if segwit:
        wit = 2 + sum(w if w > 0 else 1 for _, w in sizes)
    weight = 4 * nonwit + wit
    return {"nonwitness_bytes": nonwit, "witness_bytes": wit, "weight": weight,
            "vsize": math.ceil(weight / 4), "size": nonwit + wit, "segwit": segwit}


def tps(weight):
    return BLOCK_WU / weight / BLOCK_SECONDS


if __name__ == "__main__":
    # self-check against BIP-360 text: depth-1 P2MR witness with Schnorr sig = 135 B; P2TR key path = 66 B
    assert witness_bytes([64, 34, 33]) == 1 + 65 + 35 + 34 == 135
    assert witness_bytes([64]) == 66
    print("model ok")
