import pytest

from quietshelf.change import REGIONS, Signature, compare, signature
from quietshelf.scene import render


def flat(mean: int = 100, dev: int = 20) -> Signature:
    return Signature(bytes([mean] * REGIONS), bytes([dev] * REGIONS))


def with_regions(changed: int, by_mean: int = 0, by_dev: int = 0) -> Signature:
    means = [100 + (by_mean if i < changed else 0) for i in range(REGIONS)]
    devs = [20 + (by_dev if i < changed else 0) for i in range(REGIONS)]
    return Signature(bytes(means), bytes(devs))


@pytest.mark.parametrize(("by_mean", "changed"), [(18, False), (19, True)])
def test_a_region_changes_when_its_mean_moves_more_than_18(by_mean: int, changed: bool) -> None:
    assert compare(with_regions(1, by_mean=by_mean), flat(), last_changed=False).changed is changed


@pytest.mark.parametrize(("by_dev", "changed"), [(14, False), (15, True)])
def test_or_its_spread_moves_more_than_14(by_dev: int, changed: bool) -> None:
    assert compare(with_regions(1, by_dev=by_dev), flat(), last_changed=False).changed is changed


@pytest.mark.parametrize(("regions", "occluded"), [(115, False), (116, True)])
def test_more_than_60_percent_of_regions_is_occluded(regions: int, occluded: bool) -> None:
    reading = compare(with_regions(regions, by_mean=40), flat(), last_changed=False)
    assert reading.regions == regions
    assert reading.occluded is occluded


def test_the_flip_flag_marks_only_a_change_of_state() -> None:
    assert compare(with_regions(3, by_mean=40), flat(), last_changed=False).flip is True
    assert compare(with_regions(3, by_mean=40), flat(), last_changed=True).flip is False
    assert compare(flat(), flat(), last_changed=True).flip is True


@pytest.mark.parametrize("last", [True, False])
def test_an_occluded_frame_keeps_the_last_state(last: bool) -> None:
    reading = compare(with_regions(150, by_mean=40), flat(), last_changed=last)
    assert reading.changed is last
    assert reading.flip is False


def test_the_strongest_difference_and_where_are_reported_even_below_the_bar() -> None:
    means = [100] * REGIONS
    means[37] = 110
    reading = compare(Signature(bytes(means), bytes([20] * REGIONS)), flat(), last_changed=False)
    assert (reading.changed, reading.strongest, reading.strongest_region) == (False, 10, 37)


@pytest.mark.parametrize("data", [b"", b"x", render("stocked").jpeg[:4000]])
def test_a_frame_that_cannot_be_decoded_gives_no_reading(data: bytes) -> None:
    assert signature(data) is None


def test_a_baseline_is_384_bytes_and_reads_back() -> None:
    base = signature(render("stocked", seed=1).jpeg)
    assert base is not None
    assert len(base.to_bytes()) == 384
    assert Signature.from_bytes(base.to_bytes()) == base


def reading_for(kind: str, seed: int = 1):  # type: ignore[no-untyped-def]
    base = signature(render("stocked", seed=seed).jpeg)
    now = signature(render(kind, seed=seed).jpeg)
    assert base is not None and now is not None
    return compare(now, base, last_changed=False)


def test_the_shelf_as_stocked_is_unchanged() -> None:
    r = reading_for("stocked")
    assert (r.changed, r.occluded, r.regions) == (False, False, 0)


def test_one_tin_taken_changes_a_few_regions() -> None:
    r = reading_for("one-taken")
    assert r.changed and not r.occluded
    assert 1 <= r.regions <= 12


@pytest.mark.parametrize("kind", ["half", "person-passing"])
def test_these_scenes_read_as_changed_not_occluded(kind: str) -> None:
    r = reading_for(kind)
    assert r.changed and not r.occluded


def test_a_shelf_emptied_all_at_once_reads_as_occluded() -> None:
    # The tins fill most of the frame, so emptying every one changes more than 60% of regions:
    # the device's check cannot tell bare from blocked. The cloud's verdict can, which is why
    # the check is only a label.
    r = reading_for("bare")
    assert r.occluded and r.regions > 116


@pytest.mark.parametrize("kind", ["person", "blocked"])
def test_these_scenes_read_as_occluded(kind: str) -> None:
    assert reading_for(kind).occluded


def test_dimmed_lights_read_as_a_change_everywhere_since_the_baseline_is_fixed() -> None:
    r = reading_for("dim")
    assert r.regions > 116 and r.occluded
