from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import status

from app.core.errors import AppError


@dataclass(frozen=True)
class ShippingRateQuote:
    rate_id: int
    carrier_code: str
    name: str
    price_minor: int
    min_days: int
    max_days: int
    cod_supported: bool


@dataclass(frozen=True)
class ShipmentDispatchResult:
    carrier_code: str
    tracking_number: str
    metadata: dict[str, Any] = field(default_factory=dict)


class ShippingProvider(Protocol):
    """Contract for shipping carriers (internal zone/rate carrier now; Shiprocket/Delhivery/etc. later)."""

    code: str

    def create_shipment(
        self,
        *,
        order_number: str,
        destination: dict[str, Any],
        weight_grams: int,
        cod_amount_minor: int = 0,
    ) -> ShipmentDispatchResult: ...


class StandardCarrierProvider:
    """Default local carrier adapter generating deterministic-format tracking IDs."""

    def __init__(self, code: str = "standard") -> None:
        self.code = code

    def create_shipment(
        self,
        *,
        order_number: str,
        destination: dict[str, Any],
        weight_grams: int,
        cod_amount_minor: int = 0,
    ) -> ShipmentDispatchResult:
        tracking = f"TRK-{self.code.upper()}-{uuid.uuid4().hex[:10].upper()}"
        return ShipmentDispatchResult(
            carrier_code=self.code,
            tracking_number=tracking,
            metadata={"weight_grams": weight_grams, "cod_amount_minor": cod_amount_minor},
        )


_SHIPPING_REGISTRY: dict[str, ShippingProvider] = {
    "standard": StandardCarrierProvider("standard"),
    "express": StandardCarrierProvider("express"),
}


def register_shipping_provider(provider: ShippingProvider) -> None:
    _SHIPPING_REGISTRY[provider.code.lower()] = provider


def get_shipping_provider(code: str) -> ShippingProvider:
    provider = _SHIPPING_REGISTRY.get(code.lower())
    if provider is None:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="UNSUPPORTED_CARRIER",
            message=f"Shipping carrier '{code}' is not configured",
        )
    return provider
