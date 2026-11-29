# Setup on the Windows PC

How to install and run **Watch Later** on a personal Windows 10 or 11 PC, and use it from your iPhone.

You only need to do the setup once. It takes about 15 minutes, mostly waiting for downloads.

---

## 1. Install Python and the download tools

1. Click **Start**, type **Terminal**, and open it. (On older Windows 10, open **PowerShell** instead.)
2. Paste this line and press **Enter**:

   ```
   winget install Python.Python.3.12 yt-dlp.yt-dlp Gyan.FFmpeg DenoLand.Deno
   ```

3. If it asks you to agree to the source terms, type **Y** and press **Enter**. If Windows asks whether to allow changes to your PC, click **Yes**.
4. Wait until all four installs say **Successfully installed**.
5. **Close Terminal.** The new programs only show up in a fresh window.

What each one does:

| Program | Purpose |
|---|---|
| **Python** | Runs the Watch Later app itself |
| **yt-dlp** | Downloads the video from YouTube |
| **FFmpeg** | Joins the separate video and sound streams. Without it, YouTube only offers 360p. |
| **Deno** | Solves YouTube's playback checks. Without it, HD formats may be missing. |

### Check that it worked

Open a **new** Terminal window and paste:

```
py --version; yt-dlp --version; deno --version; ffmpeg -version
```

You should see a version number for each. If one says *"not recognized"*, see **Troubleshooting** at the end.

---

## 2. Download and unzip Watch Later

1. Get **Watch-Later.zip** in one of two ways:
   - from the copy you were sent, or
   - from GitHub: go to **github.com/Heli-Guy/watch-later**, click the green **Code** button, then **Download ZIP**.
2. In your **Downloads** folder, **right-click the ZIP › Properties**.
3. If there's an **Unblock** checkbox at the bottom, tick it and click **OK**. This stops Windows warning about each file.
4. **Right-click the ZIP › Extract All…**, choose your **Documents** folder, then click **Extract**.

You should now have a folder like **Documents\Watch-Later** containing **Watch Later.bat**.

---

## 3. Start Watch Later

1. Open the folder and **double-click Watch Later.bat**.
2. If a blue **"Windows protected your PC"** box appears, click **More info**, then **Run anyway**. This only happens the first time.
3. When **Windows Security / Firewall** asks about Python, tick **Private networks** and click **Allow**. The iPhone needs this to connect.
4. A black window opens and shows something like:

   ```
   Watch Later
   -------------
   On this computer: http://localhost:8765
   On iPhone:        http://192.168.1.25:8765
   Access code:      123456
   Saving to:        C:\Users\you\Downloads\Watch Later
   ```

5. Watch Later opens in your browser. **Leave the black window open** while you use it; closing it stops the app.

**Tip:** right-click **Watch Later.bat › Send to › Desktop (create shortcut)** for a desktop icon.

---

## 4. Download a video

1. Copy a YouTube link (a video, Short, or YouTube Music track).
2. Paste it into Watch Later and click **Get video**.
3. Pick a tab:
   - **Video**: choose a resolution (144p up to 4K).
   - **Audio**: M4A (original quality) or MP3.
   - **Subtitles**: SRT files.
4. Click **Download**. When it finishes, click **Show in folder**.

Files are saved in **Downloads › Watch Later**.

> **Note:** YouTube only offers 2K and 4K in VP9 or AV1 formats. The Windows Photos app may not play those; the free **VLC** player will. 1080p and below play everywhere.

---

## 5. Use it from your iPhone (same Wi-Fi)

1. Make sure Watch Later is running on the PC.
2. On the iPhone, open **Safari** and go to the **On iPhone** address from the black window (for example `http://192.168.1.25:8765`).
3. Enter the **6-digit access code**. The iPhone remembers it.
4. Tap **Share › Add to Home Screen** to get a Watch Later icon.
5. After a download finishes, tap **Save to iPhone**. The file goes to **Files › Downloads**. To put a video in Photos, open it in Files, tap **Share**, then **Save Video**.

> The PC has its own access code, different from the Mac's, so give it its own home-screen icon (for example "Watch Later PC").

---

## 6. Use it from your iPhone away from home (Tailscale)

1. **On the PC:** download **Tailscale** from **tailscale.com/download**, install it, and sign in.
2. **On the iPhone:** install **Tailscale** from the App Store, sign in with the **same account**, and allow the VPN configuration.
3. On the PC, click the **Tailscale icon** in the system tray (bottom-right, near the clock; you may need the **^** arrow). Note the PC's address, which starts with **100.**
4. On the iPhone, with Tailscale switched on, open `http://100.x.x.x:8765` in Safari, using the PC's 100.x.x.x address. Enter the access code and add it to your Home Screen.

> Use the **100.x number**, not the PC's name. Watch Later only accepts the number.

**Before you leave home:**

- Leave Watch Later running (black window open).
- Keep the PC from sleeping: **Settings › System › Power & battery › Screen and sleep** › set **"When plugged in, put my device to sleep after"** to **Never**.
- If it's a laptop, keep it plugged in, and set **closing the lid** to **Do nothing** (search Start for *"Change what closing the lid does"*).

---

## Keeping it working

- Watch Later checks for **yt-dlp updates once a day** when it starts. YouTube changes often, and updates usually fix any new problems.
- To update by hand, run this in Terminal:

  ```
  winget upgrade yt-dlp.yt-dlp
  ```

- To get a **new access code**, delete `C:\Users\<you>\.watch-later.json` and restart Watch Later. Every iPhone will need to enter the new code.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **"yt-dlp is missing"** or **"not recognized"** | Close every Terminal window and open a new one. If it still fails, sign out of Windows and back in, then try again. |
| **"Python is missing"** | Run `winget install Python.Python.3.12`, then start Watch Later again. |
| The black window flashes and closes | Open Terminal, drag **Watch Later.bat** into it, press **Enter**, and read the message it shows. |
| iPhone says it **can't connect** | Check that the PC and iPhone are on the same Wi-Fi, and that Watch Later is running. In **Windows Security › Firewall › Allow an app through firewall**, make sure **Python** is ticked for **Private**. |
| Your Wi-Fi is set to **Public** | In **Settings › Network & internet › Wi-Fi ›** *your network*, set **Network profile type** to **Private**. |
| Only low resolutions show up | FFmpeg or Deno is missing. Re-run the install line from step 1. |
| **"Sign in to confirm you're not a bot"** | YouTube is limiting your network for a while. Wait an hour and try again, and run `winget upgrade yt-dlp.yt-dlp`. |
| Downloads suddenly stop working | Run `winget upgrade yt-dlp.yt-dlp`. |

---

*Only download videos you have the right to keep. Downloading may break YouTube's Terms of Service.*
