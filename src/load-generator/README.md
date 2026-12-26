# Load Generator

The load generator creates simulated traffic to the demo.

## Accessing the Load Generator

You can access the web interface to Locust at `http://localhost:8080/loadgen/`.

## Modifying the Load Generator

Please see the [Locust
documentation](https://docs.locust.io/en/stable/writing-a-locustfile.html) to
learn more about modifying the locustfile.

## Configuration

The web UI binds to `0.0.0.0` by default. When `IPV6_ENABLED=true` in the
root `.env` file, Locust binds to `::` instead, which accepts both IPv6 and
IPv4-mapped connections on Linux. `LOCUST_WEB_HOST` in `.env` is the
hostname the frontend-proxy (Envoy) uses to reach Locust; it is unrelated to
Locust's bind address inside the container.

* `LOCUST_BROWSER_TRAFFIC_ENABLED`: when `true`, spawns `WebsiteBrowserUser`
  virtual users that drive a real headless Chromium session against the
  frontend. Each one keeps its browser process alive for its whole lifetime,
  so raising the ratio of these users increases memory usage.
* `AGENT_CHATS_PER_DAY`: when above `0`, one `ShopAssistantUser` plays the
  multi-turn chats in `conversations.json` against the agent at this pace, in
  place of the single prompts. They need a live model, so leave it at `0` with
  recorded replies.
* `LOCUST_HTTP_USER_WEIGHT`: relative [Locust
  weight](https://docs.locust.io/en/stable/writing-a-locustfile.html#weight-of-tasks)
  of `WebsiteUser` (plain HTTP). This fork always runs exactly one
  `WebsiteBrowserUser`, taken out of `LOCUST_USERS` before the weights apply,
  so `LOCUST_BROWSER_USER_WEIGHT` has no effect here.
