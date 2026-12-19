"""Native framing, session and packaging tests. All browser and service IDs are made up."""

import io
import json
import os
import socket
import subprocess
import sys
import uuid
import zipfile

import pytest

from . import build, loopback
from .fixture import BASE, MemoryZone
from .probe import Canary, Halt, Outcome, candidate, run
from .readers import host
from .session_fixture import offline_session


def ticket(c):
    return {"cmd": "start", "nonce": c.nonce, "folder": "Inbox", "title": c.title, "url": c.url}


def test_standalone_command_never_probes_inherited_settings(tmp_path):
    sentinel = tmp_path / "untouchable"
    env = {**os.environ, "LOCALAPPDATA": str(sentinel), "_SKYFOLD_TEST_DATA_DIR": str(sentinel)}
    script = """
import os, runpy, sys
from pathlib import Path
original = Path(os.environ['_SKYFOLD_TEST_DATA_DIR'])
touches = []
def audit(event, args):
    if event in ('open', 'os.mkdir', 'os.listdir', 'os.scandir') and args and isinstance(args[0], str):
        if Path(args[0]).is_relative_to(original):
            touches.append(event)
            raise AssertionError('inherited profile accessed')
sys.addaudithook(audit)
runpy.run_module('experiments.bookmarks.probe', run_name='__main__')
assert Path(os.environ['_SKYFOLD_TEST_DATA_DIR']) == original and not touches
"""
    proc = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, env=env,
                          cwd=build.HERE.parents[1], timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert b"Create attempts: 1" in proc.stdout and not sentinel.exists()


def exchange(path, *messages):
    src, dst = io.BytesIO(), io.BytesIO()
    for message in messages:
        host.write_message(src, message)
    src.seek(0)
    loopback.serve(src, dst, path)
    dst.seek(0)
    return list(iter(lambda: host.read_message(dst), None))


def test_full_native_frames_and_skyfold_html_without_network(tmp_path, monkeypatch):
    def forbidden(*_args):
        pytest.fail("A local test attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    c = Canary(uuid.uuid4().hex)
    read = {"cmd": "read", "nonce": c.nonce}
    first, same, changed, last = exchange(tmp_path / "db", ticket(c), read, dict(read, cmd="simulate-rename"), read)
    assert first == same and changed == last
    assert first["offline"] and first["ok"] and changed["offline"] and changed["ok"]
    assert first["recordName"] == changed["recordName"] == c.record_name
    assert first["tag"] != changed["tag"] and first["writes"] == changed["writes"] == 1
    assert first["title"] == c.title and changed["title"] == c.renamed
    assert first["url"] == changed["url"] == c.url
    assert c.folder in changed["html"] and changed["html"].count("<DT><A ") == 1
    assert f">{c.renamed}</A>" in changed["html"]


@pytest.mark.parametrize("bad", [
    {"cmd": "delete"}, {"folder": "Other"}, {"title": "Real link"}, {"url": "https://private.invalid"},
    {"api": "https://example.com"}, {"cmd": "read"}, {"nonce": None}, {"account": "other"},
])
def test_loopback_refuses_extra_fields_without_echo_or_journal(tmp_path, bad):
    c = Canary(uuid.uuid4().hex)
    path = tmp_path / "db"
    assert exchange(path, ticket(c) | bad) == [{"ok": False, "offline": True, "error": "invalid-trial"}]
    assert not path.exists()


def test_scope_bound_to_pipe(tmp_path):
    c = Canary(uuid.uuid4().hex)
    ok, rejected = exchange(tmp_path / "db", ticket(c), {"cmd": "read", "nonce": uuid.uuid4().hex},
                            {"cmd": "read", "nonce": c.nonce})
    assert ok["ok"] and not rejected["ok"] and "html" not in rejected


def test_pyicloud_stack_has_only_fake_transport_and_blocks_replays(tmp_path):
    c = Canary(uuid.uuid4().hex)
    service = MemoryZone(c)
    with offline_session(service) as port:
        session = port.api.session
        assert not session.trust_env and list(session.adapters) == [BASE + "/"]
        assert not session.cookies
        assert run(port, c, tmp_path / "db", millis=1790000000000) is Outcome.PRESENT
        assert session.adapters[BASE + "/"].calls == ["zone", "zone", "modify", "zone", "zone"]
        with pytest.raises(Halt):
            port.create_once(candidate(c, service.parent, 1790000000000))
        session.trust_env = True
        with pytest.raises(Halt):
            port.snapshot()
        assert service.writes == 1


@pytest.mark.parametrize("fault", ["extra", "method", "id", "parent", "title", "url", "timestamp"])
def test_transport_rejects_changes_to_only_allowed_request(fault):
    c = Canary(uuid.uuid4().hex)
    service = MemoryZone(c)
    with offline_session(service) as port:
        body = candidate(c, service.parent, 1790000000000)
        op = body["operations"][0]
        if fault == "extra":
            body["operations"].append(op)
        elif fault == "method":
            op["operationType"] = "forceUpdate"
        elif fault == "id":
            op["record"]["recordName"] = "unrelated"
        else:
            key = {"parent": "ParentFolder", "title": "Title", "url": "URL", "timestamp": "DateAdded"}[fault]
            op["record"]["fields"][key]["value"] = "wrong"
        with pytest.raises(Halt):
            port.create_once(body)
        assert service.writes == 0


def test_lab_is_separate_and_only_uses_local_assets(tmp_path):
    build.build(tmp_path / "one")
    build.build(tmp_path / "two")
    source = tmp_path / "one"
    archive = "Skyfold-Bookmark-Lab.zip"
    assert (source / archive).read_bytes() == (tmp_path / "two" / archive).read_bytes()
    with zipfile.ZipFile(source / archive) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["permissions"] == ["bookmarks", "storage"]
        assert not ({"key", "host_permissions", "content_scripts", "externally_connectable"} & manifest.keys())
        assert "connect-src 'none'" in manifest["content_security_policy"]["extension_pages"]
        script = b"".join(z.read(f) for f in z.namelist() if f.endswith(".js"))
        for forbidden in (b".getTree(", b".remove(", b".removeTree(", b"sendNativeMessage", b".innerHTML",
                          b"fetch(", b"XMLHttpRequest", b"chrome.storage.sync", b"com.skyfold.bookmarks"):
            assert forbidden not in script
    page = (source / "Skyfold-Bookmark-Lab.html").read_text(encoding="utf-8")
    assert "connect-src 'none'" in page and "unsafe-inline" not in page
    assert '<script src=' not in page and 'href="style.css"' not in page
    assert build.digest(page.split("<script>")[1].split("</script>")[0]) in page
    assert build.digest(page.split("<style>")[1].split("</style>")[0]) in page
    with pytest.raises(FileExistsError):
        build.build(source)
