# jellyfin-anime-rpc

Shows the anime you are watching on Jellyfin as a Discord Rich Presence: title, episode, progress bar and AniList cover.

- One Python file, no dependencies.
- Covers come from AniList, so your Jellyfin server does not need to be reachable from the internet.
- Movies and non-anime shows work too, without a cover.

> **Early version:** covered by unit tests only so far, not yet tried against a live Jellyfin server and Discord client. Please open an issue if something breaks.

## Setup

Requires Python 3.9+ and the Discord desktop app, on the same PC.

1. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications). Its name is what Discord shows after "Watching". Copy the **Application ID**.
2. In Jellyfin, open **Dashboard > API Keys** and create a key.
3. Copy `config.example.json` to `config.json` and fill it in:

| Key | Value |
| --- | --- |
| `jellyfin_url` | Server address, e.g. `http://localhost:8096` |
| `jellyfin_api_key` | The key from step 2 |
| `jellyfin_user` | Your Jellyfin username |
| `discord_client_id` | The Application ID from step 1 |

4. Run it:

```
python jellyfin_anime_rpc.py
```

`config.json` holds your API key. It is git-ignored: keep it private.

## Limitations

- The series title must match an AniList title or synonym exactly (case and punctuation are ignored), otherwise no cover is shown.
- All seasons of a series share the cover that matches the series title.

## Tests

```
python -m unittest
```

## License

MIT
