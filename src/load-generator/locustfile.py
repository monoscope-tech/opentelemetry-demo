#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import json
import os
import random
import uuid
import logging
import math

import gevent
from locust import HttpUser, task, between
from locust_plugins.users.playwright import PlaywrightUser, pw, PageWithRetry, event

from opentelemetry import context, baggage, trace
from opentelemetry.context import Context
from opentelemetry.metrics import set_meter_provider
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.jinja2 import Jinja2Instrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.system_metrics import SystemMetricsInstrumentor
from opentelemetry.instrumentation.urllib3 import URLLib3Instrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource

from openfeature import api
from openfeature.contrib.provider.ofrep import OFREPProvider
from openfeature.contrib.hook.opentelemetry import TracingHook

from playwright.async_api import Route, Request, TimeoutError as PlaywrightTimeoutError

metric_exporter = OTLPMetricExporter()
meter_provider = MeterProvider(
    [PeriodicExportingMetricReader(metric_exporter)]
)
set_meter_provider(meter_provider)

# Configure tracer provider first (needed for trace context in logs)
tracer_provider = TracerProvider(meter_provider=meter_provider)
trace.set_tracer_provider(tracer_provider)
tracer_provider.add_span_processor(
    BatchSpanProcessor(
        OTLPSpanExporter(),
        meter_provider=meter_provider,
    )
)

# Configure logger provider with the same resource
logger_provider = LoggerProvider(meter_provider=meter_provider)
set_logger_provider(logger_provider)

# Set up log exporter and processor
log_exporter = OTLPLogExporter()
logger_provider.add_log_record_processor(
    BatchLogRecordProcessor(
        log_exporter,
        meter_provider=meter_provider,
    )
)

# Configure root logger
logging.getLogger().setLevel(logging.INFO)

LoggingInstrumentor().instrument(set_logging_format=True, log_handler_level=logging.INFO)

# Instrumenting manually to avoid error with locust gevent monkey
Jinja2Instrumentor().instrument()
RequestsInstrumentor().instrument()
SystemMetricsInstrumentor().instrument()
URLLib3Instrumentor().instrument()

logging.info("Instrumentation complete - logs will now include trace context")

# Initialize Flagd provider
base_url = os.environ["OFREP_ENDPOINT"]
api.set_provider(OFREPProvider(base_url=base_url))
api.add_hooks([TracingHook()])

def get_flagd_value(FlagName):
    # Initialize OpenFeature
    client = api.get_client()
    return client.get_integer_value(FlagName, 0)

categories = [
    "binoculars",
    "telescopes",
    "accessories",
    "assembly",
    "travel",
    "books",
    None,
]

products = [
    "0PUK6V6EV0",
    "1YMWWN1N4O",
    "2ZYFJ3GM2N",
    "66VCHSJNUP",
    "6E92ZMYYFZ",
    "9SIQT8TOJO",
    "L9ECAV7KIM",
    "LS4PSXUNUM",
    "OLJCESPC7Z",
    "HQTGWGPNH4",
]

people_file = open('people.json')
people = json.load(people_file)

# Prompts the AstronomyShopAgent's bundled VCR fixtures
# (src/agent/fixtures/vcr_cassettes) have canned responses for, so
# USE_VCR=True replays cleanly without a real LLM.
agent_prompts = [
    "Show all available products in the store.",
    "What currencies are supported by the Astronomy Shop?",
    "What current promotions are available on binoculars?",
]
agent_endpoint = os.environ.get("AGENT_ENDPOINT", "agent")
agent_port = os.environ.get("AGENT_PORT", "8010")

# Whole conversations need a live model: the recorded replies only cover agent_prompts. Setting
# this replaces those single prompts, so the model is only ever called at this pace.
agent_chats_per_day = int(os.environ.get("AGENT_CHATS_PER_DAY", "0"))

