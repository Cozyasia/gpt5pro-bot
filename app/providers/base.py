from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


@dataclass(frozen=True)
class ProviderRequest:
    kind: str
    payload: dict[str, Any]
    on_provider_update: Callable[[dict[str, str]], None] | None = field(
        default=None, compare=False, repr=False
    )


@dataclass(frozen=True)
class ProviderCapabilities:
    operations: frozenset[str]
    provider_name: str

    def supports(self, operation: str) -> bool:
        return operation in self.operations


@dataclass(frozen=True)
class CostEstimate:
    credits: int
    provider_name: str


@dataclass(frozen=True)
class ProviderResult:
    output: Any
    metadata: dict[str, Any] = field(default_factory=dict)


class ProviderAdapter(Protocol):
    def capabilities(self) -> ProviderCapabilities: ...

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate: ...

    def create(self, request: ProviderRequest) -> ProviderResult: ...
