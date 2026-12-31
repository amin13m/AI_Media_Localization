# SRT to Persian Cyber Security Translation Pipeline

An offline-first Python pipeline for converting English SRT subtitles into natural, technically accurate Persian subtitles, with a strong focus on **Cyber Security, Networking, Linux, Programming, and IT training content**.

The project is designed as the **translation and subtitle-processing stage** of a larger Persian dubbing workflow.

The actual Text-to-Speech and audio generation stage is maintained as a **separate project**.

---

## Overview

This project takes English `.srt` subtitle files and processes them through a controlled translation pipeline:

```text
English SRT
     │
     ▼
SRT Reader
     │
     ▼
Subtitle Cleaning
     │
     ▼
Clean Text
     │
     ▼
20-Line Chunking
     │
     ▼
Dynamic Cyber Security Glossary
     │
     ▼
LLM Translation
     │
     ▼
Quality Check
     │
     ├── PASS ───────► Save Translation
     │
     └── FAIL
           │
           ▼
      Intelligent Retry
           │
           ▼
      Correction Prompt
           │
           ▼
      Quality Check
```

The main goal is not literal translation.

The goal is to produce Persian that sounds like it was originally written by an experienced Iranian Cyber Security instructor.

---

# Project Goals

The pipeline focuses on:

* Natural Persian localization
* Cyber Security terminology accuracy
* Spoken and narration-friendly Persian
* Preservation of technical content
* Preservation of commands and code
* Consistent terminology
* Line-by-line subtitle preservation
* Local/offline LLM processing
* Automatic quality validation
* Intelligent correction of failed translations
* Reproducible processing
* Simple and extensible architecture

---

# What This Project Does

Currently, the project is responsible for:

1. Finding SRT files
2. Reading subtitle files
3. Removing subtitle metadata
4. Removing HTML/formatting tags
5. Cleaning subtitle text
6. Splitting subtitles into manageable chunks
7. Building a specialized translation prompt
8. Detecting Cyber Security terms inside each chunk
9. Injecting only relevant glossary terms into the prompt
10. Sending the chunk to a local LLM
11. Validating the returned translation
12. Retrying failed translations
13. Sending the failed translation back to the model with a correction prompt
14. Saving successful translations
15. Merging translated chunks into the final Persian text

---

# What This Project Does NOT Do

Audio generation is intentionally outside the scope of this repository.

The Text-to-Speech stage is maintained separately.

```text
This Repository
────────────────────────────────────
SRT
 ↓
Cleaning
 ↓
Chunking
 ↓
Translation
 ↓
Quality Control
 ↓
Persian Subtitle/Text
```

```text
Separate TTS Project
────────────────────────────────────
Persian Text
 ↓
Text Processing
 ↓
TTS
 ↓
Audio Generation
 ↓
Episode Audio
```

This separation keeps both projects smaller, easier to maintain, and easier to improve independently.

---

# Why Separate the TTS Project?

Translation and TTS have different requirements.

The translation pipeline needs to focus on:

* Context
* Meaning
* Technical terminology
* Subtitle structure
* LLM prompting
* Translation quality
* Error correction

The TTS pipeline needs to focus on:

* Voice generation
* Pronunciation
* Audio segmentation
* Timing
* Speech rate
* Silence
* Audio normalization
* Episode audio assembly

Keeping these responsibilities separate makes the overall system easier to develop and debug.

---

# Core Architecture

```text
                    ┌─────────────────────┐
                    │     English SRT     │
                    └──────────┬──────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │     SRT Reader      │
                    └──────────┬──────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │  Subtitle Cleaner   │
                    │                     │
                    │ • Remove timestamps │
                    │ • Remove HTML tags  │
                    │ • Normalize text   │
                    └──────────┬──────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │      Chunker        │
                    │                     │
                    │   20 lines/chunk    │
                    └──────────┬──────────┘
                               │
                               ▼
              ┌──────────────────────────────────┐
              │       Translation Engine         │
              │                                  │
              │  System Prompt                   │
              │  Translation Rules               │
              │  Dynamic Glossary                │
              │  Good Examples                   │
              │  Bad Examples                    │
              └────────────────┬─────────────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │   Local Ollama LLM  │
                    └──────────┬──────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │   Quality Checker    │
                    └──────────┬──────────┘
                               │
                     ┌─────────┴─────────┐
                     │                   │
                    PASS                FAIL
                     │                   │
                     ▼                   ▼
                  Save              Retry Prompt
                                         │
                                         ▼
                                  Correct Translation
                                         │
                                         ▼
                                   Quality Check
```

