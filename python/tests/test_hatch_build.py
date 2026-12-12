"""The build hook refuses platforms without a wheel instead of building for hours (#1485)."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

from _repo import ROOT, needs_repo

pytestmark = needs_repo

GLIBC = ["manylinux_2_39_x86_64", "manylinux_2_17_x86_64", "linux_x86_64"]
MUSL = ["musllinux_1_2_x86_64", "linux_x86_64"]
OLD_GLIBC = ["manylinux_2_12_x86_64", "linux_x86_64"]


class _Interface:
    """hatchling's `BuildHookInterface`, as far as the hook uses it (`root`)."""

    def __init__(self, root, *args):
        self.root = root


@pytest.fixture(scope="module")
def hook():
    # The hook runs inside hatchling's build environment. The dev environment
    # has no hatchling, so a stand-in for its interface keeps these tests
    # running (#3716); `packaging`, hatchling's own dependency, is there.
    stubs = {}
    if importlib.util.find_spec("hatchling") is None:
        interface = types.ModuleType("hatchling.builders.hooks.plugin.interface")
        interface.BuildHookInterface = _Interface  # type: ignore[attr-defined]
        stubs["hatchling.builders.hooks.plugin.interface"] = interface
        for name in (
            "hatchling",
            "hatchling.builders",
            "hatchling.builders.hooks",
            "hatchling.builders.hooks.plugin",
        ):
            stubs[name] = types.ModuleType(name)
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        path = ROOT / "python" / "hatch_build.py"
        spec = importlib.util.spec_from_file_location("hatch_build", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
    return module


@pytest.mark.parametrize(
    ("plat", "machine", "tags"),
    [
        ("linux", "x86_64", GLIBC),
        ("linux", "aarch64", ["manylinux_2_17_aarch64", "linux_aarch64"]),
        ("darwin", "arm64", ["macosx_14_0_arm64"]),
    ],
)
def test_the_platforms_with_a_wheel_build(hook, plat, machine, tags):
    assert hook.no_wheel_message(plat, machine, tags) is None


@pytest.mark.parametrize(
    ("plat", "machine"), [("win32", "AMD64"), ("darwin", "x86_64"), ("linux", "riscv64")]
)
def test_the_others_get_a_message_naming_the_way_out(hook, plat, machine):
    message = hook.no_wheel_message(plat, machine, [])
    assert message is not None
    assert plat in message and "SVERIFY_BUILD_FROM_SOURCE=1" in message and "elan" in message


@pytest.mark.parametrize("tags", [MUSL, OLD_GLIBC], ids=["musl", "old-glibc"])
def test_linux_without_the_manylinux_floor_gets_the_message(hook, tags):
    """The manylinux wheel doesn't install on musl or an older glibc, so pip
    falls back to the sdist: refused, not built (#3716)."""
    message = hook.no_wheel_message("linux", "x86_64", tags)
    assert message is not None
    assert "glibc 2.17" in message and "musl" in message
    assert "SVERIFY_BUILD_FROM_SOURCE=1" in message


def _initialize(hook, monkeypatch, tmp_path, version, plat, machine, env=None, tags=GLIBC):
    monkeypatch.setattr(sys, "platform", plat)
    monkeypatch.setattr(hook.platform, "machine", lambda: machine)
    monkeypatch.setattr(hook.tags, "platform_tags", lambda: iter(tags))
    # No lake: a build that passes the refusal stops at the lookup, never runs one.
    monkeypatch.setattr(hook.shutil, "which", lambda _: None)
    monkeypatch.setenv("HOME", str(tmp_path))
    for k in ("SVERIFY_BUILD_FROM_SOURCE", "SVERIFY_PREBUILT_CHECKER", "SVERIFY_PREBUILT_CHECK"):
        monkeypatch.delenv(k, raising=False)
    if env:
        monkeypatch.setenv(*env)
    here = str(Path(__file__).parent)
    h = hook.LakeBuildHook(here, {}, None, None, here, "wheel")
    build_data = {"force_include": {}}
    h.initialize(version, build_data)
    return build_data


def test_a_wheel_build_stops_before_lake_on_windows(hook, monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="no wheel for win32"):
        _initialize(hook, monkeypatch, tmp_path, "standard", "win32", "AMD64")


def test_a_wheel_build_stops_before_lake_on_musl(hook, monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="no wheel for linux on x86_64 without glibc"):
        _initialize(hook, monkeypatch, tmp_path, "standard", "linux", "x86_64", tags=MUSL)


def test_the_variable_asks_for_the_build(hook, monkeypatch, tmp_path):
    # Past the refusal, the musl build goes on and looks for lake.
    with pytest.raises(RuntimeError, match="needs `lake`"):
        _initialize(
            hook,
            monkeypatch,
            tmp_path,
            "standard",
            "linux",
            "x86_64",
            ("SVERIFY_BUILD_FROM_SOURCE", "1"),
            tags=MUSL,
        )


def test_a_glibc_linux_build_goes_on_to_lake(hook, monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="needs `lake`"):
        _initialize(hook, monkeypatch, tmp_path, "standard", "linux", "x86_64")


def test_an_editable_install_is_not_refused(hook, monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="needs `lake`"):
        _initialize(hook, monkeypatch, tmp_path, "editable", "win32", "AMD64")


def test_windows_gets_its_tag(hook, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(hook.platform, "machine", lambda: "AMD64")
    assert hook.platform_tag() == "win_amd64"


def test_the_old_prebuilt_variable_names_the_new_one(hook, monkeypatch, tmp_path):
    """0.9.0 renamed `SVERIFY_PREBUILT_CHECK` (#2081, #2577): set, it stops
    the build and names `SVERIFY_PREBUILT_CHECKER`."""
    with pytest.raises(RuntimeError, match="set SVERIFY_PREBUILT_CHECKER"):
        env = ("SVERIFY_PREBUILT_CHECK", "/x")
        _initialize(hook, monkeypatch, tmp_path, "editable", "darwin", "arm64", env)
