import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, List, Tuple

import pysrt
from deep_translator import GoogleTranslator

from libs.core import (
    check_pysrt,
    check_torch,
    check_wishper,
    dd,
    get_optimal_device,
    separate_audio,
    split_sound,
    process_srt,
    combine_video_audios,
)

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


def check_dependencies() -> None:
    """Verify all required dependencies are installed."""
    required = ["ffmpeg", "ffprobe", "demucs"]
    missing = [dep for dep in required if not shutil.which(dep)]

    if missing:
        logger.error(f"Missing dependencies: {', '.join(missing)}")
        logger.error("Please install missing dependencies before running.")
        sys.exit(1)

    check_torch()
    check_pysrt()
    check_wishper()

    logger.info("✓ All dependencies found")


def get_subtitle_streams(video_path: str) -> List[Tuple[int, Optional[str]]]:
    """
    Get all subtitle streams from video.

    Args:
        video_path: Path to video file

    Returns:
        List of tuples (stream_index, language)
    """
    try:
        # fmt: off
        probe_cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "s",
            "-show_entries",
            "stream=index:stream_tags=language",
            "-of", "json", video_path,
        ]
        # fmt: on

        result = subprocess.run(probe_cmd, capture_output=True, text=True, check=True)
        probe_data = json.loads(result.stdout)

        streams = []
        for stream in probe_data.get("streams", []):
            index = stream.get("index")
            language = stream.get("tags", {}).get("language")
            streams.append((index, language))

        return streams
    except Exception as e:
        logger.info(f"Error probing subtitle streams: {e}")
        return []


def extract_subtitles_from_video(
    video_path: str,
    output_srt: str,
    stream_index: Optional[int] = None,
    preferred_language: Optional[str] = None,
) -> bool:
    """
    Extract embedded subtitles from video file using ffmpeg.

    Args:
        video_path: Path to input video
        output_srt: Path to output SRT file
        stream_index: Specific subtitle stream index to extract
        preferred_language: Preferred language code (e.g., 'eng', 'khm')

    Returns:
        True if subtitles were extracted, False otherwise
    """
    try:
        logger.info(f"Checking for embedded subtitles in {video_path}...")

        # Get all subtitle streams
        streams = get_subtitle_streams(video_path)

        if not streams:
            logger.warning("No subtitle streams found in video")
            return False

        logger.info(f"Found {len(streams)} subtitle stream(s)")

        # Select stream to extract
        selected_stream = None

        if stream_index is not None:
            # Use specified stream
            for idx, lang in streams:
                if idx == stream_index:
                    selected_stream = idx
                    logger.info(f"Using specified stream index: {idx}")
                    break
        elif preferred_language:
            # Try to find preferred language
            for idx, lang in streams:
                if lang and lang.lower().startswith(preferred_language.lower()):
                    selected_stream = idx
                    logger.info(f"Found preferred language '{lang}' at stream {idx}")
                    break

        # Fallback to first stream
        if selected_stream is None:
            selected_stream = streams[0][0]
            lang_info = f" (language: {streams[0][1]})" if streams[0][1] else ""
            logger.info(f"Using first subtitle stream: {selected_stream}{lang_info}")

        # Extract subtitle
        extract_cmd = [
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-map",
            f"0:{selected_stream}",
            output_srt,
        ]

        result = subprocess.run(extract_cmd, capture_output=True, text=True, check=True)

        # Verify output
        if os.path.exists(output_srt) and os.path.getsize(output_srt) > 0:
            # Try to validate SRT format
            try:
                srt_data = pysrt.open(output_srt)
                if len(srt_data) > 0:
                    logger.info(
                        f"✓ Extracted {len(srt_data)} subtitle entries to {output_srt}"
                    )
                    return True
                else:
                    logger.warning("Extracted subtitle file is empty")
                    return False
            except Exception as e:
                logger.warning(f"Extracted file may not be valid SRT format: {e}")
                return False
        else:
            logger.warning("Subtitle extraction produced empty file")
            return False

    except subprocess.CalledProcessError as e:
        logger.error(f"FFmpeg extraction failed: {e.stderr if e.stderr else e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error during subtitle extraction: {e}")
        return False


