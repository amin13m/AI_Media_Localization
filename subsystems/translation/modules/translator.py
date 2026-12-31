import requests

from config import (
    MODEL,
    OLLAMA_URL,
    TEMPERATURE,
    TOP_P,
)


class Translator:

    def __init__(self):
        self.url = OLLAMA_URL

    def translate(self, prompt: str) -> str:

        payload = {
            "model": MODEL,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "options": {
                "temperature": TEMPERATURE,
                "top_p": TOP_P,
                "num_predict": 2048,
                "repeat_penalty": 1.1
            }
        }

        response = requests.post(
            self.url,
            json=payload,
            timeout=600
        )

        response.raise_for_status()

        data = response.json()

        return data["message"]["content"].strip()