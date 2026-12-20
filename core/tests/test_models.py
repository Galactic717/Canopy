import pytest

from canopy_core.models import (
    Hardware,
    ModelRouter,
    Profile,
    Role,
    choose_profile,
    detect_hardware,
    load_manifest,
)


@pytest.mark.parametrize(
    "hw,expected",
    [
        (Hardware(ram_gb=8, apple_silicon=True), Profile.SMALL),
        (Hardware(ram_gb=16, apple_silicon=True), Profile.STANDARD),
        (Hardware(ram_gb=64, apple_silicon=True), Profile.MAX),
        (Hardware(ram_gb=32, apple_silicon=False, gpu_vram_gb=0), Profile.SMALL),
        (Hardware(ram_gb=32, apple_silicon=False, gpu_vram_gb=16), Profile.STANDARD),
        (Hardware(ram_gb=64, apple_silicon=False, gpu_vram_gb=24), Profile.MAX),
    ],
)
def test_choose_profile(hw, expected):
    assert choose_profile(hw) == expected


def test_detect_hardware_runs():
    hw = detect_hardware()
    assert hw.ram_gb > 0
    assert hw.gpu_vram_gb >= 0


def test_manifest_covers_every_role_on_every_profile():
    entries = load_manifest()
    ids = [e.id for e in entries]
    assert len(ids) == len(set(ids))
    for profile in Profile:
        router = ModelRouter(entries, profile)
        for role in Role:
            assert router.pick(role).id


def test_primary_beats_alternative():
    router = ModelRouter(load_manifest(), Profile.STANDARD)
    assert not router.pick(Role.HANDS).alternative