def extract_audio_for_transcription(video_path: str, output_audio: str) -> bool:
    """
    Extract audio from video/audio file optimized for Whisper transcription.

    Args:
        video_path: Path to input video/audio
        output_audio: Path to output audio file

    Returns:
        True if successful, False otherwise
    """
    try:
        logger.info("Extracting audio for transcription...")

        extract_cmd = [
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-vn",  # No video
            "-acodec",
            "pcm_s16le",  # PCM for best quality
            "-ar",
            "16000",  # 16kHz (Whisper optimal)
            "-ac",
            "1",  # Mono
            output_audio,
        ]

        result = subprocess.run(extract_cmd, capture_output=True, text=True, check=True)

        if os.path.exists(output_audio) and os.path.getsize(output_audio) > 0:
            logger.info(f"✓ Audio extracted: {output_audio}")
            return True
        else:
            logger.error("Audio extraction produced empty file")
            return False

    except subprocess.CalledProcessError as e:
        logger.error(f"Audio extraction failed: {e.stderr if e.stderr else e}")
        return False
    except Exception as e:
        logger.error(f"Error extracting audio: {e}")
        return False


def transcribe_audio_whisper(
    audio_path: str,
    output_srt: str,
    language: Optional[str] = None,
    model_size: str = "base",
) -> bool:
    """
    Transcribe audio to SRT using OpenAI Whisper.

    Args:
        audio_path: Path to audio file
        output_srt: Path to output SRT file
        language: Language code (e.g., 'km' for Khmer, None for auto-detect)
        model_size: Whisper model size ('tiny', 'base', 'small', 'medium', 'large')

    Returns:
        True if transcription succeeded, False otherwise
    """
    try:
        import whisper
        from whisper.utils import get_writer

        logger.info(f"Transcribing audio using Whisper model '{model_size}'...")
        if language:
            logger.info(f"Target language: {language}")
        else:
            logger.info("Language: auto-detect")

        device = get_optimal_device()

        # Load model
        logger.info(f"Loading Whisper model (this may take a while)...")
        model = whisper.load_model(model_size, device=device)

        # Transcribe
        logger.info("Transcribing... (this may take several minutes)")
        result = model.transcribe(
            audio_path, language=language, task="transcribe", verbose=False, fp16=False
        )

        # Save as SRT
        output_dir = os.path.dirname(output_srt) or "."
        output_filename = os.path.splitext(os.path.basename(output_srt))[0]

        dd(output_filename)

        writer = get_writer("srt", output_dir)
        writer(result, output_filename)

        # Verify output
        if os.path.exists(output_srt) and os.path.getsize(output_srt) > 0:
            try:
                srt_data = pysrt.open(output_srt)
                logger.info(
                    f"✓ Transcription complete: {len(srt_data)} subtitle entries"
                )
                logger.info(f"   Saved to: {output_srt}")
                return True
            except Exception as e:
                logger.error(f"Failed to parse generated SRT: {e}")
                return False
        else:
            logger.error("Transcription produced empty file")
            return False

    except ImportError:
        logger.error("=" * 70)
        logger.error("Whisper not installed!")
        logger.error("Install with: pip install openai-whisper")
        logger.error("=" * 70)
        return False
    except Exception as e:
        logger.error(f"Transcription failed: {e}", exc_info=True)
        return False


