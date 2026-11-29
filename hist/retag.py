"""Writing the catalog's tags back into existing M4A files (for files converted before a catalog change)."""

import os
import unicodedata
from collections import defaultdict
from pathlib import Path

from hist import catalog, matching, state, tags
from hist.config import Config
from hist.log import log
from hist.tags import Match


def snapshot(config: Config, found: list) -> Path:
    """Save the current tags of the files before writing, in the catalog's format."""
    dest = state.Backup(config.state, "retag").folder()
    records = [{"file": t.path, "tags": t.tags, "blobs": t.blobs} for t in tags.read_tracks(found, dest / "covers")]
    state.write_json(dest / "tracks.json", {"format": catalog.FORMAT, "tracks": records})
    return dest


def path_key(path: str) -> str:
    return unicodedata.normalize("NFC", os.path.realpath(path))


def pair_by_path(saved: list, current: list):
    """matching.pair_tracks, after first pairing each file with the catalog track recorded at the same path.

    The catalog records where each file is, so a file at a recorded path is that track even when the catalog's
    album, artist or title no longer resemble the file's old tags (after 'hist catalog edit' renamed them).
    """
    by_path = {}
    for si, s in enumerate(saved):
        by_path.setdefault(path_key(s.path), []).append(si)
    pairs, rest_c = [], []
    taken = set()
    for ci, c in enumerate(current):
        found = by_path.get(path_key(c.path), [])
        if len(found) == 1 and found[0] not in taken:
            taken.add(found[0])
            pairs.append((ci, found[0]))
        else:
            rest_c.append(ci)
    rest_s = [si for si in range(len(saved)) if si not in taken]
    sub_pairs, sub_unmatched, sub_number = matching.pair_tracks(
        [saved[i] for i in rest_s], [current[i] for i in rest_c], "similarity", 0.9, 0.85, True
    )
    pairs += [(rest_c[ci], rest_s[si]) for ci, si in sub_pairs]
    number_only = {(rest_c[ci], rest_s[si]) for ci, si in sub_number}
    return pairs, sub_unmatched, number_only


def run(config: Config, roots: list, apply: bool, fields: str, prune: bool, verbose: bool) -> int:
    saved = catalog.load(config)
    found = tags.find_tracks(roots, "m4a")
    if not found:
        log.info("No M4A files found.")
        return 0
    current = tags.read_tracks(found)
    pairs, unmatched, number_only = pair_by_path(saved, current)
    wanted = {f.strip().lower() for f in fields.split(",") if f.strip()} if fields else set()
    matches, identical, skipped = [], 0, defaultdict(int)
    for ci, si in pairs:
        sets, blob_sets, deletes, skip = tags.diff_tracks(current[ci], saved[si], wanted, prune)
        for tag in skip:
            skipped[tags.tag_name(tag)] += 1
        if sets or blob_sets or deletes:
            matches.append(Match(current[ci], saved[si], sets, blob_sets, deletes, (ci, si) in number_only))
        else:
            identical += 1
    log.info(
        f"{len(current)} files: {len(pairs)} matched ({len(number_only)} without a similar title), "
        f"{identical} already equal, {len(matches)} to change, {len(unmatched)} without a match"
    )
    for m in matches:
        log.info(f"~ {m.current.path}" + ("  (matched by number or elimination)" if m.by_number else ""))
        for tag, value in m.sets.items():
            log.info(f"    {tag}: {m.current.tags.get(tag, '<none>')} -> {value}")
        for tag in m.blob_sets:
            log.info(f"    {tag}: cover replaced")
        for tag in m.deletes:
            log.info(f"    {tag}: removed")
    if unmatched and verbose:
        for c, reason in unmatched:
            log.info(f"? {c.path}: {reason}")
    if skipped:
        log.info(
            "not writable by exiftool and left alone: " + ", ".join(f"{k} ({v})" for k, v in sorted(skipped.items()))
        )
    if not apply:
        if matches:
            log.info("Nothing was written; add --apply to write these changes.")
        return 0
    if not matches:
        return 0
    dest = snapshot(config, [(m.current.root, m.current.path) for m in matches])
    log.info(f"Saved the current tags to {dest}")
    failed = 0
    for m in matches:
        error = tags.write_match(m, config.covers)
        if error is None:
            after = tags.read_tracks([(m.current.root, m.current.path)])
            if after:
                sets, blob_sets, deletes, _ = tags.diff_tracks(after[0], m.saved, wanted, prune)
                if sets or blob_sets or deletes:
                    error = "tags differ from the catalog after writing"
        if error:
            failed += 1
            log.error(f"{m.current.path}: {error}")
    log.info(
        f"Wrote {len(matches) - failed} files, {failed} failed. Writing changed the files' dates: "
        "run 'hist dates apply' for albums in the library."
    )
    return 1 if failed else 0
