from PIL import Image, ImageDraw

from core.images import align_to, annotate_result, downscale, draw_zones, encode, pad_to_min
from core.pipeline import prepare_views
from core.schema import RunSettings
from tests.conftest import shelf_image


def capture_text(monkeypatch) -> list[str]:
    drawn: list[str] = []
    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *args, **kwargs):
        drawn.append(str(text))
        return original(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    return drawn


def test_downscale_never_upscales():
    img = Image.new("RGB", (3000, 1500))
    assert downscale(img, 1536).size == (1536, 768)
    assert downscale(Image.new("RGB", (400, 300)), 1536).size == (400, 300)


def test_encode_formats():
    img = Image.new("RGB", (10, 10))
    j, p = encode(img, "x", "jpeg"), encode(img, "y", "png")
    assert (j.name, j.mime, p.name, p.mime) == ("x.jpg", "image/jpeg", "y.png", "image/png")
    assert j.data_url().startswith("data:image/jpeg;base64,")


def test_draw_zones_changes_pixels_on_outline(zones):
    img = Image.new("RGB", (200, 100), (0, 0, 0))
    out = draw_zones(img, zones, {})
    assert out.getpixel((50, 0)) != (0, 0, 0)  # top edge of Z01
    assert img.getpixel((50, 0)) == (0, 0, 0)  # input untouched


def test_model_images_never_show_display_names_by_default(monkeypatch, images, zones):
    drawn = capture_text(monkeypatch)
    for mode in ("whole", "pairs"):
        prepare_views(*images, zones, RunSettings(mode=mode))
    assert drawn and set(drawn) == {"Z01", "Z02"}
    assert not any("Secret" in t or "Juice" in t for t in drawn)


def test_model_images_show_names_only_when_enabled(monkeypatch, images, zones):
    drawn = capture_text(monkeypatch)
    prepare_views(*images, zones, RunSettings(mode="whole", zone_names=True))
    assert "Z01 Secret Brand Cola" in drawn


def test_pairs_crops_match_zone_regions(images, zones):
    views, _, _ = prepare_views(*images, zones, RunSettings(mode="pairs", margin=0.1))
    assert [v.key for v in views] == ["Z01", "Z02"]
    # Z01 = top-left quarter of 800x600 -> (0,0,400,300) + 10% margin, clamped
    assert views[0].region == (0, 0, 440, 330)
    assert (views[0].images[1].width, views[0].images[1].height) == (440, 330)
    assert views[1].region == (360, 270, 800, 600)


def test_whole_view_downscales_and_keeps_full_region(zones):
    big = shelf_image(3000, 2000)
    views, _, _ = prepare_views(big, big, zones, RunSettings(mode="whole", whole_long_edge=1536))
    [v] = views
    assert v.region == (0, 0, 3000, 2000)
    assert max(v.images[0].width, v.images[0].height) == 1536


def test_annotate_result_draws_ids_and_scores_only(monkeypatch, zones):
    drawn = capture_text(monkeypatch)
    out = annotate_result(
        Image.new("RGB", (200, 100)), zones, {"Z01": True}, {"Z01": 0.9, "Z02": 0.1}, {"Z01": (10, 10, 40, 40)}
    )
    assert out.size == (200, 100)
    assert "Z01 0.90" in drawn and not any("Secret" in t for t in drawn)


def test_align_recovers_shift():
    base = shelf_image(800, 600, seed=3)
    shifted = Image.new("RGB", base.size, (200, 200, 200))
    shifted.paste(base, (12, 8))
    a = align_to(shifted, base)
    assert a.ok and a.warning is None and a.image.size == base.size


def test_align_falls_back_with_warning_on_blank_image():
    base = shelf_image(400, 300)
    a = align_to(Image.new("RGB", (400, 300), (128, 128, 128)), base)
    assert not a.ok and "unaligned" in (a.warning or "")


def test_align_failure_is_recorded_as_warning(zones):
    base = shelf_image(400, 300)
    blank = Image.new("RGB", (400, 300), (128, 128, 128))
    _, _, warnings = prepare_views(base, blank, zones, RunSettings(align=True))
    assert any("align" in w for w in warnings)


def test_pad_to_min_keeps_pixels_and_meets_limits():
    img = Image.new("RGB", (300, 100), (255, 0, 0))
    out = pad_to_min(img, 256, 78_400)
    assert out.size == (300, 262) and out.getpixel((0, 0)) == (255, 0, 0) and out.getpixel((0, 200)) != (255, 0, 0)
    assert pad_to_min(img, 0) is img


def test_pad_to_max_aspect():
    out = pad_to_min(Image.new("RGB", (1280, 194)), 256, 78_400, max_aspect=4.0)
    assert out.size == (1280, 320)
