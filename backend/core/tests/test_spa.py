import pytest


@pytest.fixture
def dist(tmp_path, settings):
    settings.FRONTEND_DIST = tmp_path
    return tmp_path


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/", "/?user=u002", "/plan/u002"])
def test_프론트_경로는_index_html_을_돌려준다(client, dist, path):
    (dist / "index.html").write_text("<div id=root></div>", encoding="utf-8")

    response = client.get(path)

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/html")
    assert b"<div id=root>" in b"".join(response.streaming_content)
    assert "no-cache" in response["Cache-Control"]


@pytest.mark.django_db
def test_빌드가_없으면_안내와_404(client, dist):
    response = client.get("/")

    assert response.status_code == 404
    assert "npm run dev" in response.content.decode()


@pytest.mark.django_db
def test_API_경로는_SPA_로_넘기지_않는다(client, dist):
    (dist / "index.html").write_text("<div id=root></div>", encoding="utf-8")

    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/nope").status_code == 404
