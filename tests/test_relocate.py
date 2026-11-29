import json

import pytest
from test_agent import record

from hist import music_app, proc, relocate
from hist.cli import main

OLD, NEW = "Help!", "4人はアイドル"


def rec(album, artist, title, number):
    r = record(album, title, number, artist=artist)
    r["tags"]["ItemList:Title"] = title
    return r


@pytest.fixture
def home(env, tmp_path, monkeypatch):
    monkeypatch.setattr(proc, "require_macos", lambda name: None)
    records = [rec(NEW, "ザ・ビートルズ", "One", 1), rec(NEW, "ザ・ビートルズ", "Two", 2), rec("Other", "Z", "O", 1)]
    for r in records[:2]:
        r["file"] = f"The Beatles/Help!/{r['file'].rsplit('/', 1)[1]}"
    (env.home / "tracks.json").write_text(json.dumps({"format": 2, "tracks": records}), encoding="utf-8")
    (env.home / "dates.json").write_text(
        json.dumps(
            {
                "entries": [
                    {"kind": "artist", "path": "The Beatles", "date": "1963-03-22"},
                    {"kind": "album", "path": "The Beatles/Help!", "date": "1965-08-06"},
                    {"kind": "artist", "path": "Z", "date": "1990-01-01"},
                ]
            }
        ),
        encoding="utf-8",
    )
    with (env.home / "config.toml").open("a", encoding="utf-8") as f:
        f.write(f'\n[match.aliases]\n"{OLD}" = "Help (download)"\n\n[match.renumber."{OLD}"]\ndisc = 1\noffset = 3\n')
    state = env.home / "state"
    state.mkdir()
    (state / "converted.json").write_text(json.dumps({OLD: {"time": "t", "tracks": 2}}), encoding="utf-8")
    (state / "added.json").write_text(
        json.dumps({OLD: {"time": "t", "folder": "The Beatles/Help!", "tracks": 2}}), encoding="utf-8"
    )
    return env


def rows(env, locations):
    return [
        {
            "id": str(n),
            "name": "x",
            "album": NEW,
            "album_artist": "ザ・ビートルズ",
            "artist": "x",
            "track": n,
            "disc": 1,
            "location": loc,
        }
        for n, loc in enumerate(locations, 1)
    ]


def mock(monkeypatch, found):
    monkeypatch.setattr(music_app.MusicApp, "tracks", lambda self, album: found if album == NEW else [])


def good(env):
    base = f"{env.library}/ザ・ビートルズ/4人はアイドル"
    return rows(env, [f"{base}/01 One.m4a", f"{base}/02 Two.m4a"])


def snapshot(env):
    return {p.name: p.read_bytes() for p in (*env.home.glob("*.json"), env.home / "config.toml")} | {
        p.name: p.read_bytes() for p in (env.home / "state").glob("*.json")
    }


def files(env):
    return [r["file"] for r in json.loads((env.home / "tracks.json").read_text("utf-8"))["tracks"]]


def test_dry_run_writes_nothing(home, monkeypatch, capsys):
    mock(monkeypatch, good(home))
    before = snapshot(home)
    assert main(["relocate", NEW, "--renamed-from", OLD]) == 0
    assert "Nothing was written" in capsys.readouterr().out
    assert snapshot(home) == before
    assert not (home.home / "state" / "backups").exists()


