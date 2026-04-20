# Local AI Jarvis

Local AI Jarvis is a local-first Windows desktop assistant built for fast voice control, privacy, and everyday convenience.

It can wake on a double clap or the word `Jarvis`, recognize commands offline, show a live on-screen orb while active, and launch apps, games, music, folders, and web searches from natural language.

## Highlights

- wakes on a double clap
- wakes when you say `Jarvis`
- recognizes spoken requests offline with local Whisper or Vosk
- shows a purple sphere in the upper-right corner while running
- opens apps by name
- opens games by name
- plays songs by name
- handles multi-open requests like "open Discord and Spotify and VS Code"
- slowly adapts to your habits using a local JSON memory file

## Why this project

Most desktop assistants are either cloud-heavy, locked into one ecosystem, or too invasive for a simple personal workflow. This project is meant to be a more practical alternative: a customizable Windows assistant that stays as local as possible, gives clear visual feedback through the orb, and can be extended with your own apps, games, aliases, bundles, and routines.

## Privacy model

This project is designed to stay local:

- speech recognition uses local Whisper or Vosk models on your machine
- clap detection is done from live microphone amplitude only
- habit learning is stored in local JSON files under `data/`
- no cloud API calls are required

News lookups are the main exception: when you ask for current news, Jarvis fetches fresh Google News RSS headlines so it can read back something current.

## What it can do

Examples:

- `open spotify`
- `open discord and vscode`
- `fire up discord`
- `bring up chrome and then play gustave on spotify`
- `launch chrome, notion, and cursor`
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

You can also define custom bundles like `work apps` that open several apps at once.
You can define games separately if they need launch arguments or launcher-specific commands.
Jarvis also auto-discovers Steam library games and scans configured game folders for launchable files.

## Setup

1. Install Python 3.11+.
2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Download an offline Vosk model for wake-word detection and set `vosk_model_path`.
4. For better multilingual command recognition, let `faster-whisper` download the configured Whisper model on first run, or pre-download it yourself.
5. Copy `config\assistant_config.example.json` to `config\assistant_config.json`.
6. Edit the config with paths to your apps, songs, bundles, and model settings.
7. Start the assistant:

```powershell
python main.py
```

To run it silently in the background, use:

```powershell
wscript .\run_jarvis_hidden.vbs
```

When Jarvis is active, a purple orb appears in the upper-right corner so you can tell it is running. The orb changes state when Jarvis wakes, listens, thinks, or completes an action.

If clap wake is not triggering, run the local mic monitor:

```powershell
python tools\mic_debug.py
```

## GitHub publishing

If you want to publish this project for other people to use, keep these files local and out of the repo:

- `config/assistant_config.json`
- `data/`
- `models/`
- downloaded archives like local model `.zip` files

This repo already includes a `.gitignore` for that. Other people should use:

- `config/assistant_config.example.json` as the template
- `requirements.txt` for dependencies
- the README for setup steps

Typical publish flow:

```powershell
git init
git add .
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/YOUR_NAME/YOUR_REPO.git
git push -u origin main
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
- folders/playlists
- URLs
- Spotify/YouTube Music/custom protocol links

Song entries can also include `spoken_aliases` for pronunciation-friendly matching. This is especially useful for:

- Spanish titles with accents like `senorita` for `señorita`
- French titles where the spoken form drops accents
- Japanese and Korean songs where you want romanized phrases like `gurenge`, `yoasobi gunjo`, or `bts bomnal`

The assistant can also auto-discover Start Menu apps and scan your local music folders, so manual config is mostly for custom aliases, bundles, or special launch commands.

`music_volume_boost` controls how much Jarvis nudges the system volume upward after starting a song.
`steam_root_paths` and `game_library_paths` control where Jarvis looks for installed games.
`spotify_warm_focus_delay_ms` and `spotify_focus_delay_ms` control how quickly Jarvis drives Spotify when it is already open versus cold-starting.
`command_silence_seconds` controls how quickly Jarvis stops listening once you finish speaking.
`speech_backend` controls the command recognizer. Use `whisper` for multilingual speech, or `vosk` if you want the older lightweight path.
`whisper_model` controls the quality/speed tradeoff. `small` is a good default, `medium` is more accurate, and larger models need a stronger machine.
`whisper_compute_type` controls local inference speed. `int8` is the safest CPU default.
`command_speech_threshold` controls how loudly you need to speak before Jarvis starts capturing a Whisper command.
`open_news_in_browser` controls whether it also opens Google News after speaking.
`news_headline_count` controls how many headlines it reads in each briefing.

For reliable Spotify playback, create a Spotify developer app and set:

- `spotify_client_id`
- `spotify_redirect_uri`

Jarvis will store Spotify auth tokens locally in `data\spotify_auth.json` and use the official Spotify Web API to search tracks and start playback on your active Spotify device.

Bundles are named groups of apps that can all be opened together.

Example song config:

```json
"songs": {
  "senorita": {
    "target": "spotify:track:example",
    "aliases": ["señorita"],
    "spoken_aliases": ["senorita", "senyorita"]
  },
  "紅蓮華": {
    "target": "spotify:track:example",
    "spoken_aliases": ["gurenge", "lisa gurenge"]
  },
  "봄날": {
    "target": "spotify:track:example",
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

## Clap wake

The assistant waits locally for either:

- two clap spikes close together
- the spoken wake phrase `Jarvis`

After that it listens for your full command.

You can also say the wake phrase and command together, like:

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
- Truly good offline speech quality depends on the microphone and the local speech model you use.
- Song matching is based on configured aliases and local fuzzy matching, not internet search.
- Pronunciation-aware matching works best when you add a few `spoken_aliases` for songs whose spoken form differs a lot from the written title.

## Files

- [main.py](c:\Users\ivann\Documents\AI Jarvis\main.py)
- [jarvis_local\assistant.py](c:\Users\ivann\Documents\AI Jarvis\jarvis_local\assistant.py)
- [config\assistant_config.example.json](c:\Users\ivann\Documents\AI Jarvis\config\assistant_config.example.json)
