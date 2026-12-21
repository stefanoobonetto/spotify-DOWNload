# Spotify-DOWNload

This CLI reads Spotify playlist metadata, searches YouTube for each title and first artist, and converts the first successful result to MP3 with a target bitrate of 192 kb/s. The result can be a different recording. Only download material you have permission to use.

## Setup

Use Python 3.11 or newer. Install FFmpeg (including ffprobe) and a recent Deno or Node.js runtime for YouTube extraction. On macOS with Homebrew, run `brew install ffmpeg deno`. On other systems, install [FFmpeg](https://ffmpeg.org/download.html) and [Deno](https://deno.com/) and add them to PATH.

From the project directory on macOS or Linux, run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows PowerShell, use `py -m venv .venv` and `.\.venv\Scripts\Activate.ps1`, then run the same pip command.

## Spotify sign-in

1. Open your app in the [Spotify developer dashboard](https://developer.spotify.com/dashboard) or create one with Web API access.
2. Register the exact redirect URI `http://127.0.0.1:8888/callback` and save the settings.
3. Set the client ID in the terminal where you run the CLI.

```sh
export SPOTIPY_CLIENT_ID="your-client-id"
```

In PowerShell use `$env:SPOTIPY_CLIENT_ID = "your-client-id"`.

The CLI uses PKCE and keeps tokens in memory. It opens a browser for authorization each run. No client secret is needed. If you used the credentials from an earlier version, rotate the exposed secret in the developer dashboard.

## Run

```sh
source .venv/bin/activate
export SPOTIPY_CLIENT_ID="your-client-id"
python main.py
```

Paste a Spotify playlist link at the prompt, or pass the quoted link as an argument. Start with a playlist you own. If Spotify returns 403 or 404, check the signed-in account, app access and [playlist availability](https://developer.spotify.com/personal/documentation/web-api/reference/get-playlists-items).

Files go to `output/<playlist> [playlist ID]/<title> - <artist> [track ID].mp3`. IDs keep same-name tracks and playlists separate. Earlier versions' files are left in place and aren't matched automatically.

Rerun the same command to retry failures. The CLI skips existing files with an MP3 audio stream, local tracks, episodes and unavailable entries. It checks each new conversion with ffprobe before moving it into place. A failed track does not stop the remaining downloads. The summary counts skipped entries separately from failures. Playlist errors and track failures produce a nonzero exit status.

## Retry failed tracks

Each pass tries up to five distinct YouTube videos per missing track. If the original search fails, the CLI tries a title without extra credits or version labels and an artist-first search with a shortened title. Alternative matches may be different versions of the song.

After the first pass, the CLI retries failed tracks once. Each playlist folder contains a `failed_tracks.csv` with the remaining failures, Spotify IDs and errors from both passes. A header alone means there are no outstanding failures. To retry just those rows without Spotify sign-in, run

```sh
python main.py --retry-failed "output/Your playlist [playlist ID]/failed_tracks.csv"
```

## Verify locally

```sh
python -m pip check
python -m unittest -v
```

Tests run offline. Spotify responses are simulated. The conversion test uses yt-dlp on a generated WAV file and skips if FFmpeg or ffprobe is missing.
