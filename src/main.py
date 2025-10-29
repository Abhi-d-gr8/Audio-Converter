import os
import shutil
import tempfile
import uuid
import subprocess
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, StreamingResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Video → Audio (M4A)")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)

# Helper: run ffmpeg command safely
def run_ffmpeg(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", errors="ignore"))

def cleanup_paths(*paths: str):
    for p in paths:
        if not p:
            continue
        try:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.isfile(p):
                os.remove(p)
        except Exception:
            pass

@app.get("/")
def root():
    return {
        "message": "POST /extract (multipart) or POST /extract-url (x-www-form-urlencoded). Returns audio in M4A format."
    }

@app.post("/extract")
async def extract_audio(
    background_tasks: BackgroundTasks,
    video: UploadFile = File(..., description="Video file"),
    target_ext: Optional[str] = Form(".m4a"),  # only m4a format supported
    bitrate: Optional[str] = Form("192k"),     # AAC bitrate
):
    """
    Accept a video upload and return audio-only MP4 (.m4a) using AAC.
    """
    # sanity checks
    if not video.filename:
        raise HTTPException(status_code=400, detail="Missing filename")

    # workspace
    tmpdir = tempfile.mkdtemp(prefix="v2a_")
    input_path = os.path.join(tmpdir, video.filename)
    base = os.path.splitext(os.path.basename(video.filename))[0]
    # ".m4a" is the conventional extension for audio/mp4; use ".mp4" if required
    out_ext = target_ext if target_ext in (".m4a", ".mp4") else ".m4a"
    output_name = f"{base}{out_ext}"
    output_path = os.path.join(tmpdir, output_name)

    # persist upload
    with open(input_path, "wb") as f:
        while chunk := await video.read(1024 * 1024):
            f.write(chunk)

    # ffmpeg command:
    # -vn (no video) ; -acodec aac ; -b:a <bitrate> ; -movflags +faststart ; container: mp4/m4a
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-vn",
        "-acodec", "aac",
        "-b:a", bitrate,
        "-movflags", "+faststart",
        "-f", "mp4",  # Force MP4 container format
        output_path,
    ]

    try:
        run_ffmpeg(cmd)
    except Exception as e:
        cleanup_paths(tmpdir)
        raise HTTPException(status_code=500, detail=f"FFmpeg failed: {str(e)[:300]}")

    # schedule cleanup after response is sent
    background_tasks.add_task(cleanup_paths, tmpdir)

    # content-type for m4a/mp4 audio
    headers = {
        "Content-Disposition": f'attachment; filename="{output_name}"'
    }
    return FileResponse(output_path, media_type="audio/mp4", filename=output_name, headers=headers)


@app.post("/extract-url")
async def extract_audio_from_url(
    background_tasks: BackgroundTasks,
    url: str = Form(..., description="Direct video URL (HTTP(S))"),
    target_ext: Optional[str] = Form(".m4a"),
    bitrate: Optional[str] = Form("192k"),
):
    """
    Accept a direct video URL and return audio-only MP4 (.m4a).
    Note: URL must be reachable by the server; authenticated/protected links won’t work.
    """
    tmpdir = tempfile.mkdtemp(prefix="v2a_")
    output_name = f"audio-{uuid.uuid4().hex}{target_ext if target_ext in ('.m4a', '.mp4') else '.m4a'}"
    output_path = os.path.join(tmpdir, output_name)

    cmd = [
        "ffmpeg",
        "-y",
        "-i", url,
        "-vn",
        "-acodec", "aac",
        "-b:a", bitrate,
        "-movflags", "+faststart",
        output_path,
    ]

    try:
        run_ffmpeg(cmd)
    except Exception as e:
        cleanup_paths(tmpdir)
        raise HTTPException(status_code=500, detail=f"FFmpeg failed: {str(e)[:300]}")

    background_tasks.add_task(cleanup_paths, tmpdir)
    headers = {"Content-Disposition": f'attachment; filename="{output_name}"'}
    return FileResponse(output_path, media_type="audio/mp4", filename=output_name, headers=headers)


@app.get("/health")
def health():
    return PlainTextResponse("OK")