def translate_srt(
    input_srt: str,
    output_srt: str,
    target_lang: str = "km",
    source_lang: str = "auto",
) -> bool:
    """
    Translate SRT subtitle file from source language to target language.

    Args:
        input_srt: Path to input SRT file
        output_srt: Path to output translated SRT file
        source_lang: Source language code (e.g., 'en', 'auto' for auto-detect)
        target_lang: Target language code (e.g., 'km' for Khmer)

    Returns:
        True if translation succeeded, False otherwise
    """
    try:
        logger.info(f"Translating subtitles from {source_lang} to {target_lang}...")

        # Load input SRT
        srt_data = pysrt.open(input_srt)

        if not srt_data or len(srt_data) == 0:
            logger.error("Input SRT file is empty")
            return False

        logger.info(f"Processing {len(srt_data)} subtitle entries...")

        # Initialize translator
        translator = GoogleTranslator(source=source_lang, target=target_lang)

        # Translate each subtitle entry
        translated_subs = []
        for i, sub in enumerate(srt_data):
            try:
                # Translate the text
                translated_text = translator.translate(sub.text)

                # Create new subtitle entry with translated text
                translated_sub = pysrt.SubRipItem(
                    index=sub.index,
                    start=sub.start,
                    end=sub.end,
                    text=translated_text,
                )
                translated_subs.append(translated_sub)

                # Log progress
                if (i + 1) % 10 == 0:
                    logger.info(f"Translated {i + 1}/{len(srt_data)} entries...")

            except Exception as e:
                logger.warning(f"Failed to translate subtitle {i + 1}: {e}")
                # Keep original text if translation fails
                translated_subs.append(sub)

        # Create SubRipFile from the list of SubRipItem objects
        translated_srt_file = pysrt.SubRipFile(translated_subs)

        # Save translated subtitles
        translated_srt_file.save(output_srt, encoding="utf-8")

        # Verify output
        if os.path.exists(output_srt) and os.path.getsize(output_srt) > 0:
            try:
                translated_data = pysrt.open(output_srt)
                logger.info(
                    f"✓ Translation complete: {len(translated_data)} subtitle entries"
                )
                logger.info(f"   Saved to: {output_srt}")
                return True
            except Exception as e:
                logger.error(f"Failed to parse translated SRT: {e}")
                return False
        else:
            logger.error("Translation produced empty file")
            return False

    except ImportError:
        logger.error("=" * 70)
        logger.error("deep-translator not installed!")
        logger.error("Install with: pip install deep-translator")
        logger.error("=" * 70)
        return False
    except Exception as e:
        logger.error(f"Translation failed: {e}", exc_info=True)
        return False


