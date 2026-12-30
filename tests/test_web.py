"""The web page: what is served at the base address, and the rules that keep it safe."""

import re
from pathlib import Path

import pytest

from app import config as C

WEB = Path(__file__).parent.parent / "app" / "web"


def test_the_base_address_serves_the_page(client):
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Drive RAG</title>" in response.text
    assert '<script src="/static/app.js" defer></script>' in response.text
    assert '<link rel="stylesheet" href="/static/styles.css">' in response.text


def test_the_page_allows_scripts_and_styles_only_from_the_service_itself(client):
    policy = client.get("/").headers["content-security-policy"]

    assert "default-src 'none'" in policy  # nothing is loaded unless a line below allows it
    assert "script-src 'self'" in policy
    assert "style-src 'self'" in policy
    assert "connect-src 'self'" in policy  # the page may call this API and nothing else
    assert "frame-ancestors 'none'" in policy  # no other site can show the page inside a frame
    assert "unsafe" not in policy


def test_the_page_has_no_script_or_style_written_into_the_html():
    # the policy above blocks these, so one that slipped in would silently not run
    html = (WEB / "index.html").read_text()

    assert not re.search(r"<script(?![^>]*\bsrc=)", html)
    assert "<style" not in html
    assert not re.search(r"\sstyle\s*=", html)
    assert not re.search(r"\son[a-z]+\s*=", html)
    assert not re.search(r"""(?:src|href)=["'](?:https?:)?//""", html)  # nothing from another site


def test_the_stylesheet_loads_nothing():
    # A font or picture named in the stylesheet would be fetched by the browser. The policy above
    # blocks every address but the service's own, so the look would break without any error.
    css = (WEB / "styles.css").read_text()

    assert "url(" not in css
    assert "@import" not in css


@pytest.mark.parametrize(
    ("name", "kind"),
    [("app.js", "text/javascript"), ("styles.css", "text/css"), ("favicon.svg", "image/svg+xml")],
)
def test_the_files_of_the_page_are_served_with_their_type(client, name, kind):
    response = client.get(f"/static/{name}")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(kind)
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "name", ["index.html", "config.py", "..%2fconfig.py", "%2e%2e%2fmain.py", "app.js.map"]
)
def test_no_other_file_can_be_fetched(client, name):
    assert client.get(f"/static/{name}").status_code == 404


def test_the_script_never_puts_text_on_the_page_as_html():
    # File names, excerpts and answers come from documents and from the model. Written with
    # textContent they stay text; any of the calls below would let them become markup or script.
    script = (WEB / "app.js").read_text()

    for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert risky not in script


def test_the_script_has_no_pattern_that_slows_down_on_a_long_answer():
    # A pattern such as /\\s+$/ starts again at every space of a long run of spaces, so the work
    # grows with the square of the length. The answer comes from the model and has no length
    # limit, so one such pattern lets a document freeze the reader's browser tab.
    script = (WEB / "app.js").read_text()

    assert not re.search(r"[+*]\$/", script)


def test_the_page_opens_without_a_key_while_the_api_still_asks_for_one(client, monkeypatch):
    monkeypatch.setattr(C, "API_KEY", "s3cret-key")

    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/documents").status_code == 401


def test_the_script_keeps_the_api_key_out_of_browser_storage():
    script = (WEB / "app.js").read_text()

    assert "localStorage" not in script
    assert "sessionStorage" not in script
    assert "document.cookie" not in script
