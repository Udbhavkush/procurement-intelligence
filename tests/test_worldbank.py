import httpx
import pytest

from procurement.ingest import worldbank


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(worldbank.time, "sleep", lambda _: None)


def test_temporary_errors_are_retried():
    replies = iter([httpx.Response(503), httpx.Response(200, json={"ok": True})])
    assert worldbank.get_json(client(lambda _: next(replies)), "http://x", {}) == {"ok": True}


def test_client_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400)

    with pytest.raises(httpx.HTTPStatusError):
        worldbank.get_json(client(handler), "http://x", {})
    assert len(calls) == 1


def test_notices_never_request_contact_details():
    assert "contact" not in worldbank.NOTICE_FIELDS
    assert "notice_text" not in worldbank.NOTICE_FIELDS


def test_missing_notices_are_reported():
    reply = {"total": "100", "procnotices": [{"id": "1", "project_id": "P1"}]}
    with pytest.raises(worldbank.IncompleteDownload):
        worldbank.fetch_notices(client(lambda _: httpx.Response(200, json=reply)), "P1")


def test_unchanged_file_is_not_downloaded_again(tmp_path):
    def handler(request):
        if request.headers.get("if-none-match") == "v1":
            return httpx.Response(304)
        return httpx.Response(200, content=b"a,b\n1,2\n", headers={"etag": "v1"})

    for _ in range(2):
        path = worldbank.download(client(handler), "DS1", "f.csv", tmp_path)
        assert list(worldbank.read_csv(path)) == [{"a": "1", "b": "2"}]


def test_projects_are_collected_from_every_page():
    def handler(request):
        start = int(request.url.params["os"])
        ids = range(start, min(start + worldbank.PAGE, 1200))
        projects = {f"P{i}": {"id": f"P{i}"} for i in ids}
        return httpx.Response(200, json={"total": "1200", "projects": projects})

    assert len(worldbank.fetch_projects(client(handler))) == 1200
