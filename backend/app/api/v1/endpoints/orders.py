from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.api.dependencies import (
    ClientIp,
    CurrentUser,
    DbSession,
    Pagination,
    RequestId,
    has_permissions,
    require_permission,
)
from app.core.permissions import Permission
from app.core.rate_limit import rate_limit
from app.models.user import User
from app.schemas.common import PaginatedResponse, paginate
from app.schemas.order import (
    AssignSerialsRequest,
    CheckoutRequest,
    CollectCodRequest,
    DigitalGoodsItemRead,
    InvoiceRead,
    ManualRefundRequest,
    OrderCancelRequest,
    OrderDetailRead,
    OrderStatusUpdateRequest,
    OrderSummaryRead,
    PaymentRead,
)
from app.services import invoice_service, order_service

router = APIRouter()

IdempotencyHeader = Annotated[str | None, Header(alias="Idempotency-Key")]


# ---------------------------------------------------------------------------
# Customer Checkout, Orders, Invoices & Digital Goods
# ---------------------------------------------------------------------------


@router.post(
    "/orders/checkout",
    response_model=OrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[rate_limit("orders:checkout", limit=20, window_seconds=60)],
)
def checkout(
    body: CheckoutRequest,
    response: Response,
    db: DbSession,
    current_user: CurrentUser,
    ip_address: ClientIp,
    request_id: RequestId,
    idempotency_key: IdempotencyHeader = None,
):
    """Place an order from the authenticated user's cart (idempotent via Idempotency-Key)."""
    order, replayed = order_service.checkout(
        db,
        user_id=current_user.id,
        data=body,
        idempotency_key=idempotency_key,
        ip_address=ip_address,
        request_id=request_id,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return order


@router.get("/orders", response_model=PaginatedResponse[OrderSummaryRead])
def list_my_orders(
    db: DbSession,
    current_user: CurrentUser,
    pagination: Pagination,
    order_status: str | None = Query(default=None, alias="status"),
):
    items, total = order_service.list_orders(
        db,
        user_id=current_user.id,
        order_status=order_status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.get("/orders/{order_id}", response_model=OrderDetailRead)
def get_order(order_id: int, db: DbSession, current_user: CurrentUser):
    allow_any = has_permissions(current_user, Permission.ORDERS_READ)
    order = order_service.get_order_for_user(
        db, order_id, user_id=current_user.id, allow_any=allow_any
    )
    return order_service.serialize_order_detail(order)


@router.post("/orders/{order_id}/cancel", response_model=OrderDetailRead)
def cancel_my_order(
    order_id: int,
    body: OrderCancelRequest,
    db: DbSession,
    current_user: CurrentUser,
    ip_address: ClientIp,
    request_id: RequestId,
):
    is_admin = has_permissions(current_user, Permission.ORDERS_MANAGE)
    return order_service.cancel_order(
        db,
        order_id=order_id,
        data=body,
        actor_user_id=current_user.id,
        is_admin=is_admin,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.get("/orders/{order_id}/invoice", response_model=InvoiceRead)
def get_order_invoice_json(order_id: int, db: DbSession, current_user: CurrentUser):
    allow_any = has_permissions(current_user, Permission.ORDERS_READ)
    order = order_service.get_order_for_user(
        db, order_id, user_id=current_user.id, allow_any=allow_any
    )
    inv = invoice_service.get_or_generate_invoice(db, order.id)
    return InvoiceRead(
        invoice_number=inv.invoice_number,
        order_id=inv.order_id,
        order_number=order.order_number,
        issued_at=inv.issued_at,
        data=inv.snapshot_json,
    )


@router.get("/orders/{order_id}/invoice/pdf")
def get_order_invoice_pdf(order_id: int, db: DbSession, current_user: CurrentUser):
    allow_any = has_permissions(current_user, Permission.ORDERS_READ)
    order = order_service.get_order_for_user(
        db, order_id, user_id=current_user.id, allow_any=allow_any
    )
    inv = invoice_service.get_or_generate_invoice(db, order.id)
    pdf_bytes = invoice_service.render_invoice_pdf(inv)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{inv.invoice_number}.pdf"'
        },
    )


@router.get("/orders/{order_id}/digital-goods", response_model=list[DigitalGoodsItemRead])
def get_order_digital_goods(order_id: int, db: DbSession, current_user: CurrentUser):
    allow_any = has_permissions(current_user, Permission.ORDERS_READ)
    return order_service.get_digital_goods_for_order(
        db, order_id=order_id, user_id=current_user.id, allow_any=allow_any
    )


# ---------------------------------------------------------------------------
# Admin / Warehouse Order Management & COD Payments
# ---------------------------------------------------------------------------


@router.get(
    "/admin/orders",
    response_model=PaginatedResponse[OrderSummaryRead],
    dependencies=[Depends(require_permission(Permission.ORDERS_READ))],
)
def list_orders_admin(
    db: DbSession,
    pagination: Pagination,
    user_id: int | None = Query(default=None),
    order_status: str | None = Query(default=None, alias="status"),
    payment_status: str | None = Query(default=None),
):
    items, total = order_service.list_orders(
        db,
        user_id=user_id,
        order_status=order_status,
        payment_status=payment_status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.post(
    "/admin/orders/{order_id}/items/{item_id}/serials",
    response_model=OrderDetailRead,
)
def assign_order_item_serials(
    order_id: int,
    item_id: int,
    body: AssignSerialsRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.ORDERS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    """Assign serial numbers / IMEIs during packing before transitioning to `packed`."""
    return order_service.assign_serials_to_order_item(
        db,
        order_id=order_id,
        item_id=item_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post("/admin/orders/{order_id}/status", response_model=OrderDetailRead)
def update_order_status_admin(
    order_id: int,
    body: OrderStatusUpdateRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.ORDERS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return order_service.update_order_status(
        db,
        order_id=order_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post("/admin/payments/{payment_id}/collect-cod", response_model=PaymentRead)
def collect_cod_payment(
    payment_id: int,
    body: CollectCodRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.PAYMENTS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
    idempotency_key: IdempotencyHeader = None,
):
    """Mark Cash on Delivery payment as collected (idempotent)."""
    return order_service.collect_cod_payment(
        db,
        payment_id=payment_id,
        data=body,
        actor_user_id=caller.id,
        idempotency_key=idempotency_key,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post("/admin/payments/{payment_id}/refund", response_model=PaymentRead)
def record_manual_refund(
    payment_id: int,
    body: ManualRefundRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.PAYMENTS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
    idempotency_key: IdempotencyHeader = None,
):
    """Record a full or partial manual refund against a captured payment (idempotent)."""
    return order_service.record_manual_refund(
        db,
        payment_id=payment_id,
        data=body,
        actor_user_id=caller.id,
        idempotency_key=idempotency_key,
        ip_address=ip_address,
        request_id=request_id,
    )
