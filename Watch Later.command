#!/bin/bash
# Double-click this file on your Mac to start Watch Later.
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.deno/bin:$PATH"

if ! command -v yt-dlp >/dev/null 2>&1; then
  echo "yt-dlp is missing. Install it once with:"
  echo "    brew install yt-dlp ffmpeg deno"
  echo
  read -n 1 -s -r -p "Press any key to close."
  exit 1
fi

# YouTube changes often; keep the download engine current (at most once a day).
STAMP="$HOME/.watch-later-updated"
if command -v brew >/dev/null 2>&1 && [ -z "$(find "$STAMP" -mtime -1 2>/dev/null)" ]; then
  echo "Checking for yt-dlp updates…"
  HOMEBREW_NO_AUTO_UPDATE= brew upgrade yt-dlp >/dev/null 2>&1
  touch "$STAMP"
fi

exec /usr/bin/python3 watch_later.py "$@"
