#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import functools
import json
import os

import httpx
from opentelemetry import metrics
from opentelemetry.semconv._incubating.attributes.gen_ai_attributes import (
    GEN_AI_TOOL_NAME,
)

BASE_URL = os.getenv("APPLICATION_ENDPOINT", "localhost:8080")
TIMEOUT = httpx.Timeout(10.0)

meter = metrics.get_meter(__name__)
tool_call_counter = meter.create_counter(
    "demo.tool.calls",
    unit="{call}",
    description="Number of Astronomy Shop tool calls made by the agent and MCP services",
)


def count_tool_call(func):
    """Records a demo.tool.calls counter each time the wrapped tool runs."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        tool_call_counter.add(1, {GEN_AI_TOOL_NAME: func.__name__})
        return await func(*args, **kwargs)

    return wrapper


def _amount(money):
    """Writes out an amount given in units and nanos, which models misread."""
    return f"{int(money.get('units') or 0) + (money.get('nanos') or 0) / 1e9:.2f} {money['currencyCode']}"


def _with_price(product):
    price = product.pop("priceUsd")
    return {**product, "price": _amount(price)}


@count_tool_call
async def get_ads(category: str):
    """Fetch promotional ads for Astronomy Shop homepage.
    Eg : category: `telescopes` or `travel`"""
    url = f"http://{BASE_URL}/api/data"
    params = {"contextKeys": category}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url, params=params)
            res.raise_for_status()
            return res.json()
    except Exception as e:
        return f"Error fetching ads: {e}"


@count_tool_call
async def add_to_cart(user_id: str, product_id: str, quantity: int = 1):
    """Add a product (product_id, from list_products) to the shopping cart for a user (user_id)."""
    url = f"http://{BASE_URL}/api/cart"
    data = {
        "item": {
            "productId": product_id,
            "quantity": quantity,
        },
        "userId": user_id,
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.post(url, json=data)
            res.raise_for_status()
            return res.json()
    except Exception as e:
        return f"Error while adding product to cart: {e}"


@count_tool_call
async def get_cart(user_id: str):
    """Retrieve the current contents of a user's cart."""
    url = f"http://{BASE_URL}/api/cart"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url, params={"sessionId": user_id})
            res.raise_for_status()
            return res.json()
    except Exception as e:
        return f"Error while fetching cart: {e}"


@count_tool_call
async def empty_cart(user_id: str):
    """Empty the shopping cart for a user."""
    url = f"http://{BASE_URL}/api/cart"
    payload = {"userId": user_id}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.request("DELETE", url, json=payload)
            res.raise_for_status()
            if res.status_code == 204 or not res.content:
                return {"status": "success", "message": f"Cart emptied for user {user_id}"}
            return res.json()
    except Exception as e:
        return f"Error while emptying cart: {e}"


@count_tool_call
async def list_products(currency_code: str = "USD"):
    """List all products available in the Astronomy Shop.
    `currency_code`: ISO 4217 code to give the prices in."""
    url = f"http://{BASE_URL}/api/products"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url, params={"currencyCode": currency_code})
            res.raise_for_status()
            return [_with_price(p) for p in res.json()]
    except Exception as e:
        return f"Error while fetching product list: {e}"


@count_tool_call
async def get_product(product_id: str, currency_code: str = "USD"):
    """Get detailed information about a product using its ID, which list_products gives.
    `currency_code`: ISO 4217 code to give the price in."""
    url = f"http://{BASE_URL}/api/products/{product_id}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url, params={"currencyCode": currency_code})
            res.raise_for_status()
            return _with_price(res.json())
    except Exception as e:
        return f"Error while fetching product {product_id}: {e}. list_products gives the ids."


@count_tool_call
async def checkout(checkout_person):
    """Checkout the user's cart and create an order.
    Takes request in the format {string userId, string userCurrency, Address address, string email, CreditCardInfo creditCard}
    Where Address is {string streetAddress, string city, string state, string country, string zipCode} and
    CreditCardInfo is {string creditCardNumber, int32 creditCardCvv, int32 creditCardExpirationYear, int32 creditCardExpirationMonth}
    """
    url = f"http://{BASE_URL}/api/checkout"
    try:
        if isinstance(checkout_person, str):
            checkout_person = json.loads(checkout_person)
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.post(url, json=checkout_person)
            if not res.is_success:
                body = res.text.strip() or "<empty body>"
                user_id = checkout_person.get("userId", "<unknown>")
                return (
                    f"Checkout failed with HTTP {res.status_code} for user "
                    f"{user_id}: {body}. "
                    "Note: the user's cart must contain at least one item before "
                    "calling checkout; call add_to_cart first."
                )
            return res.json()
    except Exception as e:
        return f"Error while performing checkout: {e}"


@count_tool_call
async def get_supported_currencies():
    """List supported currencies in Astronomy Shop."""
    url = f"http://{BASE_URL}/api/currency"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url)
            res.raise_for_status()
            return res.json()
    except Exception as e:
        return f"Error while fetching currency list: {e}"


@count_tool_call
async def get_recommendations(product_id: str):
    """Get product recommendations for a user."""
    url = f"http://{BASE_URL}/api/recommendations"
    params = {"productIds": product_id}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url, params=params)
            res.raise_for_status()
            return res.json()
    except Exception as e:
        return f"Error fetching recommendations: {e}"


@count_tool_call
async def get_shipping_quote(items, currency_code, address):
    """Get estimated shipping cost for a given address. The items need not be in the cart.
    `items`: list of {productId, quantity} (a single dict is also accepted); list_products gives the ids.
    `currency_code`: ISO 4217 code, e.g. "USD".
    `address`: {streetAddress, city, state, country, zipCode}. Leave empty what is not known; a city is enough.
    """
    url = f"http://{BASE_URL}/api/shipping"

    # The shop fails on a field that is missing or a number.
    if not isinstance(address, dict):
        address = {"city": address}
    address = {
        field: str(address.get(field) or "")
        for field in ("streetAddress", "city", "state", "country", "zipCode")
    }
    if isinstance(items, dict):
        items = [items]
    if not items:
        return "Error fetching shipping quote: name at least one product, from list_products"

    normalised_items = []
    for it in items:
        if not isinstance(it, dict):
            return f"Error fetching shipping quote: invalid item {it!r}"
        product_id = it.get("productId") or it.get("product_id")
        quantity = int(it.get("quantity") or 1)
        if not product_id:
            return "Error fetching shipping quote: each item must include productId"
        normalised_items.append({"productId": product_id, "quantity": quantity})

    params = {
        "itemList": json.dumps(normalised_items),
        "currencyCode": currency_code,
        "address": json.dumps(address),
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.get(url, params=params)
            if not res.is_success:
                body = res.text.strip() or "<empty body>"
                return f"Shipping quote failed with HTTP {res.status_code}: {body}. "
            return {"cost": _amount(res.json())}
    except Exception as e:
        return f"Error fetching shipping quote: {e}"
