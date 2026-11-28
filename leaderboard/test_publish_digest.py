"""Unit tests for the digest publish HTML rendering. Pure string-in/
string-out, no network -- GitHubPublisher itself is a thin API wrapper and
is exercised manually against the real API (see trending-cron rollout
notes), matching this repo's convention of not mocking requests for thin
network wrappers (c.f. fetch_trending_repos)."""

from publish_digest import (
    GitHubPublisher,
    markdown_to_html_body,
    render_digest_page,
    render_index_html,
)


def test_markdown_to_html_body_renders_headings():
    out = markdown_to_html_body("# Title\n\n## Section\n")
    assert "<h1>Title</h1>" in out
    assert "<h2>Section</h2>" in out


def test_markdown_to_html_body_renders_bullet_list_with_link():
    out = markdown_to_html_body("- [a/b](https://github.com/a/b) — composite 10/100\n")
    assert "<ul>" in out
    assert '<a href="https://github.com/a/b">a/b</a>' in out
    assert "composite 10/100" in out
    assert out.strip().endswith("</ul>")


def test_markdown_to_html_body_closes_list_before_paragraph():
    out = markdown_to_html_body("- item one\n\nplain paragraph\n")
    assert "</ul>\n<p>plain paragraph</p>" in out


def test_markdown_to_html_body_renders_whole_line_italic():
    out = markdown_to_html_body("_no scored repos in this window._")
    assert out == "<p><em>no scored repos in this window.</em></p>"


def test_markdown_to_html_body_escapes_html_special_chars():
    out = markdown_to_html_body("plain <script>alert(1)</script>")
    assert "<script>" not in out
    assert "&lt;script&gt;" in out


def test_render_digest_page_includes_date_and_body():
    out = render_digest_page("# repovet weekly trending digest\n", "2026-08-10")
    assert "2026-08-10" in out
    assert "<h1>repovet weekly trending digest</h1>" in out
    assert '<a href="index.html">' in out


def test_render_index_html_lists_dates_newest_first():
    out = render_index_html(["2026-08-03", "2026-08-10", "2026-07-27"])
    idx_10 = out.index("2026-08-10.html")
    idx_03 = out.index("2026-08-03.html")
    idx_27 = out.index("2026-07-27.html")
    assert idx_10 < idx_03 < idx_27


def test_render_index_html_dedupes_dates():
    out = render_index_html(["2026-08-10", "2026-08-10"])
    assert out.count("2026-08-10.html") == 1


def test_render_index_html_handles_empty_list():
    out = render_index_html([])
    assert "No digests published yet" in out


class _FakeResponse:
    status_code = 201
    text = ""


class _RecordingSession:
    def __init__(self):
        self.body = None

    def put(self, url, headers=None, json=None, timeout=None):
        self.body = json
        return _FakeResponse()


def test_put_file_sets_noreply_author_and_committer():
    session = _RecordingSession()
    publisher = GitHubPublisher("takowei/repovet", "tok", session=session)
    publisher.put_file("docs/x.html", "hi", "msg", None)
    expected = {
        "name": "takowei",
        "email": "186452654+takowei@users.noreply.github.com",
    }
    assert session.body["author"] == expected
    assert session.body["committer"] == expected


def test_non_http_link_schemes_are_not_rendered_as_anchors():
    from publish_digest import _inline_html

    for url in ("javascript:alert(1)", "data:text/html,x", "JAVASCRIPT:alert(1)", "//evil.test"):
        out = _inline_html(f"[click]({url})")
        assert "<a " not in out and "href" not in out


def test_http_and_https_links_still_render():
    from publish_digest import _inline_html

    assert '<a href="https://github.com/a/b">x</a>' in _inline_html("[x](https://github.com/a/b)")
    assert '<a href="http://example.test/">x</a>' in _inline_html("[x](http://example.test/)")


def test_index_ignores_malformed_dates_and_escapes():
    from publish_digest import render_index_html

    out = render_index_html(["2026-11-23", '"><script>alert(1)</script>', "x.html"])
    assert "<script>" not in out
    assert "2026-11-23.html" in out
