from pathlib import Path


class FileManager:

    @staticmethod
    def create_episode_structure(name):

        root = Path("output") / name

        folders = {
            "root": root,
            "chunks": root / "chunks",
            "translated": root / "translated",
            "reports": root / "reports",
            "audio": root / "audio",
            "logs": root / "logs"
        }

        for folder in folders.values():
            folder.mkdir(parents=True, exist_ok=True)

        return folders

    @staticmethod
    def save_text(path, text):

        with open(path, "w", encoding="utf8") as f:
            f.write(text)

    @staticmethod
    def load_text(path):

        with open(path, encoding="utf8") as f:
            return f.read()