import json
import mimetypes

import asyncio
import logging
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import edge_tts
import tqdm

from typing import Dict, Tuple
from gtts import gTTS


# ---------------- Logging ---------------- #

logger = logging.getLogger("srt2tts")
LOG_FORMAT = (
    "[%(asctime)s %(filename)s->%(funcName)s():%(lineno)s] %(levelname)s: %(message)s"
)
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)


def dd(data):
    try:
        print(json.dumps(data, indent=4, ensure_ascii=False))
    except TypeError as e:
        if "BufferedRandom" in str(e):
            print(data)
        else:
            raise
    exit(1)


def pp(data):
    try:
        print(json.dumps(data, indent=4, ensure_ascii=False))
    except TypeError as e:
        if "BufferedRandom" in str(e):
            print(data)
        else:
            print(None)


# ---------------- Checking ---------------- #


def check_torch():
    try:
        import torch

        print(f"PyTorch: Installed {torch.__version__}")
        print(f"MPS available: {torch.backends.mps.is_available()}")
    except:
        print("PyTorch: Not installed")


def check_pysrt():
    import pysrt

    try:
        print(f"PySrt: Installed")
    except Exception as e:
        print("PySrt: Not installed ")


def check_wishper():
    try:
        import whisper

        print(f"Whisper: Installed {whisper.__version__}")
    except:
        print("Whisper: Not installed")


# ---------------- Checking ---------------- #


async def extract_audio(video_path: str, audio_output: str, audio_ext=".mp3"):
    # fmt: off
    if audio_ext == ".mp3":
        codec = ["-vn", "-acodec", "libmp3lame", "-q:a", "2"]  # good quality mp3
    elif audio_ext == ".wav":
        codec = ["-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2"]  # standard wav 16-bit
    else:
        codec = ["-vn", "-acodec", "copy"]  # fallback: copy original audio

    cmd = [
        "-i", video_path,
        *codec,
        audio_output
    ]
    # fmt: on

    try:
        await ffmpeg_run_async(cmd)
        print(f"🎬 Extracting audio from video: {video_path} to {audio_output}")
    except RuntimeError as e:
        raise RuntimeError(f"Failed to extract audio: {str(e)}")


async def ffmpeg_run_async(cmd: list):
    """Async version of ffmpeg runner"""
    try:
        command = ["ffmpeg", "-y", "-loglevel", "error"] + cmd
        print("CMD.async: ", " ".join(command), "\n")
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error_msg = f"FFmpeg async command failed: {' '.join(command)}\nError: {stderr.decode()}"
            logger.error(error_msg)
            raise RuntimeError(error_msg)

        return stdout.decode(), stderr.decode()
    except Exception as e:
        error_msg = f"FFmpeg async execution failed: {str(e)}"
        logger.error(error_msg)
        raise RuntimeError(error_msg)


def live_log(text):
    sys.stdout.write(f"\r{text}")
    sys.stdout.flush()


def file_log(text):
    global logger
    logger.debug(text)


def create_logger(name, file="logs/app.log"):
    if not os.path.exists("logs"):
        os.mkdir("logs")

    logging.basicConfig(
        level=logging.DEBUG,  # INFO or DEBUG, WARNING, etc.
        filename=file,  # your log file path
        filemode="w",  # 'w' = overwrite, 'a' = append
        format="%(asctime)s - %(levelname)s - %(message)s",
    )

    return logging.getLogger(name)


def check_dependencies() -> None:
    """Ensure ffmpeg and ffprobe are available."""
    for dep in ["ffmpeg", "ffprobe"]:
        if not shutil.which(dep):
            print(f"{dep} is not installed", file=sys.stderr)
            sys.exit(1)


def run_ffmpeg(cmd: list) -> None:
    """Run ffmpeg safely, raising if it fails."""
    retcode = subprocess.call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if retcode != 0:
        raise subprocess.CalledProcessError(retcode, "ffmpeg")


def ffprobe_duration(in_file: str) -> float:
    """Return media duration in seconds."""
    cmd = [
        # fmt: off
        "ffprobe", "-v",
        "error", "-show_entries",
        "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        in_file,
        # fmt: on
    ]
    return float(subprocess.check_output(cmd).decode("utf-8"))


