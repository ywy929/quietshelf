import json

import pytest
from PIL import Image

from quietshelf.pipeline.config import ConfigRefused, load_devices
from quietshelf.pipeline.events import parse_event
from quietshelf.pipeline.geometry import mask, mask_box, rotate

DEVICES = {"cam-harbour-1": 270}


def event(*keys: str, bucket: str = "shelf") -> bytes:
    records = [{"s3": {"bucket": {"name": bucket}, "object": {"key": k}}} for k in keys]
    return json.dumps({"EventName": "s3:ObjectCreated:Post", "Records": records}).encode()


GOOD = "quarantine/cam-harbour-1/20261129/0123abcd.jpg"


@pytest.mark.parametrize(
    "key",
    [
        GOOD,
        "quarantine/cam-harbour-1/20261129/0123abcd.JPG",
        "quarantine/cam-harbour-1/20261129/x.jpeg",
    ],
)
def test_a_raw_frame_from_a_known_camera_is_work(key: str) -> None:
    assert parse_event(event(key), DEVICES).keys == [key]


@pytest.mark.parametrize(
    "key",
    [
        "quarantine/cam-harbour-1/0123abcd.jpg",
        "quarantine/cam-harbour-1/20261129/extra/0123abcd.jpg",
        "redacted/cam-harbour-1/20261129/0123abcd.jpg",
        "redacted/cam-harbour-1/20261129/0123abcd.jpg.verdict.json",
        "poison/cam-harbour-1/20261129/0123abcd.jpg",
        "quarantine/cam-nobody/20261129/0123abcd.jpg",
        "quarantine/cam-harbour-1/20261129/0123abcd.png",
    ],
)
def test_anything_else_is_acknowledged_and_ignored(key: str) -> None:
    parsed = parse_event(event(key), DEVICES)
    assert parsed.keys == [] and parsed.ignored == 1 and parsed.dropped == 0


def test_a_name_arrives_url_encoded() -> None:
    assert parse_event(
        event("quarantine%2Fcam-harbour-1%2F20261129%2F0123abcd.jpg"), DEVICES
    ).keys == [GOOD]


@pytest.mark.parametrize(
    "body",
    [
        b"{nope",
        b"[]",
        b'{"Records": [{"s3": {"bucket": "x", "object": {"key": "k"}}}]}',
        b'{"Records": [{"s3": {"bucket": {"name": "shelf"}, "object": ["k"]}}]}',
        b'{"Records": [7]}',
        b'{"Records": [{"s3": {"bucket": {"name": "shelf"}, "object": {"key": 1'
        + b"2" * 5000
        + b"}}}]}",
        json.dumps({"Records": [{"s3": {"object": {"key": GOOD}}}]}).encode(),
        json.dumps({"Records": [{"s3": {"bucket": {"name": "shelf"}, "object": {}}}]}).encode(),
    ],
)
def test_a_malformed_event_is_dropped_not_retried(body: bytes) -> None:
    parsed = parse_event(body, DEVICES)
    assert parsed.keys == [] and parsed.dropped >= 1


def test_a_rotation_must_be_a_quarter_turn() -> None:
    assert load_devices('{"cam-harbour-1": 270}') == {"cam-harbour-1": 270}
    with pytest.raises(ConfigRefused):
        load_devices('{"cam-harbour-1": 45}')
    with pytest.raises(ConfigRefused):
        load_devices('{"Cam Harbour": 90}')


def test_rotating_a_quarter_turn_swaps_the_sides() -> None:
    image = Image.new("RGB", (1920, 1080))
    assert rotate(image, 270).size == (1080, 1920)
    assert rotate(image, 180).size == (1920, 1080)


def test_rotation_is_clockwise() -> None:
    image = Image.new("RGB", (4, 2), (0, 0, 0))
    image.putpixel((0, 0), (255, 255, 255))  # top left
    turned = rotate(image, 90)  # clockwise: top left goes to top right
    assert turned.size == (2, 4) and turned.getpixel((1, 0)) == (255, 255, 255)


def test_the_box_grows_by_three_quarters_and_moves_up() -> None:
    # A 100×100 face at (400, 400): 175×175 about its centre, then up by 15% of 175 (26.25),
    # rounded outwards so a mask never comes up short.
    assert mask_box((400, 400, 500, 500), (1080, 1920)) == (362, 336, 538, 512)


def test_the_box_is_clamped_to_the_frame() -> None:
    assert mask_box((0, 0, 100, 100), (1080, 1920)) == (0, 0, 138, 112)
    assert mask_box((1000, 1850, 1080, 1920), (1080, 1920)) == (970, 1805, 1080, 1920)


def test_the_masked_region_is_solid_black_and_the_rest_untouched() -> None:
    image = Image.new("RGB", (1080, 1920), (200, 180, 160))
    out, boxes = mask(image, [(400, 400, 500, 500)])
    assert boxes == [(362, 336, 538, 512)]
    assert out.crop(boxes[0]).getextrema() == ((0, 0), (0, 0), (0, 0))
    assert out.getpixel((10, 10)) == (200, 180, 160)
    assert image.getpixel((450, 450)) == (200, 180, 160)  # the input is not changed
