# YouTube Clip Hook & Upload Automation

An automated Windows background pipeline that watches your clipped videos, enhances their visual quality, generates AI hooks, titles, descriptions, and tags with Gemini, burns a clean top-margin hook onto each clip with FFmpeg, verifies there is no quality drop, and uploads the finished video to YouTube.

## What It Does

1. **Watches your clips folder** (`CLIPS_DIR`, recursively scanning subfolders while skipping `source/` directories and waiting for files to finish writing).
2. **Enhances clip quality** (`enhance_video`): upscales sub-1080p clips with Lanczos, cleans up compression noise (`hqdn3d`), sharpens (`unsharp`), and boosts contrast/saturation (`eq`).
3. **Generates hook, title, description & tags** (`ai_generator.py`): uses Gemini (reading `.srt` transcripts when present for speed, or analyzing the video directly) and fixes speech-to-text typos.
4. **Burns the hook overlay** (`add_hook_to_video`): renders bold, outlined white hook text near the top edge (`y = h * 0.018`) above the creator's facecam for the full clip duration.
5. **Pre-upload quality check** (`verify_video_quality`): verifies resolution, FPS, duration, and bitrate before uploading (auto re-rendering at higher quality if bitrate drops).
6. **Uploads to YouTube** (`youtube_uploader.py`): uploads via YouTube Data API v3 (`private` by default for safe review) and archives processed clips to `uploaded/`.
7. **Runs silently in the background**: `pythonw.exe` + `CREATE_NO_WINDOW` subprocess flags ensure zero FFmpeg popup windows.

## Setup

### 1. Create `.env`
Copy `.env.example` to `.env` and add your Gemini API key:
```powershell
Copy-Item .env.example .env
```
Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

### 2. Add YouTube OAuth Credentials (`client_secrets.json`)
1. Open [Google Cloud Console](https://console.cloud.google.com/).
2. Create/select a project and enable **YouTube Data API v3**.
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**.
4. Choose **Desktop app**, download the JSON, and save it as `client_secrets.json` in this folder.
5. On your first run, authorize your YouTube channel once to generate `token.json`:
   ```powershell
   .\.venv\Scripts\python main.py --auth-only
   ```

## Usage

```powershell
# Run full pipeline once: enhance -> generate hook -> burn -> quality check -> upload
.\.venv\Scripts\python main.py

# Run continuously in the background (hidden window, logs to logs/automation.log)
.\start_background.ps1
.\status_background.ps1
.\stop_background.ps1

# Optional: auto-start in the background whenever you log into Windows
.\install_startup_task.ps1

# Dry run: render hooked videos to ready/ without uploading
.\.venv\Scripts\python main.py --dry-run

# Upload videos already in ready/
.\.venv\Scripts\python main.py --upload-only --privacy unlisted

# Customize hook duration (seconds, 0 = entire video) and position (top, center, bottom)
.\.venv\Scripts\python main.py --hook-duration 0 --hook-position top
```

### Optional Manual Override
If you want to provide your own hook, title, or description for a specific clip (e.g., `clips/my_clip.mp4`), create `clips/my_clip.json` with:
```json
{
  "hook_text": "Wait until you see the ending",
  "title": "Unbelievable Moment Caught on Camera",
  "description": "Watch till the end! #shorts #viral",
  "tags": ["shorts", "viral", "highlights"]
}
```
