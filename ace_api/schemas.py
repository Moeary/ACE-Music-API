"""Request models for the programmatic interface. The official editor keeps its native protocol."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class Stage(Options):
    temperature: float | None = Field(None, ge=0, le=5)
    top_k: int | None = Field(None, ge=0, le=4096)
    top_p: float | None = Field(None, gt=0, le=1)
    penalty: float | None = Field(None, gt=0, le=5)
    window: int | None = Field(None, ge=0, le=4096)


class Sampling(Options):
    plan: Stage | None = None
    abc: Stage | None = None
    music: Stage | None = None


class Generate(Options):
    caption: str = Field(
        min_length=1, max_length=4096, examples=["Instrumental. Quiet jazz trio and brushed drums."]
    )
    lyrics: str = Field("", max_length=24000)
    duration: float | None = Field(None, ge=0.08, le=600)
    max_duration: float | None = Field(None, ge=0.08, le=600)
    seed: int | None = Field(None, ge=-1, le=2**63 - 9)
    abc: bool = False
    music: bool = True
    score: str | None = Field(None, max_length=100000)
    bpm: float | None = Field(None, gt=0, le=500)
    keyscale: str | None = Field(None, max_length=64)
    timesignature: int | None = Field(None, ge=1, le=32)
    streaming: bool = True
    batch: int = Field(1, ge=1, le=8)
    workspace: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    sampling: Sampling | None = None
    sampler: Literal["ab3", "euler16"] | None = None
    steps: int | None = Field(None, ge=1, le=100)
    cfg_scale: float | None = Field(None, ge=1, le=20)
    redo: Literal[12, 16, 32] | None = None
    score_batch: int | None = Field(None, ge=1, le=64)

    @field_validator("caption")
    @classmethod
    def not_empty(cls, value):
        if not value.strip():
            raise ValueError("Caption is blank")
        return value.strip()

    @model_validator(mode="after")
    def check_request(self):
        if self.duration and self.max_duration and self.duration > self.max_duration:
            raise ValueError("duration cannot exceed max_duration")
        if not (self.abc or self.music):
            raise ValueError("Enable abc or music")
        return self


class Retake(Options):
    seconds: float | None = Field(None, ge=0.08, le=600)
    abc_prefix: str | None = Field(None, min_length=1, max_length=100000)
    seed: int | None = Field(None, ge=-1, le=2**63 - 1)

    @model_validator(mode="after")
    def one(self):
        if (self.seconds is None) == (self.abc_prefix is None):
            raise ValueError("Supply exactly one of seconds and abc_prefix")
        return self


class Job(BaseModel):
    id: str
    status: str
    batch: list[str] = Field(default_factory=list)
    options: dict
    song: dict
    links: dict[str, str]

    @classmethod
    def parse(cls, data):
        base = "/v1/jobs/" + data["id"]
        return cls(
            **{k: data[k] for k in ("id", "status", "options", "song", "batch") if k in data},
            links={
                "self": base,
                "events": base + "/events",
                "result": base + "/result",
                "score": base + "/score",
                "cancel": base + "/cancel",
            },
        )
