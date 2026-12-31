import re


class LineProcessor:

    @staticmethod
    def extract_labels(text: str):

        """
        برچسب های L01 تا L20 را استخراج می‌کند.
        """

        pattern = r"\[L(\d+)\]"

        return re.findall(pattern, text)

    @staticmethod
    def remove_labels(text: str):

        """
        برچسب ها را حذف می‌کند.
        """

        text = re.sub(r"\[L\d+\]\s*", "", text)

        return text.strip()

    @staticmethod
    def validate(text: str, expected_lines: int):

        """
        بررسی می‌کند که تمام Label ها وجود داشته باشند.
        """

        labels = LineProcessor.extract_labels(text)

        if len(labels) != expected_lines:

            return False, "Missing labels"

        for index in range(1, expected_lines + 1):

            value = f"{index:02}"

            if value not in labels:

                return False, f"Label L{value} missing"

        return True, "PASS"

    @staticmethod
    def split_lines(text: str):

        text = LineProcessor.remove_labels(text)

        return text.splitlines()