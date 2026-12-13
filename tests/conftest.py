import io
import secrets

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from post_bot_v2.api import create_app
from post_bot_v2.config import Config


@pytest.fixture
def config(tmp_path):
    key = tmp_path / "private/api-key"
    key.parent.mkdir()
    key.write_text(secrets.token_urlsafe(48))
    key.chmod(0o600)
    return Config(tmp_path / "data", key, environment="test")


@pytest.fixture
def client(config):
    with TestClient(create_app(config), headers={"Authorization": "Bearer " + config.api_key()}) as client:
        yield client


def png(color="red", size=(600, 400)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def create(client, caption="Synthetic caption A"):
    response = client.post("/v1/posts", json={"title": "Synthetic test", "caption": caption,
                           "variations": [caption + " alternative"],
                           "categories": ["Synthetic category"], "tags": ["Synthetic tag"]})
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, post, color="red"):
    response = client.put(f'/v1/posts/{post["id"]}/image', content=png(color),
                          headers={"If-Match": str(post["revision"]), "Content-Type": "image/png"})
    assert response.status_code == 200, response.text
    return response.json()
