import os
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import yt_dlp

import main
import utils

ID = "3cEYpjA9oz9GiPac4AsH4n"
URL = f"https://open.spotify.com/playlist/{ID}"


def entry(identifier):
    return {"item": {"id": identifier, "type": "track", "name": "../100%:song",
                     "artists": [{"name": "a/b"}]}}


class WorkflowTests(unittest.TestCase):
    def test_links(self):
        for suffix in ("", "/?si=123", "#track"):
            self.assertEqual(utils.playlist_id(URL + suffix), ID)
        for link in ("", URL[:-1], URL.replace("playlist", "album"),
                     URL.replace("open.spotify.com", "example.com")):
            with self.assertRaises(ValueError):
                utils.playlist_id(link)

    @patch.dict(os.environ, {}, clear=True)
    def test_no_credentials(self):
        with self.assertRaisesRegex(ValueError, "SPOTIPY_CLIENT_ID"):
            utils.spotify_client()

    def test_pagination(self):
        client = Mock()
        client.playlist.return_value = {"name": "list"}
        client.playlist_items.return_value = {"items": [entry("a")], "next": "page2"}
        client.next.return_value = {"items": [entry("b")], "next": None}
        self.assertEqual(utils.get_playlist_name_and_tracks(client, ID),
                         ("list", [entry("a"), entry("b")]))
        client.next.return_value["next"] = "page2"
        with self.assertRaises(RuntimeError):
            utils.get_playlist_name_and_tracks(client, ID)

    def test_unsupported(self):
        for item in (None, {"item": None}, {"track": {"type": "episode"}},
                     dict(entry("a"), is_local=True), {"item": {"type": "track"}}):
            self.assertIsNone(utils.track_details(item))
        self.assertEqual(utils.track_details({"track": entry("a")["item"]})[2], "a")

    @patch("main.shutil.which", return_value="installed")
    @patch("main.spotify_client")
    @patch("main.download_track")
    @patch("main.is_mp3", side_effect=lambda path: path.is_file())
    def test_failure_then_resume(self, probe, download, client, which):
        client.return_value.playlist.return_value = {"name": "../../list"}
        client.return_value.playlist_items.return_value = {
            "items": [entry("a"), None, entry("b"), entry("b")], "next": None,
        }

        def attempt(title, artist, path):
            if download.call_count <= 3 and "[a]" in path.name:
                raise RuntimeError("offline")
            path.touch()

        download.side_effect = attempt
        with TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(main.main(URL, root), 1)
            self.assertEqual(download.call_count, 3)
            report = next(root.glob("*/*.csv"))
            self.assertIn("Pass 2: RuntimeError: offline", report.read_text())
            self.assertEqual(main.retry_failed(report), 0)
            self.assertEqual(download.call_count, 4)
            self.assertEqual(len(report.read_text().splitlines()), 1)
            self.assertEqual(len(list(root.glob("*/*.mp3"))), 2)

    @patch("utils.yt_dlp.YoutubeDL")
    def test_empty_search_preserves_existing_file(self, downloader):
        downloader.return_value.__enter__.return_value.download.return_value = 0
        with TemporaryDirectory() as folder:
            target = Path(folder) / "old.mp3"
            target.write_bytes(b"old")
            with self.assertRaises(RuntimeError):
                utils.download_and_convert_to_mp3("ytsearch1:missing", target)
            self.assertEqual(target.read_bytes(), b"old")
            self.assertEqual(list(target.parent.iterdir()), [target])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
    def test_real_conversion(self):
        real_downloader = yt_dlp.YoutubeDL
        with TemporaryDirectory(prefix="100% [test]") as folder:
            source = Path(folder) / "tone.wav"
            target = source.with_suffix(".mp3")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "sine=duration=0.25", str(source)], check=True)
            self.assertFalse(utils.is_mp3(source))
            # Permit local input only for this offline fixture.
            with patch("utils.yt_dlp.YoutubeDL",
                       lambda opts: real_downloader(dict(opts, enable_file_urls=True))):
                utils.download_and_convert_to_mp3(source.as_uri(), target)
            self.assertTrue(utils.is_mp3(target))
            self.assertEqual(set(target.parent.iterdir()), {source, target})

    @patch("utils.search_youtube")
    @patch("utils.download_and_convert_to_mp3")
    def test_search_fallback(self, download, search):
        search.side_effect = [[], [{"id": "a", "title": "Song"}],
                              [{"id": "a", "title": "Song"}, {"id": "b", "title": "Other"},
                               {"id": "c", "title": "Artist - Song"}]]
        download.side_effect = [yt_dlp.utils.DownloadError("403"), None]
        utils.download_track("Song (feat. Guest)", "Artist", Path("test.mp3"))
        self.assertEqual([call.args[0] for call in search.call_args_list],
                         ["Song (feat. Guest) Artist", "Song Artist", "Artist Song"])
        self.assertEqual(download.call_count, 2)
        self.assertTrue(download.call_args.args[0].endswith("=c"))

    @patch("utils.search_youtube")
    @patch("utils.download_and_convert_to_mp3", side_effect=RuntimeError("conversion failed"))
    def test_limit(self, download, search):
        search.return_value = [{"id": str(i), "title": "Song"} for i in range(7)]
        with self.assertRaisesRegex(RuntimeError, "conversion failed"):
            utils.download_track("Song", "Artist", Path("test.mp3"))
        self.assertEqual(download.call_count, 5)
