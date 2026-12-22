import hashlib
import os
import platform as platform_module
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from glob import glob
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

CURRENT_MODULE_DIRECTORY = os.path.abspath(os.path.dirname(__file__))

# Stable releases, tried in order
RELEASE_URLS = [
    "https://ftp.nluug.nl/pub/graphics/blender/release/",
    "https://download.blender.org/release/",
]
# Daily builds, only used when no stable release matches
DAILY_URL = "https://builder.blender.org/download/daily/"

REQUEST_TIMEOUT = 60

ARCHIVE_EXTENSIONS = {
    "windows": (".zip",),
    "macos": (".dmg", ".zip", ".tar.gz"),
    "linux": (".tar.xz", ".tar.gz", ".tar.bz2"),
}


class ChecksumError(Exception):
    pass


def _normalise_platform(platform):
    if platform in ("win32", "win64", "cygwin"):
        return "windows"
    if platform == "darwin":
        return "macos"
    return "linux"


def _normalise_machine(machine):
    if machine.lower() in ("arm64", "aarch64"):
        return "arm64"
    return "x64"


def _version_key(version):
    """Sort key for a Blender version, so that 4.5.18 is newer than 4.5.9, and 2.82a newer than 2.82"""
    numbers, letter = re.match(r"([\d.]+)([a-z]?)", version).groups()
    return tuple(int(n) for n in numbers.strip(".").split(".")), letter


def _version_matches(version, requested):
    """True if 'version' is 'requested' or one of its patch releases. 4.5.1 does not match 4.5.18"""
    return re.match(re.escape(requested) + r"([a-z]?$|\.)", version) is not None


def _parse_archive_name(filename):
    """Returns the (version, platform, machine) of a Blender archive file name, or None if it is not one"""
    g = re.match(r"blender-(\d+\.\d+(?:\.\d+)?[a-z]?)[-+](.+)", filename)
    if not g:
        return None
    version, rest = g.group(1), g.group(2).lower()

    if "windows" in rest:
        platform = "windows"
    elif "macos" in rest or "darwin" in rest or "osx" in rest:
        platform = "macos"
    elif "linux" in rest:
        platform = "linux"
    else:
        return None

    if not rest.endswith(ARCHIVE_EXTENSIONS[platform]):
        return None
    if re.search(r"windows32|i686|i386", rest):
        machine = "x86"
    elif re.search(r"arm64|aarch64", rest):
        machine = "arm64"
    else:
        machine = "x64"
    return version, platform, machine


def _select_archive(links, blender_version, platform, machine):
    """Returns the newest link that matches, or None"""
    # Windows and macOS on ARM can run x64 builds, for the versions that have no ARM build
    machines = [machine]
    if machine == "arm64" and platform != "linux":
        machines.append("x64")

    candidates = []
    for link in links:
        parsed = _parse_archive_name(link.split("/")[-1])
        if not parsed:
            continue
        version, link_platform, link_machine = parsed
        if (
            link_platform == platform
            and link_machine in machines
            and _version_matches(version, blender_version)
        ):
            candidates.append(
                (_version_key(version), -machines.index(link_machine), link)
            )
    if not candidates:
        return None
    return max(candidates)[2]


def _fetch_links(url):
    page = requests.get(url, timeout=REQUEST_TIMEOUT)
    page.raise_for_status()
    soup = BeautifulSoup(page.text, features="html.parser")
    return [urljoin(url, a["href"]) for a in soup.find_all("a", href=True)]