---

# Offline-First Design

The translation system is designed to work locally using Ollama.

The application communicates with the local Ollama API instead of depending on a cloud translation provider.

This provides:

* No API key requirement
* No cloud translation quota
* No per-request cloud billing
* Local processing
* Better privacy for subtitle files
* More control over the selected model
* Reproducible model configuration

The model is configured once and reused for all chunks during a run.

---

# Ollama

The project uses Ollama as the local LLM runtime.

A typical configuration looks like:

```python
OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "qwen2.5:14b"
```

The model is configurable and is not hard-coded into the translation logic.

You can verify installed models with:

```powershell
ollama list
```

Example:

```text
NAME
qwen2.5:14b
```

The exact model used depends on available hardware and the desired balance between:

* Translation quality
* Speed
* RAM/VRAM usage
* Context capability

---

# Intelligent Translation System

The project does not send a simple:

```text
Translate this text to Persian.
```

prompt.

Instead, each chunk is processed using a structured translation prompt.

The prompt contains several layers.

```text
System Instructions
        +
Translation Rules
        +
Dynamic Security Glossary
        +
Good Translation Examples
        +
Bad Translation Examples
        +
English Subtitle Chunk
        +
Final Self-Check Instructions
```

This gives the model a much clearer translation target.

---

# Meaning-Based Translation

The system explicitly instructs the model not to translate word by word.

For example:

```text
English:
Press Enter.
```

A literal translation may produce an unnatural result.

The desired result is:

```text
کلید Enter را فشار دهید.
```

Another example:

```text
English:
Nmap starts scanning the target.
```

Desired style:

```text
Nmap اسکن هدف را آغاز می‌کند.
```

The objective is to preserve the technical meaning while producing natural Persian.

---

# Cyber Security Localization

The translation prompt is specialized for Cyber Security education.

The model is instructed to behave as:

> A senior Persian localization expert and experienced Cyber Security instructor.

This is important because technical training material often contains terminology that should not be translated literally.

Examples include:

* Nmap
* Burp Suite
* Metasploit
* Wireshark
* SSH
* HTTP
* DNS
* TCP
* UDP
* CVE
* CWE
* PowerShell
* Bash
* Linux
* Windows
* IP addresses
* Ports
* Commands
* File paths
* Registry paths

---

# Protected Technical Content

The translator is instructed to preserve technical elements such as:

* Commands
* Source code
* PowerShell
* CMD
* Bash
* URLs
* Email addresses
* IP addresses
* MAC addresses
* Hashes
* Ports
* CVE IDs
* CWE IDs
* Registry paths
* Linux paths
* Windows paths
* File names
* Folder names
* Programming languages
* Security tool names

For example:

```text
nmap -sV 192.168.1.10
```

must not become a translated command.

Similarly:

```text
CVE-2024-XXXX
```

must remain unchanged.

---

# Dynamic Security Glossary

One of the important features of the current translation system is the **Dynamic Security Glossary**.

Instead of sending the entire security dictionary with every request, the system checks which known security terms actually exist inside the current chunk.

Example:

```python
from modules.security_dictionary import SECURITY_TERMS
```

The system scans the current chunk and extracts only relevant terms.

For example, if a chunk contains:

```text
Nmap
SSH
port
vulnerability
```

only those relevant glossary entries are added to the prompt.

Conceptually:

```text
CYBER SECURITY GLOSSARY

Nmap => Nmap
SSH => SSH
port => پورت
vulnerability => آسیب‌پذیری
```

This has several advantages:

* Smaller prompts
* Less unnecessary information
* Better terminology consistency
* More focused instructions
* Easier maintenance of the terminology database

---

# Security Dictionary

The security dictionary is maintained separately:

```text
modules/
└── security_dictionary.py
```

Example:

```python
SECURITY_TERMS = {
    "vulnerability": "آسیب‌پذیری",
    "exploit": "اکسپلویت",
    "payload": "پی‌لود",
    "firewall": "فایروال",
}
```

The dictionary can grow over time as new terminology is encountered.

This creates a reusable terminology layer independent from the LLM itself.

---

# Translation Examples

