import threading
import time

from camera_rig import GOOD_TAG, FakeNetwork
from conftest import wait_until
from web import TestClient

from quietshelf.camera.battery import Battery
from quietshelf.camera.device import Camera, Slot
from quietshelf.camera.service import Floor, create_app
from quietshelf.scene import render


class SlowNetwork(FakeNetwork):
    def __init__(self) -> None:
        super().__init__()
        self.gate = threading.Event()

    def put(self, slot: Slot, jpeg: bytes) -> bool:
        self.gate.wait(10)
        return super().put(slot, jpeg)


def rig() -> tuple[TestClient, Floor, SlowNetwork]:
    network = SlowNetwork()
    camera = Camera(
        device="cam-harbour-1",
        scene=lambda: render("stocked", seed=1).jpeg,
        network=network,
        battery=Battery(),
        clock=time.time,
    )
    camera.write_tag(GOOD_TAG)
    floor = Floor(camera, {"kind": "stocked"})
    floor.start()
    return TestClient(create_app(floor)), floor, network


def test_the_camera_s_state_answers_at_once_while_a_cycle_waits_on_the_network() -> None:
    c, floor, network = rig()
    try:
        assert c.post("/camera/power").status_code == 202
        assert wait_until(
            lambda: network.calls.count("put") == 0 and "mint" in network.calls, timeout_s=5
        )
        started = time.monotonic()
        assert c.get("/camera/state").status_code == 200
        assert time.monotonic() - started < 0.5
    finally:
        network.gate.set()
        floor.stop()


def test_motion_pressed_during_a_cycle_keeps_the_moment_it_was_pressed() -> None:
    c, floor, network = rig()
    try:
        c.post("/camera/power")
        assert wait_until(lambda: "mint" in network.calls, timeout_s=5)
        pressed = time.time()
        c.post("/camera/motion")
        time.sleep(0.6)
        network.gate.set()
        assert wait_until(
            lambda: any(e["event"] == "motion-ignored" for e in floor.camera.log), timeout_s=5
        )
        (ignored,) = [e for e in floor.camera.log if e["event"] == "motion-ignored"]
        assert abs(ignored["t"] - pressed) < 0.1
    finally:
        network.gate.set()
        floor.stop()


def test_drift_and_the_battery_are_set_through_the_queue() -> None:
    c, floor, network = rig()
    network.gate.set()
    try:
        assert c.post("/camera/drift", json={"per_sleep_s": 2.5, "jump_s": 310}).status_code == 202
        assert (
            c.post("/camera/battery", json={"profile": "board", "speed": 1000}).status_code == 202
        )
        assert wait_until(lambda: floor.camera.battery.profile == "board", timeout_s=5)
        assert floor.camera.drift_per_sleep == 2.5 and floor.camera.clock_offset == 310
        assert floor.camera.battery.speed == 1000
        assert c.post("/camera/battery", json={"profile": "lab", "speed": 1}).status_code == 422
        assert c.post("/camera/battery", json={"profile": "board", "speed": 0}).status_code == 422
    finally:
        floor.stop()


def test_with_the_floor_off_nothing_can_be_changed() -> None:
    network = SlowNetwork()
    network.gate.set()
    camera = Camera(
        device="cam-harbour-1",
        scene=lambda: render("stocked", seed=1).jpeg,
        network=network,
        battery=Battery(),
        clock=time.time,
    )
    floor = Floor(camera, {"kind": "stocked"})
    c = TestClient(create_app(floor, floor_on=False))
    for path, body in [
        ("/camera/motion", None),
        ("/camera/power", None),
        ("/camera/scene", {"kind": "bare"}),
        ("/camera/tag", {"record": "v=1"}),
        ("/camera/faults", {"name": "ap-down", "on": True}),
        ("/camera/drift", {"per_sleep_s": 1, "jump_s": 0}),
        ("/camera/battery", {"profile": "board", "speed": 1}),
    ]:
        assert c.post(path, json=body).status_code == 403, path
    state = c.get("/camera/state").json()
    assert state["floorOn"] is False and state["scene"] == "stocked"
