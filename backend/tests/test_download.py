import json

import pytest
from yt_dlp.utils import DownloadError

from app.pipeline import download as dl_mod
from app.pipeline import post as post_mod
from app.pipeline.download import detect_platform
from app.pipeline.post import parse_facebook, parse_twitter, parse_youtube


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
        ("https://www.facebook.com/NASA/posts/pfbid0aFz", "facebook"),
        ("https://fb.watch/abc/", "facebook"),
        ("https://example.com/video", None),
        ("https://notyoutube.com/watch", None),
        ("https://youtube.com.evil.com/watch", None),
        ("ftp://youtube.com/x", None),
        ("not a url", None),
    ],
)
def test_detect_platform(url, expected):
    assert detect_platform(url) == expected


@pytest.mark.parametrize("url,platform,error,expected", [
    ("https://x.com/a/status/1", "twitter", "No video could be found in this tweet", "post"),
    ("https://www.instagram.com/p/a/", "instagram", "No video formats found!", "post"),
    ("https://vm.tiktok.com/a/", "tiktok", "Unsupported URL: https://www.tiktok.com/@a/photo/1", "post"),
    ("https://www.facebook.com/a/posts/1", "facebook", "HTTP Error 404: Not Found", "post"),
    # A real video that fails must report the failure, not be analysed by its caption only
    ("https://www.facebook.com/reel/1", "facebook", "Cannot parse data", "error"),
    ("https://x.com/a/status/1", "twitter", "timed out", "error"),
    ("https://youtu.be/a", "youtube", "Video unavailable", "error"),
    # Never tries to find a video
    ("https://www.youtube.com/post/Ugk", "youtube", None, "post"),
    ("https://www.youtube.com/channel/UC1/community?lb=Ugk", "youtube", None, "post"),
    ("https://www.tiktok.com/@a/photo/1", "tiktok", None, "post"),
])
def test_links_without_video_are_read_as_posts(monkeypatch, tmp_path, url, platform, error, expected):
    def download_audio(*a):
        assert error, "should not look for a video"
        raise DownloadError(error)

    monkeypatch.setattr(dl_mod, "download_audio", download_audio)
    monkeypatch.setattr(post_mod, "fetch_post", lambda *a: "post")
    if expected == "post":
        assert dl_mod.download(url, platform, tmp_path, {}) == "post"
    else:
        with pytest.raises(DownloadError):
            dl_mod.download(url, platform, tmp_path, {})


def test_parse_twitter_uses_full_text_of_long_posts():
    note = {"note_tweet_results": {"result": {"text": "long &amp; complete"}}}
    data = {"tweetResult": {"result": {"rest_id": "1", "note_tweet": note}}}
    status = {"full_text": "long &amp;…", "user": {"name": "A"}, "quoted_status": {"full_text": "other"},
              "extended_entities": {"media": [{"media_url_https": "https://pbs.twimg.com/1.jpg"}]}}
    assert parse_twitter(data, status, "1") == {
        "text": "long & complete\n\nQuoted post by someone else: other", "uploader": "A",
        "images": ["https://pbs.twimg.com/1.jpg"]}
    assert parse_twitter({}, {"full_text": "short"}, "1")["text"] == "short"


def test_parse_facebook_takes_only_the_linked_post():
    def block(text, img):
        return '<script type="application/json">' + json.dumps({"message": {"ranges": [{"a": 1}], "text": text}, "photo_image": {
            "uri": img}, "icon": {"uri": "https://x.fbcdn.net/v/t39.30808-1/me.jpg"}}) + "</script>"

    page = ('<meta property="og:title" content="NASA" /><meta property="og:description" content="Cut..." />'
            + block("Whole text", "https://x.fbcdn.net/v/t39.30808-6/a.jpg?s=1") + block("Other", "https://x.fbcdn.net/v/t39.30808-6/b.jpg"))
    assert parse_facebook(page) == {"text": "Whole text", "uploader": "NASA",
                                    "images": ["https://x.fbcdn.net/v/t39.30808-6/a.jpg?s=1"]}
    photo_page = block("Caption", "https://x.fbcdn.net/icon.png") + block("", "https://x.fbcdn.net/v/t39.30808-6/c.jpg")
    assert parse_facebook(photo_page)["images"] == ["https://x.fbcdn.net/v/t39.30808-6/c.jpg"]
    assert parse_facebook(page.split("<script")[0])["text"] == "Cut..."


def test_parse_youtube_post():
    post = {"authorText": {"runs": [{"text": "Ch"}]}, "contentText": {"runs": [{"text": "a "}, {"text": "b"}]},
            "backstageAttachment": {"backstageImageRenderer": {"image": {"thumbnails": [{"url": "s"}, {"url": "l"}]}}}}
    page = "<script>var ytInitialData = " + json.dumps({"x": [{"backstagePostRenderer": post}]}) + ";</script>"
    assert parse_youtube(page) == {"text": "a b", "uploader": "Ch", "images": ["l"]}


def test_dead_youtube_server_is_swapped_for_reachable_backup(monkeypatch):
    up = {"rr5---sn-good.googlevideo.com", "www.example.com"}
    monkeypatch.setattr(dl_mod, "_reachable", lambda host, cache: host in up)
    dead = "https://rr5---sn-dead.googlevideo.com/videoplayback?mn=sn-dead%2Csn-good&fvip=5&sig=x"
    info = {"entries": [{"formats": [{"url": dead}, {"url": "https://www.example.com/a"}]}]}
    dl_mod.avoid_dead_servers(info)
    fmts = info["entries"][0]["formats"]
    assert fmts[0]["url"] == "https://rr5---sn-good.googlevideo.com/videoplayback?mn=sn-dead%2Csn-good&fvip=5&sig=x"
    assert fmts[1]["url"] == "https://www.example.com/a"


def test_parse_twitter_expands_short_links_and_drops_media_link():
    status = {"full_text": "Source: https://t.co/abc https://t.co/pic",
              "entities": {"urls": [{"url": "https://t.co/abc", "expanded_url": "https://who.int/report"}]},
              "extended_entities": {"media": [{"url": "https://t.co/pic", "media_url_https": "https://pbs/x.jpg"}]}}
    assert parse_twitter({}, status, "1")["text"] == "Source: https://who.int/report"