The prompt contains examples of desired translations.

Example:

```text
English:
Run the command again.

Persian:
دستور را دوباره اجرا کنید.
```

Another:

```text
English:
Check the scan results.

Persian:
نتایج اسکن را بررسی کنید.
```

The examples help establish the desired Persian style.

---

# Negative Examples

The system also contains examples of translations that should be avoided.

For example:

```text
BAD:
این تکنیک را استفاده می‌کنند.

GOOD:
از این تکنیک استفاده می‌کنند.
```

Another example:

```text
BAD:
تجربه مهارت‌ها را بهبود می‌بخشد.

GOOD:
تمرین باعث تقویت مهارت‌های شما می‌شود.
```

These examples teach the model not only what to produce, but also what kind of Persian should be avoided.

---

# Subtitle Line Preservation

Line structure is extremely important.

The translator must preserve:

```text
1 input line
      ↓
1 output line
```

The system requires:

* No merged lines
* No split lines
* No skipped lines
* No additional lines
* No removed lines

Each line receives an internal label:

```text
[L01]
[L02]
[L03]
...
```

Example:

```text
[L01] Open Terminal.
[L02] Run the command again.
[L03] Check the results.
```

The model must return:

```text
[L01] ترمینال را باز کنید.
[L02] دستور را دوباره اجرا کنید.
[L03] نتایج را بررسی کنید.
```

The labels make it easier to detect structural problems.

---

# Chunking

Large subtitle files are divided into smaller chunks.

The current default is:

```text
20 lines per chunk
```

Example:

```text
Episode1.srt
│
├── Chunk 1 → Lines 1-20
├── Chunk 2 → Lines 21-40
└── Chunk 3 → Lines 41-60
```

The final chunk may contain fewer than 20 lines.

Chunking provides:

* Smaller LLM requests
* Better processing control
* Easier retries
* Easier debugging
* Easier quality validation
* Individual output files

---

# Quality Control

The current Quality Checker intentionally focuses on two core checks.

## 1. Line Count

The translated chunk must contain exactly the same number of lines as the source chunk.

Example:

```text
Source       : 20 lines
Translation  : 20 lines
Result       : PASS
```

If:

```text
Source       : 20 lines
Translation  : 18 lines
```

the translation fails validation.

---

## 2. Word Count Difference

The system also checks the difference between source and translated word counts.

The current threshold is:

```text
Less than 20%
```

Conceptually:

```text
difference =
abs(source_words - translated_words)
------------------------------------
          source_words
```

The result must remain below the configured threshold.

This is a structural sanity check, not a semantic translation-quality measurement.

A translation can pass the word-count test and still require correction, which is why prompt design and technical terminology controls remain important.

---

# Intelligent Retry System

A major part of the pipeline is the retry mechanism.

The system does not simply send the same request repeatedly.

If a translation fails validation, the next request can include:

```text
Original English
+
Previous Persian Translation
+
Failure Reason
+
Translation Rules
+
Relevant Security Glossary
```

The model is then instructed to correct the problematic translation.

Conceptually:

```text
First Request
     │
     ▼
Translation
     │
     ▼
Quality Check
     │
     ├──────── PASS ───────► Save
     │
     ▼
Failure Reason
     │
     ▼
Retry / Correction Prompt
     │
     ▼
Previous Translation
     +
     Original English
     +
     Failure Information
     │
     ▼
Corrected Translation
     │
     ▼
Quality Check
```

This is different from blindly asking the model to translate the same chunk again.

---

# Correction Prompt

The retry prompt explicitly tells the model:

```text
Correct ONLY the incorrect translations.

Do NOT rewrite correct lines unnecessarily.
```

This helps preserve good translations instead of regenerating the entire chunk unnecessarily.

The retry also keeps:

* Line count
* Labels
* Commands
* Code
* IP addresses
* Tool names
* Technical meaning

unchanged.

---

# Translation Style

The target Persian style is:

* Natural
* Conversational
* Clear
* Instructor-like
* Suitable for narration
* Technically accurate
* Concise
* Active where appropriate

The system intentionally avoids:

* Word-for-word translation
* Robotic Persian
* Machine-translation style
* Unnecessary formal language
* English sentence structure
* Awkward literal translations

The final text should sound like an Iranian instructor explaining the subject.

---

# SRT Cleaning

Before translation, subtitle content is cleaned.

