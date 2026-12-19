# KMay

KMay is a remote-friendly Android and Fire TV media player with an optional self-hosted media proxy.

[Download the signed APK](https://github.com/danieljglover/kmay/releases/latest/download/kmay.apk) · [Releases](https://github.com/danieljglover/kmay/releases) · [Downloader code 5527034](https://aftv.news/5527034)

## Install or update

On an Android-based Fire TV, enter **5527034** in Downloader, open the APK and choose **Install**. Keep KMay installed when updating to preserve your settings and watch history. Open **Settings** to confirm the installed version. Android 6 or later is required.

If you use proxy mode, **upgrade the [media proxy](server/README.md) to 1.8.0 or later first**. Older players also benefit from the server checks. KMay 2.6.0 checks for speech verification before using a proxy for film or episode playback.

In **Settings > Manage sources > Configure server**, enter the server URL including port 8788 and the access token. Choose **Test and save**. For an existing connection, **Test server connection** reports whether English dialogue checks are ready.

## How playback works

- The proxy filters source labels, isolates an eligible soundtrack and checks dialogue from different parts of the programme with a local speech model. It prefers British English when available and accepts other English accents.
- Audio must pass before speed and buffer testing. The player tries the highest-quality verified streams first, taking account of which can sustain playback. Lower-resolution sources are offered separately when needed.
- If no source passes, the player explains why and offers a retry. Picking a provider manually, finishing a comparison early and retrying an alternate stream all require the same English checks. Subtitle language is independent.
- A silent film, a music-only sample, an inaccessible soundtrack or conflicting audio tracks can leave no usable source. Sampling cannot guarantee the language of every scene.

These checks cover films and episodes in proxy mode. Standalone playback, Live TV and trailer previews have separate playback paths. Catalogues do not guarantee availability. Use sources you are authorised to access.

## Features

- Film and series discovery, search, collections and continue watching.
- A focus-driven billboard with optional trailer previews and remote controls.
- Native HLS and DASH playback, subtitles and automatic episode progression.
- Live TV with a programme guide, channel numbers, favourites, a mini guide and alternative sources.
- Daily server source discovery and playback health checks.

## Build and test

Install JDK 17 and Android SDK 35. Set `ANDROID_HOME` or configure `sdk.dir` in an untracked `local.properties` file.

```sh
./gradlew assembleDebug testDebugUnitTest lint assembleDebugAndroidTest
```

Use `gradlew.bat` on Windows. Debug builds use `uk.kmay.media.debug`. The release package is `uk.kmay.media`.

For a signed release, provide `.signing/signing.properties` in the checkout or `~/.config/kmay/signing/signing.properties` with an absolute `storeFile` path and `storePassword`, `keyAlias` and `keyPassword`. Keep these files private. Run `./gradlew assembleRelease`.

For [proxy tests](server/README.md#verification) use Python 3.13, FFmpeg and ffprobe. For Android device tests, install FFmpeg with libx264, run `python tests/live_fixture.py` from the checkout and `adb reverse tcp:8799 tcp:8799`, then run `./gradlew connectedDebugAndroidTest`. Two additional playback tests accept `proxyUrl` and `proxyToken` instrumentation arguments. Use a test server and keep credentials out of shared logs. Some device tests load public sample media and catalogue data.
