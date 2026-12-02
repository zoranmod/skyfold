"""Photos downloads ask for the whole file as a range from byte 0 (Range: bytes=0-), as icloudpd does:
Apple answers a plain GET for some older photos with 410 Gone, but sends the whole file for that.
Only a whole file is taken; anything else goes to the plain request, handled as before. (Issue #1.)
Fake responses only: no network, no account."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import requests

from skyfold.remote import ICloudRemote, RemoteResource


def _response(status: int, body: bytes, headers: dict | None = None) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = body
    r._content_consumed = True
    r.headers.update(headers or {})
    return r


class Session:
    """Answers by whether a Range header was sent; records every request."""

    def __init__(self, ranged, plain):
        self.ranged, self.plain, self.calls = ranged, plain, []

    def get(self, url, headers=None, **kwargs):
        rng = (headers or {}).get("Range")
        self.calls.append(rng)
        answer = self.ranged if rng else self.plain
        if isinstance(answer, Exception):
            raise answer
        return answer


def _remote(session: Session) -> ICloudRemote:
    from pyicloud.common.cloudkit.client import _CloudKitHTTP

    http = _CloudKitHTTP("https://example.invalid", session, {})
    client = SimpleNamespace(_http=http, download_asset_stream=http.get_stream)
    return ICloudRemote(SimpleNamespace(photos=SimpleNamespace(private_client=SimpleNamespace(_client=client))))


def _get(remote: ICloudRemote, tmp_path) -> bytes:
    dest = tmp_path / "IMG_0001.JPG"
    seen = []
    remote.download(RemoteResource("original", "IMG_0001.JPG", 6, "https://cdn.invalid/a", False), dest, seen.append)
    assert sum(seen) == dest.stat().st_size
    return dest.read_bytes()


def test_an_old_photo_gone_for_a_plain_get_comes_with_a_ranged_one(tmp_path):
    s = Session(_response(206, b"photo!", {"Content-Range": "bytes 0-5/6"}), _response(410, b"Gone"))
    assert _get(_remote(s), tmp_path) == b"photo!"
    assert s.calls == ["bytes=0-"]  # the plain request is not needed


def test_a_200_to_the_ranged_request_is_the_whole_file(tmp_path):
    s = Session(_response(200, b"photo!"), _response(200, b"never"))
    assert _get(_remote(s), tmp_path) == b"photo!"
    assert s.calls == ["bytes=0-"]


def test_a_part_of_the_file_is_never_taken_for_the_file(tmp_path):
    s = Session(_response(206, b"ph", {"Content-Range": "bytes 0-1/6"}), _response(200, b"photo!"))
    assert _get(_remote(s), tmp_path) == b"photo!"  # the plain request gave the whole file
    assert s.calls == ["bytes=0-", None]


@pytest.mark.parametrize("ranged", [_response(416, b""), _response(410, b"Gone"), _response(206, b"photo!"),
                                    requests.ConnectionError("reset")])
def test_anything_else_goes_to_the_plain_request(tmp_path, ranged):
    s = Session(ranged, _response(200, b"photo!"))
    assert _get(_remote(s), tmp_path) == b"photo!"
    assert s.calls == ["bytes=0-", None]


def test_a_plain_410_after_a_failed_ranged_request_is_still_an_error(tmp_path):
    s = Session(_response(410, b"Gone"), _response(410, b"Gone"))
    with pytest.raises(Exception, match="410"):
        _get(_remote(s), tmp_path)


def test_without_pyicloud_s_http_client_the_plain_request_is_used(tmp_path):
    seen = []
    client = SimpleNamespace(download_asset_stream=lambda url, chunk_size: (seen.append(url) or iter([b"photo!"])))
    remote = ICloudRemote(SimpleNamespace(photos=SimpleNamespace(private_client=SimpleNamespace(_client=client))))
    assert _get(remote, tmp_path) == b"photo!"
    assert seen == ["https://cdn.invalid/a"]
