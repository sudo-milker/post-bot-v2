import hashlib
import json
import unicodedata
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

Text = Annotated[str, Field(min_length=1, max_length=5000)]
Label = Annotated[str, Field(min_length=1, max_length=64)]


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def caption_hash(value):
    return hashlib.sha256(normalized(value).encode()).hexdigest()


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: Annotated[str, Field(min_length=1, max_length=200)]
    caption: Text
    variations: list[Text] = Field(default_factory=list, max_length=10)
    categories: list[Label] = Field(default_factory=list, max_length=12)
    tags: list[Label] = Field(default_factory=list, max_length=30)

    @field_validator("categories", "tags")
    @classmethod
    def labels(cls, values):
        return sorted(set(normalized(v) for v in values))

    @model_validator(mode="after")
    def unique_captions(self):
        hashes = [caption_hash(c) for c in [self.caption, *self.variations]]
        if len(hashes) != len(set(hashes)):
            raise ValueError("duplicate_caption_variation")
        return self

    def columns(self):
        return (self.title, self.caption, json.dumps(self.variations),
                json.dumps(self.categories), json.dumps(self.tags))


class ImportPost(Content):
    id: UUID
    image_base64: str | None = None


class ImportBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = Field(default=1, ge=1, le=1)
    posts: list[ImportPost] = Field(max_length=20)
    total: int | None = Field(default=None, ge=0)
    offset: int = Field(default=0, ge=0)
    next_offset: int | None = Field(default=None, ge=0)


class StateChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str = Field(pattern="^(draft|archived)$")


class EnabledChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: StrictBool


class Resolution(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outcome: str = Field(pattern='^(published|not_published)$')
    note: str = Field(min_length=10, max_length=1000)
    facebook_id: str | None = Field(default=None, max_length=80)
