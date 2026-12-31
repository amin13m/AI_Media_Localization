from pathlib import Path

from modules.translator import Translator
from modules.prompt_builder import (
    build_prompt,
    build_retry_prompt,
)
from modules.normalizer import Normalizer
from modules.line_processor import LineProcessor
from modules.quality_checker import QualityChecker
from modules.file_manager import FileManager

from config import MAX_RETRY


class TranslationService:

    def __init__(self):

        self.translator = Translator()

    def write_warning_log(
        self,
        output_file,
        retry,
        reason,
        translation
    ):

        report_dir = output_file.parent.parent / "reports"
        report_dir.mkdir(exist_ok=True)

        log_file = report_dir / "quality_report.log"

        with open(log_file, "a", encoding="utf8") as f:

            f.write("=" * 70 + "\n")
            f.write(f"Chunk      : {output_file.stem}\n")
            f.write(f"Status     : WARNING\n")
            f.write(f"Retry      : {retry}\n")
            f.write(f"Reason     : {reason}\n")
            f.write("\n")
            f.write("Last Translation\n")
            f.write("-" * 70 + "\n")
            f.write(translation)
            f.write("\n\n")

    def translate_chunk(self, chunk, output_file):

        previous_translation = ""

        reason = ""

        retry = 1

        while retry <= MAX_RETRY:

            print(f"\nRetry {retry}/{MAX_RETRY}")

            # -------------------------
            # Prompt
            # -------------------------

            if retry == 1:

                prompt = build_prompt(chunk)

            else:

                prompt = build_retry_prompt(

                    chunk,

                    previous_translation,

                    reason

                )

            # -------------------------
            # Translate
            # -------------------------

            try:

                translated = self.translator.translate(
                    prompt
                )

            except Exception as e:

                print(f"Translator Error : {e}")

                return False

            # -------------------------
            # Normalize
            # -------------------------

            translated = Normalizer.normalize(
                translated
            )

            previous_translation = translated

            # -------------------------
            # Quality
            # -------------------------

            ok, reason = QualityChecker.check(

                chunk,

                translated

            )

            if ok:

                clean = LineProcessor.remove_labels(
                    translated
                )

                FileManager.save_text(
                    output_file,
                    clean
                )

                print("✓ Translation Accepted")

                return True

            print(f"✗ {reason}")

            retry += 1

        # ==================================
        # بعد از آخرین Retry
        # آخرین ترجمه را ذخیره کن
        # ==================================

        print("\nMaximum retry reached.")

        print("Saving last translation...")

        clean = LineProcessor.remove_labels(
            previous_translation
        )

        FileManager.save_text(
            output_file,
            clean
        )

        self.write_warning_log(

            output_file,

            MAX_RETRY,

            reason,

            clean

        )

        print("⚠ Saved with warning.")

        return True