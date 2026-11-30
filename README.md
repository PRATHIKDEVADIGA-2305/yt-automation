# YouTube Clip Hook & Upload Automation

Automated pipeline that takes raw video clips, generates an attention-grabbing hook + YouTube title + description using Gemini, burns the hook text banner onto each clip with FFmpeg, and uploads the finished video to YouTube.

## Workflow

1. Put your raw video clips in `clips/`
2. Run the pipeline:
   - **Gemini** analyzes each clip and generates `hook_text`, `title`, `description`, and `tags`
   - **FFmpeg** burns a bold hook text banner onto the clip and saves it to `ready/`
   - **YouTube Data API v3** uploads the hooked video with the generated title & description (as `private` by default) and moves completed files to `uploaded/`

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
5. On your first upload, a browser window will open to authorize your YouTube channel and save `token.json`.

## Usage

Activate the virtual environment and run:

```powershell
# Full pipeline once: generate hook -> burn into clip -> upload as private
.\.venv\Scripts\python main.py

# Run continuously in the background (hidden window, logs to logs/automation.log)
.\start_background.ps1
.\status_background.ps1
.\stop_background.ps1

# Optional: auto-start in the background whenever you log into Windows
.\install_startup_task.ps1

# Dry run: generate hook/title/description and render hooked videos to ready/ without uploading
.\.venv\Scripts\python main.py --dry-run

# Upload videos already in ready/ (e.g., after reviewing a dry run)
.\.venv\Scripts\python main.py --upload-only --privacy unlisted

# Customize hook duration (seconds, 0 = entire video) and position (top, center, bottom)
.\.venv\Scripts\python main.py --hook-duration 5 --hook-position top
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
