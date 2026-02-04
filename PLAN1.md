# Video Vocal Translation Pipeline (Markdown Export)

## Project Goal

Translate **only the vocal audio** of a video into a target language, generate synchronized speech using subtitles, and merge it back with the original video while **preserving non-vocal audio**.  
All intermediate artifacts must be saved and reusable.

---

## Inputs

- **input_video** (required): source video path
- **input_subtitle** (optional): subtitle file path (`.srt`)
- **target_language**: language for translation and TTS
- **output_dir**: directory to store all intermediate files
- **output_video**: final video path

---

## Step 1: Video Validation & Audio Separation

### 1.1 Validate Input Video

- Check if `input_video` exists
- If missing → stop and raise an error

### 1.2 Check Audio Separation Cache

Verify existence of:

- `vocals.wav`
- `non_vocals.wav`

### 1.3 Extract Audio if Missing

- If either file does not exist:
  - Use **Demucs** to separate audio from `input_video`
  - Save:
    - Vocal track → `vocals.wav`
    - Background (music + effects) → `non_vocals.wav`

**Output of Step 1**

- `vocals.wav`
- `non_vocals.wav`

---

## Step 2: Subtitle Generation / Translation

### 2.1 Check Subtitle File

- If `input_subtitle` exists:
  - Load and use it directly
- Else:
  - Run **speech-to-text (STT)** on `vocals.wav`
  - Translate transcription to `target_language`
  - Generate subtitle file (`.srt`)
  - Save to `input_subtitle` path

**Rules**

- Subtitle timing must match original vocals
- Subtitle timestamps must not be modified later

**Output of Step 2**

- `subtitles.srt`

---

## Step 3: Text-to-Speech (TTS) Generation

### 3.1 Parse Subtitle

Parse `.srt` into timed segments:

```json
[{ "start": 1.2, "end": 3.8, "text": "..." }]
```

### 3.2 Generate Speech per Segment

For each subtitle segment:

- Use Edge-TTS
- Generate speech in target_language
- Adjust speech speed to fit: `duration = end - start`
- Do not change subtitle timestamps

### 3.3 Assemble Final TTS Track

- Concatenate all generated speech segments
- Insert silence for gaps if required
- Export final speech audio → tts.wav

## Step 4: Final Merge (Audio + Video)

### 4.1 Merge Audio

- Mix:
  - tts.wav (translated vocals)
  - non_vocals.wav (original background)

### 4.2 Merge with Video

- Attach merged audio to original input_video
- Preserve:
  - Original video stream
  - FPS
  - Resolution

### 4.3 Export

- Save final video to output_video

File Persistence Requirement

- Every step must save outputs to disk
- Skip regeneration if files already exist
- Pipeline must be resumable from any step

Core Design Principles

- Translate vocals only
- Subtitle timing is the single source of truth
- Preserve original background audio
- Idempotent, cache-aware pipeline
- No unnecessary re-processing
