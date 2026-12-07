"""Shared test configuration, initialized before importing application modules."""
import os
import tempfile

storage = tempfile.TemporaryDirectory()
os.environ.update(
    PROMPTPRINT_MOCK="1", OPENAI_API_KEY="", PROMPTPRINT_ACCESS_TOKEN="",
    PROMPTPRINT_SHADOW_POLICY="", DB_PATH=os.path.join(storage.name, "test.db"),
)
