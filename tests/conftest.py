"""Marks for tests that fail on one platform."""

import sys

import pytest

#: These expect '/' in keys; on Windows keys use the local separator.
_ISSUE = "https://github.com/i2mint/pydrivedol/issues/25"
_FAIL_ON_WINDOWS = (
    "test_folder_items.py::test_items_have_metadata_with_int_sizes",
    "test_folder_items.py::test_reader_metadata_comes_from_the_cached_listing",
    "test_wrapped.py::test_upload_maps_key_and_spares_the_colliding_file",
    "test_wrapped.py::test_upload_creates_new_file_under_mapped_path",
    "test_wrapped.py::test_get_url_maps_key_and_grants_on_the_right_file",
)


def pytest_collection_modifyitems(items):
    if sys.platform == "win32":
        for item in items:
            if item.nodeid.endswith(_FAIL_ON_WINDOWS):
                item.add_marker(pytest.mark.xfail(reason=_ISSUE))
