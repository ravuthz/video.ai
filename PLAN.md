# translate-ai.py - Video Processing Pipeline Plan

## Overview

`translate-ai.py` is a comprehensive video processing pipeline that automatically translates and dubs video content. It combines speech recognition, machine translation, text-to-speech synthesis, and audio separation to create localized video content.

## Architecture

### Core Components

```
┌─────────────────────────────────────────────────────────────┐
│                    Main Pipeline (main())                    │
├─────────────────────────────────────────────────────────────┤
│  1. Subtitle Processing (ensure_subtitle_exists)            │
│  2. Background Audio Extraction (split_sound)                │
│  3. TTS Audio Generation (process_srt)                     │
│  4. Video & Audio Combination (combine_video_audios)        │
└─────────────────────────────────────────────────────────────┘
```

## Detailed Workflow

### Step 1: Subtitle Processing

**Function:** [`ensure_subtitle_exists()`](translate-ai.py:422)

**Purpose:** Ensure subtitle file exists through a multi-strategy approach

**Strategies (in order of priority):**

1. **Use Existing Subtitle** ([`lines 447-459`](translate-ai.py:447-459))
   - Check if subtitle file already exists
   - Validate file is not empty and properly formatted
   - Return if valid

2. **Extract Embedded Subtitles** ([`lines 463-472`](translate-ai.py:463-472))
   - **Function:** [`extract_subtitles_from_video()`](translate-ai.py:116)
   - Use FFmpeg to extract embedded subtitles from video
   - **Helper:** [`get_subtitle_streams()`](translate-ai.py:77) - Probe video for subtitle streams
   - Select stream by:
     - Specific stream index (if provided)
     - Preferred language code (e.g., 'eng', 'khm')
     - First available stream (fallback)
   - Validate extracted SRT format

3. **Transcribe Audio with Whisper** ([`lines 474-537`](translate-ai.py:474-537))
   - **Function:** [`extract_audio_for_transcription()`](translate-ai.py:211)
     - Extract audio optimized for Whisper (16kHz, mono, PCM)
   - **Function:** [`transcribe_audio_whisper()`](translate-ai.py:257)
     - Load Whisper model (tiny/base/small/medium/large)
     - Transcribe audio to SRT format
     - Use optimal device (MPS > CUDA > CPU)
   - **Function:** [`translate_srt()`](translate-ai.py:331) - **NEW**
     - Translate transcribed subtitles to target language
     - Use Google Translate API via deep-translator
     - Handle translation errors gracefully
     - Progress logging every 10 entries
   - Fallback to original transcribed subtitles if translation fails

**Parameters:**

- `video_path`: Input video file path
- `subtitle_path`: Expected subtitle output path
- `language`: Target language code (e.g., 'km' for Khmer)
- `source_language`: Source language for translation (default: 'auto')
- `whisper_model`: Whisper model size (default: 'base')
- `force_transcribe`: Skip embedded subtitle extraction (default: False)

### Step 2: Background Audio Extraction

**Function:** [`split_sound()`](translate-ai.py:412) from `libs.core`

**Purpose:** Separate vocals from background music using Demucs

**Process:**

1. Detect if input is video or audio file
2. Extract audio if video file (using [`extract_audio()`](translate-ai.py:49))
3. Run Demucs with `--two-stems=vocals` flag
4. Output: `no_vocals.mp3` (background) and `vocals.mp3`

**Configuration:**

- Output directory: `output/htdemucs/`
- Audio format: MP3
- Stem separation: vocals vs. no_vocals

### Step 3: TTS Audio Generation

**Function:** [`process_srt()`](translate-ai.py:292) from `libs.core`

**Purpose:** Convert subtitle text to speech using Edge-TTS

**Process:**

1. Load SRT subtitle file
2. For each subtitle entry:
   - Parse timing information
   - Generate TTS audio segment
   - Adjust audio length to match subtitle duration
   - Handle custom edge_tts parameters (rate, volume, voice)
