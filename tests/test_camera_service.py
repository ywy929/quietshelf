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
