"""Standalone packaged runtime launcher and business archetype pack for OpenOntology Builder."""

from .server import build_standalone_builder_console, main

__all__ = [
    "build_standalone_builder_console",
    "main",
]
