from hist import retag
from hist.tags import Track


def track(path, album, artist, title, number):
    return Track(
        path,
        "/lib",
        {
            "ItemList:Album": album,
            "ItemList:AlbumArtist": artist,
            "ItemList:Title": title,
            "ItemList:TrackNumber": number,
        },
        {},
    )


def test_files_at_recorded_paths_pair_even_after_a_rename():
    saved = [
        track("/lib/A/B/01 x.m4a", "ベスト", "アーティスト", "邦題", "1"),
        track("/lib/A/B/02 y.m4a", "ベスト", "アーティスト", "別の邦題", "2"),
    ]
    current = [
        track("/lib/A/B/02 y.m4a", "Best", "Artist", "Other", "2"),
        track("/lib/A/B/01 x.m4a", "Best", "Artist", "Title", "1"),
    ]
    pairs, unmatched, number_only = retag.pair_by_path(saved, current)
    assert sorted(pairs) == [(0, 1), (1, 0)] and unmatched == [] and number_only == set()


def test_files_elsewhere_still_pair_by_similarity():
    saved = [track("/lib/A/B/01 x.m4a", "Best", "Artist", "Title", "1")]
    current = [track("/other/01 x.m4a", "Best", "Artist", "Title", "1")]
    pairs, unmatched, _ = retag.pair_by_path(saved, current)
    assert pairs == [(0, 0)] and unmatched == []
