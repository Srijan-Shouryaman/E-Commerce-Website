from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import status

from app.core.errors import AppError


@dataclass(frozen=True)
class PaymentEligibilityContext:
    order_total_minor: int
    currency_code: str
    shipping_postal_code: str | None
    cod_zone_supported: bool
    customer_cod_blocked: bool
    open_unpaid_cod_orders: int
    cod_enabled: bool
    cod_min_order_minor: int
    cod_max_order_minor: int
    cod_max_open_unpaid_orders: int
    cod_fee_minor: int


@dataclass(frozen=True)
class PaymentActionResult:
    status: str
    provider_reference: str | None = None
    cod_fee_minor: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(Protocol):
    """Contract for payment gateways (COD now; Stripe/Razorpay/etc. later)."""

    name: str

    def validate_eligibility(self, ctx: PaymentEligibilityContext) -> int:
        """Validate whether this provider can be used. Returns any provider fee (minor units)."""
        ...

    def initiate(
        self,
        *,
        order_number: str,
        amount_minor: int,
        currency_code: str,
        metadata: dict[str, Any] | None = None,
    ) -> PaymentActionResult: ...

    def capture(
        self,
        *,
        provider_reference: str | None,
        amount_minor: int,
        currency_code: str,
        metadata: dict[str, Any] | None = None,
    ) -> PaymentActionResult: ...

    def refund(
        self,
        *,
        provider_reference: str | None,
        amount_minor: int,
        currency_code: str,
        reason: str | None = None,
    ) -> PaymentActionResult: ...

    def void(
        self,
        *,
        provider_reference: str | None,
        reason: str | None = None,
    ) -> PaymentActionResult: ...


_REGISTRY: dict[str, PaymentProvider] = {}


def register_payment_provider(provider: PaymentProvider) -> None:
    _REGISTRY[provider.name.lower()] = provider


def get_payment_provider(name: str) -> PaymentProvider:
    provider = _REGISTRY.get(name.lower())
    if provider is None:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="UNSUPPORTED_PAYMENT_PROVIDER",
            message=f"Payment provider '{name}' is not enabled",
        )
    return provider


def list_payment_providers() -> list[str]:
    return sorted(_REGISTRY.keys())
