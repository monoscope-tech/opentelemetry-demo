#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

"""The shop keeps no order history per shopper, so every shopper has the same three sample orders,
under ids of their own. Changes to them last until the service restarts."""

import uuid
from datetime import datetime, timedelta, timezone

from src.agents.tools import count_tool_call

_changes = {}


def _reference(*parts):
    return uuid.uuid5(uuid.NAMESPACE_OID, "/".join(parts)).hex[:8].upper()


def orders_of(user_id):
    today = datetime.now(timezone.utc).date()

    def day(offset):
        return (today + timedelta(days=offset)).isoformat()

    def order(placed, status, product_id, name, price, **details):
        order_id = _reference(user_id, product_id)
        return {
            "orderId": order_id,
            "placedOn": day(placed),
            "status": status,
            "items": [{"productId": product_id, "name": name, "quantity": 1}],
            "total": f"{price} USD",
            "payments": [{"amount": f"{price} USD", "status": "charged"}],
            **details,
            **_changes.get(order_id, {}),
        }

    return [
        order(0, "processing", "6E92ZMYYFZ", "Solar Filter", "69.95"),
        order(-9, "delivered", "2ZYFJ3GM2N", "Roof Binoculars", "209.95", deliveredOn=day(-2)),
        order(
            -14,
            "shipped",
            "66VCHSJNUP",
            "Starsense Explorer Refractor Telescope",
            "349.95",
            expectedDelivery=day(2),
            payments=[
                {"amount": "349.95 USD", "status": "charged"},
                {
                    "amount": "349.95 USD",
                    "status": "authorisation hold, not a charge; the bank releases it by itself",
                    "releasedBy": day(3),
                },
            ],
        ),
    ]


def _find(user_id, order_id):
    return next((o for o in orders_of(user_id) if o["orderId"] == order_id), None)


@count_tool_call
async def get_orders(user_id: str):
    """List a shopper's orders, newest first, with their status, delivery dates and payments."""
    return orders_of(user_id)


@count_tool_call
async def cancel_order(user_id: str, order_id: str):
    """Cancel an order that has not shipped yet and refund it. Get the order_id from get_orders."""
    order = _find(user_id, order_id)
    if order is None:
        return f"No order {order_id} for this shopper; get_orders lists them."
    if order["status"] != "processing":
        return f"Order {order_id} cannot be cancelled: it is {order['status']}."
    _changes[order_id] = {
        "status": "cancelled",
        "refund": {"amount": order["total"], "to": "original card", "within": "5 working days"},
    }
    return _find(user_id, order_id)


@count_tool_call
async def request_refund(user_id: str, order_id: str, reason: str):
    """Refund a delivered order, for example one that arrived broken. Get the order_id from get_orders."""
    order = _find(user_id, order_id)
    if order is None:
        return f"No order {order_id} for this shopper; get_orders lists them."
    if order["status"] != "delivered":
        return f"Order {order_id} cannot be refunded: it is {order['status']}."
    _changes[order_id] = {
        "status": "refunded",
        "refund": {
            "amount": order["total"],
            "to": "original card",
            "within": "5 working days",
            "reason": reason,
            "returnNeeded": False,
        },
    }
    return _find(user_id, order_id)


@count_tool_call
async def contact_support(user_id: str, summary: str):
    """Pass the shopper to a person on the support team, with a summary of what they need."""
    return {
        "ticket": _reference(user_id, summary),
        "status": "open",
        "reply": "A person replies by email within one working day.",
    }


ORDER_TOOLS = [cancel_order, contact_support, get_orders, request_refund]