3. Concatenate audio segments with appropriate silences
4. Generate silence for gaps between subtitles

**Configuration:**

- Voice: `km-KH-PisethNeural` (Khmer voice)
- Rate: `+0%` (normal speed)
- Volume: `+0%` (normal volume)
- Batch size: 50 (concurrent TTS requests)
- Enhanced SRT: Enabled (custom edge_tts tags supported)

**Error Handling:**

- Retry failed TTS requests (up to 5 times)
- Generate silence for failed segments
- Human-like delays between requests (1.2-2.0s)

### Step 4: Video & Audio Combination

**Function:** [`combine_video_audios()`](translate-ai.py:444) from `libs.core`

**Purpose:** Merge original video with TTS audio and background audio

**Process:**

1. Use FFmpeg to combine:
   - Original video stream (copy)
   - TTS audio track
   - Background audio track
2. Encode audio as AAC
3. Use shortest duration to avoid audio longer than video
4. Output final video file

**FFmpeg Parameters:**

- Video codec: copy (no re-encoding)
- Audio codec: AAC
- Mapping: Video from input, audio from both TTS and background tracks
- Duration: shortest

## Key Functions

### Dependency Management

**Function:** [`check_dependencies()`](translate-ai.py:60)

**Checks:**

- System tools: ffmpeg, ffprobe, demucs
- Python packages: PyTorch, PySrt, Whisper
- Device capabilities: MPS (Apple Silicon), CUDA

### Subtitle Utilities

**Function:** [`get_subtitle_streams()`](translate-ai.py:77)

- Probe video using ffprobe
- Extract subtitle stream indices and language codes
- Return list of (index, language) tuples

**Function:** [`extract_subtitles_from_video()`](translate-ai.py:116)

- Extract specific subtitle stream from video
- Support stream index or language selection
- Validate output SRT format

### Audio Processing

**Function:** [`extract_audio_for_transcription()`](translate-ai.py:211)

- Extract audio optimized for Whisper
- Parameters: 16kHz, mono, PCM 16-bit
- Output: WAV format

**Function:** [`transcribe_audio_whisper()`](translate-ai.py:257)

- Load Whisper model
- Transcribe audio with language specification
- Generate SRT output with timing
- Support auto-detection or specific language

### Translation (NEW)

**Function:** [`translate_srt()`](translate-ai.py:331)

- Translate SRT subtitle files
- Source language: auto-detect or specified
- Target language: specified (e.g., 'km' for Khmer)
- Progress logging every 10 entries
- Error handling: keep original text if translation fails

## Configuration

### Input/Output Paths

```python
input_video = "input/video.mp4"
input_subtitle = "input/video.srt"
output_audio = "output/video.mp3"
output_video = "output/video.mp4"
background_sound = "output/htdemucs/video/no_vocals.mp3"
```

### Voice Settings

```python
voice_name = "km-KH-PisethNeural"  # Khmer voice
voice_rate = "+0%"
voice_volume = "+0%"
batch_size = 50
```

### Subtitle Settings

```python
subtitle_language = "km"  # Target language
source_language = "auto"  # Source language for translation
whisper_model = "base"  # Model size
force_transcribe = True  # Force transcription
```

## Dependencies

### System Tools

- **ffmpeg**: Video/audio processing
- **ffprobe**: Media information
- **demucs**: Audio stem separation

### Python Packages

- **PyTorch**: ML operations, device management
- **Whisper**: Speech recognition
- **PySrt**: SRT file parsing
- **deep-translator**: Machine translation
- **edge-tts**: Text-to-speech synthesis
- **gTTS**: Alternative TTS (Google)

### Internal Libraries

- **libs.core**: Core utilities (split_sound, process_srt, combine_video_audios)

## Error Handling

### Subtitle Processing

- Invalid existing subtitle: regenerate
- No embedded subtitles: fallback to transcription
- Transcription failure: raise FileNotFoundError with solutions
- Translation failure: use original transcribed subtitles

