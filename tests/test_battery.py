import pytest

from quietshelf.camera.battery import Battery


def test_a_full_cell_reads_4_2_volts_and_100_percent() -> None:
    reading = Battery(profile="production").gauge()
    assert reading == (4200, 100.0)


def test_the_development_board_drains_the_cell_far_faster_asleep() -> None:
    production, board = Battery(profile="production"), Battery(profile="board")
    for b in (production, board):
        b.asleep(24 * 3600)
    assert board.charge_pct < production.charge_pct - 3
    assert production.charge_pct > 99.9


def test_awake_on_the_network_costs_more_than_awake_on_local_work() -> None:
    a, b = Battery(profile="production"), Battery(profile="production")
    a.awake_local(60)
    b.awake_network(60)
    assert b.charge_pct < a.charge_pct


def test_the_gauge_reads_in_its_own_steps() -> None:
    battery = Battery(profile="production")
    battery.awake_network(3600)
    mv, pct = battery.gauge()  # type: ignore[misc]
    assert (pct * 256) == pytest.approx(round(pct * 256))


def test_with_no_cell_the_gauge_reports_nothing() -> None:
    assert Battery(profile="production", cell=False).gauge() is None


def test_a_speed_factor_makes_a_demo_drain_visibly() -> None:
    fast = Battery(profile="production", speed=1000)
    fast.asleep(3600)
    assert fast.charge_pct < Battery(profile="production").charge_pct
