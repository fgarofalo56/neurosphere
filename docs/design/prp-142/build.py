"""Inline src/shared.js into src/{a,b,c}.html and write the self-contained direction files."""

from pathlib import Path

here = Path(__file__).parent
shared = (here / "src" / "shared.js").read_text(encoding="utf-8")
for name in ("a", "b", "c"):
    src = here / "src" / f"{name}.html"
    if not src.exists():
        continue
    html = src.read_text(encoding="utf-8")
    assert "/*__SHARED__*/" in html, name
    (here / f"{name}.html").write_text(html.replace("/*__SHARED__*/", shared), encoding="utf-8")
    print("built", name, len(html) + len(shared))
