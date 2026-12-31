# Examples

## `smoke_translation/episode.srt`

A two-cue English SRT used for the documented smoke test and for the real
translation/voice evidence recorded in [docs/TEST_REPORT.md](../docs/TEST_REPORT.md):

```srt
1
00:00:00,500 --> 00:00:03,000
Hello and welcome to this lesson.

2
00:00:03,500 --> 00:00:06,000
Today we will learn something new.
```

Run the translation stage on it (requires a running Ollama server and an interpreter with
`pysrt` and `requests`):

```powershell
python -X utf8 main.py run --course smoke --input "examples\smoke_translation" --no-ocr --no-voice
```

Or run the complete default subtitle pipeline (add `--tts-engine xtts` or another engine
supported by `subsystems/tts/config/config.yaml` if needed):

```powershell
python -X utf8 main.py run --course smoke --input "examples\smoke_translation" --no-ocr
```

Notes:

- This is the only input file committed to the repository. Generated outputs
  (`outputs/`), logs (`logs/`) and any media are gitignored.
- OCR is disabled with `--no-ocr` because the example contains no images.
- `final_voiceover.wav` (if the voice stage runs) is a sequential concatenation of the
  per-cue segments; it is not synchronized to the subtitle timestamps or to any video.
