# Video Feedback Workflow

## Processing a Screen Recording

1. User provides a path to an iPhone screen recording (.mp4)
2. Use `process_video` to run the full pipeline:
   - Extract audio track from the .mp4
   - Transcribe speech using OpenAI Whisper
   - Extract keyframes at regular intervals using ffmpeg
   - Send keyframes + transcript to GPT-4o vision for analysis
   - Return structured UI change requests with timestamps
3. Review the change requests with the user
4. Begin implementing the requested changes

## Standard Output Format

When processing one or more videos, always present results in this format:

```
## Video Feedback Review

### Video 1: [filename]
Duration: Xs | Segments: N | Frames: N

| # | Description | Requested Change | Confidence | Target File(s) |
|---|-------------|-----------------|------------|----------------|
| 1 | [what was shown/said] | [specific change] | 🟢/🟡/🔴 | `File.swift` |
| 2 | ... | ... | ... | ... |

### Video 2: [filename]
...

## Task List
- [ ] 1. [actionable task derived from change request 1]
- [ ] 2. [actionable task derived from change request 2]
- [ ] ...
```

When the user says "review videos", find all new .mp4/.MP4/.mov/.MOV files in ~/Downloads, process each one, and present the combined results in this format. Number tasks sequentially across all videos.

## Tips for Best Results

- The user should enable the microphone when starting iPhone screen recording (long-press the Screen Recording button in Control Center, toggle mic on)
- Clear narration works best: "I want this button to be larger" beats "this thing here"
- The user should pause briefly on each screen they want to discuss
- Tapping or circling UI elements while narrating helps the vision model identify targets

## Interpreting Results

Each change request from `process_video` includes:
- `timestamp`: When in the video the request was made
- `transcript_segment`: What the user said
- `screenshot`: Base64 keyframe from that moment
- `ui_elements`: Identified UI elements on screen
- `requested_change`: Interpreted change request
- `confidence`: How confident the model is in the interpretation

When confidence is low, ask the user to clarify before implementing.

## Mapping Changes to Code

After getting change requests, cross-reference with the project's source files:
1. Read the relevant view/component files
2. Match UI elements from screenshots to source code
3. Propose specific code changes
4. Confirm with the user before applying
