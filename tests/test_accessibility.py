"""Static accessibility and safety checks on the shipped front-end."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "styles.css").read_text(encoding="utf-8")


class Collector(HTMLParser):
    """Collect tags and attributes for assertions."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.label_for: set[str] = set()
        self.wrapped_inputs = 0
        self._label_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {k: v or "" for k, v in attrs}
        self.tags.append((tag, data))
        if tag == "label":
            self._label_depth += 1
            if "for" in data:
                self.label_for.add(data["for"])
        if tag == "input" and self._label_depth:
            self.wrapped_inputs += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "label":
            self._label_depth -= 1


def parsed() -> Collector:
    collector = Collector()
    collector.feed(HTML)
    return collector


def test_document_language_and_landmarks() -> None:
    tags = [t for t, _ in parsed().tags]
    assert '<html lang="en">' in HTML
    for landmark in ("header", "main", "footer"):
        assert landmark in tags
    assert tags.count("h1") == 1


def test_skip_link_targets_main() -> None:
    assert 'href="#main"' in HTML and 'id="main"' in HTML


def test_every_form_control_has_a_label() -> None:
    doc = parsed()
    for tag, attrs in doc.tags:
        if tag in ("input", "select", "textarea") and attrs.get("type") != "hidden":
            assert attrs.get("id") in doc.label_for or attrs.get("type") == "checkbox", attrs
    checkboxes = sum(1 for t, a in doc.tags if t == "input" and a.get("type") == "checkbox")
    assert doc.wrapped_inputs >= checkboxes


def test_live_regions_for_dynamic_content() -> None:
    assert 'role="status"' in HTML and 'aria-live="polite"' in HTML
    assert 'role="alert"' in HTML


def test_hindi_option_is_language_tagged() -> None:
    assert 'lang="hi"' in HTML


def test_no_inline_scripts_or_handlers() -> None:
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", HTML)
    assert not re.search(r"\son[a-z]+=", HTML)
    assert "style=" not in HTML


def test_javascript_never_uses_html_sinks() -> None:
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in JS


def test_css_supports_focus_motion_and_contrast_modes() -> None:
    for feature in (":focus-visible", "prefers-reduced-motion", "prefers-color-scheme", "forced-colors"):
        assert feature in CSS
    assert "min-height: 44px" in CSS  # touch target size (WCAG 2.5.8)


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_aqi_badge_colours_meet_wcag_aa_with_white_text() -> None:
    for name in ("good", "satisfactory", "moderate", "poor", "very_poor", "severe"):
        colour = re.search(rf"--{name}: (#[0-9a-f]{{6}})", CSS)
        assert colour, name
        assert contrast(colour.group(1), "#ffffff") >= 4.5, name


def test_body_text_contrast() -> None:
    assert contrast("#1b1f1d", "#f6f8f7") >= 7
    assert contrast("#4a5350", "#ffffff") >= 4.5
    assert contrast("#ffffff", "#0f5132") >= 4.5
