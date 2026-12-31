from pathlib import Path

from config import INPUT_DIR

from modules.srt_reader import SRTReader
from modules.chunker import Chunker
from modules.file_manager import FileManager
from modules.translation_service import TranslationService


def process_episode(srt_file: Path):

    episode_name = srt_file.stem

    print(f"\n========== {episode_name} ==========\n")

    # ایجاد ساختار پوشه‌ها
    folders = FileManager.create_episode_structure(
        episode_name
    )

    print("[1/4] Reading SRT...")

    lines = SRTReader.read(srt_file)

    print(f"Total Lines : {len(lines)}")

    print("[2/4] Splitting into chunks...")

    chunks = Chunker.split(lines)

    print(f"Total Chunks : {len(chunks)}")

    translator = TranslationService()

    print("[3/4] Translating...")

    success = 0
    failed = 0

    for index, chunk in enumerate(chunks, start=1):

        print(f"\nChunk {index}/{len(chunks)}")

        chunk_file = (
            folders["chunks"]
            / f"chunk_{index:03}.txt"
        )

        translated_file = (
            folders["translated"]
            / f"chunk_{index:03}_fa.txt"
        )

        # ذخیره متن اصلی
        FileManager.save_text(
            chunk_file,
            "\n".join(chunk)
        )

        # ترجمه
        ok = translator.translate_chunk(
            chunk,
            translated_file
        )

        if ok:
            success += 1
            print("✓ PASS")
        else:
            failed += 1
            print("✗ FAILED")

    print("\n=============================")
    print("Episode Finished")
    print("=============================")

    print(f"Success : {success}")
    print(f"Failed  : {failed}")
    print(f"Chunks  : {len(chunks)}")


def main():

    srt_files = list(INPUT_DIR.glob("*.srt"))

    if not srt_files:

        print("No SRT file found in input folder.")

        return

    print(f"{len(srt_files)} file(s) found.\n")

    for srt in srt_files:

        process_episode(srt)

    print("\nAll Episodes Finished.")


import time


if __name__ == "__main__":

    start_time = time.perf_counter()

    try:
        main()

    finally:
        end_time = time.perf_counter()

        elapsed = end_time - start_time

        hours = int(elapsed // 3600)
        minutes = int((elapsed % 3600) // 60)
        seconds = elapsed % 60

        print("\n" + "=" * 60)
        print("Execution Time")
        print(f"{hours:02}:{minutes:02}:{seconds:06.3f}")
        print("=" * 60)