#!/usr/bin/env python3
"""
Video Feedback Processor MCP Server

Processes iPhone screen recordings (.mp4) with voice narration
to extract structured UI change requests.
"""

import asyncio
import base64
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP

server = FastMCP(
    "video-feedback",
    description="Process screen recordings with voice narration into structured UI change requests",
)


def _check_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def _check_openai_key() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def _get_openai_client():
    from openai import OpenAI
    return OpenAI(api_key=os.environ["OPENAI_API_KEY"])


def _extract_audio(video_path: str, output_dir: str) -> str:
    """Extract audio track from video file."""
    audio_path = os.path.join(output_dir, "audio.mp3")
    subprocess.run(
        [
            "ffmpeg", "-i", video_path,
            "-vn", "-acodec", "libmp3lame", "-q:a", "2",
            "-y", audio_path,
        ],
        capture_output=True,
        check=True,
    )
    return audio_path


def _extract_keyframes(video_path: str, output_dir: str, interval_seconds: int = 3) -> list[str]:
    """Extract keyframes from video at regular intervals."""
    frames_dir = os.path.join(output_dir, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-i", video_path,
            "-vf", f"fps=1/{interval_seconds}",
            "-q:v", "2",
            "-y", os.path.join(frames_dir, "frame_%04d.jpg"),
        ],
        capture_output=True,
        check=True,
    )
    frames = sorted(Path(frames_dir).glob("frame_*.jpg"))
    return [str(f) for f in frames]


def _transcribe_audio(audio_path: str) -> list[dict]:
    """Transcribe audio using OpenAI Whisper with timestamps."""
    client = _get_openai_client()
    with open(audio_path, "rb") as f:
        result = client.audio.transcriptions.create(
            model="whisper-1",
            file=f,
            response_format="verbose_json",
            timestamp_granularities=["segment"],
        )
    segments = []
    for seg in result.segments:
        segments.append({
            "start": seg.start,
            "end": seg.end,
            "text": seg.text.strip(),
        })
    return segments


