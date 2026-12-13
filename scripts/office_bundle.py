"""Versioned, separately encrypted Office data file and backward-compatible reader.

The full UI stays in index.html, the large ciphertext lives in office-enc.js.
Both files must be published in the same Git commit, by publish_sync.py.
"""
import json
import re
from pathlib import Path


DATA_REFERENCE = "assets/office-enc.js"


def render_ciphertext(envelope):
    return "window.MINT_OFFICE_ENC = " + json.dumps(
        envelope, ensure_ascii=False, separators=(",", ":")) + ";\n"


def extract_published_envelope(cipher_path, html_path):
    """Prefer separate cipher; allow the legacy inline snapshot for migration."""
    cipher = Path(cipher_path)
    if cipher.is_file():
        match = re.search(r"window\.MINT_OFFICE_ENC\s*=\s*(\{.*?\});",
                          cipher.read_text(encoding="utf-8"), re.S)
        if match:
            return json.loads(match.group(1))
    html = Path(html_path).read_text(encoding="utf-8")
    match = re.search(r"const ENC = (\{.*?\});", html, re.S)
    if not match:
        raise ValueError("Previous snapshot not found")
    return json.loads(match.group(1))


def is_split_ready(cipher_path, html_path):
    if not Path(cipher_path).is_file():
        return False
    return "const ENC = window.MINT_OFFICE_ENC;" in Path(html_path).read_text(encoding="utf-8")


def bundle_html(html, revision, checked_at):
    """Switch a legacy inline ENC to a versioned script or refresh its version."""
    reference = f"{DATA_REFERENCE}?v={revision}"
    if "const ENC = window.MINT_OFFICE_ENC;" in html:
        result, count = re.subn(r"assets/office-enc\.js\?v=[a-f0-9]+",
                                lambda _: reference, html, count=1)
    else:
        result, count = re.subn(r"const ENC = \{.*?\};",
                                "const ENC = window.MINT_OFFICE_ENC;",
                                html, count=1, flags=re.S)
        if count == 1:
            include = f'<script src="{reference}"></script>\n'
            anchor = "<script>\nconst ENC = window.MINT_OFFICE_ENC;"
            if anchor in result:
                result = result.replace(anchor, include + anchor, 1)
            else:
                # Small synthetic test fixture with no surrounding script tag.
                result = include + result
    if count != 1:
        raise ValueError("Unable to find the encrypted Office data reference")
    result, count = re.subn(r'const LAST_CHECKED = "[^"]*";',
                            lambda _: f'const LAST_CHECKED = "{checked_at}";',
                            result, count=1)
    if count != 1:
        raise ValueError("Unable to find the Office source-check timestamp")
    return result
