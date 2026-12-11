import os

# Provide a strong test-only SECRET_KEY before app.core.config.get_settings() is cached.
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-at-least-64-chars-long-for-pytest-suite-2026")
