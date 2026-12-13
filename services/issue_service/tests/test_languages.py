"""Every supported language has a name for every category (the UI and voice use them)."""
from aasha_common.languages import LANGUAGES
from app.seed_data import CATEGORIES, CATEGORY_NAMES_MORE, CATEGORY_SPOKEN, CATEGORY_SPOKEN_MORE


def test_every_category_is_named_and_spoken_in_every_language():
    codes = {lang.code for lang in LANGUAGES}
    for cid, names, *_ in CATEGORIES:
        assert codes <= set(names | CATEGORY_NAMES_MORE.get(cid, {})), cid
        assert codes <= set(CATEGORY_SPOKEN[cid] | CATEGORY_SPOKEN_MORE.get(cid, {})), cid
