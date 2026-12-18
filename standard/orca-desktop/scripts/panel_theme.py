"""Adapt legacy fixed Workbench palette to native theme tokens at build time."""

import re

# Keep one semantic mapping for all surfaces, including inactive tab dialogs.
# Token names are provided by the host. The standalone app is never rewritten.
GROUPS = {
    "background": "151a21 181d24",
    "panel": "1f252d 20252c 20252d 1c222a 1c2128 1b2128 181e26 161b22 20262f 202833 262e39 212731 222932 222934",
    "da-subtle": "0c1118 0d1218 0f141b 0f151a 10151b 10161d 12161b 14191f 141a21 141b24",
    "da-surface": "292f38 22272e 252a32 26313f 2a333e 2b323b 343d49 343e4a",
    "da-hover": "363f4a 424f5e",
    "da-info": "1c2836 1d262e 213344 23344a 2a3c54 304256 304358",
    "da-safe": "1c2b29 1d2b2d 203a36 213b3b 334940 245f56",
    "da-caution": "302722 392f23 2d2820",
    "da-problem": "58373e 71424b",
    "da-derived": "342e46",
    "line": "2e343c 303844 333943 343d47 353d48 373d47 373e48 393f48 3a434e 3b4450 3b4651 3c4859",
    "edge": "425266 42566a 434d5a 455262 46515e 4a5562 515b69",
    "da-guide": "526783 536980 55759b 587caa 597493 8092aa 849db7 8caaca 90abc7",
    "da-warning-edge": "594637 62503b 655231 695941 735636",
    "da-success-edge": "2f5649 426461 529d92",
    "da-error-edge": "674544",
    "bad": "f7babb",
    "sub": "7b8f9e 849aaf 858f9e 8e9d95 929fad a0adbd a6b4c4 a7b5c5 adbfce adbccd b0bcc9 b6c4d4 b8c3ce",
    "text": "bdc7d1 c4cedb c9d6e6 cbd7e5 d4dbe5 d4dce5",
    "fg": "e4eaf2 e6edf6 f3f7fc",
    "blue": "649ad4 71a3dc 769bc4 77a9e7 8bbaf0 a3cdff a7c9ed a8cdf7 b6d8ff d3e4f7",
    "lilac": "b7a6ed b3a7d6 c5b2ed",
    "green": "76cfa0",
    "amber": "efc285",
    "da-soft": "ffffff02 ffffff03 ffffff04 ffffff06",
    "da-drop": "1a3249e6",
}
TOKENS = {
    hex_code: "var(--" + name + ")" for name, group in GROUPS.items() for hex_code in group.split()
}
TOKENS.update(
    {
        "151a21fa": "var(--background)",
        "151a21c4": "color-mix(in srgb, var(--background) 84%, transparent)",
    }
)


def adapt_styles(sheet):
    text = sheet.read_text()
    preamble = ""
    if text.startswith(":root.dark {"):
        preamble, text = text.split("}", 1)
        preamble += "}"
    text = re.sub(r"#([a-f0-9]{6,8})\b", lambda m: TOKENS.get(m[1], m[0]), text)
    sheet.write_text(preamble + text)
