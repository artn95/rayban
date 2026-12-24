import pytest

from glasses_server.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        api_token="t" * 32,
        ai_base_url="http://ai.invalid/v1",
        ai_api_key="key",
        ai_model="model",
        ai_project="folder",
        data_dir=tmp_path,
        max_upload_bytes=100_000,
        min_free_bytes=0,
    )
