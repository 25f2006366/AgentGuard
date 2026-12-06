import re
from pathlib import Path


STYLE_PATH = Path(__file__).resolve().parents[1] / "static" / "style.css"
TEXT_PAIRS = (
    ("body text on page", "--text", "--bg", 4.5),
    ("body text on panel", "--text", "--panel", 4.5),
    ("muted text on page", "--muted", "--bg", 4.5),
    ("muted text on panel", "--muted", "--panel", 4.5),
    ("faint text on page", "--faint", "--bg", 4.5),
    ("faint text on panel", "--faint", "--panel", 4.5),
    ("accent text on page", "--mint", "--bg", 4.5),
    ("accent text on panel", "--mint", "--panel", 4.5),
    ("danger text on page", "--red", "--bg", 4.5),
    ("warning text on page", "--amber", "--bg", 4.5),
    ("info text on page", "--blue", "--bg", 4.5),
    ("primary button", "--button-primary-text", "--button-primary-fill", 4.5),
    ("danger button", "--badge-danger-text", "--button-danger-fill", 4.5),
    ("secondary button", "--button-secondary-text", "--button-secondary-fill", 4.5),
    ("input text", "--text", "--control-bg", 4.5),
    ("table header", "--faint", "--table-head-bg", 4.5),
    ("success badge", "--badge-success-text", "--badge-success-bg", 4.5),
    ("danger badge", "--badge-danger-text", "--badge-danger-bg", 4.5),
    ("warning badge", "--badge-warning-text", "--badge-warning-bg", 4.5),
    ("info badge", "--badge-info-text", "--badge-info-bg", 4.5),
    ("count chip", "--badge-warning-text", "--count-badge-bg", 4.5),
    ("simulation badge", "--badge-warning-text", "--sim-badge-bg", 4.5),
    ("toast text", "--text", "--toast-bg", 4.5),
    ("toast alert heading", "--badge-danger-text", "--toast-bg", 4.5),
    ("QR card text", "--qr-text", "--qr-bg", 4.5),
    ("run log text", "--run-json-text", "--run-json-bg", 4.5),
    ("dialog text", "--text", "--dialog-bg", 4.5),
    ("event detail text", "--detail-pre-text", "--detail-pre-bg", 4.5),
    ("keyboard key text", "--mint", "--kbd-bg", 4.5),
    ("success badge border", "--badge-success-border", "--badge-success-bg", 3),
    ("danger badge border", "--badge-danger-border", "--badge-danger-bg", 3),
    ("warning badge border", "--badge-warning-border", "--badge-warning-bg", 3),
    ("info badge border", "--badge-info-border", "--badge-info-bg", 3),
    ("panel border", "--line", "--panel", 3),
    ("page border", "--line", "--bg", 3),
    ("input border", "--line", "--control-bg", 3),
    ("table header border", "--line", "--table-head-bg", 3),
    ("primary button border", "--button-primary-border", "--panel", 3),
    ("danger button border", "--button-danger-border", "--button-danger-fill", 3),
    ("focus ring", "--focus-ring", "--control-bg", 3),
)


def _variables(css: str, selector: str) -> dict[str, str]:
    block = re.search(
        rf"{re.escape(selector)}\s*\{{([^{{}}]*)\}}",
        css,
        flags=re.DOTALL,
    )
    assert block is not None, f"Missing CSS block for {selector}"
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block.group(1)))