# ---------------- Audio Helpers ---------------- #


def adjust_audio_length(in_file: str, out_file: str, target_length: float) -> None:
    """Stretch/compress audio to match target length."""
    duration = ffprobe_duration(in_file)
    atempo = max(0.5, min(duration / target_length, 100))

    if atempo > 1:  # speed up
        run_ffmpeg(
            [
                # fmt: off
                "ffmpeg", "-y",
                "-i", in_file,
                "-filter:a", f"atempo={atempo}",
                out_file,
                # fmt: on
            ]
        )
    else:  # keep original
        shutil.copyfile(in_file, out_file)


def generate_silence(out_file: str, duration: float) -> None:
    """Generate silent audio of given duration."""
    logger.debug("Generating silence: %s (%.2fs)", out_file, duration)
    run_ffmpeg(
        [
            # fmt: off
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", "anullsrc=cl=mono:r=24000",
            "-t", str(duration),
            out_file,
            # fmt: on
        ]
    )


# ---------------- Subtitle Helpers ---------------- #


def srt_time_to_seconds(t) -> float:
    return (t.hours * 60 + t.minutes) * 60 + t.seconds + t.milliseconds / 1000


def parse_enhanced_srt(text: str, base_args: Dict) -> Tuple[Dict, str]:
    """Extract custom edge_tts parameters from srt text (edge_tts{...})."""
    last_line = text.split("\n")[-1]
    if last_line.startswith("edge_tts{") and last_line.endswith("}"):
        params = last_line[len("edge_tts{") : -1].split(",")
        parsed = dict(item.split(":") for item in params)

        for key in parsed:
            if key not in ["rate", "volume", "voice"]:
                raise ValueError("Invalid edge_tts{} parameters")

        base_args.update(parsed)
        return base_args, "\n".join(text.split("\n")[:-1])
    return base_args, text


# ---------------- Audio Generation ---------------- #

# Serialize Edge TTS websocket usage across tasks.
EDGE_TTS_SEM = asyncio.Semaphore(1)


def _gtts_save(text: str, fname: str, lang="km"):
    tts = gTTS(text=text, lang=lang, slow=False)
    tts.save(fname)


async def gtts_save_async(text: str, fname: str, lang="km"):
    await asyncio.to_thread(_gtts_save, text, fname, lang)


async def generate_audio_segment(queue: asyncio.Queue) -> None:
    """Generate one audio segment from the queue."""
    retry_count, retry_limit = 0, 5
    arg = await queue.get()

    fname, text, duration, enhanced = (
        arg["fname"],
        arg["text"],
        arg["duration"],
        arg["enhanced_srt"],
    )

    # Apply custom SRT params
    if enhanced:
        arg, text = parse_enhanced_srt(text, arg)
    text = " ".join(text.split("\n"))

    while True:
        try:
            logger.debug("Generating TTS: %s", fname)
            try:
                tts = edge_tts.Communicate(
                    text, rate=arg["rate"], volume=arg["volume"], voice=arg["voice"]
                )

                # 🔒 CRITICAL: only one Edge WS at a time
                async with EDGE_TTS_SEM:
                    await asyncio.sleep(random.uniform(1.2, 2.0))  # human-like delay
                    await tts.save(fname)
            except Exception as e:
                # Edge TTS can 403 or handshake-fail; fall back to gTTS in that case.
                if "403" in str(e) or "handshake" in str(e).lower():
                    logger.warning("Edge TTS blocked; falling back to gTTS: %s", fname)
                    await gtts_save_async(text, fname, lang="km")
                else:
                    raise

            logger.debug("TTS saved: %s", fname)
        except edge_tts.exceptions.NoAudioReceived:
            logger.warning("TTS failed: audio received: %s", fname)
            open(fname, "wb").close()
        except Exception as e:
            if retry_count >= retry_limit:
                logger.exception("TTS failed: %s", fname)
                raise Exception(f"TTS failed too many times for {fname}") from e
            retry_count += 1
            logger.debug("Retrying %s (%d/%d)", fname, retry_count, retry_limit)
            # await asyncio.sleep(retry_count + random.randint(1, 5))

            if "403" in str(e) or "handshake" in str(e).lower():
                wait = min(60, 2**retry_count + random.randint(1, 5))
            else:
                wait = retry_count + random.randint(1, 5)
            await asyncio.sleep(wait)

            continue
        break

    if os.path.getsize(fname) > 0:
        temp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
        temp.close()
        adjust_audio_length(fname, temp.name, duration)
        shutil.move(temp.name, fname)
    else:
        generate_silence(fname, duration)

    queue.task_done()
    logger.debug("Generated %s", fname)


