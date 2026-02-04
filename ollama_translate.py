import os
from pathlib import Path

# import torch
# from qwen_asr import Qwen3ASRModel


# Replace this with your TranslateGemma model API / SDK call
def translate_subtitle_text(text, source_code="en", target_code="km"):
    """
    Translate subtitle text using TranslateGemma model.
    text: str - subtitle content (one or more lines, no timestamps)
    source_code: source language code or name
    target_code: target language code or name
    """
    # Master prompt
    prompt2 = f"""
You are a professional subtitle translator. Translate the subtitles accurately from {source_code} to {target_code}. Follow these instructions:

1. Preserve timing and order.
2. Keep formatting (italics, bold, line breaks, speaker labels).
3. Translate contextually, keep idioms natural.
4. Return output in exact SRT format without extra commentary.

Input Subtitle:
{text}

Output:
"""

    codes = {"km": "Central Khmer", "en": "English", "zh": "Chinese"}
    source_lang = codes.get(source_code)
    target_lang = codes.get(target_code)

    prompt = f"""
You are a professional {source_lang} ({source_code}) to {target_lang} ({target_code}) translator. Your goal is to accurately convey the meaning and nuances of the original {source_lang} text while adhering to {target_lang} grammar, vocabulary, and cultural sensitivities.
Produce only the {target_lang} translation, without any additional explanations or commentary. Please translate the following {source_lang} text into {target_lang}:

{text}    
    
"""

    # Call your model here (this is a placeholder, replace with actual API call)
    # For example: translated_text = TranslateGemma.translate(prompt)
    # translated_text = text  # Dummy placeholder, replace with actual translation
    # translated_text = TranslateGemma.translate(prompt)

    from ollama import chat

    print(prompt)

    response = chat(
        model="qwen3-coder:480b-cloud",
        # model="gpt-oss:120b-cloud",
        # model="translategemma:4b",
        messages=[{"role": "user", "content": prompt}],
    )
    print(response.message.content)

    return response.message.content


def parse_srt(file_path):
    """
    Parse SRT file into list of entries: [(index, timestamp, text), ...]
    """
    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read().strip()

    entries = []
    for block in content.split("\n\n"):
        lines = block.split("\n")
        if len(lines) >= 3:
            index = lines[0].strip()
            timestamp = lines[1].strip()
            text = "\n".join(lines[2:])
            entries.append((index, timestamp, text))
    return entries


def write_srt(entries, output_path):
    """
    Write translated SRT entries to a file
    """
    with open(output_path, "w", encoding="utf-8") as f:
        for index, timestamp, text in entries:
            f.write(f"{index}\n{timestamp}\n{text}\n\n")


def translate_srt_file(input_srt, output_srt, source_lang="en", target_lang="km"):
    entries = parse_srt(input_srt)
    translated_entries = []

    for index, timestamp, text in entries:
        translated_text = translate_subtitle_text(text, source_lang, target_lang)
        exit(1)
        translated_entries.append((index, timestamp, translated_text))

    write_srt(translated_entries, output_srt)
    print(f"Translated SRT saved to: {output_srt}")


if __name__ == "__main__":
    input_file = "./input/video_transcribe.srt"  # your input SRT file
    output_file = "./output/ai_translated.srt"
    translate_srt_file(input_file, output_file, source_lang="zh", target_lang="km")
