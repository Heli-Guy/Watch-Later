# Watch Later

A small personal app for saving YouTube videos at the resolution you pick (144p up to 4K), as audio only (M4A or MP3), or as subtitles (SRT).

It runs on your **Mac** or **Windows PC**, which does the downloading. You can use it on that computer or **on your iPhone**, which just acts as the remote control.

## One-time setup (Mac)

1. Install **Homebrew** if you don't have it yet. Paste this into Terminal and follow the prompts:
   ```
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
2. Install the download engine and its helpers:
   ```
   brew install yt-dlp ffmpeg deno
   ```
   - **yt-dlp** downloads the video.
   - **ffmpeg** combines the separate video and audio streams. Without it, YouTube only offers 360p.
   - **Deno** solves YouTube's playback checks. Without it, HD formats may be missing.
3. Download this repo: **Code › Download ZIP**, then unzip it somewhere permanent, such as `Documents/Watch Later`.
4. Make the launcher runnable (needed once, because GitHub ZIPs drop the permission):
   ```
   chmod +x ~/Documents/Watch\ Later/Watch\ Later.command
   ```
5. If macOS says it "could not verify" the file is free of malware, clear the download flag once:
   ```
   xattr -dr com.apple.quarantine ~/Documents/Watch\ Later
   ```

## One-time setup (Windows)

Step-by-step guide with iPhone, Tailscale and troubleshooting sections: **[SETUP-WINDOWS.md](SETUP-WINDOWS.md)**. Short version:

1. Open **Terminal** (or PowerShell) and install Python and the download tools with Windows' built-in installer:
   ```
   winget install Python.Python.3.12 yt-dlp.yt-dlp Gyan.FFmpeg DenoLand.Deno
   ```
   Accept the prompts, then **close Terminal** so the new programs are picked up.
2. Download this repo: **Code › Download ZIP**. Right-click the ZIP › **Properties**, tick **Unblock** if you see it, click **OK**, then **Extract All** to somewhere permanent, such as `Documents\Watch Later`.

## Using it on Windows

Double-click **Watch Later.bat**. If SmartScreen warns you, click **More info › Run anyway**. When Windows Firewall asks about Python, allow **Private networks**; the iPhone needs that.

The rest works as on the Mac: the app opens in your browser, files go to **Downloads › Watch Later**, and yt-dlp is updated once a day. Leave the black Terminal window open while you use it.

## Using it on the Mac

Double-click **Watch Later.command**. The first time, macOS may block it: right-click it, choose **Open**, then **Open** again. If macOS asks whether Python may accept incoming network connections, choose **Allow**; the iPhone needs that.

A Terminal window opens (leave it open) and the app opens in your browser at `http://localhost:8765`. Paste a link, tap **Get video**, then pick a resolution.

Files go to **Downloads › Watch Later**. The launcher also updates yt-dlp once a day, because YouTube changes often.

## Using it on the iPhone

1. Start the app on your computer. Its page and the Terminal window show the **iPhone address** (for example `http://Your-Mac.local:8765`) and a **6-digit access code**.
2. On the iPhone, open that address in **Safari** while connected to the same Wi-Fi, and enter the code. It's remembered after that.
3. Tap **Share › Add to Home Screen** to get a Watch Later icon.
4. When a download finishes, tap **Save to iPhone**. The file lands in **Files › Downloads**. To put a video in Photos, open it in Files, tap Share, then **Save Video**.

**Away from home:** install the free [Tailscale](https://tailscale.com) app on both the computer and the iPhone, signed in to the same account. Then use the computer's Tailscale address instead (it starts with 100., e.g. `http://100.x.y.z:8765`). The computer must be awake with the app running.

**From the YouTube app:** you can open `http://Your-Mac.local:8765/?url=<video link>` and the app loads that video straight away. That makes it easy to build a Shortcuts share-sheet action later.

## Notes

- **Codecs:** up to 1080p, the app picks H.264 when YouTube offers it, which plays everywhere. YouTube only serves 2K and 4K as VP9 or AV1, which QuickTime or the Windows Photos app may not play; VLC will.
- **Access code:** stored in `~/.watch-later.json`. Delete that file to get a new code (every phone will need to enter it again).
- **Errors:** if downloads start failing, run `brew upgrade yt-dlp` (Mac) or `winget upgrade yt-dlp.yt-dlp` (Windows). YouTube breaks yt-dlp from time to time, and fixes usually arrive within days.
- **Fair use:** only download videos you have the right to keep. Downloading may break YouTube's Terms of Service.

## Settings (optional)

| Environment variable | Default | Purpose |
|---|---|---|
| `YTDL_PORT` | `8765` | Port the app listens on |
| `YTDL_OUT` | `~/Downloads/Watch Later` | Where files are saved |
