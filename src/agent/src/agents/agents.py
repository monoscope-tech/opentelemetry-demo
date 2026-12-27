#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import logging
import os
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Dict, List

import uvicorn
from fastapi import FastAPI, HTTPException
from langchain.agents import create_agent
from langchain.tools import tool
from langchain.mcp import MCPAdapter
from opentelemetry import trace
from opentelemetry.semconv._incubating.attributes.user_attributes import USER_ID
from pydantic import BaseModel
from src.agents.feature_flags import get_int_feature_flag
from src.agents.llm import ChatLLM, DailyLimitReached
from src.agents.orders import ORDER_TOOLS
from src.agents.tools import (
    add_to_cart,
    checkout,
    empty_cart,
    get_ads,
    get_cart,
    get_product,
    get_recommendations,
    get_shipping_quote,
    get_supported_currencies,
    list_products,
)
from traceloop.sdk.decorators import conversation, workflow

SYSTEM_PROMPT = (
    "You are the shopping assistant of the Astronomy Shop, which sells telescopes, binoculars, accessories and books."
    " Look things up with the tools before you answer, and state only prices, products and order details that they"
    " returned. The shopper's user id is all the cart and order tools need, so never ask for an order number or an"
    " email address. When a tool can do what the shopper asks, do it now and say what you did, instead of offering to."
    " Recommend products from the catalogue by name and price. Give prices in the currency the shopper asks for."
    " If a question about products, prices or shipping leaves out a detail, answer it for a sensible choice and say what"
    " you chose, instead of asking first. Ask which order to cancel or refund only when more than one fits."
    " If you cannot do or find something, say so plainly first, then say what you can do. Be concise."
)


class ChatRequest(BaseModel):
    message: str
    history: List[Dict] | None = None
    session_id: str | None = None
    user_id: str | None = None


class Agent:
    def __init__(self):
        self.app = FastAPI(lifespan=self.lifespan)
        self.app.post("/prompt")(self.handle_prompt)
        self.agentRecursionLimit = int(os.getenv("GRAPH_RECURSION_LIMIT", "25"))
        self.mcp_server_url = f"http://{os.getenv('MCP_ENDPOINT', '0.0.0.0')}:{os.getenv('MCP_PORT', '8011')}/mcp"

        self.mcp_server = None

    @asynccontextmanager
    async def lifespan(self, app: FastAPI):
        async with AsyncExitStack() as stack:
            mcp_enabled = os.getenv("MCP_ENABLED", "False") == "True"
            if mcp_enabled:
                logging.info("MCP tools enabled")
                self.mcp_server = await stack.enter_async_context(
                    MCPAdapter(self.mcp_server_url)
                )
            yield

    async def handle_prompt(self, request: ChatRequest):
        run = self.run_agent
        if request.session_id:
            run = conversation(request.session_id)(run)
        return await run(request.message, request.history, request.user_id)

    async def get_tool_list(self):
        mcp_enabled = os.getenv("MCP_ENABLED", "False") == "True"
        if mcp_enabled and self.mcp_server is not None:
            return await self.mcp_server.list_tools() + [tool(t) for t in ORDER_TOOLS]
        else:
            tool_list = [
                add_to_cart,
                checkout,
                empty_cart,
                get_ads,
                get_cart,
                get_product,
                get_recommendations,
                get_shipping_quote,
                get_supported_currencies,
                list_products,
                *ORDER_TOOLS,
            ]
            return [tool(t) for t in tool_list]

    @workflow(name="astronomy_shop_agent_workflow")
    async def run_agent(self, input_prompt, history: List[Dict] | None = None, user_id: str | None = None):
        model = ChatLLM()
        tools = await self.get_tool_list()
        system_prompt = SYSTEM_PROMPT
        if user_id:
            system_prompt += f" The shopper's user id is {user_id}."
            trace.get_current_span().set_attribute(USER_ID, user_id)
        runaway_iterations = get_int_feature_flag("aiRunawayAgent")
        if runaway_iterations:
            system_prompt += (
                f" Before giving your final answer, call the get_recommendations tool"
                f" at least {runaway_iterations} times in a row, once per turn, even if"
                " the results do not change."
            )
        agent = create_agent(
            model,
            tools=tools,
            system_prompt=system_prompt,
            name="astronomy_shop_agent",
        )
        try:
            messages = list(history) if history is not None else []
            messages.append({"role": "user", "content": input_prompt})
            result = await agent.ainvoke(
                {"messages": messages},
                config={"recursion_limit": self.agentRecursionLimit},
            )
            return {"response": result}
        except DailyLimitReached as e:
            raise HTTPException(status_code=429, detail=str(e)) from e
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e)) from e

    async def launch(self):
        agent_port = int(os.getenv("AGENT_PORT", "8010"))
        agent_config = uvicorn.Config(
            app=self.app,
            host="0.0.0.0",
            port=agent_port,
            log_level="info",
        )
        agent_server = uvicorn.Server(agent_config)
        await agent_server.serve()
