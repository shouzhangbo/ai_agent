from app.security.paths import safe_join
from app.security.urls import check_outbound_url


def test_url_allows_public_https():
    ok, _ = check_outbound_url("https://example.com/mcp")
    assert ok


def test_url_blocks_http_and_private_hosts():
    assert not check_outbound_url("http://example.com")[0]
    assert not check_outbound_url("https://127.0.0.1/x")[0]
    assert not check_outbound_url("https://169.254.169.254/latest")[0]
    assert not check_outbound_url("https://localhost/x")[0]
    assert not check_outbound_url("https://user:pass@example.com")[0]


def test_safe_join_blocks_traversal(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    assert safe_join(str(root), "a/b.txt").endswith("a/b.txt")
    assert safe_join(str(root), "../etc/passwd") is None
    assert safe_join(str(root), "/etc/passwd") is None