def ensure_subtitle_exists(
    video_path: str,
    subtitle_path: str,
    language: Optional[str] = None,
    source_language: str = "auto",
    whisper_model: str = "base",
    force_transcribe: bool = False,
) -> str:
    """
    Ensure subtitle file exists, extract or transcribe if needed.

    Args:
        video_path: Path to video file
        subtitle_path: Expected subtitle file path
        language: Language code for transcription and translation (e.g., 'km', 'en')
        source_language: Source language code for translation (e.g., 'en', 'auto' for auto-detect)
        whisper_model: Whisper model size if transcription is needed
        force_transcribe: Force transcription even if embedded subtitles exist

    Returns:
        Path to subtitle file

    Raises:
        FileNotFoundError: If subtitle cannot be obtained
    """
    # Check if subtitle already exists
    if os.path.exists(subtitle_path) and not force_transcribe:
        try:
            srt_data = pysrt.open(subtitle_path)
            if len(srt_data) > 0:
                logger.info(
                    f"✓ Subtitle file exists: {subtitle_path} ({len(srt_data)} entries)"
                )
                return subtitle_path
            else:
                logger.info(f"Subtitle file exists but empty, will regenerate")
        except Exception as e:
            logger.info(f"Subtitle file exists but invalid, will regenerate")

    logger.info(f"Subtitle file not exists: {subtitle_path}")

    # Strategy 1: Extract embedded subtitles
    if not force_transcribe:
        log_title("Strategy 1: Extracting embedded subtitles from video")

        if extract_subtitles_from_video(
            video_path, subtitle_path, preferred_language=language
        ):
            return subtitle_path

        logger.info("No embedded subtitles found or extraction failed")

    # Strategy 2: Transcribe using Whisper
    log_title("Strategy 2: Transcribing audio using Whisper")

    # Extract audio for transcription
    temp_audio = subtitle_path.replace(".srt", "_temp_transcribe.wav")
    temp_transcribed = subtitle_path.replace(".srt", "_temp_transcribed.srt")

    try:
        if not extract_audio_for_transcription(video_path, temp_audio):
            raise Exception("Failed to extract audio for transcription")

        # Transcribe to temporary file
        if not transcribe_audio_whisper(
            temp_audio, temp_transcribed, language, whisper_model
        ):
            raise Exception("Transcription failed")

        # Translate transcribed subtitles to target language
        if language:
            log_title("Strategy 3: Translating subtitles to target language")
            if translate_srt(
                temp_transcribed, subtitle_path, source_language, language
            ):
                # Clean up temporary transcribed file
                if os.path.exists(temp_transcribed):
                    try:
                        os.remove(temp_transcribed)
                        logger.info(
                            f"Cleaned up temp transcribed file: {temp_transcribed}"
                        )
                    except Exception as e:
                        logger.warning(
                            f"Could not remove temp file {temp_transcribed}: {e}"
                        )
                return subtitle_path
            else:
                logger.warning(
                    "Translation failed, using original transcribed subtitles"
                )
                # Copy transcribed file to final location
                shutil.copy2(temp_transcribed, subtitle_path)
                # if os.path.exists(temp_transcribed):
                #     try:
                #         os.remove(temp_transcribed)
                #         logger.info(
                #             f"Cleaned up temp transcribed file: {temp_transcribed}"
                #         )
                #     except Exception as e:
                #         logger.warning(
                #             f"Could not remove temp file {temp_transcribed}: {e}"
                #         )
                return subtitle_path
        else:
            # No target language specified, use transcribed subtitles directly
            shutil.copy2(temp_transcribed, subtitle_path)
            if os.path.exists(temp_transcribed):
                try:
                    os.remove(temp_transcribed)
                    logger.info(f"Cleaned up temp transcribed file: {temp_transcribed}")
                except Exception as e:
                    logger.warning(
                        f"Could not remove temp file {temp_transcribed}: {e}"
                    )
            return subtitle_path

    except Exception as e:
        logger.error(f"Transcription process failed: {e}")
        raise FileNotFoundError(
            f"\nCould not obtain subtitles for {video_path}\n"
            f"Attempted:\n"
            f"  1. Use existing subtitle file\n"
            f"  2. Extract embedded subtitles\n"
            f"  3. Transcribe using Whisper\n\n"
            f"Solutions:\n"
            f"  • Provide a .srt file manually at: {subtitle_path}\n"
            f"  • Install Whisper: pip install openai-whisper\n"
            f"  • Use a video with embedded subtitles\n"
        )
    finally:
        # Cleanup temp audio
        if os.path.exists(temp_audio):
            try:
                os.remove(temp_audio)
                logger.info(f"Cleaned up temp audio: {temp_audio}")
            except Exception as e:
                logger.warning(f"Could not remove temp file {temp_audio}: {e}")


def log_title(text: str):
    logger.info("=" * 70)
    logger.info(text)
    logger.info("=" * 70)