# ---------------- Main Orchestration ---------------- #


async def process_srt(
    srt_data,
    voice: str,
    out_file: str,
    rate: str,
    volume: str,
    batch_size: int,
    enhanced_srt: bool,
) -> None:
    """Convert SRT to concatenated TTS audio."""
    if not srt_data:
        raise ValueError("Empty SRT file")

    max_duration = srt_time_to_seconds(srt_data[-1].end)
    input_files, segments = [], {}

    with tempfile.TemporaryDirectory() as temp_dir:
        queue, args = asyncio.Queue(), []
        for i, item in enumerate(srt_data):
            fname = os.path.join(temp_dir, f"{i}.mp3")
            start, end = srt_time_to_seconds(item.start), srt_time_to_seconds(item.end)

            input_files.append(fname)
            segments[fname] = (start, end)

            args.append(
                dict(
                    fname=fname,
                    text=item.text,
                    rate=rate,
                    volume=volume,
                    voice=voice,
                    duration=srt_time_to_seconds(item.duration),
                    enhanced_srt=enhanced_srt,
                )
            )

        pdbar = (
            tqdm.tqdm(total=len(args), desc="Generating audio")
            if logger.level > logging.DEBUG
            else None
        )

        print("len(args): ", len(args))

        # Generate audio in batches
        for i in range(0, len(args), batch_size):
            tasks = []
            for arg in args[i : i + batch_size]:
                tasks.append(generate_audio_segment(queue))
                await queue.put(arg)

            for f in asyncio.as_completed(tasks):
                await f
                if pdbar:
                    pdbar.update()

        if pdbar:
            pdbar.close()

        # Concatenate audio with silences
        concat_list = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", delete=False
        )
        last_end = 0

        pdbar = (
            tqdm.tqdm(total=len(input_files), desc="Joining audio")
            if logger.level > logging.DEBUG
            else None
        )

        try:
            for i, fpath in enumerate(input_files):
                start, end = segments[fpath]
                gap = start - last_end
                if gap > 0.0001:
                    silence = os.path.join(temp_dir, f"silence_{i}.mp3")
                    generate_silence(silence, gap)
                    concat_list.write(f"file '{silence}'\n")
                    last_end += ffprobe_duration(silence)

                concat_list.write(f"file '{fpath}'\n")
                last_end += ffprobe_duration(fpath)
                if pdbar:
                    pdbar.update()

            # Add final silence
            needed = max_duration - (
                segments[input_files[-1]][0] + ffprobe_duration(input_files[-1])
            )
            if needed > 0:
                silence = os.path.join(temp_dir, "silence_final.mp3")
                generate_silence(silence, needed)
                concat_list.write(f"file '{silence}'\n")

            concat_list.flush()
            concat_list.close()

            run_ffmpeg(
                [
                    # fmt: off
                    "ffmpeg", "-y",
                    "-f", "concat",
                    "-safe", "0",
                    "-i", concat_list.name,
                    "-c", "copy",
                    out_file
                    # fmt: on
                ]
            )
        finally:
            concat_list.close()
            os.remove(concat_list.name)
            if pdbar:
                pdbar.close()

    logger.debug("Completed: %s", out_file)


