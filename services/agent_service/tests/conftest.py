import os

# Unit tests: no provider keys, no database, nothing leaves the process.
for key in ("GEMINI_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "SARVAM_API_KEY"):
    os.environ.pop(key, None)
os.environ.setdefault("LLM_PROVIDER", "none")
