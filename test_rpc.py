import http.server
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock

import jellyfin_anime_rpc as rpc

SESSION = {
    "UserName": "Me",
    "NowPlayingItem": {"Type": "Episode", "Name": "Pilot", "SeriesName": "Frieren",
                       "IndexNumber": 3, "ParentIndexNumber": 1, "RunTimeTicks": 14_400_000_000},
    "PlayState": {"PositionTicks": 600_000_000, "IsPaused": False},
}


class ActivityTest(unittest.TestCase):
    def test_episode(self):
        a = rpc.build_activity(SESSION, 1000, "https://x/c.jpg")
        self.assertEqual((a["details"], a["state"]), ("Frieren", "S1 E3 - Pilot"))
        self.assertEqual(a["timestamps"], {"start": 940_000, "end": 2_380_000})

    def test_paused_has_no_timer(self):
        a = rpc.build_activity({**SESSION, "PlayState": {"IsPaused": True}}, 1000)
        self.assertNotIn("timestamps", a)
        self.assertTrue(a["state"].startswith("Paused"))

    def test_movie(self):
        a = rpc.build_activity({"NowPlayingItem": {"Type": "Movie", "Name": "Akira"}}, 1000)
        self.assertEqual(a["details"], "Akira")
        self.assertNotIn("state", a)

    def test_steady_ignores_jitter_but_not_seeks(self):
        first = rpc.build_activity(SESSION, 1000)
        jitter = rpc.steady(rpc.build_activity(SESSION, 1008), first)
        self.assertEqual(jitter["timestamps"], first["timestamps"])
        seek = rpc.steady(rpc.build_activity(SESSION, 1100), first)
        self.assertNotEqual(seek["timestamps"], first["timestamps"])

    def test_cover_needs_exact_title(self):
        media = {"title": {"romaji": "Sousou no Frieren", "english": "Frieren: Beyond Journey's End",
                           "native": None}, "synonyms": [], "coverImage": {"extraLarge": "url"}}
        with mock.patch.object(rpc, "fetch_json", return_value={"data": {"Page": {"media": [media]}}}):
            self.assertEqual(rpc.anilist_cover("Frieren - Beyond Journey's End"), "url")
            self.assertIsNone(rpc.anilist_cover("Friends"))


class JellyfinTest(unittest.TestCase):
    def test_picks_my_session(self):
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers["Authorization"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps([{"UserName": "Me"}, {**SESSION, "UserName": "Other"},
                                             SESSION]).encode())

            def log_message(self, *args):
                pass

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.handle_request, daemon=True).start()
            found = rpc.now_playing({"jellyfin_url": f"http://127.0.0.1:{server.server_port}/",
                                     "jellyfin_api_key": "k", "jellyfin_user": "me"})
        self.assertEqual(found, SESSION)
        self.assertEqual(seen, [("/Sessions", 'MediaBrowser Token="k"')])


@unittest.skipIf(sys.platform == "win32", "uses a unix socket")
class DiscordTest(unittest.TestCase):
    def test_handshake_then_activity(self):
        received = []
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX) as server:
            server.bind(f"{d}/discord-ipc-0")
            server.listen()

            def serve():
                conn, _ = server.accept()
                with conn, conn.makefile("rwb") as f:
                    for _ in range(2):
                        op, size = struct.unpack("<II", f.read(8))
                        received.append((op, json.loads(f.read(size))))
                        f.write(struct.pack("<II", 1, 2) + b"{}")
                        f.flush()

            t = threading.Thread(target=serve, daemon=True)
            t.start()
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": d}):
                client = rpc.Discord("42")
                client.set_activity({"details": "Frieren"})
                client.pipe.close()
            t.join(5)
        self.assertEqual(received[0], (0, {"v": 1, "client_id": "42"}))
        self.assertEqual(received[1][1]["args"]["activity"], {"details": "Frieren"})


if __name__ == "__main__":
    unittest.main()