def _rgb(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", value.strip())
    assert match is not None, f"Expected a literal hex color, got {value!r}"
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(character * 2 for character in digits)
    return tuple(int(digits[index:index + 2], 16) for index in (0, 2, 4))


def _resolve_color(tokens: dict[str, str], token: str) -> str:
    value = tokens[token].strip()
    while match := re.fullmatch(r"var\((--[\w-]+)\)", value):
        value = tokens[match.group(1)].strip()
    return value


def _luminance(color: tuple[int, int, int]) -> float:
    channels = []
    for channel in color:
        normalized = channel / 255
        channels.append(
            normalized / 12.92
            if normalized <= 0.04045
            else ((normalized + 0.055) / 1.055) ** 2.4
        )
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast_ratio(foreground: str, background: str) -> float:
    first, second = sorted((_luminance(_rgb(foreground)), _luminance(_rgb(background))))
    return (second + 0.05) / (first + 0.05)


def test_light_theme_text_and_ui_tokens_meet_wcag_aa():
    css = STYLE_PATH.read_text(encoding="utf-8")
    light = _variables(css, ':root[data-theme="light"]')

    for label, foreground_token, background_token, minimum in TEXT_PAIRS:
        assert foreground_token in light, f"Missing foreground token {foreground_token}"
        assert background_token in light, f"Missing background token {background_token}"
        foreground = light[foreground_token].strip()
        background = light[background_token].strip()
        ratio = _contrast_ratio(foreground, background)
        assert ratio >= minimum, (
            f"{label} contrast is {ratio:.2f}:1; expected at least {minimum}:1 "
            f"({foreground_token} {foreground} on {background_token} {background})"
        )


def test_label_tokens_meet_contrast_in_both_themes():
    css = STYLE_PATH.read_text(encoding="utf-8")
    themes = (
        ("dark", ":root", 7),
        ("light", ':root[data-theme="light"]', 4.5),
    )

    for theme_name, selector, muted_minimum in themes:
        tokens = _variables(css, selector)
        surface = tokens["--panel-strong"].strip()
        for token in ("--label", "--muted", "--faint"):
            foreground = tokens[token].strip()
            ratio = _contrast_ratio(foreground, surface)
            minimum = muted_minimum if token == "--muted" else 4.5
            assert ratio >= minimum, (
                f"{theme_name} {token} contrast is {ratio:.2f}:1 on --panel-strong; "
                f"expected at least {minimum}:1"
            )


def test_toast_type_colors_meet_wcag_aa_in_both_themes():
    css = STYLE_PATH.read_text(encoding="utf-8")
    themes = (
        ("dark", ":root"),
        ("light", ':root[data-theme="light"]'),
    )
    toast_types = ("success", "danger", "warning", "info")

    for theme_name, selector in themes:
        tokens = _variables(css, selector)
        for toast_type in toast_types:
            foreground = _resolve_color(tokens, f"--toast-{toast_type}-text")
            background = _resolve_color(tokens, f"--toast-{toast_type}-bg")
            accent_ratio = _contrast_ratio(foreground, background)
            assert accent_ratio >= 4.5, (
                f"{theme_name} {toast_type} toast accent contrast is {accent_ratio:.2f}:1; "
                f"expected at least 4.5:1 ({foreground} on {background})"
            )
            detail = _resolve_color(tokens, "--text")
            detail_ratio = _contrast_ratio(detail, background)
            assert detail_ratio >= 4.5, (
                f"{theme_name} {toast_type} toast detail contrast is {detail_ratio:.2f}:1; "
                f"expected at least 4.5:1 ({detail} on {background})"
            )


def test_dark_theme_structural_borders_meet_non_text_contrast():
    css = STYLE_PATH.read_text(encoding="utf-8")
    dark = _variables(css, ":root")
    dark_surfaces = (
        "--bg",
        "--panel-strong",
        "--control-bg",
        "--run-json-bg",
        "--toast-bg",
        "--dialog-bg",
        "--kbd-bg",
        "--qr-bg",
    )

    for border_token in ("--line", "--line-soft"):
        border = _resolve_color(dark, border_token)
        for surface_token in dark_surfaces:
            surface = _resolve_color(dark, surface_token)
            ratio = _contrast_ratio(border, surface)
            assert ratio >= 3, (
                f"dark {border_token} contrast is {ratio:.2f}:1 against {surface_token}; "
                f"expected at least 3:1"
            )

    specialized_pairs = (
        ("chart grid", "--chart-grid", "--panel-strong"),
        ("chart axis", "--chart-axis", "--panel-strong"),
        ("primary button border", "--button-primary-border", "--panel-strong"),
        ("danger button border", "--button-danger-border", "--control-bg"),
        ("success badge border", "--badge-success-border", "--panel-strong"),
        ("danger badge border", "--badge-danger-border", "--panel-strong"),
        ("warning badge border", "--badge-warning-border", "--panel-strong"),
        ("info badge border", "--badge-info-border", "--panel-strong"),
        ("accent border", "--accent-border", "--panel-strong"),
        ("toast border", "--toast-border", "--toast-bg"),
    )
    for label, border_token, surface_token in specialized_pairs:
        border = _resolve_color(dark, border_token)
        surface = _resolve_color(dark, surface_token)
        ratio = _contrast_ratio(border, surface)
        assert ratio >= 3, (
            f"dark {label} contrast is {ratio:.2f}:1 against {surface_token}; "
            f"expected at least 3:1"
        )
