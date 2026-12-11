"""The free AI providers, as configuration (founder, 10 Dec 2026).

Groq, Cloudflare Workers AI and Gemini all speak the OpenAI chat API, so each is a base URL,
a key and model names, not code. Only Cloudflare's speech-to-text differs (its own run
endpoint), which `speech_style` selects.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.core.config import Settings, ai_chain

Kind = Literal["text", "vision", "speech"]
JsonMode = Literal["json_schema", "json_object", "none"]

LABELS = {"groq": "Groq", "cloudflare": "Cloudflare Workers AI", "gemini": "Gemini"}
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4/accounts"


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str  # OpenAI-compatible root (…/v1)
    api_key: str
    text_model: str | None
    vision_model: str | None
    speech_model: str | None
    # How a JSON answer is asked for. Every answer is validated against its model anyway.
    json_mode: JsonMode = "json_object"
    max_images: int = 3  # pages per vision request; more are read in batches
    speech_style: Literal["openai", "cloudflare"] = "openai"
    speech_url: str | None = None  # Cloudflare's run endpoint for its Whisper model

    def model(self, kind: Kind) -> str | None:
        return {"text": self.text_model, "vision": self.vision_model, "speech": self.speech_model}[kind]


def provider_config(settings: Settings, name: str) -> ProviderConfig | None:
    """The provider's configuration, or None when its key is not set (it is skipped)."""
    if name == "groq" and settings.groq_api_key is not None:
        return ProviderConfig(
            name="groq",
            base_url=settings.groq_base_url.rstrip("/"),
            api_key=settings.groq_api_key.get_secret_value(),
            text_model=settings.groq_text_model,
            vision_model=settings.groq_vision_model,
            speech_model=settings.groq_speech_model,
            json_mode="json_schema",
            max_images=3,
        )
    if name == "cloudflare" and settings.cloudflare_account_id and settings.cloudflare_ai_token is not None:
        account = f"{CLOUDFLARE_API}/{settings.cloudflare_account_id}/ai"
        return ProviderConfig(
            name="cloudflare",
            base_url=f"{account}/v1",
            api_key=settings.cloudflare_ai_token.get_secret_value(),
            text_model=settings.cloudflare_text_model,
            vision_model=settings.cloudflare_vision_model,
            speech_model=settings.cloudflare_speech_model,
            json_mode="none",  # not documented on its OpenAI endpoint: ask in the prompt
            max_images=1,
            speech_style="cloudflare",
            speech_url=f"{account}/run/{settings.cloudflare_speech_model}",
        )
    if name == "gemini" and settings.gemini_api_key is not None:
        return ProviderConfig(
            name="gemini",
            base_url=settings.gemini_base_url.rstrip("/"),
            api_key=settings.gemini_api_key.get_secret_value(),
            text_model=settings.gemini_model,
            vision_model=settings.gemini_model,
            speech_model=None,
            json_mode="json_schema",
            max_images=3,
        )
    return None


def chain_value(settings: Settings, kind: Kind) -> str:
    return {"text": settings.ai_text_chain, "vision": settings.ai_vision_chain, "speech": settings.ai_speech_chain}[
        kind
    ]


def chain_configs(settings: Settings, kind: Kind) -> list[ProviderConfig]:
    """The providers of a chain, in order, that have a key and a model for `kind`."""
    found = []
    for name in ai_chain(chain_value(settings, kind)):
        config = provider_config(settings, name)
        if config is not None and config.model(kind):
            found.append(config)
    return found


def configured(settings: Settings, names: list[str], kind: Kind) -> bool:
    return any((c := provider_config(settings, n)) is not None and c.model(kind) for n in names)
