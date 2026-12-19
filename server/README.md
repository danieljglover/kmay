# KMay media proxy

The proxy resolves sources, tests playback, checks dialogue locally and serves short-lived relay URLs to KMay. Version 1.8.0 retains API version 1. Existing players can use the upgraded service without reconfiguration.

## Install and upgrade

Run from the `server` directory on a Linux host with Docker Compose. For a first installation, copy `.env.example` to `.env`, choose a private LAN address for `KMAY_BIND` and set a random `KMAY_TOKEN`. The default bind address is loopback.

For upgrades, keep the existing `.env` and `data` directory. Back up both, including a consistent SQLite backup, before replacing the application files. Build first so the current proxy can keep running until the switch. Recreating the container interrupts active sessions.

```sh
mkdir -p data
sudo chown 1000:1000 data
docker compose build proxy
docker compose up -d --no-build proxy
docker compose ps
```

The container runs as UID 1000 with two CPUs and a 3 GB memory limit. The build downloads the pinned multilingual Whisper base model (about 150 MB), checks its SHA-256 digests and includes it in the image. No API key, GPU, model server or runtime model downloads are needed.

Connect to `http://YOUR_SERVER_IP:8788` over a trusted private network. Restrict inbound access to trusted devices and block container access to internal networks except the required resolver. Store configured manifests, API tokens and relay URLs privately. Keep the previous image and application files for rollback.

## English dialogue policy

Film and episode checks use [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with the [multilingual base model](https://huggingface.co/Systran/faster-whisper-base). Audio stays in memory on the proxy. KMay does not transcribe the programme, upload the samples or retain the audio.

1. Request English results and reject providers or source labels that explicitly exclude English. Unspecified metadata requires inspection. A filename, flag or English subtitle cannot verify a soundtrack.
2. Prefer main programme audio, then British English when several English tracks are available. For HLS and DASH, pin the tested rendition and video variant while retaining subtitles. For a muxed file, require a single identifiable audio track with no conflicting language tag.
3. Sample up to six distinct parts of the programme for up to ten seconds each. Positions vary by source. For a seekable file, check after five seconds and stop reading that section once the detector has enough speech. A voice activity detector combines short lines from the same track until it has at least three seconds of speech. Two independent samples must each score at least 0.85 for English. A non-English score of at least 0.65 rejects that track. Short samples cannot establish the language of every scene.
4. Each soundtrack check has a 24 MiB and 24 request limit. The proxy handles upstream requests and only passes local bytes to the decoder. An unavailable model, unreadable audio, ambiguous tracks, insufficient dialogue or unsupported encryption cannot produce a passing result.
5. Only verified sources enter speed testing and ranking. Measured quality takes precedence over download speed at the same eligibility level. Confirmed episodes have priority over uncertain matches. The top three eligible streams can be buffer-tested in order, stopping at the first that sustains 1.5x playback. Sources below 1080p are offered for manual selection if nothing better passed.

The same rules apply to daily verification, manual provider selection, early completion and fallback. Live TV and trailer previews are separate. Dialogue-free demo media may be unavailable in proxy mode.

## Discovery and API

Discovery runs at 04:00 Europe/London with catch-up after downtime. It reads the configured community directories and checks up to 100 new candidates alongside registered providers. Each batch has four concurrent add-on checks and a 15-minute verification budget. A listing alone does not enable a provider.

Comparisons have a 60-second budget. Each provider gets up to 30 seconds to find links and 20 seconds for validation and speed tests, excluding time waiting for the test slots. Clients that request a buffer test allow up to 20 additional seconds.

Check `/healthz` for service health. The control endpoints under `/v1/` use a bearer token. Authenticated `/v1/status` reports `version`, `features.english_audio` and `speech_ready`. Verified playback results carry `audio_language=en` and `audio_verification=speech`. The API also includes provider management, comparison jobs, manual resolution, Live TV and trailer lookup.

## Verification

From the repository root, install FFmpeg with ffprobe and use a Python 3.13 virtual environment.

```sh
python -m pip install -r server/requirements.txt pytest pytest-asyncio httpx
python -m pytest server/tests -q
```

The unit tests need no model download. To test the real detector offline after installing the model, supply two local recordings with clear speech in different languages. The script generates temporary test video, marks both soundtracks as English and checks progressive MP4, DASH, muxed HLS and HLS with separate audio. It requires FFmpeg with libx264.

```sh
python server/speech_model.py
python tests/verify_dialogue.py english.wav non-english.wav
```

The default model directory for a local installation is `~/.cache/kmay/whisper-base`. Set `KMAY_WHISPER_MODEL` to choose another location for installation and runtime.