The reader removes SRT-specific information such as:

```text
1
00:00:01,000 --> 00:00:04,000
```

and extracts the actual subtitle text.

HTML/formatting tags are also removed.

For example:

```html
<i>Open Terminal.</i>
```

becomes:

```text
Open Terminal.
```

This prevents formatting tags from being sent to the translation model.

---

# Current Project Structure

```text
str to dub/
│
├── main.py
├── config.py
├── requirements.txt
├── README.md
├── .gitignore
│
├── input/
│   └── Episode1.srt
│
├── output/
│   ├── chunks_raw/
│   ├── translated/
│   └── translated_full.txt
│
└── modules/
    ├── __init__.py
    ├── srt_reader.py
    ├── chunker.py
    ├── translator.py
    ├── quality.py
    ├── file_manager.py
    └── security_dictionary.py
```

---

# Module Responsibilities

## `main.py`

Controls the complete pipeline.

Responsible for:

* Finding subtitle files
* Processing episodes
* Running each pipeline stage
* Displaying progress
* Reporting success/failure
* Measuring execution time

---

## `config.py`

Contains configurable project settings.

Typical settings include:

```python
OLLAMA_URL
OLLAMA_MODEL
LINES_PER_CHUNK
MAX_RETRIES
WORD_DIFFERENCE_THRESHOLD
```

Keeping these values in one location makes the pipeline easier to configure.

---

## `srt_reader.py`

Responsible for:

* Reading SRT files
* Extracting subtitle text
* Removing timestamps
* Removing sequence numbers
* Removing HTML/formatting tags
* Cleaning whitespace
* Returning clean subtitle lines

---

## `chunker.py`

Splits cleaned subtitle lines into fixed-size chunks.

Default:

```text
20 lines
```

---

## `translator.py`

Contains the main translation logic.

Responsibilities include:

* Ollama communication
* Prompt construction
* Dynamic glossary generation
* Line numbering
* Translation requests
* Retry requests
* Parsing model output

---

## `security_dictionary.py`

Contains the Cyber Security terminology database.

The dictionary is used dynamically so only relevant terms are injected into each prompt.

---

## `quality.py`

Performs the current structural quality checks:

1. Line count
2. Word-count difference

---

## `file_manager.py`

Responsible for:

* Creating directories
* Saving raw chunks
* Saving translated chunks
* Saving merged output
* Managing output filenames

---

# Output Structure

For an episode such as:

```text
Episode1.srt
```

the pipeline can produce:

```text
output/
│
├── chunks_raw/
│   ├── Episode1_chunk_01.txt
│   ├── Episode1_chunk_02.txt
│   └── Episode1_chunk_03.txt
│
├── translated/
│   ├── Episode1_chunk_01.txt
│   ├── Episode1_chunk_02.txt
│   └── Episode1_chunk_03.txt
│
└── translated_full.txt
```

This makes every processing stage inspectable.

---

# Logging

The application provides progress information during execution.

Example:

```text
1 file(s) found.

========== Episode1 ==========

[1/4] Reading SRT...
Total Lines : 60

[2/4] Splitting into chunks...
Total Chunks : 3

[3/4] Translating...

Chunk 1/3

Retry 1/3

Translation received.

Quality Check:
Line Count      : PASS
Word Difference : PASS

✓ SAVED

Chunk 2/3
...
```

At the end:

```text
=============================
Episode Finished
=============================
Success : 3
Failed  : 0
Chunks  : 3

All Episodes Finished.
```

Execution time is also reported.

---

# Installation

## 1. Clone the repository

Clone the project from GitHub and enter the project directory.

---

## 2. Create a virtual environment

Windows:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.venv\Scripts\Activate.ps1
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

---

## 3. Install dependencies

```powershell
pip install -r requirements.txt
```

---

# Ollama Setup

Install Ollama and make sure it is running.

Verify the service:

```powershell
curl http://localhost:11434/api/tags
```

A successful response should return the installed models.

Check installed models:

```powershell
ollama list
```

Pull the model configured in `config.py` if it is not already installed.

---

# Configuration

Example:

```python
OLLAMA_URL = "http://localhost:11434/api/generate"

OLLAMA_MODEL = "qwen2.5:14b"

LINES_PER_CHUNK = 20

MAX_RETRIES = 3

WORD_DIFFERENCE_THRESHOLD = 20
```

