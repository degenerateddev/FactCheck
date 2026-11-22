import pytest

from app.pipeline.download import detect_platform


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"),
        ("https://youtu.be/dQw4w9WgXcQ", "youtube"),
        ("https://m.youtube.com/shorts/abc", "youtube"),
        ("https://www.tiktok.com/@user/video/123", "tiktok"),
        ("https://vm.tiktok.com/ZMabc/", "tiktok"),
        ("https://www.instagram.com/reel/Cabc/", "instagram"),
        ("https://x.com/user/status/123", "twitter"),
        ("https://twitter.com/user/status/123", "twitter"),
        ("https://example.com/video", None),
        ("https://notyoutube.com/watch", None),
        ("https://youtube.com.evil.com/watch", None),
        ("ftp://youtube.com/x", None),
        ("not a url", None),
    ],
)
def test_detect_platform(url, expected):
    assert detect_platform(url) == expected
