from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Generation:
    prompt: str
    params: dict
    references: list[tuple[str, Path]]
    output: Path


class BaseGenerator(Protocol):
    def generate(self, job: Generation) -> None:
        """Write a single completed asset to job.output, or raise an error."""
        ...


class ProviderError(RuntimeError):
    """A diagnostic that is safe to display on the node."""
