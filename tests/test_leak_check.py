import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("leak_check", ROOT / "scripts" / "leak_check.py")
assert spec is not None and spec.loader is not None
leak_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leak_check)


def matches(term: str, text: str) -> bool:
    return bool(leak_check.compile_term(term).search(text))


def test_a_word_is_found_on_its_own_and_with_separators() -> None:
    assert matches("acme widgets", "the Acme-Widgets team")
    assert matches("acme", "ACME.")
    assert not matches("acme", "acmeology")


def test_an_identifier_ending_in_digits_is_found_only_as_itself() -> None:
    assert matches("ab12", "device ab12 failed")
    assert matches("ab12", "(AB12)")
    assert not matches("ab12", "hash 7ab12c9e")  # inside a longer hex string
    assert not matches("ab12", "ab123")  # a different identifier


def test_a_name_made_of_letters_is_still_found_when_digits_touch_it() -> None:
    assert matches("zorblat", "zorblat2")
    assert matches("zorblat", "2zorblat")
    assert matches("zorblat", "Zorblat2026 report")
    assert not matches("zorblat", "zorblatx")
