# Local AI Jarvis

Local AI Jarvis is a local-first Windows desktop assistant focused on privacy, fast voice control, and practical automation.

It wakes on a double clap or the word `Jarvis`, recognizes commands offline, shows a live desktop orb while running, and can launch apps, games, music, folders, and web actions from natural language.

## Highlights

- offline speech recognition with local Whisper or Vosk
- double-clap or voice wake
- visible desktop orb while the assistant is active
- app, game, folder, website, and music launching
- multi-action commands such as `open discord and chrome`
- local usage memory that adapts to your phrasing over time
- local-first design with minimal cloud dependency

## Why this project

Most desktop assistants are either cloud-heavy, locked into one ecosystem, or too intrusive for a simple personal workflow. This project is meant to be a more practical alternative: a customizable Windows assistant that stays as local as possible, gives clear visual feedback through the orb, and can be extended with your own apps, games, aliases, bundles, and routines.

## Privacy model

This project is designed to stay local:

- speech recognition runs on your machine
- clap detection uses live microphone amplitude only
- habit learning is stored in local JSON files under `data/`
- no cloud API calls are required for normal command execution

Current news lookups are the main exception: if you ask for current news, Jarvis fetches fresh Google News RSS headlines.

## What it can do

Example commands:

- `open spotify`
- `open discord and vscode`
- `fire up discord`
- `bring up chrome and then play gustave on spotify`
- `play bohemian rhapsody`
- `throw on gustave by lorien testard on spotify`
- `open my work apps`
- `open downloads`
- `open youtube`
- `open minecraft`
- `open valorant`
- `search spotify for runaway`
- `play on youtube blinding lights`
- `search for best mechanical keyboards`
- `latest news`
- `news about ai`
- `tell me the latest news on japan`
- `close discord`
- `pause`
- `resume`
- `next song`
- `previous song`
- `turn it up a bit`
- `shut down mass effect legendary edition`

Jarvis can also:

- define custom bundles like `work apps`
- define manual app, game, song, website, and folder aliases
- auto-discover Start Menu apps
- scan Steam libraries and configured game folders for launchable games

## Setup

1. Install Python 3.11+.
2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Download an offline Vosk model for wake-word detection and set `vosk_model_path`.
4. Let `faster-whisper` download the configured Whisper model on first run, or pre-download it yourself.
5. Copy `config\assistant_config.example.json` to `config\assistant_config.json`.
6. Edit the config for your machine.
7. Start the assistant:

```powershell
python main.py
```

To run it silently in the background:

```powershell
wscript .\run_jarvis_hidden.vbs
```

If clap wake is not triggering, run the local mic monitor:

```powershell
python tools\mic_debug.py
```

## Config notes

App targets can be:

- `.exe` paths
- `.lnk` shortcut paths
- folders
- URLs
- protocol URIs like `spotify:track:...`
- shell URIs like `shell:AppsFolder\SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify`

Song targets can be:

- local audio files
- folders or playlists
- URLs
- Spotify or YouTube Music links

Song entries can include `spoken_aliases` for pronunciation-friendly matching. This is especially useful for:

- Spanish titles with accents, such as `senorita` for `señorita`
- French titles where the spoken form drops accents
- Japanese and Korean songs where you want romanized phrases like `gurenge` or `bomnal`

Useful config values:

- `music_volume_boost`
- `steam_root_paths`
- `game_library_paths`
- `spotify_warm_focus_delay_ms`
- `spotify_focus_delay_ms`
- `command_silence_seconds`
- `speech_backend`
- `whisper_model`
- `whisper_compute_type`
- `command_speech_threshold`
- `open_news_in_browser`
- `news_headline_count`

For reliable Spotify playback, create a Spotify developer app and set:

- `spotify_client_id`
- `spotify_redirect_uri`

Jarvis stores Spotify auth tokens locally in `data\spotify_auth.json` and uses the Spotify Web API to search tracks and start playback on your active Spotify device.

Example song config:

```json
"songs": {
  "senorita": {
    "target": "spotify:track:example",
    "aliases": ["señorita"],
    "spoken_aliases": ["senorita", "senyorita"]
  },
  "gurenge": {
    "target": "spotify:track:example",
    "aliases": ["紅蓮華"],
    "spoken_aliases": ["gurenge", "lisa gurenge"]
  },
  "spring day": {
    "target": "spotify:track:example",
    "aliases": ["봄날"],
    "spoken_aliases": ["bomnal", "spring day bts"]
  }
}
```

## Adaptation

Jarvis stores lightweight usage history in `data\memory.json`.

That memory helps it:

- prefer names you use often
- learn phrase aliases for apps and songs you repeatedly trigger
- improve fuzzy matching over time without sending anything anywhere

## Wake behavior

The assistant waits locally for either:

- two clap spikes close together
- the spoken wake phrase `Jarvis`

After that it listens for your command.

You can also say the wake phrase and command together, such as:

- `Jarvis open Discord`
- `Jarvis open Chrome and Spotify`
- `Jarvis search for best ramen near me`

You will likely need to tune these config values for your microphone:

- `clap_threshold`
- `clap_window_seconds`
- `cooldown_seconds`
- `input_device`

## Limitations

- Auto-discovery is limited to the local folders you allow it to scan.
- Offline speech quality depends heavily on your microphone and local speech model.
- Song matching is based on configured aliases and local fuzzy matching, not full internet search.
- Pronunciation-aware matching works best when you add `spoken_aliases` for songs whose spoken form differs a lot from the written title.

## Publishing notes

If you publish this project, keep these files local and out of the repo:

- `config/assistant_config.json`
- `data/`
- `models/`
- downloaded archives such as local model `.zip` files

This repo already includes a `.gitignore` for that. Public users should rely on:

- `config/assistant_config.example.json`
- `requirements.txt`
- this README

## Files

- [main.py](c:\Users\ivann\Documents\AI Jarvis\main.py)
- [jarvis_local\assistant.py](c:\Users\ivann\Documents\AI Jarvis\jarvis_local\assistant.py)
- [config\assistant_config.example.json](c:\Users\ivann\Documents\AI Jarvis\config\assistant_config.example.json)
