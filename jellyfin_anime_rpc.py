"""Show what you are watching on Jellyfin as a Discord Rich Presence, with AniList covers."""
import functools
import http.client
import json
import os
import pathlib
import socket
import struct
import sys
import time
import urllib.request
import uuid

POLL_SECONDS = 15
NETWORK_ERRORS = (OSError, ValueError, http.client.HTTPException)
ANILIST_QUERY = """query ($search: String) { Page(perPage: 5) { media(search: $search, type: ANIME) {
  title { romaji english native } synonyms coverImage { extraLarge } } } }"""


def fetch_json(url, headers, body=None):
    headers = {"User-Agent": "jellyfin-anime-rpc", "Content-Type": "application/json", **headers}
    data = json.dumps(body).encode() if body else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as r:
        return json.load(r)


def normalize(title):
    return "".join(c for c in (title or "").casefold() if c.isalnum())


@functools.lru_cache(maxsize=256)
def anilist_cover(title):
    reply = fetch_json("https://graphql.anilist.co", {},
                       {"query": ANILIST_QUERY, "variables": {"search": title}})
    # Exact title only: a fuzzy hit would put a random anime cover on a live-action show.
    for media in reply["data"]["Page"]["media"]:
        names = [*media["title"].values(), *media["synonyms"]]
        if normalize(title) in map(normalize, names):
            return media["coverImage"]["extraLarge"]
    return None


def now_playing(config):
    sessions = fetch_json(config["jellyfin_url"].rstrip("/") + "/Sessions",
                          {"Authorization": f'MediaBrowser Token="{config["jellyfin_api_key"]}"'})
    for s in sessions:
        if (s.get("UserName", "").casefold() == config["jellyfin_user"].casefold()
                and s.get("NowPlayingItem", {}).get("Type") in ("Episode", "Movie")):
            return s
    return None


def build_activity(session, now, cover=None):
    item, play = session["NowPlayingItem"], session.get("PlayState", {})
    title = item.get("SeriesName") or item["Name"]
    state = None
    if item["Type"] == "Episode":
        number = item.get("IndexNumber")
        season = item.get("ParentIndexNumber")
        prefix = f"S{season} E{number}" if None not in (season, number) else ""
        state = " - ".join(filter(None, [prefix, item["Name"]]))
    # type 3 = "Watching"; status_display_type 2 = show the title in the member list
    activity = {"type": 3, "status_display_type": 2, "details": title[:128].ljust(2)}
    if play.get("IsPaused"):
        state = " - ".join(filter(None, ["Paused", state]))
    elif item.get("RunTimeTicks"):
        start = int((now - play.get("PositionTicks", 0) / 1e7) * 1000)
        activity["timestamps"] = {"start": start, "end": start + item["RunTimeTicks"] // 10_000}
    if state:
        activity["state"] = state[:128].ljust(2)
    if cover:
        activity["assets"] = {"large_image": cover, "large_text": title[:128].ljust(2)}
    return activity


def steady(activity, previous):
    """Jellyfin reports the position every ~10 s: ignore that jitter, keep real seeks."""
    if activity and previous and "timestamps" in activity and "timestamps" in previous:
        same = all(activity.get(k) == previous.get(k) for k in ("details", "state"))
        drift = abs(activity["timestamps"]["start"] - previous["timestamps"]["start"])
        if same and drift < 15_000:
            activity["timestamps"] = previous["timestamps"]
    return activity


class Discord:
    def __init__(self, client_id):
        self.pipe = self._connect()
        try:
            self._send(0, {"v": 1, "client_id": client_id})
        except BaseException:
            self.pipe.close()
            raise

    @staticmethod
    def _connect():
        base = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("TMPDIR") or "/tmp"
        for i in range(10):
            try:
                if sys.platform == "win32":
                    return open(rf"\\?\pipe\discord-ipc-{i}", "r+b", buffering=0)
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(10)
                    s.connect(f"{base}/discord-ipc-{i}")
                    return s.makefile("rwb", buffering=0)
            except OSError:
                continue
        raise ConnectionError("Discord is not running")

    def _read(self, size):
        data = b""
        while len(data) < size:
            chunk = self.pipe.read(size - len(data))
            if not chunk:
                raise ConnectionError("Discord closed the connection")
            data += chunk
        return data

    def _send(self, op, payload):
        data = json.dumps(payload).encode()
        self.pipe.write(struct.pack("<II", op, len(data)) + data)
        op, size = struct.unpack("<II", self._read(8))
        reply = json.loads(self._read(size))
        if op == 2 or reply.get("evt") == "ERROR":
            raise ConnectionError(f"Discord refused: {reply.get('data') or reply}")

    def set_activity(self, activity):
        self._send(1, {"cmd": "SET_ACTIVITY", "nonce": str(uuid.uuid4()),
                       "args": {"pid": os.getpid(), "activity": activity}})


def current_activity(config):
    session = now_playing(config)
    if not session:
        return None
    item = session["NowPlayingItem"]
    try:
        cover = anilist_cover(item.get("SeriesName") or item["Name"])
    except NETWORK_ERRORS as e:
        print("AniList:", e)
        cover = None
    return build_activity(session, time.time(), cover)


def main():
    path = pathlib.Path(__file__).with_name("config.json")
    if not path.exists():
        sys.exit("Copy config.example.json to config.json and fill it in.")
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    discord = activity = None
    print("Running, Ctrl+C to stop.")
    while True:
        try:
            activity = steady(current_activity(config), activity)
        except NETWORK_ERRORS as e:
            print("Jellyfin:", e)
            activity = None
        # Sent on every poll so the presence comes back after a Discord restart.
        try:
            discord = discord or Discord(str(config["discord_client_id"]))
            discord.set_activity(activity)
        except (OSError, ValueError) as e:
            print("Discord:", e)
            if discord:
                discord.pipe.close()
            discord = None
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
