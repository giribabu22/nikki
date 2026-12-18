from pathlib import Path

from conftest import windows_only_tests

TESTS = Path(__file__).resolve().parent


def test_windows_only_entries_are_real_test_files_listed_once_in_order():
    names = windows_only_tests()
    assert names == sorted(set(names))
    for name in names:
        assert name.startswith("test_") and name.endswith(".py"), name
        assert (TESTS / name).is_file(), f"{name} is listed in windows_only.txt but no longer exists"
