---
name: "video-feedback"
displayName: "Video Feedback Processor"
description: "Process iPhone screen recordings with voice narration to extract structured UI change requests. Records your screen, transcribes your voice, analyzes frames, and produces actionable change lists."
keywords: ["video", "record", "recording", "feedback", "screen", "narrate", "walkthrough", "ui changes", "voice", "audio", "screencast", "review", "mp4", "screen recording"]
---

# Video Feedback Processor

Process iPhone screen recordings where you narrate UI changes you want. The power transcribes your voice, extracts key frames from the video, and uses vision + language models to produce structured UI change requests.

## Onboarding

### Step 1: Validate dependencies

Before using Video Feedback Processor, ensure the following are installed:

- **Python 3.10+**: Required to run the MCP server
  - Verify with: `python3 --version`
- **ffmpeg**: Required for audio extraction and keyframe capture from .mp4 files
  - Verify with: `ffmpeg -version`
  - Install via Homebrew: `brew install ffmpeg`
- **OpenAI API key**: Required for Whisper transcription and GPT-4o vision analysis
  - Set `OPENAI_API_KEY` environment variable
- **Python packages**: `pip install mcp openai`

**CRITICAL**: If ffmpeg is not installed, the video processing tools will not work.

### Step 2: Verify setup

Run the `check_dependencies` tool to verify everything is configured correctly before first use.

# When to Load Steering Files

- Processing a video recording → `video-workflow.md`
