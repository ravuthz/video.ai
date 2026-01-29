import os
import sys
import tempfile
import subprocess


def run_ffmpeg(cmd):
    print("\n▶️  Running: ", " ".join(cmd))
    subprocess.run(cmd, check=True)


def normalize_audio(infile):
    # Convert every file to temp AAC 44.1kHz stereo
    tmp_out = tempfile.NamedTemporaryFile(delete=False, suffix=".m4a").name
    # fmt: off
    run_ffmpeg([ 
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", infile,
        "-ac", "2", "-ar", "44100",
        "-c:a", "aac", "-b:a", "192k",  tmp_out
    ])
    # fmt: on
    return tmp_out


def combine_audios(folder, output_audio):
    """Combine multiple audio files sequentially using FFmpeg."""

    audio_files = sorted(
        [
            os.path.join(folder, f)
            for f in os.listdir(folder)
            if f.lower().endswith(".wav")
        ]
    )

    if not audio_files:
        raise ValueError("No audio files found in folder!")

    # Build input arguments and concat filter
    inputs = []
    concat_inputs = ""
    for i, path in enumerate(audio_files):
        inputs += ["-i", path]
        concat_inputs += f"[{i}:a]"
    concat_filter = f"{concat_inputs}concat=n={len(audio_files)}:v=0:a=1[outa]"

    # fmt: off
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        *inputs,
        "-filter_complex",
        concat_filter,
        "-map", "[outa]",
        # "-c:a", "aac", "-b:a", "192k",
        "-c:a", "libmp3lame", "-b:a", "192k",
        output_audio,
    ]
    # fmt: on
    run_ffmpeg(cmd)


def create_video(cover, audio, output):
    # Combine the static image and merged audio

    if not os.path.exists(cover):
        print("❌ Cover is required to process")
        exit(1)

    # fmt: off
    run_ffmpeg(
        [
            "ffmpeg", "-y", 
            "-hide_banner",
            "-loop", "1",
            "-i", cover,
            "-i", audio,
            "-c:v", "libx264",
            "-tune",
            "stillimage",
            "-c:a", "aac",
            "-b:a", "192k", "-pix_fmt",
            "yuv420p", "-shortest",
            output,
        ]
    )
    # fmt: on


def main():

    # folder = "/Users/ravuthz/Projects/@data/daddy-1/father-in-law"
    # folder = "/Users/ravuthz/Projects/@data/daddy-1/massage"
    folder = "/Users/ravuthz/Projects/@data/daddy-1/unexpect"
    image_file = f"{folder}/cover.jpg"
    output_audio = f"{folder}/story.mp3"
    output_video = f"{folder}/story.mp4"

    print(f"🎬 Start processing at {folder} ...")

    if not os.path.exists(output_audio):
        combine_audios(folder, output_audio)
        print(f"✅ Created audit: {output_audio}")

    if not os.path.exists(output_video):
        create_video(image_file, output_audio, output_video)
        print(f"✅ Created video: {output_video}")


if __name__ == "__main__":
    main()
