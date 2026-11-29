"""Following the Music app after it moved an album's files ('Consolidate Files' or the media-folder organizer).

After the catalog's names changed, the Music app puts the files in new folders with new names. This module reads
the new locations from the Music app and updates what hist keeps about them: the 'file' of each track in
tracks.json, the album and artist paths in dates.json, the folder of the progress records in state/, and, when the
album itself was renamed, the album names in config.toml, converted.json and added.json. Nothing is written
unless the whole album could be matched; the files in the library and the Music app are never changed.
"""

import os
import re
import unicodedata
from pathlib import Path

from hist import catalog, dates, state
from hist.catalog import CatalogError
from hist.config import Config
from hist.log import log

ARTIST_TAG, ALBUM_TAG = "ItemList:AlbumArtist", "ItemList:Album"


class RelocateError(CatalogError):
    code = "relocate"


def relative(location: str, library: Path) -> str:
    """location as an NFC path relative to the library with '/' separators, or '' when it is not inside it."""
    if not location:
        return ""
    for base, path in ((library, Path(location)), (Path(os.path.realpath(library)), Path(os.path.realpath(location)))):
        try:
            parts = path.relative_to(base).parts
        except ValueError:
            continue
        if len(parts) >= 3:  # Artist/Album/file
            return unicodedata.normalize("NFC", "/".join(parts))
    return ""


def pair(records: list, rows: list, library: Path) -> tuple[dict, list]:
    """({index of record: new file}, problems) for the records of one album and the Music app's rows."""
    problems, by_number = [], {}
    for row in rows:
        key = (row["disc"], row["track"])
        if key in by_number:
            problems.append(f"the Music app lists disc {key[0]} track {key[1]} twice")
        by_number[key] = row
    new, used = {}, set()
    for i, record in enumerate(records):
        number = catalog.record_number(record)
        row = by_number.get(number)
        name = f"disc {number[0]} track {number[1]} ({record['file']})"
        if row is None:
            problems.append(f"{name} is not in the Music app")
            continue
        used.add(number)
        target = relative(row["location"], library)
        if not target:
            problems.append(f"{name}: the Music app's location '{row['location']}' is not a file in {library}")
            continue
        new[i] = target
    for key in sorted(set(by_number) - used):
        problems.append(f"the Music app lists disc {key[0]} track {key[1]} that the catalog does not have")
    return new, problems


