#!/usr/bin/env python3
"""Small deterministic integrity check for the static portfolio."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
import sys

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
ADSENSE_SRC = "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-2997245545539223"
ADS_TXT_LINE = "google.com, pub-2997245545539223, DIRECT, f08c47fec0942fa0"


class PortfolioParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.local_assets: list[str] = []
        self.external_links: list[tuple[str, str | None]] = []
        self.images_without_alt = 0
        self.fragment_targets: list[str] = []
        self.control_targets: list[str] = []
        self._in_head = False
        self._in_title = False
        self.title_parts: list[str] = []
        self.meta_description: str | None = None
        self.canonical_href: str | None = None
        self.has_adsense_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if element_id := values.get("id"):
            self.ids.append(element_id)
        for relation in ("aria-controls", "aria-labelledby", "aria-describedby"):
            if targets := values.get(relation):
                self.control_targets.extend(targets.split())
        if tag == "head":
            self._in_head = True
        if self._in_head and tag == "title" and not self.title_parts:
            self._in_title = True
        if self._in_head and tag == "meta" and (values.get("name") or "").lower() == "description":
            self.meta_description = values.get("content")
        if tag == "img":
            if "alt" not in values:
                self.images_without_alt += 1
            if src := values.get("src"):
                self._record_asset(src)
        if tag == "source" and (srcset := values.get("srcset")):
            for candidate in srcset.split(","):
                url = candidate.strip().split()[0] if candidate.strip() else ""
                if url:
                    self._record_asset(url)
        if tag == "link" and (href := values.get("href")):
            rel_tokens = {(token or "").lower() for token in (values.get("rel") or "").split()}
            if self._in_head and "canonical" in rel_tokens:
                self.canonical_href = href
            self._record_asset(href)
        if tag == "script" and (src := values.get("src")):
            if (
                self._in_head
                and src == ADSENSE_SRC
                and "async" in values
                and (values.get("crossorigin") or "").lower() == "anonymous"
            ):
                self.has_adsense_script = True
            self._record_asset(src)
        if tag in {"a", "use"} and (href := values.get("href")):
            if href.startswith("#") and len(href) > 1:
                self.fragment_targets.append(href[1:])
            if tag == "a":
                if href.startswith(("http://", "https://")):
                    self.external_links.append((href, values.get("rel")))
                elif not href.startswith(("#", "mailto:", "data:")):
                    self._record_asset(href)

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self._in_head = False
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)

    def _record_asset(self, value: str) -> None:
        parsed = urlparse(value)
        if parsed.scheme or value.startswith("data:"):
            return
        self.local_assets.append(parsed.path)


def main() -> int:
    html_path = ROOT / "index.html"
    parser = PortfolioParser()
    parser.feed(html_path.read_text(encoding="utf-8"))

    errors: list[str] = []
    duplicate_ids = sorted({value for value in parser.ids if parser.ids.count(value) > 1})
    if duplicate_ids:
        errors.append(f"duplicate IDs: {', '.join(duplicate_ids)}")

    for asset in sorted(set(parser.local_assets)):
        resolved = (ROOT / asset).resolve()
        if not resolved.is_relative_to(ROOT.resolve()) or not resolved.exists():
            errors.append(f"missing local asset: {asset}")

    missing_targets = sorted(set(parser.fragment_targets + parser.control_targets).difference(parser.ids))
    if missing_targets:
        errors.append("missing navigation/control targets: " + ", ".join(missing_targets))

    if parser.images_without_alt:
        errors.append(f"images without alt text: {parser.images_without_alt}")

    unsafe_external = [href for href, rel in parser.external_links if "noreferrer" not in (rel or "")]
    if unsafe_external:
        errors.append("external links missing rel=noreferrer: " + ", ".join(unsafe_external))

    required_sections = {"top", "about", "work", "writing", "contact"}
    missing_sections = required_sections.difference(parser.ids)
    if missing_sections:
        errors.append("missing sections: " + ", ".join(sorted(missing_sections)))

    title_text = "".join(parser.title_parts).strip()
    if not title_text:
        errors.append("missing or empty <title>")

    if not (parser.meta_description and parser.meta_description.strip()):
        errors.append("missing or empty <meta name=\"description\">")

    canonical = (parser.canonical_href or "").strip()
    if not canonical or not canonical.startswith(("http://", "https://")):
        errors.append("missing or invalid <link rel=\"canonical\">")

    if not parser.has_adsense_script:
        errors.append("missing Google AdSense async script tag in <head>")

    ads_txt_path = ROOT / "ads.txt"
    if not ads_txt_path.is_file():
        errors.append("missing ads.txt")
    else:
        ads_lines = [line.strip() for line in ads_txt_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if ADS_TXT_LINE not in ads_lines:
            errors.append("ads.txt missing expected Google AdSense publisher entry")

    if errors:
        print("Portfolio validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1

    print(
        "Portfolio validation passed: "
        f"{len(parser.ids)} IDs, {len(set(parser.local_assets))} local assets, "
        f"{len(parser.external_links)} external links."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
