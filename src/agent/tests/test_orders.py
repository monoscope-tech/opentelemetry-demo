# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import asyncio
import unittest

from src.agents.orders import cancel_order, get_orders, request_refund


class OrdersTest(unittest.TestCase):
    def test_changes_stay_with_their_shopper_and_follow_the_order_state(self):
        async def scenario():
            mine, theirs = await get_orders("a"), await get_orders("b")
            processing, delivered, shipped = [o["orderId"] for o in mine]
            self.assertFalse({o["orderId"] for o in mine} & {o["orderId"] for o in theirs})

            self.assertEqual((await cancel_order("a", processing))["status"], "cancelled")
            self.assertEqual((await request_refund("a", delivered, "broken"))["status"], "refunded")
            for refused in [
                await cancel_order("a", shipped),
                await cancel_order("a", processing),
                await request_refund("a", shipped, "late"),
                await request_refund("a", delivered, "again"),
                await cancel_order("b", shipped),
            ]:
                self.assertIsInstance(refused, str)

            self.assertEqual([o["status"] for o in await get_orders("a")], ["cancelled", "refunded", "shipped"])
            self.assertEqual(await get_orders("b"), theirs)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
