[![CI](https://github.com/nangtani/blender-addon-tester/actions/workflows/ci.yml/badge.svg)](https://github.com/nangtani/blender-addon-tester/actions/workflows/ci.yml)
[![Weekly tests](https://github.com/nangtani/blender-addon-tester/actions/workflows/weekly.yml/badge.svg)](https://github.com/nangtani/blender-addon-tester/actions/workflows/weekly.yml)
[![codecov](https://codecov.io/gh/nangtani/blender-addon-tester/branch/master/graph/badge.svg)](https://codecov.io/gh/nangtani/blender-addon-tester)

# blender-addon-tester

## Background

[Blender](https://blender.org) can be extended with python addons. 

When an addon is released, it's developed to work with the current version of Blender.  
But over time as Blender releases new versions, the Blender API changes, leading to the addon to eventually breaking and stop working.

Currently there's no native testing environment that:  
* Allows an addon to be tested against multiple versions of blender and multiple OSs (ubuntu, windows and macosx)
* Used an industry standard of testing, i.e. `pytest`
* Plugs into a continuous integration tool, i.e. Github Actions
* Ability to test a passing addon against the nightly builds, to catch API breaks as close to when they happen
* Code coverage of the addon. Used to assess comprehensiveness of the tests.

## What does blender-addon-tester do

This python module allows command line `pytest`ing to be performed on different versions of blender. It will:
- download and maintain different versions of blender locally.    
- install the addon under test into a location accessible by the respective version of blender.   
- execute a series of tests, by default, located in the `tests` directory. These tests are written in the `pytest` format.  

Once the addon has been completed and the tests have been written, they are checked in to github.   
They can be run against a continuous integration tool.   
This repo is tested with Github Actions, see `.github/workflows/ci.yml` for an example.    

## Usage

It can be confusing with blender as it has an internal version of python that is different from the system python.   
`blender-addon-tester` is install to the system python and is used to call different versions of blender.   
It is inside this instance of blender that the addon under test gets installed.

`blender-addon-tester` can be install from pypi:  
```batch
pip install blender-addon-tester
```

Then it can be called from any script:  
```
    import blender_addon_tester as BAT
    BAT.test_blender_addon(addon_path=addon, blender_revision=blender_rev)
```

Once called, it will  
* Check to see if the version of blender is present in the cache location, if not it will download that version of blender and install it to the cache location, installing all the extra python modules required to enable pytest-ing and coverage.
* It will install the addon to the version of blender
* It will run all the tests, default `tests` directory, but this can be explicitly set. \it will report a pass or failure.  This result is written to be capturable by CI tools.
* It will also report to coverage of the test.  This coverage can be amalgamated across all versions to get a full idea of testing.

Online continuous integration and code coverage need to be setup explicitly. 

## pytest

Example output of a successful `pytest`.

```
============================= test session starts =============================
platform win32 -- Python 3.7.4, pytest-5.4.1, py-1.8.1, pluggy-0.13.1 -- C:\blender\blender-2.93\blender.exe
cachedir: .pytest_cache
rootdir: C:\blender\blender-fake-addon
plugins: cov-2.8.1
collected 2 items

tests/test_version.py::test_versionID_pass PASSED                         [ 50%]
tests/test_version.py::test_versionID_fail PASSED                         [100%]

========================== 2 passed in 0.20 seconds ===========================
```

Example of a failing `pytest`.

```
_____________________________ test_versionID_pass ______________________________
bpy_module = 'fake_addon'
    def test_versionID_pass(bpy_module):
        expect_version = (1, 0, 1)
        return_version = get_version(bpy_module)
>       assert  expect_version == return_version
E       assert (1, 0, 1) == (0, 0, 1)
E         At index 0 diff: 1 != 0
E         Use -v to get the full diff
tests/test_pytest.py:11: AssertionError
====================== 1 failed, 1 passed in 0.08 seconds ======================
```

## Operational

To see a working addon environment checkout this repo.  In the sub directory `examples\testing-fake-addon`, it contains a dummy addon that can be used to verify that the whole environment is setup correctly.
```
cd examples\testing-fake-addon
test_addon_blender.py fake_addon 3.2
```
However it is better to use this module with an addon in a different repo.  Check out this repo for that example, [fake_addon](https://github.com/nangtani/blender-fake-addon)

## Projects using `blender-addon-tester`
- [fake_addon](https://github.com/nangtani/blender-fake-addon)
- [blender-import-lwo](https://github.com/nangtani/blender-import-lwo)
- [ba_io_scene_obj](https://github.com/nangtani/ba_io_scene_obj)
- [gmic-blender](https://github.com/myselfhimself/gmic-blender)

## Code checks

The code is formatted with `black`, and checked with `ruff`, `pyflakes` and `mypy`. CI runs the same checks:

```
pip install . -r requirements-lint.txt
make lint
```

`make format` applies `black` and the fixes that `ruff` can make itself.

## Releases
### v0.12.2
- A failed or stalled download is retried, on the other server first, #12

### v0.12.1
- Fixed pytest not being installed into Blender on a clean machine, #37
- The newest patch release is now used, i.e. 4.5.18 and not 4.5.9
- Fixed the ARM build being downloaded on x64 Windows
- Fixed Blender not being found on macOS
- Works on Python 3.12 and later
- Downloads are checked against Blender's published checksums, and fall back to download.blender.org if the mirror is down
- The cache directory is named after the exact Blender version, so older cached copies can be deleted

### v0.10
- Add support for 3.4
- Add support for 3.5
- Bumped all the github actions revs
- Added support for github actions release

### v0.9
- Add support for 3.1
- Add support for 3.2
- Add support for 3.3
- Move to python3.10 on CI

### v0.8
- Needed to updated how the blender packages got fetch from the server (again)
- Fixed the non-default addon directory option, #26
- Break out the addon directory setup from the addon install
- Deprecated 2.79, which removes any dependency on python3.5
- Deprecated 2.80

### v0.7
- Re-do how the most recent version of Blender is fetched as the format used on the server has changed.
- Deprecated 2.78.

### v0.6
- Added PYTEST_ARGS on the config option
- Need a separate PYTHONPATH for the scripts directory that the addon uses for helper scripts:  
`addon_helper = os.environ.get("ADDON_TEST_HELPER", None)`

### v0.5
- Fix Blender rev edit bug

### v0.4
- Introduce per Blender rev addons support

### v0.3
- New release required due to repo migration

### v0.2
- Added default cache location if not specified
- Deleted built-in addon from reference Blender if testing a new version of the addon
- Updated setup.py to remove unnecessary modules needed for blender-addon-tester to work.
- Updated documentation

### v0.1
- Initial check-in to PyPI
- Working against GitHub Actions
- Working against Travis CI


