import re
from pathlib import Path


APP_PATH = Path(__file__).resolve().parents[1] / "static" / "app.js"
VALID_TYPES = {"success", "danger", "warning", "info"}


def test_every_toast_call_has_an_explicit_valid_type():
    source = APP_PATH.read_text(encoding="utf-8")
    calls = re.findall(r"\bthis\.toast\s*\(", source)
    first_arguments = re.findall(
        r"\bthis\.toast\s*\(\s*(['\"])(.*?)\1",
        source,
        flags=re.DOTALL,
    )

    assert len(first_arguments) == len(calls), (
        "Every this.toast call must pass its type as a string literal first argument."
    )
    invalid_types = {
        toast_type for _, toast_type in first_arguments if toast_type not in VALID_TYPES
    }
    assert not invalid_types, f"Invalid toast types: {sorted(invalid_types)}"
