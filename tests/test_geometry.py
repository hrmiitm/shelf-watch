import json

import pytest

from core.boxes import describe_box_format, to_full_px
from core.zones import Zone, crop_box, expand_box, load_zones_file, polygon_bbox_px, zone_from_dict


def square(zid="Z01", x1=0.25, y1=0.25, x2=0.75, y2=0.75):
    return Zone(zone_id=zid, polygon=[(x1, y1), (x2, y1), (x2, y2), (x1, y2)])


def test_polygon_bbox_px():
    assert polygon_bbox_px(square(), 800, 600) == (200, 150, 600, 450)


def test_polygon_bbox_of_irregular_polygon():
    z = Zone(zone_id="Z9", polygon=[(0.1, 0.5), (0.4, 0.2), (0.9, 0.6), (0.3, 0.8)])
    assert polygon_bbox_px(z, 1000, 1000) == (100, 200, 900, 800)


def test_expand_box_margin_is_fraction_of_box_size():
    assert expand_box((200, 150, 600, 450), 0.1, 800, 600) == (160, 120, 640, 480)


def test_expand_box_clamps_to_image():
    assert expand_box((0, 0, 800, 600), 0.5, 800, 600) == (0, 0, 800, 600)
    assert expand_box((700, 500, 800, 600), 0.5, 800, 600) == (650, 450, 800, 600)


def test_crop_box_default_margin():
    assert crop_box(square(), 0.12, 800, 600) == (152, 114, 648, 486)


def test_zone_from_dict_drops_labels_and_maps_label_to_display_name():
    z = zone_from_dict(
        {"zone_id": "Z01", "label": "Cola row", "expected_contents": "cola cans", "polygon": [[0, 0], [1, 0], [1, 1]]}
    )
    assert z.display_name == "Cola row"
    assert "cola cans" not in z.model_dump_json()


def test_zone_validation():
    with pytest.raises(ValueError):
        Zone(zone_id="bad id!", polygon=[(0, 0), (1, 0), (1, 1)])
    with pytest.raises(ValueError):
        Zone(zone_id="Z1", polygon=[(0, 0), (5, 0), (1, 1)])


def test_generic_zones_file(tmp_path):
    p = tmp_path / "zones.json"
    p.write_text(json.dumps({"zones": [{"zone_id": "A", "polygon": [[0, 0], [1, 0], [1, 1]]}]}))
    [z] = load_zones_file(p)
    assert z.zone_id == "A" and z.display_name == ""
    p.write_text(json.dumps({"zones": [{"zone_id": "A", "polygon": [[0, 0], [1, 0], [1, 1]]}] * 2}))
    with pytest.raises(ValueError, match="duplicate"):
        load_zones_file(p)


WHOLE = (0, 0, 1000, 500)


def test_yxyx_1000_gemini():
    # [ymin, xmin, ymax, xmax] on 0-1000
    assert to_full_px([100, 200, 300, 400], "yxyx_1000", (500, 250), WHOLE) == (200, 50, 400, 150)


def test_xyxy_1000_qwen():
    assert to_full_px([200, 100, 400, 300], "xyxy_1000", (500, 250), WHOLE) == (200, 50, 400, 150)


def test_xyxy_px_scales_from_sent_image():
    # sent image was downscaled 2x
    assert to_full_px([100, 25, 200, 75], "xyxy_px", (500, 250), WHOLE) == (200, 50, 400, 150)


def test_box_in_crop_maps_through_region():
    region = (100, 200, 300, 400)  # 200x200 crop
    assert to_full_px([0, 0, 500, 500], "xyxy_1000", (100, 100), region) == (100, 200, 200, 300)
    assert to_full_px([50, 50, 100, 100], "xyxy_px", (100, 100), region) == (200, 300, 300, 400)


def test_box_swapped_and_out_of_range_coords_are_fixed():
    assert to_full_px([400, 300, 200, 1200], "xyxy_1000", (10, 10), WHOLE) == (200, 150, 400, 500)


def test_box_bad_input():
    with pytest.raises(ValueError):
        to_full_px([1, 2, 3], "xyxy_1000", (10, 10), WHOLE)
    with pytest.raises(ValueError):
        to_full_px([1, 2, 3, 4], "nope", (10, 10), WHOLE)  # type: ignore[arg-type]


def test_describe_box_format_px_mentions_size():
    assert "640x480" in describe_box_format("xyxy_px", 640, 480)
    assert "ymin" in describe_box_format("yxyx_1000", 1, 1)
