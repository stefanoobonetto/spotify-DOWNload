import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import spotipy
import yt_dlp
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyPKCE


def playlist_id(value):
    url = urlsplit(value.strip())
    match = re.fullmatch(r"/(?:intl-[a-zA-Z-]+/)?playlist/([A-Za-z0-9]{22})/?", url.path)
    if url.scheme != "https" or url.hostname != "open.spotify.com" or not match:
        raise ValueError("Expected https://open.spotify.com/playlist/<22-character ID>")
    return match[1]


def spotify_client():
    client_id = os.getenv("SPOTIPY_CLIENT_ID", "").strip()
    if not client_id:
        raise ValueError("Set SPOTIPY_CLIENT_ID as described in README.md.")
    auth = SpotifyPKCE(
        client_id=client_id,
        redirect_uri="http://127.0.0.1:8888/callback",
        scope="playlist-read-private playlist-read-collaborative",
        cache_handler=MemoryCacheHandler(),
        requests_timeout=20,
    )
    return spotipy.Spotify(auth_manager=auth, requests_timeout=20, retries=2)


def get_playlist_name_and_tracks(client, identifier):
    name = client.playlist(identifier, fields="name")["name"]
    page = client.playlist_items(identifier)
    tracks = []
    seen = set()
    while True:
        tracks.extend(page["items"])
        link = page["next"]
        if not link:
            return name, tracks
        if link in seen:
            raise RuntimeError("Spotify returned a repeated playlist page.")
        seen.add(link)
        page = client.next(page)


def track_details(entry):
    if not entry or entry.get("is_local"):
        return None
    track = entry.get("item") or entry.get("track")
    if (not track or track.get("type") != "track" or track.get("is_local")
            or track.get("is_playable") is False):
        return None
    artists = track.get("artists") or []
    artist = (artists[0] or {}).get("name") if artists else None
    if not artist or not track.get("name") or not track.get("id"):
        return None
    return track["name"], artist, track["id"]


def safe_name(value):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)
    return cleaned.encode()[:95].decode(errors="ignore").strip(" .") or "untitled"


def is_mp3(path):
    if not path.is_file() or not path.stat().st_size:
        return False
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(path.resolve())],
        capture_output=True, text=True, timeout=30,
    )
    return result.returncode == 0 and result.stdout.strip() == "mp3"


def download_and_convert_to_mp3(url, destination):
    # Keep incomplete downloads out of the final path, even on interruption.
    with TemporaryDirectory(dir=destination.parent) as folder:
        options = {
            "paths": {"home": folder},
            "outtmpl": "audio.%(ext)s",
            "format": "bestaudio/best",
            "noplaylist": True,
            "quiet": True,
            "socket_timeout": 20,
            "retries": 3,
            "js_runtimes": {"deno": {}, "node": {}},
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            status = downloader.download([url])
        audio = Path(folder) / "audio.mp3"
        if status:
            raise RuntimeError(f"yt-dlp exited with status {status}")
        if not audio.is_file():
            raise RuntimeError("Conversion produced no audio.mp3")
        if not is_mp3(audio):
            raise RuntimeError("ffprobe found no MP3 audio stream")
        audio.replace(destination)


def search_queries(title, artist):
    clean = re.sub(r"\([^()]*\)|\[[^]]*\]", "", title)
    clean = re.split(r"\s+(?:feat\.?|ft\.?|[-–—])\s+", clean, flags=re.I)[0].strip() or title
    words = clean.split()
    short = " ".join(words[:max(1, len(words) // 2)])
    for query in dict.fromkeys([f"{title} {artist}", f"{clean} {artist}",
                                f"{artist} {short}"]):
        yield query, clean


def normalized(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def search_youtube(query):
    options = {"extract_flat": True, "quiet": True, "socket_timeout": 20,
               "extractor_retries": 2, "nocolor": True}
    with yt_dlp.YoutubeDL(options) as search:
        results = search.extract_info(f"ytsearch5:{query}", download=False)
        return list(results["entries"])


def candidate_ids(title, artist, errors):
    seen = set()
    deferred = []
    # Leave space for a simplified query even if the first search returns five hits.
    for query, clean in search_queries(title, artist):
        try:
            results = search_youtube(query)
        except yt_dlp.utils.DownloadError as error:
            errors.append(f"{query}: {error}")
            continue
        if not results:
            errors.append(f"{query}: no results")
            continue
        before = len(seen)
        for video in results:
            if not video or not video.get("id") or video["id"] in seen:
                continue
            if query != f"{title} {artist}":
                if f" {normalized(clean)} " not in f" {normalized(video.get('title') or '')} ":
                    continue
            seen.add(video["id"])
            if query == f"{title} {artist}" and len(seen) > 3:
                deferred.append(video["id"])
            else:
                yield video["id"]
        if before == len(seen):
            errors.append(f"{query}: no new matching titles")
    yield from deferred


def download_track(title, artist, destination):
    errors = []
    for number, video_id in enumerate(candidate_ids(title, artist, errors), 1):
        url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            download_and_convert_to_mp3(url, destination)
            return
        except (yt_dlp.utils.DownloadError, RuntimeError, subprocess.TimeoutExpired) as error:
            errors.append(f"{url}: {error}")
            if number == 5:
                break
    raise RuntimeError(" | ".join(errors))