The model can be changed without modifying the translation architecture.

For example:

```python
OLLAMA_MODEL = "your-installed-model"
```

The selected model must exist in Ollama.

---

# Running the Project

Place one or more SRT files inside:

```text
input/
```

For example:

```text
input/
└── Episode1.srt
```

Run:

```powershell
python main.py
```

The pipeline will automatically process the available subtitle files.

---

# Example Workflow

Suppose:

```text
input/Episode1.srt
```

contains:

```text
60 subtitle lines
```

The pipeline produces:

```text
60 cleaned lines
        ↓
3 chunks
        ↓
Dynamic glossary per chunk
        ↓
LLM translation
        ↓
Quality Check
        ↓
Retry if required
        ↓
3 translated chunks
        ↓
Final Persian text
```

---

# Failure Handling

A chunk can fail for several reasons:

* Ollama is unavailable
* Model does not exist
* Request timeout
* Invalid model response
* Wrong line count
* Word-count difference exceeds the threshold
* Unexpected output format

The application reports failed chunks instead of silently treating the original English text as a successful Persian translation.

This is important because an untranslated chunk should never be mistaken for a successful translation.

---

# Troubleshooting

## Ollama connection error

Check:

```powershell
curl http://localhost:11434/api/tags
```

If the service is unavailable, start Ollama.

---

## Model not found

Run:

```powershell
ollama list
```

Make sure the model name exactly matches `config.py`.

For example:

```text
qwen2.5:14b
```

is different from:

```text
qwen2.5:7b
```

---

## Translation is very slow

Larger local models require more computational resources.

Performance depends on:

* CPU
* GPU
* VRAM
* RAM
* Model size
* Context size
* Chunk size

A larger model may provide better translation quality but require substantially more processing time.

---

## Line count validation fails

This usually means the model:

* Merged two lines
* Split one line
* Removed a line
* Added an explanation
* Changed the required output format

The retry mechanism sends the failure information back to the model for correction.

---

## HTML tags appear in the translation

The SRT cleaning stage should remove tags such as:

```html
<i>
</i>
<b>
</b>
<u>
</u>
<font>
</font>
```

If they appear in the output, inspect the cleaning stage before modifying the translation prompt.

---

# Privacy

The translation stage is designed for local processing.

Subtitle content is sent to:

```text
localhost
```

through the local Ollama API.

No external translation API is required by the core translation pipeline.

This is especially useful for private training material, internal courses, or subtitles that should remain on the local machine.

---

# Important Limitation: Subtitle Timing

The current translation pipeline focuses on **text**, not final audio synchronization.

The original SRT file remains the source of truth for:

* Subtitle index
* Start time
* End time
* Subtitle timing

The clean translated text output intentionally focuses on translation rather than audio timing.

This separation is important because the later TTS stage may need the original timing information when generating synchronized audio.

---

# Relationship With the TTS Project

The overall dubbing workflow is now split into two repositories.

```text
                 ┌──────────────────────────┐
                 │ English SRT              │
                 └────────────┬─────────────┘
                              │
                              ▼
                 ┌──────────────────────────┐
                 │ This Project             │
                 │                          │
                 │ SRT → Persian Text       │
                 │                          │
                 │ Cleaning                │
                 │ Chunking                │
                 │ Translation             │
                 │ Glossary                │
                 │ Quality Control         │
                 │ Intelligent Retry       │
                 └────────────┬─────────────┘
                              │
                              ▼
                    Persian Text / Data
                              │
                              ▼
                 ┌──────────────────────────┐
                 │ Separate TTS Project     │
                 │                          │
                 │ Persian Text → Speech    │
                 │                          │
                 │ TTS                     │
                 │ Audio Processing         │
                 │ Timing                   │
                 │ Episode Audio            │
                 └──────────────────────────┘
```

This repository should therefore be considered the **translation/localization pipeline**, not the complete dubbing engine.

---

# Design Principles

The project follows several core principles.

## 1. Meaning over literal translation

The goal is natural localization, not word substitution.

## 2. Technical accuracy

Cyber Security terminology must remain technically correct.

## 3. Preserve executable content

Commands, code, paths, URLs, IPs, and identifiers must not be corrupted.

## 4. Small controlled requests

Large subtitle files are divided into manageable chunks.

## 5. Context-aware terminology

Only relevant glossary terms are injected into each chunk.

