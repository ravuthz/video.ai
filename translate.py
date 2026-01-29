import os, asyncio
from pathlib import Path

# from libs.tools import create_logger, pp, dd
# from libs.audio import split_sound
# from libs.utils import subtitle_to_voice, combine_video_audios
# from libs.subtitle import process_srt

# from libs.tools import create_logger, pp, dd
from libs.core import split_sound, process_srt, combine_video_audios


async def main():

    kh_subtitle = "input/kisskh.do_1.srt"
    input_video = "input/video.mp4"
    output_video = "output/video_kh.mp4"
    output_audio = "output/video_kh.mp3"

    background_sound = "output/htdemucs/video/no_vocals.mp3"
    # background_sound = "output/video/no_vocals.mp3"

    print("====================================================================")

    os.environ["TQDM"] = (
        "--bar-format {l_bar}{bar} | {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}]"
    )

    if not Path(background_sound).exists():
        print("Background sound not exists - extracting from video ...")
        background_output = Path(background_sound).parts[0]
        await split_sound(input_video, str(background_output))
    else:
        print("Background sound exists")

    print("====================================================================")

    if not Path(output_audio).exists():
        print("Vocals sound not exists - generate from subtitle ...")
        # await subtitle_to_voice(kh_subtitle, output_audio)
        import pysrt

        srt_data = pysrt.open(kh_subtitle)

        await process_srt(
            srt_data=srt_data,
            voice="km-KH-PisethNeural",
            out_file=output_audio,
            rate="+0%",
            volume="+0%",
            batch_size=50,
            enhanced_srt=True,
        )
    else:
        print("Vocals sound exists")

    print("====================================================================")

    if not Path(output_audio).exists():
        print(f"No output_audio {output_audio}")
        exit(1)

    combine_video_audios(input_video, [output_audio, background_sound], output_video)


if __name__ == "__main__":
    asyncio.run(main())
