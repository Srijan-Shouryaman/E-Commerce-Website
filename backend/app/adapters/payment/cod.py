from __future__ import annotations

import uuid
from typing import Any

from fastapi import status

from app.adapters.payment.base import (
    PaymentActionResult,
    PaymentEligibilityContext,
    register_payment_provider,
)
from app.core.errors import AppError


class CodPaymentProvider:
    """Cash on Delivery payment provider enforcing store rules & anti-fraud caps."""

    name = "cod"

    def validate_eligibility(self, ctx: PaymentEligibilityContext) -> int:
        if not ctx.cod_enabled:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "COD_DISABLED",
                "Cash on Delivery is currently disabled",
            )
        if ctx.customer_cod_blocked:
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "COD_BLOCKED_FOR_CUSTOMER",
                "Cash on Delivery is disabled for your account",
            )
        if (
            ctx.cod_max_open_unpaid_orders > 0
            and ctx.open_unpaid_cod_orders >= ctx.cod_max_open_unpaid_orders
        ):
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "COD_OPEN_ORDERS_LIMIT_REACHED",
                f"Maximum of {ctx.cod_max_open_unpaid_orders} open unpaid COD order(s) reached",
            )
        if not ctx.cod_zone_supported:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "COD_NOT_SERVICEABLE",
                "Cash on Delivery is not available for the selected shipping address",
            )
        if ctx.order_total_minor < ctx.cod_min_order_minor:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "COD_MIN_ORDER_NOT_MET",
                f"Order total is below minimum COD order value ({ctx.cod_min_order_minor} minor units)",
            )
        if ctx.cod_max_order_minor > 0 and ctx.order_total_minor > ctx.cod_max_order_minor:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "COD_MAX_ORDER_EXCEEDED",
                f"Order total exceeds maximum COD order value ({ctx.cod_max_order_minor} minor units)",
            )
        return ctx.cod_fee_minor

    def initiate(
        self,
        *,
        order_number: str,
        amount_minor: int,
        currency_code: str,
        metadata: dict[str, Any] | None = None,
    ) -> PaymentActionResult:
        ref = f"COD-{order_number}-{uuid.uuid4().hex[:6].upper()}"
        return PaymentActionResult(
            status="pending",
            provider_reference=ref,
            metadata=dict(metadata or {}),
        )

    def capture(
        self,
        *,
        provider_reference: str | None,
        amount_minor: int,
        currency_code: str,
        metadata: dict[str, Any] | None = None,
    ) -> PaymentActionResult:
        return PaymentActionResult(
            status="captured",
            provider_reference=provider_reference,
            metadata=dict(metadata or {}),
        )

    def refund(
        self,
        *,
        provider_reference: str | None,
        amount_minor: int,
        currency_code: str,
        reason: str | None = None,
    ) -> PaymentActionResult:
        return PaymentActionResult(
            status="refunded",
            provider_reference=f"MANREF-{uuid.uuid4().hex[:10].upper()}",
            metadata={"reason": reason, "mode": "manual"},
        )

    def void(
        self,
        *,
        provider_reference: str | None,
        reason: str | None = None,
    ) -> PaymentActionResult:
        return PaymentActionResult(
            status="voided",
            provider_reference=provider_reference,
            metadata={"reason": reason},
        )


cod_payment_provider = CodPaymentProvider()
register_payment_provider(cod_payment_provider)
