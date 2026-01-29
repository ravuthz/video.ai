import os
import mimetypes
import subprocess

from pathlib import Path
from libs.utils import extract_audio, dd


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
        "demucs",
        f"--two-stems=vocals",
        "--mp3", 
        "-o", output_path,
        audio_file,
    ]
    # output_root = str(Path(output_path).parts[0])
    # output_name = str(Path(input_media).stem)
    # cmd = [
    #     "demucs",
    #     f"--two-stems=vocals",
    #     "--mp3",
    #     "-o", output_root,
    #     "--name", output_name,   # prevent model name (htdemucs) in path
    #     audio_file,
    # ]
    # fmt: on

    # Run the command and print output
    subprocess.run(cmd, check=True)

    print(
        f"Separation complete. Output files are in: {output_path}{os.path.basename(input_media)}"
    )
