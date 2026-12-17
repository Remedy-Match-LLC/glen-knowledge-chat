"""Static registry of free-ebook Starters. `dir` is the folder under
static/ebooks/ holding the pilot's `pdf` (read) and `audio` (listen) assets."""

CATALOG = {
    "healing-glaucoma-starter": {
        "slug": "healing-glaucoma-starter",
        "title": "Healing Glaucoma: a free first look",
        "book": "Healing Glaucoma",
        "site": "healingglaucoma.com",
        "dir": "healing-glaucoma-starter",
        "pdf": "starter.pdf",
        "audio": "starter.mp3",
        "audio_key": "ebooks/healing-glaucoma/starter/audio.mp3",
        "condition": "glaucoma",
    },
    "macular-regeneration-starter": {
        "slug": "macular-regeneration-starter",
        "title": "Macular Regeneration: a free first look",
        "book": "Macular Regeneration",
        "site": "macularegeneration.com",
        "dir": "macular-regeneration-starter",
        "pdf": "starter.pdf",
        "audio": "starter.mp3",
        "audio_key": "ebooks/macular-regeneration/starter/audio.mp3",
        "condition": "macular",
    },
    "cataract-solutions-starter": {
        "slug": "cataract-solutions-starter",
        "title": "Cataract Solutions: a free first look",
        "book": "Cataract Solutions",
        "site": "eyehealingcenter.com",
        "dir": "cataract-solutions-starter",
        "pdf": "starter.pdf",
        "audio": "starter.mp3",
        "audio_key": "ebooks/cataract-solutions/starter/audio.mp3",
        "condition": "cataract",
    },
    "dry-eye-relief-starter": {
        "slug": "dry-eye-relief-starter",
        "title": "Dry Eye Relief: a free first look",
        "book": "Dry Eye Relief",
        "site": "eyehealingcenter.com",
        "dir": "dry-eye-relief-starter",
        "pdf": "starter.pdf",
        "audio": "starter.mp3",
        "audio_key": "ebooks/dry-eye-relief/starter/audio.mp3",
        "condition": "dry-eye",
    },
    "refreshing-vision-starter": {
        "slug": "refreshing-vision-starter",
        "title": "Refreshing Vision: a free first look",
        "book": "Refreshing Vision",
        "site": "refreshingvision.com",
        "dir": "refreshing-vision-starter",
        "pdf": "starter.pdf",
        "audio": "starter.mp3",
        "audio_key": "ebooks/refreshing-vision/starter/audio.mp3",
        "condition": "vision-improvement",
    },
}


# Paid ebooks sold on the /begin store ($10, products.json `digital: true`). Granted
# on payment (dashboard/paid_ebooks.py), never by the free opt-in. The PDF lives in
# the PRIVATE R2 bucket under `pdf_key` and is streamed by the library asset route.
# There is no `dir`: these files must never sit under static/, which is public.
# The public /clip/ route refuses every key under ebooks/ (app.py serve_clip).
def _paid(slug, title):
    return {"slug": slug, "title": title,
            "pdf_key": f"ebooks/full/{slug}.pdf", "paid": True}


PAID_CATALOG = {e["slug"]: e for e in (
    _paid("book-anima-medica-ebook", "Anima Medica ebook"),
    _paid("book-materia-medica-ebook", "Materia Medica ebook"),
    _paid("book-the-shire-ebook", "The Shire ebook"),
    _paid("book-emf-pollution-solutions-ebook",
          "Electromagnetic Pollution Solutions ebook"),
    _paid("book-living-universe-ebook", "The Living Universe ebook"),
    _paid("book-cataract-solutions-ebook", "Cataract Solutions ebook"),
    _paid("book-macular-regeneration-ebook",
          "Macular Degeneration \u2192 Macular Regeneration (ebook)"),
    _paid("book-dry-eye-relief-ebook", "Dry Eye Relief (ebook)"),
    _paid("book-healing-glaucoma-ebook", "Healing Glaucoma ebook"),
    _paid("book-refreshing-vision-ebook", "Refreshing Vision ebook"),
)}


def get(slug):
    """Any library ebook: a free Starter or a paid ebook."""
    slug = (slug or "").strip()
    return CATALOG.get(slug) or PAID_CATALOG.get(slug)


def get_starter(slug):
    """A free Starter only. The public opt-in must never resolve a paid ebook."""
    return CATALOG.get((slug or "").strip())


def get_paid(slug):
    return PAID_CATALOG.get((slug or "").strip())


def all():
    """The free Starters (unchanged: the paid ebooks are in PAID_CATALOG)."""
    return list(CATALOG.values())