def getSuffix(blender_version, platform=None, machine=None):
    """Finds the newest Blender archive for 'blender_version'

    :param blender_version: A series such as "4.5", or an exact version such as "4.5.3"
    :param platform: As given by sys.platform. Default: the current platform
    :param machine: As given by platform.machine(). Default: the current machine, or x64 for another platform
    :return: (url, nightly) tuple
    """
    if machine is None:
        machine = (
            platform_module.machine() if platform in (None, sys.platform) else "x64"
        )
    machine = _normalise_machine(machine)
    platform = _normalise_platform(platform or sys.platform)

    g = re.search(r"\d+\.\d+", blender_version)
    if not g:
        raise RuntimeError(
            f"Blender version cannot be guessed in the following string: {blender_version}"
        )
    rev = g.group(0)

    urls = [f"{url}Blender{rev}/" for url in RELEASE_URLS] + [DAILY_URL]
    problems = []
    for url in urls:
        print(f"FETCHING RELEASES FROM: {url}")
        try:
            links = _fetch_links(url)
        except requests.RequestException as e:
            print(f"Could not read {url}: {e}")
            problems.append(f"{url}: {e}")
            continue
        link = _select_archive(links, blender_version, platform, machine)
        if link:
            return link, False
        problems.append(f"{url}: no match")

    details = "\n\t".join(problems)
    raise Exception(
        f"Unable to find Blender {blender_version} for {platform} {machine}:\n\t{details}"
    )


def _expected_sha256(url):
    """Returns the checksum published next to a release archive, or None if there is not one"""
    folder, filename = url.rsplit("/", 1)
    version = _parse_archive_name(filename)[0]
    try:
        r = requests.get(f"{folder}/blender-{version}.sha256", timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
    except requests.RequestException:
        return None
    for line in r.text.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1].lstrip("*") == filename:
            return fields[0].lower()
    return None


def _download(url, filename):
    """Downloads a Blender archive, trying the other release server when a download fails"""
    urls = [url]
    for release_url in RELEASE_URLS:
        if url.startswith(release_url):
            urls += [
                other + url[len(release_url) :]
                for other in RELEASE_URLS
                if other != release_url
            ]
    # One more try each, for a server that only failed for a moment
    urls += urls

    first_error = None
    for candidate in urls:
        try:
            return _download_once(candidate, filename)
        except (requests.RequestException, ChecksumError) as e:
            print(f"Download of {candidate} failed: {e}")
            first_error = first_error or e
    raise first_error


