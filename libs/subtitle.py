import argparse
import asyncio
import logging
import os
import random
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, Tuple

import edge_tts
import pysrt
import tqdm

# ---------------- Logging ---------------- #

logger = logging.getLogger("srt2tts")
LOG_FORMAT = (
    "[%(asctime)s %(filename)s->%(funcName)s():%(lineno)s]%(levelname)s: %(message)s"
)
logging.basicConfig(format=LOG_FORMAT)


# ---------------- System Utilities ---------------- #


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
            tts = edge_tts.Communicate(
                text, rate=arg["rate"], volume=arg["volume"], voice=arg["voice"]
            )
            await tts.save(fname)
        except edge_tts.exceptions.NoAudioReceived:
            open(fname, "wb").close()
        except Exception as e:
            if retry_count >= retry_limit:
                raise Exception(f"TTS failed too many times for {fname}") from e
            retry_count += 1
            logger.debug("Retrying %s (%d/%d)", fname, retry_count, retry_limit)
            await asyncio.sleep(retry_count + random.randint(1, 5))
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


# ---------------- CLI ---------------- #


def main():
    check_dependencies()

    parser = argparse.ArgumentParser(description="Convert .srt to mp3 using Edge-TTS")
    parser.add_argument("srt_file", help="Input SRT file")
    parser.add_argument("out_file", help="Output MP3 file")
    parser.add_argument("--voice", default="en-US-AriaNeural", help="TTS voice")
    parser.add_argument(
        "--parallel-batch-size",
        type=int,
        default=50,
        help="Batch size for TTS requests",
    )
    parser.add_argument("--default-speed", default="+0%", help="Default TTS rate")
    parser.add_argument("--default-volume", default="+0%", help="Default TTS volume")
    parser.add_argument(
        "--enable-debug", action="store_true", help="Enable debug logging"
    )
    parser.add_argument(
        "--disable-enhanced-srt",
        action="store_true",
        help="Disable custom edge-tts tags",
    )
    args = parser.parse_args()

    if args.parallel_batch_size < 1:
        raise ValueError("parallel-batch-size must be >= 1")

    if args.enable_debug:
        logger.setLevel(logging.DEBUG)

    srt_data = pysrt.open(args.srt_file)

    asyncio.get_event_loop().run_until_complete(
        process_srt(
            srt_data=srt_data,
            voice=args.voice,
            out_file=args.out_file,
            rate=args.default_speed,
            volume=args.default_volume,
            batch_size=args.parallel_batch_size,
            enhanced_srt=not args.disable_enhanced_srt,
        )
    )


if __name__ == "__main__":
    main()
