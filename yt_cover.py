import os
import sys
import tempfile
import subprocess


def run_ffmpeg(cmd):
    print("\n▶️  Running: ", " ".join(cmd))
    subprocess.run(cmd, check=True)


def create_video(cover, audio, video, output):
    # Combine the static image and merged audio

    # cover: (16:9) Background image
    # video: (9:16) Foreground Portrait video

    if not os.path.exists(cover):
        print("❌ Cover is required to process")
        exit(1)

    # Output resolution (16:9)
    width = 1920
    height = 1080

    # fmt: off
    run_ffmpeg(
        [
            "ffmpeg", "-y",
            "-hide_banner",
            "-loop", "1", "-i", cover,
            "-i", video,
            "-i", audio,
            "-filter_complex",
            (
                f"[0:v]scale={width}:{height}[bg];"  # scale cover to 16:9
                f"[1:v]scale=-1:{height}[vid];"      # scale portrait to fit height
                f"[bg][vid]overlay=(W-w)/2:0"        # center horizontally
            ),
            "-shortest",                        # stop when shortest input ends
            "-c:v", "libx264",
            "-c:a", "aac",
            "-pix_fmt", "yuv420p",
            output
        ]
    )
    # fmt: on


#
def main():
    folder = "/Users/ravuthz/Projects/@data/daddy-1/unexpect"

    image_file = f"{folder}/cover.jpg"
    input_audio = f"{folder}/remix1.mp3"
    input_video = f"{folder}/remix1.mp4"

    output = "output/remix1.mp4"

    print(f"🎬 Start processing at {folder} ...")

    if not os.path.exists(output):
        create_video(image_file, input_audio, input_video, output)
        print(f"✅ Created video: {output}")


if __name__ == "__main__":
    main()


#
