#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

"""Asks the running agent every question in a dataset, has the model judge each answer, and reports
the results as one experiment trace. See "Experiments" in README.md."""

import argparse
import asyncio
import json
import os
import uuid

import httpx
from langchain_openai import ChatOpenAI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from pydantic import BaseModel

JUDGE = """A shopper wrote to a shop's assistant. Decide whether the assistant's answer meets the expectation.
Judge only what the answer says and what the tools it called returned. A question back to the shopper, or an
offer to do it later, does not meet an expectation to do or say something.

Shopper: {question}

Tools called: {tools}

Assistant: {answer}

Expectation: {expected}"""


class Judgement(BaseModel):
    reason: str
    met: bool


async def ask(client, url, question):
    run = str(uuid.uuid4())
    res = await client.post(url, json={"message": question, "session_id": run, "user_id": run})
    res.raise_for_status()
    messages = res.json()["response"]["messages"]
    tools = [f"{m['name']} returned {m['content']}" for m in messages if m["type"] == "tool"]
    return messages[-1]["content"], tools


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", help="JSON file with a name and cases")
    parser.add_argument("name", help="name of this run")
    parser.add_argument("--agent", default=f"http://localhost:{os.getenv('AGENT_PORT', '8010')}/prompt")
    parser.add_argument("--dry-run", action="store_true", help="print the spans instead of sending them")
    args = parser.parse_args()

    with open(args.dataset, encoding="utf-8") as f:
        dataset = json.load(f)
    judge = ChatOpenAI(
        model=os.environ["LLM_MODEL"],
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ["API_KEY"].strip(),
    ).with_structured_output(Judgement)

    # Every answer is in before anything is reported, so an agent that fails leaves no half-run behind.
    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for case in dataset["cases"]:
            answer, tools = await ask(client, args.agent, case["inputs"])
            verdict = await judge.ainvoke(
                JUDGE.format(question=case["inputs"], tools=tools, answer=answer, expected=case["expected_output"])
            )
            print(f"{'pass' if verdict.met else 'FAIL'}  {case['name']}\n      {answer}\n      {verdict.reason}")
            results.append((case, answer, verdict))

    exporter = (
        ConsoleSpanExporter()
        if args.dry_run
        else OTLPSpanExporter(endpoint=f"{os.environ['TRACELOOP_BASE_URL']}/v1/traces")
    )
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(exporter))
    tracer = provider.get_tracer("experiment")
    with tracer.start_as_current_span("experiment") as run:
        run.set_attributes(
            {
                "gen_ai.operation.name": "experiment",
                "name": args.name,
                "dataset_name": dataset["name"],
                "n_cases": len(results),
                "assertion_pass_rate": sum(v.met for _, _, v in results) / len(results),
            }
        )
        for case, answer, verdict in results:
            with tracer.start_as_current_span("case") as span:
                span.set_attributes(
                    {
                        "case_name": case["name"],
                        "inputs": case["inputs"],
                        "expected_output": case["expected_output"],
                        "output": answer,
                        "assertions": json.dumps(
                            {"meets expectation": {"value": verdict.met, "reason": verdict.reason}}
                        ),
                    }
                )
    provider.shutdown()
    print(f"{sum(v.met for _, _, v in results)} of {len(results)} passed")


if __name__ == "__main__":
    asyncio.run(main())