def _download_once(url, filename):
    """Downloads to a temporary name first, so that a failed download is never mistaken for a good one"""
    print(f"Downloading {url}")
    partial = f"{filename}.part"
    sha256 = hashlib.sha256()
    with requests.get(url, stream=True, timeout=REQUEST_TIMEOUT) as r:
        r.raise_for_status()
        with open(partial, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                f.write(chunk)
                sha256.update(chunk)

    expected = _expected_sha256(url)
    if expected is None:
        print(f"No checksum is published for {filename}, skipping the check")
    elif expected != sha256.hexdigest():
        os.remove(partial)
        raise ChecksumError(
            f"Checksum mismatch for {url}: expected {expected}, got {sha256.hexdigest()}"
        )
    os.replace(partial, filename)


def get_cache_version(url):
    """Returns the exact version to name the cache directory after, so that "4.5" picks up new patch releases.
    Daily builds share a version number, so their whole archive name is used.
    """
    filename = url.split("/")[-1]
    if url.startswith(tuple(RELEASE_URLS)):
        return _parse_archive_name(filename)[0]
    return re.sub(r"^blender-|\.(zip|dmg|tar\.\w+)$", "", filename)


def findMacOSContentsParentDirectory(starting_path):
    cwd = os.getcwd()
    osx_mounted_contents_parent = None
    for root, dirs, files in os.walk(starting_path):
        if osx_mounted_contents_parent:
            break
        # print(f"root is {root}")
        if os.path.basename(root) == "Contents" and "blender.app" in root.lower():
            osx_mounted_contents_parent = os.path.realpath(os.path.dirname(root))
            print(
                "Found Contents parent", os.path.realpath(osx_mounted_contents_parent)
            )
            print("Contents of Contents/:", os.listdir(root))
            break
        path = root.split(os.sep)
        # print((len(path) - 1) * '---', os.path.basename(root))
        for file in files:
            # print(len(path) * '---', file)
            pass

    if not osx_mounted_contents_parent:
        print(
            f"Error, could not find some [bB]lender.app/Contents directory in downloaded dmg archive, under {starting_path}"
        )
        exit(1)

    os.chdir(cwd)

    return osx_mounted_contents_parent


def getBlender(blender_version, blender_zippath, nightly):
    """Downloads Blender v'blender_version'//'nightly' if not yet in cache. Returns a decompressed Blender release path."""
    print(
        f"About to try to download Blender {blender_version} from {blender_zippath} nightly: {nightly}"
    )
    remove = False
    cwd = os.getcwd()
    if "BLENDER_CACHE" in os.environ.keys():
        print(f"BLENDER_CACHE environment variable found {os.environ['BLENDER_CACHE']}")
        cache_path = os.path.expanduser(os.environ["BLENDER_CACHE"])
        if not os.path.exists(cache_path):
            print(f"Creating cache directory: {cache_path}")
            os.makedirs(cache_path)
        else:
            print(f"Cache directory already exists: {cache_path}")
    else:
        cache_path = ".."
    os.chdir(cache_path)

    cache_dir = os.getcwd()

    ext = ""
    if nightly == True:
        ext = "-nightly"
    dst = os.path.join(cache_dir, f"blender-{blender_version}{ext}")

    if os.path.exists(dst):
        if nightly == True or remove:
            print(f"Removing directory (nightly:{nightly}, remove:{remove}): {dst}")
            shutil.rmtree(dst)
        else:
            print(f"Blender {blender_version} (non-nightly) release found at: {dst}")
            os.chdir(cwd)
            return dst

    blender_zipfile = blender_zippath.split("/")[-1]

    is_osx_archive = False

    if not os.path.exists(blender_zipfile):
        _download(blender_zippath, blender_zipfile)

    if blender_zipfile.endswith("zip"):
        z = zipfile.ZipFile(blender_zipfile, "r")
        zfiles = z.namelist()
        zdir = zfiles[0].split("/")[0]
    elif blender_zipfile.endswith("dmg"):
        is_osx_archive = True
        from dmglib import attachedDiskImage

        with attachedDiskImage(blender_zipfile) as mounted_dmg:
            print(f"Mounted {blender_zipfile}")
            osx_mounted_contents_parent = findMacOSContentsParentDirectory(
                mounted_dmg[0]
            )
            print(
                f"Copying Blender out of mounted space from {osx_mounted_contents_parent} to {cache_dir}..."
            )
            # Keep the .app bundle whole: macOS may refuse to run Blender from outside of it
            app_dir = os.path.join(
                cache_dir, os.path.basename(osx_mounted_contents_parent)
            )
            shutil.rmtree(app_dir, ignore_errors=True)
            shutil.copytree(osx_mounted_contents_parent, app_dir, symlinks=True)
        os.chdir(cache_dir)
        zdir = os.path.join(app_dir, "Contents")
        print("DEBUG: zdir is:", zdir)
        print("DEBUG: is zdir a dir?", os.path.isdir(zdir))
    elif (
        blender_zipfile.endswith("tar.bz2")
        or blender_zipfile.endswith("tar.gz")
        or blender_zipfile.endswith("tar.xz")
    ):
        z = tarfile.open(blender_zipfile)
        zfiles = z.getnames()
        zdir = zfiles[0].split("/")[0]
    else:
        print(
            f"Error, unknown archive extension: {blender_zipfile}. Will not extract it."
        )
        exit(1)

    if not is_osx_archive:
        # Always unpack, a directory left by an interrupted run may be incomplete
        print(f"Unpacking {blender_zipfile}")
        z.extractall()
        z.close()

    if not is_osx_archive:
        # Some non-dmg archives may abnormally contain an OSX release
        # Example cases:
        # https://ftp.nluug.nl/pub/graphics/blender/release/Blender2.78/blender-2.78c-OSX_10.6-x86_64.zip
        # https://download.blender.org/release/Blender2.79/blender-2.79-macOS-10.6.tar.gz
        for zfile in zfiles:
            if re.search(r".*OSX.*|.lender\.app", zfile):
                print(
                    "Detected old-style type of MacOSX release: a .zip/.tar.gz archive (instead of .dmg) containing a directory."
                )
                is_osx_archive = True
                print("CWD IS:", os.getcwd())
                print("CWD listdir:", os.listdir())
                osx_extracted_contents_dir = os.path.join(
                    findMacOSContentsParentDirectory(os.getcwd()), "Contents"
                )
                print("contents dir:", osx_extracted_contents_dir)
                zdir = os.path.realpath(osx_extracted_contents_dir)
                print("new zdir:", zdir)
                break

    blender_archive = os.path.realpath(zdir)

    # Directories for MacOSX have a special structure, search for blender and python executables and change permissions
    if is_osx_archive:
        print("OSX DETECTED, current dir is:", os.getcwd())
        print("OSX DETECTED, files in current dir:", os.listdir("."))
        print("OSX DETECTED, files in zdir:", os.listdir(zdir))
        expected_executable_dir = os.path.realpath(os.path.join(zdir, "MacOS"))
        executable_path = glob(f"{expected_executable_dir}/*lender")
        if executable_path:
            executable_path = executable_path[0]
            print("Blender MacOS executable found at:", executable_path)
            print("Adding executable rights to MacOS blender binary file")
            os.chmod(
                executable_path,
                os.stat(executable_path).st_mode
                | stat.S_IXOTH
                | stat.S_IXGRP
                | stat.S_IXUSR,
            )
        else:
            print(
                "Error, Blender MacOS executable not found in directory:",
                expected_executable_dir,
                "glob result:",
                executable_path,
                "files in target directory:",
                os.listdir(expected_executable_dir),
            )
            exit(1)

        zfiles = []
        for root, directories, filenames in os.walk(zdir):
            for filename in filenames:
                zfiles.append(os.path.realpath(os.path.join(root, filename)))

    python = None
    for zfile in zfiles:
        if re.search("bin/python.exe", zfile) or re.search(
            r"bin/python\d\.\d+m?$", zfile
        ):
            python = os.path.realpath(zfile)
            print(f"Blender's bundled python executable was found: {python}")
            print("Adding executable rights to blender bundled python binary file")
            os.chmod(
                python,
                os.stat(python).st_mode | stat.S_IXOTH | stat.S_IXGRP | stat.S_IXUSR,
            )
            break
    if not python:
        print(
            "ERROR, Blender's bundled python executable could not be found within Blender's files"
        )
        exit(1)

    # A failure here must stop the run: 'dst' is only created once Blender is ready to be used
    subprocess.run([python, "-m", "ensurepip"], check=True)
    subprocess.run([python, "-m", "pip", "install", "-U", "pip"], check=True)
    subprocess.run(
        [
            python,
            "-m",
            "pip",
            "install",
            "--upgrade",
            "-r",
            os.path.join(CURRENT_MODULE_DIRECTORY, "blender_requirements.txt"),
            "-r",
            os.path.join(CURRENT_MODULE_DIRECTORY, "requirements.txt"),
        ],
        check=True,
    )

    shutil.rmtree("tests/__pycache__", ignore_errors=True)

    src = blender_archive
    if is_osx_archive:
        # Move the .app bundle that holds Contents/ into 'dst'
        src = os.path.dirname(blender_archive)
        os.mkdir(dst)
    print(f"Move {src} to {dst}")
    shutil.move(src, dst)
    # The archive is not needed again, and it is large
    os.remove(blender_zipfile)
    os.chdir(cwd)

    return dst


def get_blender_from_suffix(blender_version):
    print(
        f"Request to get Blender from suffix, with blender_version: {blender_version}"
    )

    blender_zipfile, nightly = getSuffix(blender_version)

    return getBlender(get_cache_version(blender_zipfile), blender_zipfile, nightly)


if __name__ == "__main__":
    if "cygwin" == sys.platform:
        print(
            "ERROR, do not run this under cygwin, run it under Linux and Windows cmd!!"
        )
        exit(1)

    if len(sys.argv) > 1:
        blender_rev = sys.argv[1]
    else:
        blender_rev = "2.92"

    if re.search("-", blender_rev):
        blender_rev, _ = blender_rev.split("-")

    get_blender_from_suffix(blender_rev)
