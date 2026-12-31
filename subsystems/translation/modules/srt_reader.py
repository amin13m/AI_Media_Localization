import pysrt


class SRTReader:

    @staticmethod
    def read(path):

        subs = pysrt.open(path)

        lines = []

        for sub in subs:

            text = sub.text.replace("\n", " ").strip()

            if text:

                lines.append(text)

        return lines