"""Adaptive multi-agent math tutor powered by CrewAI + Ollama."""

__version__ = "0.1.0"

# Load settings before any module imports crewai, which reads them from the environment.
from math_tutor import config as config  # noqa: E402
