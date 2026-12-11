"""Hardening H13: desktop app expiry as a build-time setting."""

import json
from datetime import date

import pytest

from src.build_info import BUILD_INFO_FILENAME, is_expired, read_expiry, write_build_info


class TestWriteAndRead:
    def test_date_round_trip(self, tmp_path):
        path = write_build_info(tmp_path, "2027-03-31")
        assert path.name == BUILD_INFO_FILENAME
        assert read_expiry(tmp_path) == date(2027, 3, 31)

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_no_date_means_no_expiry(self, tmp_path, value):
        write_build_info(tmp_path, value)
        assert json.loads((tmp_path / BUILD_INFO_FILENAME).read_text())["expires_on"] is None
        assert read_expiry(tmp_path) is None

    def test_missing_file_means_no_expiry(self, tmp_path):
        assert read_expiry(tmp_path) is None

    @pytest.mark.parametrize("value", ["31/03/2027", "2027-13-01", "soon"])
    def test_invalid_date_stops_the_build(self, tmp_path, value):
        with pytest.raises(ValueError, match="STET_EXPIRES"):
            write_build_info(tmp_path, value)
        assert not (tmp_path / BUILD_INFO_FILENAME).exists()

    @pytest.mark.parametrize("content", ["not json", '{"expires_on": "2027-99-99"}', "[1, 2]"])
    def test_unreadable_file_means_no_expiry(self, tmp_path, content):
        (tmp_path / BUILD_INFO_FILENAME).write_text(content, encoding="utf-8")
        assert read_expiry(tmp_path) is None


class TestIsExpired:
    def test_last_valid_day_is_the_date_itself(self, tmp_path):
        write_build_info(tmp_path, "2027-03-31")
        assert not is_expired(tmp_path, date(2027, 3, 30))
        assert not is_expired(tmp_path, date(2027, 3, 31))
        assert is_expired(tmp_path, date(2027, 4, 1))

    def test_no_date_never_expires(self, tmp_path):
        write_build_info(tmp_path, None)
        assert not is_expired(tmp_path, date(2100, 1, 1))
        assert not is_expired(tmp_path / "missing", date(2100, 1, 1))
