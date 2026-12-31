from modules.line_processor import LineProcessor
from config import WORD_DIFFERENCE


class QualityChecker:

    @staticmethod
    def check(chunk, translated):

        # بررسی Label ها

        ok, reason = LineProcessor.validate(

            translated,

            len(chunk)

        )

        if not ok:

            return False, reason

        translated = LineProcessor.remove_labels(

            translated

        )

        source_lines = chunk

        translated_lines = translated.splitlines()

        if len(source_lines) != len(translated_lines):

            return False, "Line count mismatch"

        src_words = len(

            " ".join(source_lines).split()

        )

        dst_words = len(

            " ".join(translated_lines).split()

        )

        difference = abs(

            src_words-dst_words

        ) / max(src_words, 1)

        if difference > WORD_DIFFERENCE :

            return False, f"Word difference >{WORD_DIFFERENCE*100}%"

        for line in translated_lines:

            if not line.strip():

                return False, "Empty line"

        return True, "PASS"