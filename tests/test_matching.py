def test_matches_only_ignores_case_accents_and_an_empty_filter():
    from hist import tags

    assert tags.matches_only("", "Anything")
    assert tags.matches_only("cafe", "Le Café Album")
    assert not tags.matches_only("hits", "Ballads")


def beatles_albums():
    from pathlib import Path

    from hist import matching, tags

    def album(name):
        return {"key": (tags.norm(name), tags.norm("ビートルズ")), "name": name, "tracks": [object()] * 2}

    folder = matching.Folder(
        Path("/nowhere/The Beatles/The Best Hits"),
        [Path("/nowhere/1.flac"), Path("/nowhere/2.flac")],
        [],
        tags.norm("The Best Hits"),
        tags.norm("The Beatles"),
    )
    return album("Hits"), album("The Best Hits"), folder


def test_artist_aliases_let_a_download_by_another_artist_name_match():
    from hist import matching, tags

    _, best, folder = beatles_albums()
    assert matching.pick_folder(best, [folder], 0.9) == (None, "not downloaded yet")
    assert matching.pick_folder(best, [folder], 0.9, [tags.norm("The Beatles")]) == (folder, None)


def test_artist_aliases_apply_to_the_better_matching_album(tmp_path):
    from hist import config, convert

    hits, best, folder = beatles_albums()
    cfg = config.Config(home=tmp_path, artists={"ビートルズ": "The Beatles"})
    found, why = convert.album_state(cfg, hits, [folder], [hits, best])
    assert found is None and why == f"{folder.path} belongs to the better-matching album The Best Hits"
    assert convert.artist_names(cfg, best["key"][1]) == ("ビートルズ", "beatles")
