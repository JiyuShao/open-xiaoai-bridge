"""Playback interruption capability gating.

Custom wake words may only be accepted while TTS is playing when the input
path provides an echo reference (AEC).  A plain microphone stream is unsafe:
the speaker can retrigger its own wake word.
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BargeInCapability:
    enabled: bool
    echo_reference: bool
    reason: str

    @property
    def allowed(self) -> bool:
        return self.enabled and self.echo_reference


def resolve_barge_in_capability(config: dict[str, Any]) -> BargeInCapability:
    section = config.get("wakeup", {}).get("barge_in", {})
    if not isinstance(section, dict):
        return BargeInCapability(False, False, "invalid_configuration")

    enabled = section.get("enabled", False) is True
    echo_reference = section.get("echo_reference", False) is True
    if not enabled:
        return BargeInCapability(False, echo_reference, "disabled_by_config")
    if not echo_reference:
        return BargeInCapability(True, False, "echo_reference_unavailable")
    return BargeInCapability(True, True, "echo_reference_available")
