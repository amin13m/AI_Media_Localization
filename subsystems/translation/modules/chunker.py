class Chunker:

    @staticmethod
    def split(lines, size=20):

        chunks = []

        for i in range(0, len(lines), size):

            chunks.append(lines[i:i+size])

        return chunks