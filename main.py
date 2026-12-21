import argparse
import csv
from tempfile import NamedTemporaryFile
import shutil
import sys
from pathlib import Path

from utils import (
    download_track, get_playlist_name_and_tracks, is_mp3,
    playlist_id, safe_name, spotify_client, track_details,
)


def main(playlist_url, output=Path("output")):
    identifier = playlist_id(playlist_url)
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise RuntimeError(f"Install {tool} and add it to PATH.")
    if not any(shutil.which(tool) for tool in ("deno", "node")):
        print("Warning: YouTube may require Deno or Node.js.", file=sys.stderr)

    name, tracks = get_playlist_name_and_tracks(spotify_client(), identifier)
    folder = output / f"{safe_name(name)} [{identifier}]"
    folder.mkdir(parents=True, exist_ok=True)
    return process_tracks(folder, [track_details(entry) for entry in tracks])


def write_failures(folder, failures):
    report = folder / "failed_tracks.csv"
    with NamedTemporaryFile("w", dir=folder, encoding="utf-8", newline="", delete=False) as file:
        writer = csv.writer(file)
        writer.writerow(["title", "artist", "track_id", "error"])
        writer.writerows((*details, error) for details, error in failures.items())
    Path(file.name).replace(report)


def retry_failed(report):
    with report.open(encoding="utf-8", newline="") as file:
        tracks = [(row["title"], row["artist"], row["track_id"]) for row in csv.DictReader(file)]
    return process_tracks(report.parent, tracks)


def process_tracks(folder, tracks):
    downloaded = existing = skipped = 0
    failures = {}
    for attempt in (1, 2):
        for index, details in enumerate(tracks, 1):
            if not details:
                skipped += 1
                continue
            title, artist, track_id = details
            target = folder / f"{safe_name(title)} - {safe_name(artist)} [{safe_name(track_id)}].mp3"
            print(f"[pass {attempt}, {index}/{len(tracks)}] {target.name}", flush=True)
            try:
                if is_mp3(target):
                    existing += 1
                else:
                    download_track(title, artist, target)
                    downloaded += 1
                failures.pop(details, None)
            except Exception as error:
                reason = f"Pass {attempt}: {type(error).__name__}: {error}"
                failures[details] = (failures.get(details, "") + " " + reason).strip()
                print(f"Failed {target.name}: {reason}", file=sys.stderr)
        write_failures(folder, failures)
        if not failures:
            break
        tracks = list(failures)

    print(f"{folder}: {downloaded} downloaded, {existing} existing, "
          f"{skipped} unsupported or unavailable, {len(failures)} failed")
    return int(bool(failures))


def cli():
    parser = argparse.ArgumentParser(description="Find Spotify playlist tracks on YouTube.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--retry-failed", type=Path, help="Retry only a playlist failed_tracks.csv")
    source.add_argument("url", nargs="?", help="Spotify playlist link")
    args = parser.parse_args()
    try:
        if args.retry_failed:
            return retry_failed(args.retry_failed)
        return main(args.url or input("Enter Spotify playlist URL: "))
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Playlist failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
