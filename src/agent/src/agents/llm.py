#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import asyncio
import os
import threading
import time
from datetime import datetime, timezone

import httpx
from langchain_openai import ChatOpenAI
from src.agents.feature_flags import get_int_feature_flag
from src.agents.patch_vcr import VCR


# vcrpy patches global state, so overlapping cassette contexts leave stale patches behind
_async_vcr_lock = asyncio.Lock()
_sync_vcr_lock = threading.Lock()


class DailyLimitReached(Exception):
    pass


class DailyLimit:
    """Caps live model calls per UTC day, so nobody's traffic can run up a bill. 0 means no cap."""

    def __init__(self, limit):
        self.limit = limit
        self.day = None
        self.calls = 0
        self.lock = threading.Lock()

    def spend(self):
        with self.lock:
            today = datetime.now(timezone.utc).date()
            if today != self.day:
                self.day, self.calls = today, 0
            if self.limit and self.calls >= self.limit:
                raise DailyLimitReached(f"The daily limit of {self.limit} model calls is reached")
            self.calls += 1


_daily_limit = DailyLimit(int(os.getenv("LLM_DAILY_CALL_LIMIT", "0")))


class ChatLLM(ChatOpenAI):
    def __init__(self, **kwargs):
        model_name = os.getenv("LLM_MODEL", "default")
        use_vcr = os.getenv("USE_VCR", "True").lower() == "true"
        llm_tls_verify = os.getenv("LLM_TLS_VERIFY", "True").lower() == "true"
        cassette_name = ""
        if use_vcr:
            cassette_name = f"{model_name.replace('/', '_')}_cassette.yaml"
        if "http_async_client" not in kwargs:
            kwargs["http_async_client"] = httpx.AsyncClient(verify=llm_tls_verify)
        kwargs.setdefault("openai_api_base", os.getenv("LLM_BASE_URL"))
        kwargs.setdefault("model", model_name)

        # A newline kept from a secret file breaks the auth header, and the error quotes the key.
        api_key = os.getenv("API_KEY", "").strip()
        if not api_key:
            api_key = "sk-dummy"
        kwargs.setdefault("api_key", api_key)
        # The client's own retries would not be counted by the daily limit.
        kwargs.setdefault("max_retries", 0)

        if max_tokens := os.getenv("LLM_MAX_OUTPUT_TOKENS"):
            kwargs.setdefault("max_tokens", int(max_tokens))

        super().__init__(**kwargs)

        object.__setattr__(self, "_use_vcr", use_vcr)
        object.__setattr__(self, "_cassette_name", cassette_name)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        delay_ms = get_int_feature_flag("aiSlowResponse")
        if delay_ms:
            time.sleep(delay_ms / 1000)
        if getattr(self, "_use_vcr", False):
            with _sync_vcr_lock, VCR.use_cassette(self._cassette_name):
                return super()._generate(messages, stop, run_manager, **kwargs)
        _daily_limit.spend()
        return super()._generate(messages, stop, run_manager, **kwargs)

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        delay_ms = get_int_feature_flag("aiSlowResponse")
        if delay_ms:
            await asyncio.sleep(delay_ms / 1000)
        if getattr(self, "_use_vcr", False):
            async with _async_vcr_lock:
                with VCR.use_cassette(self._cassette_name):
                    return await super()._agenerate(messages, stop, run_manager, **kwargs)
        _daily_limit.spend()
        return await super()._agenerate(messages, stop, run_manager, **kwargs)
