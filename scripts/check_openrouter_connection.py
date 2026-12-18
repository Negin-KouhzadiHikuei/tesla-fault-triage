"""Manual OpenRouter connectivity check.

Makes ONE live API call. Run it deliberately:

    python scripts/check_openrouter_connection.py

It is guarded by ``if __name__ == "__main__"`` and lives outside ``tests/``,
so pytest never collects or executes it.
"""

import os
import sys

import requests
from dotenv import load_dotenv

API_URL = "https://openrouter.ai/api/v1/chat/completions"


def main() -> int:
    load_dotenv()
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        print("OPENROUTER_API_KEY not found in environment or .env", file=sys.stderr)
        return 1

    response = requests.post(
        API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": "openrouter/free",
            "messages": [
                {
                    "role": "user",
                    "content": "Reply with exactly these two words: Connection successful",
                }
            ],
            "max_tokens": 200,
        },
        timeout=60,
    )

    print("Status:", response.status_code)
    if not response.ok:
        print("Error:", response.text[:500])
        return 1

    data = response.json()
    message = data["choices"][0]["message"]
    print("Model used:", data.get("model"))
    print("Content:", message.get("content"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
