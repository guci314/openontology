"""External FDE adapters (Inbound Actor -> Agent & Outbound Action -> ERP)."""

from .openai_actor_adapter import OpenAIActorAdapter, register_openai_actor_adapter

__all__ = [
    "OpenAIActorAdapter",
    "register_openai_actor_adapter",
]