def rename_keys(config_text: str, section: str, old: str, new: str) -> str:
    """config.toml text with the key (in table [section]) or table [section."old"] named old renamed to new."""

    def quoted(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    out, current = [], ""
    header = re.compile(r"^\s*\[\s*([^\]]*?)\s*\]\s*(#.*)?$")
    for line in config_text.splitlines(keepends=True):
        m = header.match(line)
        if m:
            current = m[1]
            if current == f"{section}.{quoted(old)}":
                line = line.replace(f"{section}.{quoted(old)}", f"{section}.{quoted(new)}", 1)
                current = f"{section}.{quoted(new)}"
        elif current == section:
            key = re.match(rf"^(\s*){re.escape(quoted(old))}(\s*=)", line)
            if key:
                line = key[1] + quoted(new) + line[key.end(1) + len(quoted(old)) :]
        out.append(line)
    return "".join(out)


def plan_dates(doc: dict, mapping: dict, remaining: set) -> list:
    """The entries of dates.json after the albums moved; mapping is {old 'Artist/Album': new 'Artist/Album'}."""
    entries = [dict(e) for e in doc["entries"]]
    for e in entries:
        if e.get("kind") == "album" and e.get("path") in mapping:
            e["path"] = mapping[e["path"]]
    artists = {o.split("/")[0]: n.split("/")[0] for o, n in mapping.items() if o.split("/")[0] != n.split("/")[0]}
    for old, new in artists.items():
        left = old in remaining or any(e.get("kind") == "album" and e["path"].split("/")[0] == old for e in entries)
        has_new = any(e.get("kind") == "artist" and e.get("path") == new for e in entries)
        index = next((i for i, e in enumerate(entries) if e.get("kind") == "artist" and e.get("path") == old), None)
        if index is None:
            continue
        if has_new:
            if not left:
                del entries[index]
        elif left:
            entries.insert(index, {**entries[index], "path": new})
        else:
            entries[index]["path"] = new
    return entries


def run(config: Config, music, album_text: str, renamed_from: str | None, apply: bool, exact: bool = False) -> dict:
    """Update the catalog's records of one album to the Music app's locations; the caller holds the writer lock.

    Returns what was (or, without apply, would be) changed. Raises RelocateError, writing nothing, when a track
    cannot be matched or is outside the library.
    """
    records = catalog.read_records(config)
    album = catalog.select_album(records, album_text, exact)
    picked = [i for i, r in enumerate(records) if catalog.album_of(r) == album]
    mine = [records[i] for i in picked]
    artists = {r["tags"].get(ARTIST_TAG) for r in mine}
    rows = [r for r in music.tracks(album) if r["album_artist"] in artists or len(artists) != 1]
    if not rows:
        raise RelocateError(f"the Music app lists no tracks of '{album}' (by {', '.join(sorted(map(str, artists)))})")
    new, problems = pair(mine, rows, config.library)
    if problems:
        shown = "; ".join(problems[:5]) + (f"; and {len(problems) - 5} more" if len(problems) > 5 else "")
        raise RelocateError(f"'{album}' cannot be matched, so nothing was written: {shown}")
    changed = {i: f for i, f in new.items() if mine[i]["file"] != f}
    folders = {}
    for i, target in new.items():
        old_folder, new_folder = mine[i]["file"].rsplit("/", 1)[0], target.rsplit("/", 1)[0]
        if folders.setdefault(old_folder, new_folder) != new_folder:
            raise RelocateError(
                f"'{album}': the tracks of {old_folder} are now in several folders; nothing was written"
            )
    mapping = {o: n for o, n in folders.items() if o != n}
    outside = [n for n in folders.values() if n.count("/") != 1]
    if outside:
        raise RelocateError(f"'{album}': {outside[0]} is not an 'Artist/Album' folder; nothing was written")

    doc = dates.read_document(config.dates_file) if config.dates_file.exists() else {"entries": []}
    remaining = {r["file"].split("/")[0] for j, r in enumerate(records) if j not in picked}
    entries = plan_dates(doc, mapping, remaining)
    gone = [e["path"] for e in doc["entries"] if e not in entries]
    added = [e["path"] for e in entries if e not in doc["entries"]]
    dates_changed = {"removed": gone, "added": added} if gone or added else {}

    config_text = config.config_file.read_text(encoding="utf-8") if config.config_file.exists() else ""
    config_new = config_text
    old_name = renamed_from if renamed_from and renamed_from != album else None
    if old_name:
        for section in ("match.aliases", "match.renumber"):
            config_new = rename_keys(config_new, section, old_name, album)

    progress = {}
    for label, store in (("converted", state.converted(config.state)), ("added", state.added(config.state))):
        data = store.load()
        key = old_name if old_name in data else album
        if key not in data:
            continue
        info = dict(data[key])
        folder = next(iter(sorted(set(folders.values()))), None)
        if (label == "added" or "folder" in info) and folder:
            info["folder"] = folder
        if info != data[key] or key != album:
            progress[label] = (store, key, info, data)
    result = {
        "album": album,
        "renamed_from": old_name,
        "files": [{"from": mine[i]["file"], "to": f} for i, f in sorted(changed.items())],
        "folders": mapping,
        "dates": dates_changed,
        "config": config_new != config_text,
        "progress": sorted(progress),
        "dry_run": not apply,
    }
    if not apply:
        return result
    backup = state.Backup(config.state, "catalog-relocate")
    if changed:
        for i, f in changed.items():
            records[picked[i]] = {**records[picked[i]], "file": f}
        catalog.write_records(config, records, backup)
    if dates_changed:
        backup.keep(config.dates_file)
        state.write_json(config.dates_file, {**doc, "entries": entries})
    if config_new != config_text:
        backup.keep(config.config_file)
        state.write_bytes(config.config_file, config_new.encode("utf-8"))
    for store, key, info, data in progress.values():
        backup.keep(store.path)
        if key != album:
            del data[key]
        data[album] = info
        state.write_json(store.path, dict(sorted(data.items())))
    log.debug(f"relocate backup: {backup.path}")
    return result
