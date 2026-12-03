# name_editor.py
# Full script: decode -> replace "Shaab ji" -> re-encode
# DOES NOT EXECUTE the payload.

import base64
import marshal
import re
import sys
import zlib
from pathlib import Path

SRC = Path("old1_.py")
OUT = Path("old1_updated.py")

OLD_NAME = "Shaab ji"
NEW_NAME = sys.argv[1] if len(sys.argv) > 1 else "YOUR_NEW_NAME_HERE"


# ------------------------------------------------------------------
# 1. Recursively replace strings/bytes inside a code object
#    - substring replacement (not just exact match)
#    - descends into nested code objects and tuples
# ------------------------------------------------------------------
def replace_in_code(code, old, new, log):
    old_b, new_b = old.encode(), new.encode()

    def fix_leaf(c):
        if isinstance(c, str) and old in c:
            c2 = c.replace(old, new)
            log.append(f"  [str ] {c!r} -> {c2!r}")
            return c2, True
        if isinstance(c, bytes) and old_b in c:
            c2 = c.replace(old_b, new_b)
            log.append(f"  [byte] {c!r} -> {c2!r}")
            return c2, True
        return c, False

    def fix_const(c):
        if isinstance(c, (str, bytes)):
            return fix_leaf(c)

        if isinstance(c, tuple):
            items, any_ch = [], False
            for it in c:
                if isinstance(it, (str, bytes)):
                    it2, ch = fix_leaf(it)
                    any_ch = any_ch or ch
                    items.append(it2)
                else:
                    items.append(it)
            return (tuple(items), True) if any_ch else (c, False)

        if hasattr(c, "co_consts"):
            return replace_in_code(c, old, new, log)

        return c, False

    new_consts, changed_any = [], False
    for c in code.co_consts:
        c2, ch = fix_const(c)
        changed_any = changed_any or ch
        new_consts.append(c2)

    if changed_any:
        try:
            return code.replace(co_consts=tuple(new_consts)), True
        except Exception as e:
            raise SystemExit(
                f"Failed to rebuild code object: {e}\n"
                f"Python {sys.version.split()[0]} may be too old (need 3.8+)."
            )
    return code, False


# ------------------------------------------------------------------
# 2. Extract the encoded payload from the source text
# ------------------------------------------------------------------
PAYLOAD_RE = re.compile(
    r"exec\s*\(\s*\(\s*_\s*\)\s*\(\s*b['\"]([0-9A-Fa-f]+)['\"]\s*\)\s*\)"
)


def extract_payload(text):
    m = PAYLOAD_RE.search(text)
    if not m:
        raise SystemExit("Could not find payload in source.")
    return m


# ------------------------------------------------------------------
# 3. Decode / encode helpers (matches the loader)
# ------------------------------------------------------------------
def decode_payload(hex_str):
    # loader does: zlib.decompress(base64.b16decode(hex[::-1]))
    return zlib.decompress(base64.b16decode(hex_str[::-1]))


def encode_payload(raw):
    # inverse of the above
    return base64.b16encode(zlib.compress(raw))[::-1].decode()


# ------------------------------------------------------------------
# 4. Main
# ------------------------------------------------------------------
def main():
    if not SRC.exists():
        raise SystemExit(f"File not found: {SRC}")

    if NEW_NAME == "YOUR_NEW_NAME_HERE":
        raise SystemExit(
            "Set NEW_NAME in the script, or pass it on the command line.\n"
            f"Usage: python {Path(sys.argv[0]).name} 'New Name'"
        )

    print(f"[*] Reading {SRC} ...")
    text = SRC.read_text(encoding="utf-8")

    m = extract_payload(text)
    hex_str = m.group(1)
    print(f"[*] Payload length: {len(hex_str)} hex chars")

    print("[*] Decoding ...")
    try:
        raw = decode_payload(hex_str)
    except Exception as e:
        raise SystemExit(
            f"Decode failed: {e}\n"
            f"Try running with the same Python version used to build the file "
            f"(current = {sys.version.split()[0]})."
        )

    print("[*] Unmarshalling ...")
    try:
        code = marshal.loads(raw)
    except Exception as e:
        raise SystemExit(
            f"marshal.loads failed: {e}\n"
            f"marshal is Python-version specific. "
            f"Use the same Python version as the original file."
        )

    print(f"[*] Searching for {OLD_NAME!r} in code constants ...")
    log = []
    new_code, changed = replace_in_code(code, OLD_NAME, NEW_NAME, log)

    if not changed:
        print("[!] Name not found. Short string/bytes constants follow — "
              "use these to identify the real spelling:\n")
        dump_strings(code, maxlen=60)
        raise SystemExit("Nothing replaced.")

    for line in log:
        print(line)

    print("[*] Re-encoding ...")
    new_raw = marshal.dumps(new_code)
    new_hex = encode_payload(new_raw)

    new_text = text[:m.start(1)] + new_hex + text[m.end(1):]

    if OUT.exists():
        bak = OUT.parent / (OUT.name + ".bak")
        OUT.replace(bak)
        print(f"[*] Backed up previous output to {bak}")

    OUT.write_text(new_text, encoding="utf-8")

    print(f"[+] Done. Saved: {OUT}")
    print(f"    Old size: {len(text)} bytes")
    print(f"    New size: {len(new_text)} bytes")


# ------------------------------------------------------------------
# Debug helper
# ------------------------------------------------------------------
def dump_strings(code, maxlen=60, depth=0):
    pad = "  " * depth
    for c in code.co_consts:
        if isinstance(c, str) and 0 < len(c) <= maxlen:
            print(pad + repr(c))
        elif isinstance(c, bytes) and 0 < len(c) <= maxlen:
            print(pad + repr(c))
        elif hasattr(c, "co_consts"):
            print(pad + f"<code {c.co_name}>")
            dump_strings(c, maxlen, depth + 1)


if __name__ == "__main__":
    main()