def _encode_image(image_path: str) -> str:
    """Encode image to base64 for the vision API."""
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _get_video_duration(video_path: str) -> float:
    """Get video duration in seconds."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def _match_transcript_to_frames(
    segments: list[dict], frame_paths: list[str], interval: int
) -> list[dict]:
    """Match transcript segments to their nearest keyframe."""
    matched = []
    for seg in segments:
        mid_time = (seg["start"] + seg["end"]) / 2
        frame_index = int(mid_time / interval)
        frame_index = min(frame_index, len(frame_paths) - 1)
        matched.append({
            "timestamp": f"{seg['start']:.1f}s - {seg['end']:.1f}s",
            "transcript": seg["text"],
            "frame_path": frame_paths[frame_index] if frame_paths else None,
            "frame_index": frame_index,
        })
    return matched


def _analyze_with_vision(matched_segments: list[dict]) -> list[dict]:
    """Send matched transcript+frames to GPT-4o for UI change extraction."""
    client = _get_openai_client()
    change_requests = []

    # Group segments by frame to reduce API calls
    frame_groups: dict[int, list[dict]] = {}
    for seg in matched_segments:
        idx = seg["frame_index"]
        if idx not in frame_groups:
            frame_groups[idx] = []
        frame_groups[idx].append(seg)

    for frame_idx, segs in frame_groups.items():
        transcript_text = " ".join(s["transcript"] for s in segs)
        timestamp_range = f"{segs[0]['timestamp'].split(' - ')[0]} - {segs[-1]['timestamp'].split(' - ')[1]}"
        frame_path = segs[0]["frame_path"]

        messages_content = [
            {
                "type": "text",
                "text": (
                    "You are analyzing a screen recording where a developer is narrating "
                    "UI changes they want made to their app. Below is a screenshot from the "
                    "recording and what the developer said at that moment.\n\n"
                    f"Timestamp: {timestamp_range}\n"
                    f"Developer said: \"{transcript_text}\"\n\n"
                    "Extract the UI change request. Identify:\n"
                    "1. Which UI elements are being discussed\n"
                    "2. What specific change is requested\n"
                    "3. Your confidence level (high/medium/low)\n\n"
                    "Respond in JSON format:\n"
                    '{"ui_elements": ["element1"], "requested_change": "description", '
                    '"confidence": "high|medium|low", "notes": "any clarifications"}'
                ),
            },
        ]

        if frame_path and os.path.exists(frame_path):
            b64 = _encode_image(frame_path)
            messages_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"},
            })

        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": messages_content}],
            max_tokens=500,
        )

        raw = response.choices[0].message.content.strip()
        # Try to parse JSON from the response
        try:
            # Handle markdown code blocks
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {
                "ui_elements": ["unknown"],
                "requested_change": raw,
                "confidence": "low",
                "notes": "Could not parse structured response",
            }

        change_requests.append({
            "timestamp": timestamp_range,
            "transcript_segment": transcript_text,
            "ui_elements": parsed.get("ui_elements", []),
            "requested_change": parsed.get("requested_change", ""),
            "confidence": parsed.get("confidence", "low"),
            "notes": parsed.get("notes", ""),
        })

    return change_requests


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------

@server.tool()
async def check_dependencies() -> str:
    """Check that all required dependencies (ffmpeg, OpenAI API key, Python packages) are available."""
    results = []
    if _check_ffmpeg():
        results.append("✅ ffmpeg is installed")
    else:
        results.append("❌ ffmpeg is NOT installed — run: brew install ffmpeg")

    if _check_openai_key():
        results.append("✅ OPENAI_API_KEY is set")
    else:
        results.append("❌ OPENAI_API_KEY is NOT set — export it in your environment")

    try:
        import openai  # noqa: F401
        results.append("✅ openai package is installed")
    except ImportError:
        results.append("❌ openai package is NOT installed — run: pip install openai")

    return "\n".join(results)


@server.tool()
async def transcribe_audio(video_path: str) -> str:
    """
    Transcribe the audio track from an iPhone screen recording (.mp4).

    Args:
        video_path: Absolute path to the .mp4 video file

    Returns:
        JSON array of timestamped transcript segments
    """
    video_path = os.path.expanduser(video_path)
    if not os.path.exists(video_path):
        return json.dumps({"error": f"File not found: {video_path}"})

    with tempfile.TemporaryDirectory(prefix="vf_") as tmp:
        audio_path = _extract_audio(video_path, tmp)
        segments = _transcribe_audio(audio_path)

    return json.dumps(segments, indent=2)


@server.tool()
async def analyze_frames(
    frames_directory: str,
    transcript: str = "",
) -> str:
    """
    Analyze a directory of screenshot images for UI elements and changes.

    Args:
        frames_directory: Path to directory containing .jpg or .png screenshots
        transcript: Optional transcript text to provide context for the analysis

    Returns:
        JSON array of UI analysis results per frame
    """
    frames_dir = os.path.expanduser(frames_directory)
    if not os.path.isdir(frames_dir):
        return json.dumps({"error": f"Directory not found: {frames_dir}"})

    frame_paths = sorted(
        [str(p) for p in Path(frames_dir).glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
    )
    if not frame_paths:
        return json.dumps({"error": "No image files found in directory"})

    # Build pseudo-segments from transcript if provided
    if transcript.strip():
        segments = [{
            "timestamp": "manual",
            "transcript": transcript,
            "frame_path": fp,
            "frame_index": i,
        } for i, fp in enumerate(frame_paths)]
    else:
        segments = [{
            "timestamp": "manual",
            "transcript": "(no narration provided)",
            "frame_path": fp,
            "frame_index": i,
        } for i, fp in enumerate(frame_paths)]

    results = _analyze_with_vision(segments)
    return json.dumps(results, indent=2)


@server.tool()
async def process_video(
    video_path: str,
    frame_interval: int = 3,
    context_files: str = "",
) -> str:
    """
    Full pipeline: process an iPhone screen recording with voice narration
    into structured UI change requests.

    Extracts audio, transcribes speech, captures keyframes, and analyzes
    everything with GPT-4o vision to produce actionable change requests.

    Args:
        video_path: Absolute path to the .mp4 screen recording
        frame_interval: Seconds between keyframe captures (default 3)
        context_files: Optional comma-separated list of source file paths
                       to include as context for better change mapping

    Returns:
        JSON object with transcript, change_requests, and metadata
    """
    video_path = os.path.expanduser(video_path)
    if not os.path.exists(video_path):
        return json.dumps({"error": f"File not found: {video_path}"})

    if not _check_ffmpeg():
        return json.dumps({"error": "ffmpeg is not installed. Run: brew install ffmpeg"})

    if not _check_openai_key():
        return json.dumps({"error": "OPENAI_API_KEY is not set in environment"})

    with tempfile.TemporaryDirectory(prefix="vf_") as tmp:
        # Step 1: Get video duration
        duration = _get_video_duration(video_path)

        # Step 2: Extract audio and transcribe
        audio_path = _extract_audio(video_path, tmp)
        segments = _transcribe_audio(audio_path)

        # Step 3: Extract keyframes
        frame_paths = _extract_keyframes(video_path, tmp, frame_interval)

        # Step 4: Match transcript to frames
        matched = _match_transcript_to_frames(segments, frame_paths, frame_interval)

        # Step 5: Analyze with vision
        change_requests = _analyze_with_vision(matched)

    # Build context file list if provided
    source_context = []
    if context_files.strip():
        for fp in context_files.split(","):
            fp = fp.strip()
            expanded = os.path.expanduser(fp)
            if os.path.exists(expanded):
                source_context.append(fp)

    result = {
        "metadata": {
            "video_file": video_path,
            "duration_seconds": round(duration, 1),
            "total_frames_extracted": len(frame_paths),
            "total_transcript_segments": len(segments),
            "frame_interval_seconds": frame_interval,
            "context_files": source_context,
        },
        "transcript": [
            {"timestamp": f"{s['start']:.1f}s - {s['end']:.1f}s", "text": s["text"]}
            for s in segments
        ],
        "change_requests": change_requests,
        "summary": _build_summary(change_requests),
    }

    return json.dumps(result, indent=2)


def _build_summary(change_requests: list[dict]) -> str:
    """Build a human-readable summary of all change requests."""
    if not change_requests:
        return "No UI change requests were identified in the recording."

    lines = [f"Found {len(change_requests)} UI change request(s):\n"]
    for i, cr in enumerate(change_requests, 1):
        confidence_emoji = {"high": "🟢", "medium": "🟡", "low": "🔴"}.get(cr["confidence"], "⚪")
        lines.append(f"{i}. [{cr['timestamp']}] {confidence_emoji} {cr['requested_change']}")
        if cr["ui_elements"]:
            lines.append(f"   Elements: {', '.join(cr['ui_elements'])}")
        if cr["notes"]:
            lines.append(f"   Note: {cr['notes']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    server.run()