async def main():
    """Main processing pipeline."""

    # ==================== Configuration ====================
    input_video = "input/video.mp4"
    input_subtitle = "input/video.srt"

    output_audio = "output/video.mp3"
    output_video = "output/video_km.mp4"

    # foreground_sound = "output/htdemucs/video/vocals.mp3"
    # background_sound = "output/htdemucs/video/no_vocals.mp3"

    # Voice settings
    voice_name = "km-KH-PisethNeural"  # Khmer voice
    voice_rate = "+0%"
    voice_volume = "+0%"
    batch_size = 50

    # Subtitle settings
    subtitle_language = "km"  # Khmer language code
    source_language = (
        "auto"  # Source language for translation (e.g., 'en', 'auto' for auto-detect)
    )
    whisper_model = "base"  # Options: tiny, base, small, medium, large
    force_transcribe = True  # Set True to force new transcription

    # ==================== Start Pipeline ====================
    # log_title("VIDEO PROCESSING PIPELINE")

    # logger.info(f"Input:  {input_video}")
    # logger.info(f"Output: {output_video}")

    # Check dependencies
    # print("")
    # check_dependencies()
    # print("")

    # Create output directories
    for directory in ["input", "output", "output/htdemucs"]:
        os.makedirs(directory, exist_ok=True)

    # Verify input video exists
    if not os.path.exists(input_video):
        logger.error(f"Input video not found: {input_video}")
        logger.error(f"Please place your video at: {os.path.abspath(input_video)}")
        sys.exit(1)

    # ==================== Step 1: Extract Audio ====================
    log_title("[Step 1/4] Extracting Audio")

    # dd(os.path.splitext(os.path.basename(input_video))[0])
    # dd(Path(input_video).stem)
    video_name = Path(input_video).stem

    audio_path = Path("output") / video_name

    if not audio_path.exists():
        try:
            await separate_audio(input_video, audio_path)
        except Exception as e:
            logger.error(f"Failed to extract audio: {e}", exc_info=True)
            sys.exit(1)
    else:
        logger.info(f"✓ Audio already exists")

    # ==================== Step 2: Process Subtitles ====================
    log_title("[Step 2/4] Processing Subtitles")

    transcribe = input_video.replace(".mp4", "_transcribe.srt")
    translate = input_video.replace(".mp4", "_translate.srt")

    if not Path(input_subtitle).exists():
        try:
            if not Path(transcribe).exists():
                transcribe_audio_whisper(audio_path, transcribe)

            if not Path(translate).exists():
                translate_srt(transcribe, translate, subtitle_language)

            shutil.copy(translate, input_subtitle)
        except FileNotFoundError as e:
            logger.error(f"Failed to process subtitle: {e}", exc_info=True)
            sys.exit(1)

    # ==================== Step 3: Generate TTS Audio ====================
    log_title("[Step 3/4] Generating Text-to-Speech Audio")

    if not Path(output_audio).exists():
        logger.info("Converting subtitles to speech...")
        logger.info(f"Voice: {voice_name}")

        try:
            srt_data = pysrt.open(input_subtitle)

            if not srt_data:
                logger.error(f"Subtitle file is empty: {input_subtitle}")
                sys.exit(1)

            logger.info(f"Processing {len(srt_data)} subtitle entries...")
            logger.info("(This may take several minutes)")

            await process_srt(
                srt_data=srt_data,
                voice=voice_name,
                out_file=output_audio,
                rate=voice_rate,
                volume=voice_volume,
                batch_size=batch_size,
                enhanced_srt=True,
            )

            if Path(output_audio).exists():
                logger.info(f"✓ TTS audio saved to {output_audio}")
            else:
                logger.error("TTS audio generation failed")
                sys.exit(1)

        except Exception as e:
            logger.error(f"Failed to generate TTS audio: {e}", exc_info=True)
            sys.exit(1)
    else:
        logger.info(f"✓ TTS audio already exists")

    # ==================== Step 4: Combine Video and Audio ====================
    log_title("\n[Step 4/4] Combining Video and Audio")

    # Verify all required files exist
    missing_files = []

    background_sound = Path("output") / video_name / "non_vocals.wav"

    for file_path, name in [
        (output_audio, "TTS audio"),
        (background_sound, "Background audio"),
    ]:
        if not Path(file_path).exists():
            missing_files.append(f"  • {name}: {file_path}")

    if missing_files:
        logger.error("Required files are missing:")
        for f in missing_files:
            logger.error(f)
        sys.exit(1)

    try:
        logger.info("Merging video with audio tracks:")
        logger.info(f"  • Original video: {input_video}")
        logger.info(f"  • TTS audio: {output_audio}")
        logger.info(f"  • Background audio: {background_sound}")

        combine_video_audios(
            input_video, [output_audio, background_sound], output_video
        )

        if not Path(output_video).exists():
            logger.error("Video combination failed - output file not created")
            sys.exit(1)

        file_size = Path(output_video).stat().st_size / (1024 * 1024)  # MB
        logger.info(f"✓ Final video saved to {output_video} ({file_size:.2f} MB)")

    except Exception as e:
        logger.error(f"Failed to combine video and audio: {e}", exc_info=True)
        sys.exit(1)

    # ==================== Complete ====================
    logger.info("\n" + "=" * 70)
    logger.info("✓✓✓ PROCESSING COMPLETE! ✓✓✓")

    log_title(f"Output file: {os.path.abspath(output_video)}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.warning("\n\n⚠ Process interrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.error(f"\n❌ Unexpected error: {e}", exc_info=True)
        sys.exit(1)
