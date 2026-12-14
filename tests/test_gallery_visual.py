"""The pure parts of gallery_visual.py: parsing the "like:" search-box prefix, and picking which of a folder's
entries can be indexed from thumbnails already on screen. The Qt worker classes (VisualSearchWorker,
VisualIndexWorker) need a real Embedder/VisualIndex and a live thread, so they are not exercised here - this covers
what every one of their callers (the "like:" search box, the "Index for visual search" button) actually depends on
to decide what to search or index in the first place."""
import pytest

import gallery_visual as gv


@pytest.mark.parametrize("text, expected", [
    ("like: red sports car", "red sports car"),
    ("like:red sports car", "red sports car"),
    ("LIKE:   mossy rock  ", "mossy rock"),
    ("Like :  cracked vase", "cracked vase"),
    ("like:", None),                        # nothing to search for yet
    ("like:   ", None),
    ("red sports car", None),               # an ordinary search, not a visual one
    ("tag:rock", None),
    ("", None),
    ("dislike: something", None),           # must not fire on a word that merely contains "like"
])
def test_parse_like_query(text, expected):
    assert gv.parse_like_query(text) == expected


def _fp(path: str) -> str:
    return f"fp:{path}"


def test_gather_indexable_only_takes_real_models_with_a_thumbnail():
    entries = [
        {"path": "/f/rock.glb", "dir": False},                           # has a thumbnail: indexable
        {"path": "/f/bike.glb", "dir": False},                           # no thumbnail yet: skipped
        {"path": "/f/sub", "dir": True},                                 # a folder, not a model: never indexable
        {"path": "/f/rock.png", "dir": False, "related": True},          # a related picture, not a model
    ]
    thumbs = {"/f/rock.glb": object(), "/f/rock.png": object()}

    indexable, skipped = gv.gather_indexable(entries, thumbs, _fp)

    assert indexable == [("/f/rock.glb", "fp:/f/rock.glb")]
    assert skipped == 1                      # only bike.glb counts: no thumbnail and it is a real model


def test_gather_indexable_on_an_empty_folder():
    assert gv.gather_indexable([], {}, _fp) == ([], 0)


def test_candidate_ids_covers_real_models_only():
    entries = [
        {"path": "/f/rock.glb", "dir": False},
        {"path": "/f/sub", "dir": True},
        {"path": "/f/rock.png", "dir": False, "related": True},
    ]
    assert gv.candidate_ids(entries, _fp) == {"fp:/f/rock.glb"}


def test_candidate_ids_on_an_empty_folder():
    assert gv.candidate_ids([], _fp) == set()


def test_filter_relevant_drops_everything_when_even_the_best_score_is_weak():
    hits = [("a", 0.23, "/a.glb"), ("b", 0.20, "/b.glb")]           # best (0.23) is below the default floor (0.25)
    assert gv.filter_relevant(hits) == []


def test_filter_relevant_keeps_only_scores_close_to_the_best():
    hits = [("a", 0.30, "/a.glb"), ("b", 0.26, "/b.glb"), ("c", 0.24, "/c.glb"), ("d", 0.15, "/d.glb")]
    # default margin is 0.05: 0.30 and 0.26 stay (within 0.05 of 0.30); 0.24 and 0.15 are too far behind
    assert gv.filter_relevant(hits) == [("a", 0.30, "/a.glb"), ("b", 0.26, "/b.glb")]


def test_filter_relevant_keeps_everything_when_scores_are_a_tight_cluster():
    hits = [("a", 0.30, "/a.glb"), ("b", 0.29, "/b.glb"), ("c", 0.28, "/c.glb")]
    assert gv.filter_relevant(hits) == hits


def test_filter_relevant_on_no_hits():
    assert gv.filter_relevant([]) == []


# These three mirror real open-clip ViT-B-32 scores gathered live (via the visual-index CLI, --top 500) against one
# real folder of fantasy-prop models, searching for "pot", "flower" and "sword" - see the comment above
# RELEVANCE_MARGIN/RELEVANCE_FLOOR in gallery_visual.py for the full story. They pin down the exact cutoff the
# default constants were chosen to produce, using the real numbers rather than invented ones.

def test_filter_relevant_on_real_scores_for_a_query_with_one_good_match():
    # "pot": only the actual cauldron is a real match: everything else is the same ~0.22-0.24 baseline noise.
    hits = [("cauldron", 0.2968, "/Witch's Cauldron.glb"),
            ("mushroom", 0.2411, "/Bioluminescent Glowing Mushroom.glb"),
            ("lantern", 0.2335, "/Lantern.glb"),
            ("battleaxe", 0.2231, "/HAND PAINTED DOUBLE-SIDED CRYSTAL BATTLEAXE.glb"),
            ("sword", 0.2226, "/Barbarian King Sword.glb")]
    assert gv.filter_relevant(hits) == [hits[0]]


def test_filter_relevant_on_real_scores_for_a_query_with_no_good_match():
    # "flower": nothing in the folder is flower-like - even the top score (the mushroom) is just baseline noise.
    hits = [("mushroom", 0.2332, "/Bioluminescent Glowing Mushroom.glb"),
            ("battleaxe", 0.2264, "/HAND PAINTED DOUBLE-SIDED CRYSTAL BATTLEAXE.glb"),
            ("lantern", 0.2071, "/Lantern.glb"),
            ("sword", 0.2033, "/Barbarian King Sword.glb"),
            ("cauldron", 0.2023, "/Witch's Cauldron.glb")]
    assert gv.filter_relevant(hits) == []


def test_filter_relevant_on_real_scores_for_a_query_with_several_good_matches():
    # "sword": the real sword and a thematically-similar battleaxe both clear the baseline; the rest don't.
    hits = [("sword", 0.3117, "/Barbarian King Sword.glb"),
            ("battleaxe", 0.2785, "/HAND PAINTED DOUBLE-SIDED CRYSTAL BATTLEAXE.glb"),
            ("lantern", 0.2335, "/Lantern.glb")]
    assert gv.filter_relevant(hits) == [hits[0], hits[1]]


def test_filter_relevant_respects_custom_margin_and_floor():
    hits = [("a", 0.50, "/a.glb"), ("b", 0.20, "/b.glb")]
    assert gv.filter_relevant(hits, margin=0.40, floor=0.10) == hits     # wide margin: both survive
    assert gv.filter_relevant(hits, margin=0.05, floor=0.10) == [("a", 0.50, "/a.glb")]   # tight margin: only best
    assert gv.filter_relevant(hits, margin=0.40, floor=0.60) == []       # floor above even the best score