class WebsiteUser(HttpUser):
    weight = int(os.environ.get("LOCUST_HTTP_USER_WEIGHT", "9"))
    wait_time = between(1, 10)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tracer = trace.get_tracer(__name__)

    @task(1)
    def index(self):
        with self.tracer.start_as_current_span("user_index", context=context.get_current()):
            logging.info("User accessing index page")
            self.client.get("/")

    @task(10)
    def browse_product(self):
        product = random.choice(products)
        with self.tracer.start_as_current_span("user_browse_product", context=context.get_current(), attributes={"demo.product.id": product}):
            logging.info(f"User browsing product: {product}")
            self.client.get("/api/products/" + product)

    @task(3)
    def get_recommendations(self):
        product = random.choice(products)
        with self.tracer.start_as_current_span("user_get_recommendations", context=context.get_current(), attributes={"demo.product.id": product}):
            logging.info(f"User getting recommendations for product: {product}")
            params = {
                "productIds": [product],
            }
            self.client.get("/api/recommendations", params=params)

    @task(3)
    def get_ads(self):
        category = random.choice(categories)
        with self.tracer.start_as_current_span("user_get_ads", context=context.get_current(), attributes={"demo.ad.category": str(category)}):
            logging.info(f"User getting ads for category: {category}")
            params = {
                "contextKeys": [category],
            }
            self.client.get("/api/data/", params=params)

    @task(3)
    def view_cart(self):
        with self.tracer.start_as_current_span("user_view_cart", context=context.get_current()):
            logging.info("User viewing cart")
            self.client.get("/api/cart")

    @task(2)
    def add_to_cart(self, user=""):
        if user == "":
            user = str(uuid.uuid1())
        product = random.choice(products)
        quantity = random.choice([1, 2, 3, 4, 5, 10])
        with self.tracer.start_as_current_span("user_add_to_cart", context=context.get_current(), attributes={"user.id": user, "demo.product.id": product, "demo.product.quantity": quantity}):
            logging.info(f"User {user} adding {quantity} of product {product} to cart")
            self.client.get("/api/products/" + product)
            cart_item = {
                "item": {
                    "productId": product,
                    "quantity": quantity,
                },
                "userId": user,
            }
            self.client.post("/api/cart", json=cart_item)

    @task(1)
    def checkout(self):
        user = str(uuid.uuid1())
        with self.tracer.start_as_current_span("user_checkout_single", context=context.get_current(), attributes={"user.id": user}):
            self.add_to_cart(user=user)
            checkout_person = random.choice(people)
            checkout_person["userId"] = user
            self.client.post("/api/checkout", json=checkout_person)
            logging.info(f"Checkout completed for user {user}")

    @task(1)
    def checkout_multi(self):
        user = str(uuid.uuid1())
        item_count = random.choice([2, 3, 4])
        with self.tracer.start_as_current_span("user_checkout_multi", context=context.get_current(),
                                            attributes={"user.id": user, "demo.cart.items.count": item_count}):
            for i in range(item_count):
                self.add_to_cart(user=user)
            checkout_person = random.choice(people)
            checkout_person["userId"] = user
            self.client.post("/api/checkout", json=checkout_person)
            logging.info(f"Multi-item checkout completed for user {user}")

    @task(5)
    def flood_home(self):
        flood_count = get_flagd_value("loadGeneratorFloodHomepage")
        if flood_count > 0:
            with self.tracer.start_as_current_span("user_flood_home",  context=context.get_current(), attributes={"demo.request.flood.count": flood_count}):
                logging.info(f"User flooding homepage {flood_count} times")
                for _ in range(0, flood_count):
                    self.client.get("/")

    @task(3)
    def ask_agent(self):
        prompt = random.choice(agent_prompts)
        with self.tracer.start_as_current_span("user_ask_agent", context=context.get_current()):
            logging.info(f"User asking agent: {prompt}")
            self.client.post(
                f"http://{agent_endpoint}:{agent_port}/prompt",
                json={"message": prompt},
            )

    def on_start(self):
        session_id = str(uuid.uuid4())
        logging.info(f"Starting user session: {session_id}")
        # Attach the baggage-bearing context OUTSIDE of any span's `with` block.
        # If this were attached *inside* start_as_current_span(...)'s `with` block,
        # that block's own exit would detach past this manual attach and silently
        # discard the baggage for the rest of the user's session.
        ctx = baggage.set_baggage("session.id", session_id)
        ctx = baggage.set_baggage("synthetic_request", "true", context=ctx)
        context.attach(ctx)
        with self.tracer.start_as_current_span("user_session_start", context=context.get_current()):
            self.index()


browser_traffic_enabled = os.environ.get("LOCUST_BROWSER_TRAFFIC_ENABLED", "").lower() in ("true", "yes", "on")

if agent_chats_per_day:
    WebsiteUser.tasks = [t for t in WebsiteUser.tasks if t is not WebsiteUser.ask_agent]

    with open('conversations.json') as conversations_file:
        conversations = json.load(conversations_file)

    class ShopAssistantUser(HttpUser):
        fixed_count = 1
        wait_time = between(0.5 * 86400 / agent_chats_per_day, 1.5 * 86400 / agent_chats_per_day)

        @task
        def chat(self):
            user = str(uuid.uuid4())
            session_id = str(uuid.uuid4())
            history = []
            ctx = baggage.set_baggage("session.id", session_id, context=Context())
            ctx = baggage.set_baggage("synthetic_request", "true", context=ctx)
            context.attach(ctx)
            for message in random.choice(conversations):
                with trace.get_tracer(__name__).start_as_current_span("user_ask_agent", attributes={"user.id": user}):
                    response = self.client.post(
                        f"http://{agent_endpoint}:{agent_port}/prompt",
                        json={"message": message, "history": history, "session_id": session_id, "user_id": user},
                        timeout=120,
                    )
                    if not response.ok:
                        logging.error(f"Shop assistant failed with HTTP {response.status_code}")
                        return
                    reply = response.json()["response"]["messages"][-1]["content"]
                history += [{"role": "user", "content": message}, {"role": "assistant", "content": reply}]
                gevent.sleep(random.uniform(5, 20))


