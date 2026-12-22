import contextlib
import hashlib
import os
import sys
import types

import pytest
import requests

from blender_addon_tester import get_blender

NLUUG, BLENDER_ORG = get_blender.RELEASE_URLS

LISTING_45 = [
    f"blender-4.5.{patch}-{build}"
    for patch in (1, 18, 9)
    for build in (
        "linux-x64.tar.xz",
        "macos-arm64.dmg",
        "macos-x64.dmg",
        "windows-arm64.msi",
        "windows-arm64.zip",
        "windows-x64.msi",
        "windows-x64.zip",
    )
] + ["blender-4.5.18.sha256", "../"]


class Response:
    def __init__(self, content=b"", status=200):
        self.content = content
        self.text = content.decode()
        self.status = status

    def raise_for_status(self):
        if self.status != 200:
            raise requests.HTTPError(str(self.status))

    def iter_content(self, chunk_size):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


@pytest.fixture
def web(monkeypatch):
    """Fake web: a dict of url to page content. Every other url is a 404."""
    pages: dict = {}
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        return Response(pages[url]) if url in pages else Response(status=404)

    monkeypatch.setattr(get_blender.requests, "get", get)
    pages["requested"] = requested
    return pages


def listing(names):
    return "".join(f'<a href="{name}">{name}</a>' for name in names).encode()


@pytest.mark.parametrize(
    "platform, machine, expected",
    [
        ("linux", "x86_64", "linux-x64.tar.xz"),
        ("win32", "AMD64", "windows-x64.zip"),
        ("win32", "ARM64", "windows-arm64.zip"),
        ("darwin", "arm64", "macos-arm64.dmg"),
        ("darwin", "x86_64", "macos-x64.dmg"),
    ],
)
def test_newest_patch_for_each_platform(web, platform, machine, expected):
    web[f"{NLUUG}Blender4.5/"] = listing(LISTING_45)
    url, _ = get_blender.getSuffix("4.5", platform, machine)
    assert url == f"{NLUUG}Blender4.5/blender-4.5.18-{expected}"
    assert web["requested"] == [f"{NLUUG}Blender4.5/"]


def test_exact_version(web):
    web[f"{NLUUG}Blender4.5/"] = listing(LISTING_45)
    assert "blender-4.5.1-" in get_blender.getSuffix("4.5.1", "linux")[0]


def test_letter_release_and_old_names(web):
    names = [
        "blender-2.82a-macOS.dmg",
        "blender-2.82-macOS.dmg",
        "blender-2.82a-windows32.zip",
        "blender-2.82a-windows64.zip",
    ]
    web[f"{NLUUG}Blender2.82/"] = listing(names)
    # There is no ARM build this old, macOS can run the Intel one
    assert get_blender.getSuffix("2.82", "darwin", "arm64")[0].endswith(
        "/blender-2.82a-macOS.dmg"
    )
    assert get_blender.getSuffix("2.82", "win64")[0].endswith(
        "/blender-2.82a-windows64.zip"
    )


def test_falls_back_to_blender_org(web):
    web[f"{BLENDER_ORG}Blender4.5/"] = listing(LISTING_45)
    assert get_blender.getSuffix("4.5", "linux")[0].startswith(BLENDER_ORG)


def test_daily_build(web):
    link = "https://cdn.builder.blender.org/download/daily/blender-9.9.0-alpha+main.0123456789ab-linux.x86_64-release.tar.xz"
    web[get_blender.DAILY_URL] = listing([link + ".sha256", link])
    assert get_blender.getSuffix("9.9", "linux")[0] == link
    assert (
        get_blender.get_cache_version(link)
        == "9.9.0-alpha+main.0123456789ab-linux.x86_64-release"
    )


def test_cache_version_of_a_release():
    url = f"{NLUUG}Blender4.5/blender-4.5.18-linux-x64.tar.xz"
    assert get_blender.get_cache_version(url) == "4.5.18"


def test_not_found(web):
    with pytest.raises(Exception, match="Unable to find Blender 4.5 for linux x64"):
        get_blender.getSuffix("4.5", "linux")


@pytest.mark.parametrize("good", [True, False])
def test_download_checks_sha256(web, tmp_path, good):
    name = "blender-4.5.18-linux-x64.tar.xz"
    url = f"{NLUUG}Blender4.5/{name}"
    web[url] = b"archive"
    digest = hashlib.sha256(b"archive" if good else b"other").hexdigest()
    web[f"{NLUUG}Blender4.5/blender-4.5.18.sha256"] = f"{digest}  {name}\n".encode()

    target = tmp_path / name
    if good:
        get_blender._download(url, str(target))
        assert target.read_bytes() == b"archive"
    else:
        with pytest.raises(Exception, match="Checksum mismatch"):
            get_blender._download(url, str(target))
        assert list(tmp_path.iterdir()) == []


def test_download_falls_back_to_the_other_server(web, tmp_path):
    name = "blender-4.5.18-linux-x64.tar.xz"
    web[f"{BLENDER_ORG}Blender4.5/{name}"] = b"archive"
    get_blender._download(f"{NLUUG}Blender4.5/{name}", str(tmp_path / name))
    assert (tmp_path / name).read_bytes() == b"archive"


def test_download_http_error(web, tmp_path):
    with pytest.raises(requests.HTTPError):
        get_blender._download(
            f"{NLUUG}Blender4.5/blender-4.5.18-linux-x64.tar.xz", str(tmp_path / "x")
        )
    assert list(tmp_path.iterdir()) == []


def test_macos_app_bundle_is_kept_whole(tmp_path, monkeypatch):
    """macOS can only run Blender from inside its .app bundle"""
    contents = tmp_path / "volume" / "Blender.app" / "Contents"
    python = contents / "Resources" / "4.5" / "python" / "bin" / "python3.11"
    for file in (contents / "MacOS" / "Blender", python):
        file.parent.mkdir(parents=True)
        file.touch()

    @contextlib.contextmanager
    def attached(path):
        yield [str(tmp_path / "volume")]

    monkeypatch.setitem(
        sys.modules, "dmglib", types.SimpleNamespace(attachedDiskImage=attached)
    )
    monkeypatch.setattr(
        get_blender, "_download", lambda url, filename: open(filename, "w").close()
    )
    monkeypatch.setattr(get_blender.subprocess, "run", lambda cmd, check: None)
    monkeypatch.setenv("BLENDER_CACHE", str(tmp_path / "cache"))

    dst = get_blender.getBlender(
        "4.5.18", f"{NLUUG}Blender4.5/blender-4.5.18-macos-arm64.dmg", False
    )
    assert os.listdir(tmp_path / "cache") == ["blender-4.5.18"]
    assert os.path.isfile(
        os.path.join(dst, "Blender.app", "Contents", "MacOS", "Blender")
    )
