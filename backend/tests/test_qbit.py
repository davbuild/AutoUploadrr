from types import SimpleNamespace

import pytest

from app.uploader.qbit import _accepted


@pytest.mark.parametrize(
    "result, expected",
    [
        ("Ok.", True),
        ("Fails.", False),
        (SimpleNamespace(success_count=1, failure_count=0), True),   # qBittorrent 5.x
        (SimpleNamespace(success_count=0, failure_count=1), False),
        (SimpleNamespace(success_count=1, failure_count=1), False),
        ({"success_count": 1, "failure_count": 0}, True),
        (None, False),
    ],
)
def test_accepted(result, expected):
    assert _accepted(result) is expected