### Audio Processing

- Audio extraction failure: log error and return False
- Demucs failure: log error and exit
- TTS generation failure: retry up to 5 times, generate silence on failure

### Video Processing

- Missing input video: exit with error message
- Missing output files: exit with error message
- Video combination failure: log error and exit

## Logging

**Format:** `[YYYY-MM-DD HH:MM:SS] LEVEL: message`

**Levels:**

- INFO: Normal operations, progress updates
- WARNING: Non-critical issues, fallbacks
- ERROR: Critical failures, exit conditions

**Key Log Points:**

- Dependency checks
- Subtitle extraction/transcription progress
- Translation progress (every 10 entries)
- Audio generation progress
- File operations (creation, cleanup)

## Performance Considerations

### Whisper Model Selection

- **tiny**: Fastest, lowest accuracy
- **base**: Balanced (default)
- **small**: Better accuracy, slower
- **medium**: High accuracy, slower
- **large**: Best accuracy, slowest

### Device Optimization

- **MPS** (Apple Silicon): Best performance for Mac
- **CUDA**: Best performance for NVIDIA GPUs
- **CPU**: Fallback, slowest

### Batch Processing

- TTS batch size: 50 concurrent requests
- Human-like delays: 1.2-2.0s between requests
- Retry logic: Up to 5 attempts per segment

## File Cleanup

### Temporary Files

- `_temp_transcribe.wav`: Audio for transcription (cleaned up in finally block)
- `_temp_transcribed.srt`: Transcribed subtitles (cleaned up after translation)

### Cleanup Strategy

- Remove temp audio in finally block (always executed)
- Remove temp transcribed file after successful translation
- Log warnings if cleanup fails

## Usage

### Running the Pipeline

```bash
python translate-ai.py
```

### Prerequisites

1. Place input video at `input/video.mp4`
2. Ensure all dependencies installed:
   ```bash
   pip install openai-whisper deep-translator edge-tts pysrt torch
   ```
3. Install system tools:
   ```bash
   brew install ffmpeg demucs  # macOS
   # or
   apt install ffmpeg demucs  # Linux
   ```

### Customization

Edit configuration variables in [`main()`](translate-ai.py:570):

- Change input/output paths
- Modify voice settings (voice_name, rate, volume)
- Adjust subtitle settings (language, model size)
- Enable/disable force_transcribe

## Output

### Final Video

- Path: `output/video.mp4`
- Contains: Original video + TTS audio + Background audio
- Format: MP4 with AAC audio

### Intermediate Files

- `input/video.srt`: Translated subtitles
- `output/video.mp3`: TTS audio
- `output/htdemucs/video/no_vocals.mp3`: Background audio

## Future Enhancements

### Potential Improvements

1. **Batch Processing**: Process multiple videos in sequence
2. **Language Detection**: Auto-detect source language before translation
3. **Quality Control**: Add subtitle validation and correction
4. **Progress Indicators**: Visual progress bars for long operations
5. **Configuration File**: External config instead of hardcoded values
6. **Parallel Processing**: Concurrent transcription and translation
7. **Voice Selection**: Multiple voice options for different languages
8. **Subtitle Styling**: Support for formatted subtitles (colors, fonts)
9. **Audio Normalization**: Automatic volume leveling
10. **Quality Settings**: Adjustable output quality settings

### Known Issues

1. Translation may fail for certain languages or text patterns
2. TTS rate limiting may cause delays
3. Large videos may take significant processing time
4. Demucs separation quality varies by audio content

## Summary

`translate-ai.py` provides a complete automated pipeline for video localization, combining state-of-the-art speech recognition, machine translation, and text-to-speech technologies. The modular design allows for easy customization and extension, while robust error handling ensures reliable operation across different input scenarios.

The recent addition of subtitle translation functionality enables automatic translation of transcribed content, making the pipeline suitable for cross-language video adaptation without manual subtitle preparation.