async def separate_audio(input_media: str, output_path: Path):
    vocals_path = output_path / "vocals.wav"
    non_vocals_path = output_path / "non_vocals.wav"
    mime_type, _ = mimetypes.guess_type(input_media)

    output_path.mkdir(parents=True, exist_ok=True)
    audio_file = str(output_path / Path(input_media).stem) + "_extract.wav"

    # Extract best audio for demucs extract audio
    if mime_type and mime_type.startswith("video"):
        await extract_audio(input_media, audio_file, ".wav")
    else:
        audio_file = input_media

    # fmt: off
    cmd = [
        "demucs", f"--two-stems=vocals",
        "--name", "mdx",
        "--segment", "10",
        "--overlap", "0.1",
        "-o", str(output_path),
        audio_file,
    ]
    # fmt: on

    # Run the command and print output
    subprocess.run(cmd, check=True)

    separated_path = next(output_path.glob("**/vocals.wav"))

    os.rename(separated_path, vocals_path)
    os.rename(separated_path.with_name("no_vocals.wav"), non_vocals_path)

    print(
        f"Separation complete. Output files are in: {output_path}{os.path.basename(input_media)}"
    )

    return vocals_path, non_vocals_path


async def split_sound(input_media: str, output_path: str, audio_ext: str = ".mp3"):
    # Command to run Demucs from the command line

    # Detect MIME type
    mime_type, _ = mimetypes.guess_type(input_media)

    if mime_type and mime_type.startswith("video"):
        # Create clean audio filename in same folder as input
        base_name = os.path.splitext(os.path.basename(input_media))[0]
        audio_file = os.path.join(output_path, base_name + audio_ext)
        await extract_audio(input_media, audio_file, audio_ext)
    else:
        audio_file = input_media

    # fmt: off
    cmd = [
        "demucs", f"--two-stems=vocals",
        "--mp3", "-o", output_path, 
        # '-n', 'htdemucs',
        audio_file,
    ]
    # fmt: on

    # Run the command and print output
    subprocess.run(cmd, check=True)

    print(
        f"Separation complete. Output files are in: {output_path}{os.path.basename(input_media)}"
    )


def combine_video_audios(video: str, audios: list[str], output: str):
    """Combine original video with one or more audio tracks"""

    if not audios:
        raise ValueError("audios must not be empty")

    # Build ffmpeg command
    cmd = ["-i", str(video)]

    # Add each audio input
    for audio in audios:
        cmd.extend(["-i", str(audio)])

    # fmt: off
    cmd.extend([
        "-c:v", "copy",  # Copy video stream,
        "-c:a", "aac",  # Encode audio as AAC
        "-map", "0:v:0"  # Map video stream
    ])
    # fmt: on

    # Map each audio stream
    for i in range(len(audios)):
        cmd.extend(["-map", f"{i + 1}:a:0"])

    # Shortest to avoid audio longer than video
    cmd.extend(["-shortest", str(output)])

    ffmpeg_run(cmd)


def ffmpeg_run(cmd: list):
    """Reusable ffmpeg runner with error handling"""
    try:
        #  "ffmpeg", "-y",
        command = ["ffmpeg", "-y", "-loglevel", "error"] + cmd
        printable = [str(c) for c in command]
        print("CMD.sync: ", " ".join(printable), "\n")
        subprocess.run(command, check=True, capture_output=True)
        return True
    except subprocess.CalledProcessError as e:
        error_msg = f"FFmpeg command failed: {' '.join(cmd)}\nError: {e.stderr if e.stderr else str(e)}"
        logger.error(error_msg)
        raise RuntimeError(error_msg)


def get_optimal_device():
    """Get the optimal device for ML operations (MPS > CUDA > CPU)"""
    try:
        import torch

        # Check for MPS (Apple Silicon)
        if torch.backends.mps.is_available():
            logger.info("Using MPS device for acceleration")
            # Enable MPS-specific optimizations
            torch.backends.mps.allow_tf32 = (
                True  # Allow TF32 on MPS for better performance
            )
            return "mps"

        # Check for CUDA
        if torch.cuda.is_available():
            logger.info("Using CUDA device for acceleration")
            # Enable CUDA-specific optimizations
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
            torch.backends.cudnn.benchmark = True
            return "cuda"

        # Fallback to CPU
        logger.info("Using CPU device")
        return "cpu"

    except ImportError:
        logger.warning("PyTorch not available, using CPU")
        return "cpu"
