# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import asyncio
import json
import unittest
from unittest.mock import patch

import httpx
from src.agents import tools


class ShippingQuoteTest(unittest.TestCase):
    def test_gaps_and_numbers_in_the_address_are_sent_as_text(self):
        sent = []

        def shop(request):
            sent.append(request.url.params)
            return httpx.Response(200, json={"currencyCode": "EUR", "units": 7, "nanos": 950000000})

        client = httpx.AsyncClient
        with patch.object(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(shop), **kw)):
            for address in [{"city": "Berlin", "zipCode": 10115, "state": None}, "Berlin"]:
                quote = asyncio.run(tools.get_shipping_quote({"productId": "A", "quantity": "1"}, "EUR", address))
                self.assertEqual(quote, {"cost": "7.95 EUR"})

        text = {"streetAddress": "", "city": "Berlin", "state": "", "country": "", "zipCode": ""}
        self.assertEqual([json.loads(p["address"]) for p in sent], [{**text, "zipCode": "10115"}, text])
        self.assertIn("at least one product", asyncio.run(tools.get_shipping_quote([], "EUR", text)))
        self.assertEqual(json.loads(sent[0]["itemList"]), [{"productId": "A", "quantity": 1}])


if __name__ == "__main__":
    unittest.main()
