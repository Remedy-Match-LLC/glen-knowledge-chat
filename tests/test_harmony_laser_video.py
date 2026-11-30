"""Glen, 30 Nov 2026: put the Harmony Laser video from the old store on the new
store's laser page. The page's Watch section must carry his YouTube video."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _product():
    with open(os.path.join(ROOT, "data", "products.json")) as f:
        data = json.load(f)
    return data.get("products", data)["harmony-laser"]


def test_harmony_laser_has_its_video():
    vids = _product().get("videos") or []
    assert [v["src"] for v in vids] == ["https://www.youtube.com/watch?v=9UJT-4CigFs"]
    assert vids[0]["title"] == "Harmony 172 Hz Infrared Laser Controls"


def test_page_data_watch_section_carries_it():
    os.environ.setdefault("NO_BACKGROUND_SCHEDULER", "1")
    import app as app_module
    client = app_module.app.test_client()
    r = client.get("/begin/product-page-data/harmony-laser")
    assert r.status_code == 200
    secs = {s["id"]: s for s in r.get_json()["sections"]}
    srcs = [v.get("src") for v in secs["video"]["body"]["videos"]]
    assert "https://www.youtube.com/watch?v=9UJT-4CigFs" in srcs


def test_harmony_laser_has_its_real_photo():
    # A still cut from Glen's own video at 60 s (not an AI image), 30 Nov 2026.
    img = _product().get("image")
    assert img == "/static/product-photos/harmony-laser.jpg"
    assert os.path.getsize(os.path.join(ROOT, img.lstrip("/"))) > 10000


def test_harmony_laser_has_no_ai_images_section():
    # Glen, 30 Nov 2026: hide the AI botanical/mechanism pictures on the laser page.
    os.environ.setdefault("NO_BACKGROUND_SCHEDULER", "1")
    import app as app_module
    r = app_module.app.test_client().get("/begin/product-page-data/harmony-laser")
    ids = [s["id"] for s in r.get_json()["sections"]]
    assert "images" not in ids
