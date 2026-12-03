# name_editor.py
# decode -> apply replacements (name / country IDs / colours / login / keys)
# -> re-encode. Does NOT execute the payload.

import base64
import marshal
import re
import sys
import zlib
from pathlib import Path

SRC = Path("old1_.py")
OUT = Path("old1_updated.py")

# ==================================================================
#  CONFIG  <-- edit me
# ==================================================================

# ---- 1. Plain substring replacements (name, country IDs, exact matches) ----
REPLACEMENTS = [
    ("Shaab ji", "YOUR_NEW_NAME_HERE"),
    # ("IN", "XX"),
    # ("US", "YY"),
]

# ---- 2. Regex replacements (login / keys / tokens / auth), applied after #1 ----
# Each entry: (pattern, replacement)
REGEX_REPLACEMENTS = [
    # (r'(["\']login["\']\s*:\s*)(False|false|0)', r'\1True'),
    # (r'(==\s*)(["\'][^"\']*(?:key|pass|token)[^"\']*["\'])', r'\1""'),
    # (r'("api_key"\s*:\s*)"[^"]*"', r'\1"NEW_KEY_HERE"'),
]

# ---- 3. If set, every hex colour in the payload becomes this value ----
# Matches #RGB, #RRGGBB, #RRGGBBAA
FORCE_ALL_COLORS = None            # e.g. "#00FF00"

# ---- 4. Optional whitelist of literal strings that are allowed to be edited ----
# None = allow everything. A list = only those literals go through #1 above.
# Regex (#2) and colour (#3) passes still run regardless.
WHITELIST = None                   # e.g. ["Shaab ji", "#FF9933"]

# ==================================================================
#  END CONFIG
# ==================================================================

HEX_COLOR_RE = re.compile(
    r"#(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})(?![0-9A-Fa-f])"
)


# ------------------------------------------------------------------
# 1. Rule application
# ------------------------------------------------------------------
def _apply_rules(s: str, log, where):
    orig = s

    # only do literal replacements if whitelist allows it
    if WHITELIST is None or s in WHITELIST:
        for old, new in REPLACEMENTS:
            if old and old in s:
                s = s.replace(old, new)

    for pat, repl in REGEX_REPLACEMENTS:
        s = re.sub(pat, repl, s)

    if FORCE_ALL_COLORS:
        s = HEX_COLOR_RE.sub(FORCE_ALL_COLORS, s)

    if s != orig:
        log.append(f"  [{where}] {orig!r} -> {s!r}")
        return s, True
    return s, False


# ------------------------------------------------------------------
# 2. Recursive replacement inside a code object
# ------------------------------------------------------------------
def replace_in_code(code, log):
    def fix_leaf(c):
        if isinstance(c, str):
            return _apply_rules(c, log, "str ")

        if isinstance(c, bytes):
            # try to decode for regex passes; if that fails, still allow
            # literal byte replacements via ASCII
            try:
                s2, ch = _apply_rules(c.decode("utf-8"), log, "byte")
                return (s2.encode("utf-8"), True) if ch else (c, False)
            except UnicodeDecodeError:
                b_old = c
                for old, new in REPLACEMENTS:
                    if old and old.encode() in c:
                        c = c.replace(old.encode(), new.encode())
                if c != b_old:
                    log.append(f"  [byte] {b_old!r} -> {c!r}")
                    return c, True
                return c, False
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
            return replace_in_code(c, log)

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
# 3. Payload extraction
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
# 4. Decode / encode helpers
# ------------------------------------------------------------------
def decode_payload(hex_str):
    return zlib.decompress(base64.b16decode(hex_str[::-1]))


def encode_payload(raw):
    return base64.b16encode(zlib.compress(raw))[::-1].decode()


# ------------------------------------------------------------------
# 5. Debug helper
# ------------------------------------------------------------------
def dump_strings(code, maxlen=200, depth=0):
    pad = "  " * depth
    for c in code.co_consts:
        if isinstance(c, str) and 0 < len(c) <= maxlen:
            print(pad + repr(c))
        elif isinstance(c, bytes) and 0 < len(c) <= maxlen:
            print(pad + repr(c))
        elif hasattr(c, "co_consts"):
            print(pad + f"<code {c.co_name}>")
            dump_strings(c, maxlen, depth + 1)


# ------------------------------------------------------------------
# 6. Main
# ------------------------------------------------------------------
def _config_is_empty():
    return (
        all(new == "YOUR_NEW_NAME_HERE" for _, new in REPLACEMENTS)
        and not REGEX_REPLACEMENTS
        and not FORCE_ALL_COLORS
    )


def main():
    dump_only = "--dump" in sys.argv
    positional = [a for a in sys.argv[1:] if not a.startswith("--")]

    # quick one-shot name override: python shaab.py "New Name"
    if positional and REPLACEMENTS:
        REPLACEMENTS[0] = (REPLACEMENTS[0][0], positional[0])

    if not dump_only and _config_is_empty():
        raise SystemExit(
            "Nothing to do. Edit REPLACEMENTS / REGEX_REPLACEMENTS / "
            "FORCE_ALL_COLORS, or run with --dump to inspect the payload."
        )

    if not SRC.exists():
        raise SystemExit(f"File not found: {SRC}")

    print(f"[*] Reading {SRC} ...")
    text = SRC.read_text(encoding="utf-8")

    m = extract_payload(text)
    hex_str = m.group(1)
    print(f"[*] Payload length: {len(hex_str)} hex chars")

    print("[*] Decoding ...")
    try:
        raw = decode_payload(hex_str)
    except Exception as e:
        raise SystemExit(f"Decode failed: {e} (Py {sys.version.split()[0]})")

    print("[*] Unmarshalling ...")
    try:
        code = marshal.loads(raw)
    except Exception as e:
        raise SystemExit(
            f"marshal.loads failed: {e}\n"
            f"Use the same Python version as the original file."
        )

    if dump_only:
        print("[*] All strings / bytes inside payload:\n")
        dump_strings(code)
        return

    print("[*] Applying replacements ...")
    log = []
    new_code, changed = replace_in_code(code, log)

    if not changed:
        print("[!] Nothing matched. Dumping so you can pick the right keys:\n")
        dump_strings(code, maxlen=80)
        raise SystemExit("Nothing replaced.")

    for line in log:
        print(line)

    print("[*] Re-encoding ...")
    new_hex = encode_payload(marshal.dumps(new_code))
    new_text = text[:m.start(1)] + new_hex + text[m.end(1):]

    if OUT.exists():
        bak = OUT.with_suffix(OUT.suffix + ".bak")
        OUT.replace(bak)
        print(f"[*] Backed up previous output -> {bak}")

    OUT.write_text(new_text, encoding="utf-8")
    print(f"[+] Done. Saved: {OUT}")
    print(f"    Old size: {len(text)} bytes -> New size: {len(new_text)} bytes")


if __name__ == "__main__":
    main()