def test_apply_updates_everything(home, monkeypatch):
    mock(monkeypatch, good(home))
    assert main(["relocate", NEW, "--renamed-from", OLD, "--apply"]) == 0
    assert files(home)[:2] == ["ザ・ビートルズ/4人はアイドル/01 One.m4a", "ザ・ビートルズ/4人はアイドル/02 Two.m4a"]
    assert files(home)[2] == "Z/Other/01 O.m4a"
    dates = json.loads((home.home / "dates.json").read_text("utf-8"))["entries"]
    assert [(e["kind"], e["path"]) for e in dates] == [
        ("artist", "ザ・ビートルズ"),
        ("album", "ザ・ビートルズ/4人はアイドル"),
        ("artist", "Z"),
    ]
    assert dates[1]["date"] == "1965-08-06"
    text = (home.home / "config.toml").read_text("utf-8")
    assert f'"{NEW}" = "Help (download)"' in text and f'[match.renumber."{NEW}"]' in text and OLD not in text
    added = json.loads((home.home / "state" / "added.json").read_text("utf-8"))
    converted = json.loads((home.home / "state" / "converted.json").read_text("utf-8"))
    assert list(added) == [NEW] and added[NEW]["folder"] == "ザ・ビートルズ/4人はアイドル"
    assert list(converted) == [NEW] and converted[NEW]["tracks"] == 2
    assert main(["catalog", "check"]) == 0
    assert main(["relocate", NEW, "--renamed-from", OLD, "--apply"]) == 0  # nothing left to change


def test_without_renamed_from_only_places_and_folder_change(home, monkeypatch):
    mock(monkeypatch, good(home))
    (home.home / "state" / "added.json").write_text(
        json.dumps({NEW: {"time": "t", "folder": "The Beatles/Help!", "tracks": 2}}), encoding="utf-8"
    )
    assert main(["relocate", NEW, "--apply"]) == 0
    assert OLD in (home.home / "config.toml").read_text("utf-8")
    added = json.loads((home.home / "state" / "added.json").read_text("utf-8"))
    assert added[NEW]["folder"] == "ザ・ビートルズ/4人はアイドル"
    assert OLD in json.loads((home.home / "state" / "converted.json").read_text("utf-8"))


def test_artist_entry_stays_when_another_album_uses_it(home, monkeypatch):
    other = rec("Rest", "The Beatles", "R", 1)
    path = home.home / "tracks.json"
    doc = json.loads(path.read_text("utf-8"))
    doc["tracks"].append(other)
    path.write_text(json.dumps(doc), encoding="utf-8")
    mock(monkeypatch, good(home))
    assert main(["relocate", NEW, "--apply"]) == 0
    paths = [e["path"] for e in json.loads((home.home / "dates.json").read_text("utf-8"))["entries"]]
    assert "The Beatles" in paths and "ザ・ビートルズ" in paths


@pytest.mark.parametrize("problem", ["missing", "outside", "extra", "empty"])
def test_unmatched_tracks_fail_and_write_nothing(home, monkeypatch, capsys, problem):
    found = good(home)
    if problem == "missing":
        found = found[:1]
    elif problem == "outside":
        found[1]["location"] = "/elsewhere/02 Two.m4a"
    elif problem == "extra":
        found += rows(home, [found[0]["location"]] * 3)[2:]
    else:
        found[1]["location"] = ""
    mock(monkeypatch, found)
    before = snapshot(home)
    assert main(["relocate", NEW, "--renamed-from", OLD, "--apply"]) == 1
    assert "nothing was written" in capsys.readouterr().err
    assert snapshot(home) == before


def test_no_tracks_in_the_music_app(home, monkeypatch, capsys):
    mock(monkeypatch, [])
    assert main(["relocate", NEW, "--apply"]) == 1
    assert "lists no tracks" in capsys.readouterr().err


def test_rename_keys_handles_quotes_and_other_tables():
    text = '[match.aliases]\n"A \\"q\\"" = "x"\n"B" = "A \\"q\\""\n[other]\n"A \\"q\\"" = 1\n'
    out = relocate.rename_keys(text, "match.aliases", 'A "q"', "C")
    assert out == '[match.aliases]\n"C" = "x"\n"B" = "A \\"q\\""\n[other]\n"A \\"q\\"" = 1\n'


def test_relative_normalizes_to_nfc(tmp_path):
    import unicodedata

    from hist.relocate import relative

    name = unicodedata.normalize("NFD", "ビートルズ/4人はアイドル/01 ヘルプ.m4a")
    assert relative(str(tmp_path / name), tmp_path) == "ビートルズ/4人はアイドル/01 ヘルプ.m4a"
