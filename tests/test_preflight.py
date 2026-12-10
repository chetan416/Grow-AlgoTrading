"""Tests for growalgo.system.preflight — pass and fail paths for every check."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from growalgo.system.preflight import (
    GIB,
    MIB,
    CheckResult,
    SwapUsage,
    all_passed,
    check_architecture,
    check_free_disk,
    check_python_version,
    check_swap,
    parse_swapusage,
    run_preflight,
)


class TestArchitecture:
    def test_arm64_passes(self) -> None:
        assert check_architecture("arm64").ok

    @pytest.mark.parametrize("arch", ["x86_64", "i386", "", "aarch64"])
    def test_non_arm64_fails(self, arch: str) -> None:
        result = check_architecture(arch)
        assert not result.ok
        assert "expected arm64" in result.detail

    def test_this_machine_is_native_arm64(self) -> None:
        # Guards against the test suite itself running under Rosetta.
        assert check_architecture().ok


class TestPythonVersion:
    def test_minimum_passes(self) -> None:
        assert check_python_version((3, 12), minimum=(3, 12)).ok

    def test_newer_passes(self) -> None:
        assert check_python_version((3, 13), minimum=(3, 12)).ok

    def test_older_fails(self) -> None:
        assert not check_python_version((3, 11), minimum=(3, 12)).ok


class TestFreeDisk:
    def test_enough_space_passes(self, tmp_path: Path) -> None:
        assert check_free_disk(tmp_path, 10 * GIB, free_bytes=11 * GIB).ok

    def test_exact_threshold_passes(self, tmp_path: Path) -> None:
        assert check_free_disk(tmp_path, 10 * GIB, free_bytes=10 * GIB).ok

    def test_low_space_fails(self, tmp_path: Path) -> None:
        result = check_free_disk(tmp_path, 10 * GIB, free_bytes=2 * GIB)
        assert not result.ok
        assert "free=2.0 GiB" in result.detail

    def test_reads_real_volume(self, tmp_path: Path) -> None:
        assert check_free_disk(tmp_path, 0).ok


class TestSwapParsing:
    def test_parses_real_macos_output(self) -> None:
        text = "total = 9216.00M  used = 8476.56M  free = 739.44M  (encrypted)"
        swap = parse_swapusage(text)
        assert swap.total == 9216 * MIB
        assert swap.used == int(8476.56 * MIB)
        assert swap.free == int(739.44 * MIB)

    def test_parses_gigabyte_units(self) -> None:
        swap = parse_swapusage("total = 2.00G  used = 0.50G  free = 1.50G")
        assert swap.used == GIB // 2

    def test_zero_swap(self) -> None:
        swap = parse_swapusage("total = 0.00M  used = 0.00M  free = 0.00M")
        assert swap == SwapUsage(0, 0, 0)

    @pytest.mark.parametrize("text", ["", "garbage", "total = 1.00M used = 1.00M"])
    def test_rejects_unrecognised_output(self, text: str) -> None:
        with pytest.raises(ValueError, match="unrecognised"):
            parse_swapusage(text)

    @given(
        total=st.floats(min_value=0, max_value=1e6),
        used=st.floats(min_value=0, max_value=1e6),
        free=st.floats(min_value=0, max_value=1e6),
    )
    def test_round_trip_never_negative(self, total: float, used: float, free: float) -> None:
        swap = parse_swapusage(f"total = {total:.2f}M  used = {used:.2f}M  free = {free:.2f}M")
        assert min(swap.total, swap.used, swap.free) >= 0


class TestSwapCheck:
    def test_below_limit_passes(self) -> None:
        assert check_swap(4 * GIB, SwapUsage(8 * GIB, 1 * GIB, 7 * GIB)).ok

    def test_above_limit_fails(self) -> None:
        assert not check_swap(4 * GIB, SwapUsage(9 * GIB, 8 * GIB, 1 * GIB)).ok

    def test_unreadable_swap_fails_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom() -> SwapUsage:
            raise OSError("sysctl missing")

        monkeypatch.setattr("growalgo.system.preflight.read_swapusage", boom)
        result = check_swap(4 * GIB)
        assert not result.ok
        assert "could not read" in result.detail


class TestRunPreflight:
    def test_returns_all_checks(self, tmp_path: Path) -> None:
        names = [r.name for r in run_preflight(tmp_path)]
        assert names == ["architecture", "python_version", "free_disk", "swap"]

    def test_all_passed_requires_every_check(self) -> None:
        good = CheckResult("a", True, "")
        bad = CheckResult("b", False, "")
        assert all_passed([good, good])
        assert not all_passed([good, bad])

    def test_no_checks_is_not_a_pass(self) -> None:
        # Fail closed: an empty result list must never authorise startup.
        assert not all_passed([])