## 6. Validate before saving

A translation is not considered successful until it passes the required checks.

## 7. Correct instead of blindly repeating

Failed translations receive a correction-oriented retry prompt.

## 8. Separate responsibilities

Translation and TTS are maintained as independent projects.

---

# Known Limitations

The project is still dependent on the capabilities of the selected local LLM.

Potential limitations include:

* Weak models may produce unnatural Persian.
* Larger models can be significantly slower.
* Word-count validation is only a heuristic.
* Chunk-level translation may have limited context across chunk boundaries.
* Very unusual Cyber Security terminology may require dictionary updates.
* Subtitle timing is not the responsibility of the current translation stage.
* LLM output is not guaranteed to be semantically perfect.

For this reason, the security dictionary, examples, prompts, and retry logic are intentionally designed to be extensible.

---

# Roadmap

## Translation Pipeline

* [x] SRT file discovery
* [x] SRT parsing
* [x] Subtitle cleaning
* [x] HTML tag removal
* [x] Text chunking
* [x] Local Ollama integration
* [x] Configurable model
* [x] Cyber Security system prompt
* [x] Dynamic security glossary
* [x] Good translation examples
* [x] Bad translation examples
* [x] Line preservation
* [x] Line-count validation
* [x] Word-count validation
* [x] Retry mechanism
* [x] Correction prompt
* [x] Raw chunk storage
* [x] Translated chunk storage
* [x] Final merged output
* [x] Detailed execution logging

## Future Improvements

* [ ] Better cross-chunk context
* [ ] Expanded security dictionary
* [ ] Terminology consistency across an entire episode
* [ ] Better structured model response parsing
* [ ] Automated translation regression tests
* [ ] Translation benchmarking across local models
* [ ] Optional semantic quality checks
* [ ] Better subtitle/timing data exchange with the TTS project

---

# Recommended Development Workflow

When improving the project, changes should generally follow this order:

```text
SRT Input
   ↓
Cleaning
   ↓
Chunking
   ↓
Prompt Construction
   ↓
Glossary
   ↓
LLM
   ↓
Parsing
   ↓
Quality Check
   ↓
Retry
   ↓
Output
```

This makes it easier to identify where a problem originates.

For example:

```text
HTML tag appears
        ↓
Check SRT Reader
```

```text
Wrong technical term
        ↓
Check Security Dictionary
        ↓
Check Translation Prompt
```

```text
Missing line
        ↓
Check Model Output
        ↓
Check Parser
        ↓
Check Quality Checker
```

```text
Translation sounds unnatural
        ↓
Check Translation Rules
        ↓
Check Good/Bad Examples
        ↓
Consider a stronger model
```

---

# Contributing

Contributions are welcome, especially in the following areas:

* Cyber Security terminology
* Persian localization examples
* Translation quality improvements
* Prompt engineering
* Ollama model compatibility
* Subtitle parsing
* Automated testing
* Performance improvements

When adding terminology, prefer standard expressions used by Persian-speaking Cyber Security professionals.

---

# License

No open-source license has been selected for this project yet.

If this repository is later released as open source, an explicit license should be added to the repository.

---

# Project Status

**Status:** Active Development

The translation pipeline is functional and focused on producing high-quality Persian Cyber Security training text through local LLM processing.

The TTS/audio generation stage is intentionally maintained as a separate project.

---

# Final Pipeline

The current architecture can be summarized as:

```text
English SRT
    │
    ▼
Read
    │
    ▼
Clean
    │
    ▼
Split into 20-line chunks
    │
    ▼
Detect Cyber Security terminology
    │
    ▼
Build dynamic glossary
    │
    ▼
Build specialized translation prompt
    │
    ▼
Local Ollama LLM
    │
    ▼
Parse response
    │
    ▼
Quality Check
    │
    ├── PASS ───────────────► Save
    │
    └── FAIL
           │
           ▼
      Intelligent Retry
           │
           ▼
      Correction Prompt
           │
           ▼
      Quality Check
           │
           ▼
      Save Translation
           │
           ▼
      Merge Chunks
           │
           ▼
   Persian Translation Output
           │
           ▼
    Separate TTS Project
```

The long-term objective is to build a reliable pipeline for converting English Cyber Security training material into **technically accurate, natural, narration-ready Persian**, while keeping translation, quality control, and speech generation as independent and maintainable components.