VIEWPORT = {"width": 1280, "height": 800}


# Session replay records what the DOM and the pointer actually did, so a script that only calls
# page.click() produces a recording of jump cuts. Shopper moves the pointer along a path, pauses
# the way a reader does, and scrolls before deciding.
class Shopper:
    def __init__(self, page):
        self.page = page
        self.x = VIEWPORT["width"] / 2
        self.y = VIEWPORT["height"] / 2

    async def pause(self, low, high):
        await self.page.wait_for_timeout(random.uniform(low, high))

    async def move_to(self, x, y, steps=18):
        start_x, start_y = self.x, self.y
        for i in range(1, steps + 1):
            t = i / steps
            eased = 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2
            drift = math.sin(eased * math.pi) * 14 * (random.random() - 0.5)
            await self.page.mouse.move(start_x + (x - start_x) * eased + drift, start_y + (y - start_y) * eased + drift)
            await self.pause(8, 20)
        self.x, self.y = x, y

    async def move_to_element(self, locator, steps=18):
        await locator.scroll_into_view_if_needed(timeout=15000)
        box = await locator.bounding_box()
        if box:
            await self.move_to(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps)

    async def click(self, selector, timeout=25000):
        locator = self.page.locator(selector).first
        await locator.wait_for(timeout=timeout)
        await self.move_to_element(locator)
        await self.pause(200, 700)
        await locator.click()

    async def read(self, bursts):
        for _ in range(bursts):
            await self.page.mouse.wheel(0, random.uniform(220, 600))
            await self.pause(1200, 3200)
            await self.move_to(
                random.uniform(120, VIEWPORT["width"] - 120),
                random.uniform(160, VIEWPORT["height"] - 160),
                steps=8,
            )

    async def open_home(self):
        # The homepage is not interactive until it hydrates, and a loaded product image is the
        # best sign of that. A cached image fires no response, so this only waits, never fails.
        try:
            async with self.page.expect_response(lambda r: "/images/products/" in r.url, timeout=20000):
                await self.page.goto("/", wait_until="domcontentloaded")
        except PlaywrightTimeoutError:
            pass

    async def choose_product(self, hovers):
        for product in random.sample(products, hovers):
            tile = self.page.locator(f'a[href="/product/{product}"]').first
            if await tile.count():
                await self.move_to_element(tile, steps=12)
                await self.pause(900, 2500)
        await self.click(f'a[href="/product/{random.choice(products)}"]')

    async def add_to_cart(self):
        await self.open_home()
        await self.read(2)
        await self.choose_product(3)
        await self.page.locator('[data-cy="product-add-to-cart"]').wait_for(timeout=25000)
        await self.read(2)
        await self.click('[data-cy="product-add-to-cart"]')
        await self.pause(1500, 3000)


if browser_traffic_enabled:
    class WebsiteBrowserUser(PlaywrightUser):
        # Exactly one: by weight, 5 users at 9:1 can round to no browser at all.
        fixed_count = 1
        headless = True  # to use a headless browser, without a GUI

        async def journey(self, page, name, steps):
            tracer = trace.get_tracer(__name__)
            with tracer.start_as_current_span(f"browser_{name}", context=Context()):
                try:
                    await page.set_viewport_size(VIEWPORT)
                    await page.route('**/*', add_baggage_header)
                    await steps(Shopper(page))
                    logging.info(f"Browser journey completed: {name}")
                except Exception as e:
                    logging.error(f"Error in browser journey {name}: {str(e)}")
                finally:
                    # The replay recorder uploads in batches; closing at once loses the last seconds.
                    await page.wait_for_timeout(3000)

        @task(2)
        @pw
        async def change_currency(self, page: PageWithRetry):
            async def steps(shopper):
                await page.goto("/cart", wait_until="domcontentloaded")
                await shopper.read(1)
                await page.select_option('[name="currency_code"]', 'CHF')

            await self.journey(page, "change_currency", steps)

        @task(2)
        @pw
        async def add_product_to_cart(self, page: PageWithRetry):
            await self.journey(page, "add_to_cart", lambda shopper: shopper.add_to_cart())

        @task(6)
        @pw
        async def checkout(self, page: PageWithRetry):
            async def steps(shopper):
                await shopper.add_to_cart()
                if random.random() < 0.5:
                    await shopper.add_to_cart()
                await shopper.read(2)
                # Some carts are abandoned, so the funnel has something to show.
                if random.random() < 0.35:
                    return
                await shopper.click('[data-cy="checkout-place-order"]')
                await page.wait_for_timeout(3000)
                await shopper.read(1)

            await self.journey(page, "checkout", steps)

async def add_baggage_header(route: Route, request: Request):
    existing_baggage = request.headers.get('baggage', '')
    headers = {
        **request.headers,
        'baggage': ', '.join(filter(None, (existing_baggage, 'synthetic_request=true')))
    }
    await route.continue_(headers=headers)
