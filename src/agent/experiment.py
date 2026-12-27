#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

"""Asks the running agent every question in a dataset, has the model judge each answer, and reports
the results as one experiment trace. See "Experiments" in README.md."""

import argparse
import asyncio
import json
import os
import time
import uuid

import httpx
from langchain_openai import ChatOpenAI
from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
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
    # The agent's spans join this trace, which is how the experiment gets its cost.
    headers = {}
    propagate.inject(headers)
    res = await client.post(url, json={"message": question, "session_id": run, "user_id": run}, headers=headers)
    res.raise_for_status()
    messages = res.json()["response"]["messages"]
    tools = [f"{m['name']} returned {m['content']}" for m in messages if m["type"] == "tool"]
    return messages[-1]["content"], tools


def checkin(slug, now):
    """The span a Monoscope cron monitor waits for, as OTLP JSON."""
    attributes = {"monitor.slug": slug, "monitor.status": "ok"}
    span = {
        "traceId": uuid.uuid4().hex,
        "spanId": uuid.uuid4().hex[:16],
        "name": "cron.checkin",
        "kind": 1,
        "startTimeUnixNano": str(now),
        "endTimeUnixNano": str(now),
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attributes.items()],
    }
    service = {"key": "service.name", "value": {"stringValue": slug}}
    return {"resourceSpans": [{"resource": {"attributes": [service]}, "scopeSpans": [{"spans": [span]}]}]}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", help="JSON with a name and cases: a file or an https address")
    parser.add_argument("name", help="name of this run")
    parser.add_argument("--agent", default=f"http://localhost:{os.getenv('AGENT_PORT', '8010')}/prompt")
    parser.add_argument("--checkin", metavar="SLUG", help="tell this cron monitor that the run finished")
    parser.add_argument("--dry-run", action="store_true", help="print the spans instead of sending them")
    args = parser.parse_args()

    if args.dataset.startswith("https://"):
        dataset = httpx.get(args.dataset, timeout=30).raise_for_status().json()
    else:
        with open(args.dataset, encoding="utf-8") as f:
            dataset = json.load(f)
    judge = ChatOpenAI(
        model=os.environ["LLM_MODEL"],
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ["API_KEY"].strip(),
    ).with_structured_output(Judgement)

    # Held back until every answer is in, so an agent that fails leaves no half-run behind.
    spans = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(spans))
    tracer = provider.get_tracer("experiment")
    passed, total = 0, len(dataset["cases"])
    with tracer.start_as_current_span("experiment") as run:
        async with httpx.AsyncClient(timeout=120) as client:
            for case in dataset["cases"]:
                with tracer.start_as_current_span("case", end_on_exit=False) as span:
                    answer, tools = await ask(client, args.agent, case["inputs"])
                answered = time.time_ns()
                verdict = await judge.ainvoke(
                    JUDGE.format(question=case["inputs"], tools=tools, answer=answer, expected=case["expected_output"])
                )
                passed += verdict.met
                print(f"{'pass' if verdict.met else 'FAIL'}  {case['name']}\n      {answer}\n      {verdict.reason}")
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
                span.end(answered)  # the agent's time, without the judge's
        run.set_attributes(
            {
                "gen_ai.operation.name": "experiment",
                "name": args.name,
                "dataset_name": dataset["name"],
                "n_cases": total,
                "assertion_pass_rate": passed / total,
            }
        )

    exporter = (
        ConsoleSpanExporter()
        if args.dry_run
        else OTLPSpanExporter(endpoint=f"{os.environ['TRACELOOP_BASE_URL']}/v1/traces")
    )
    result = exporter.export(spans.get_finished_spans())
    exporter.shutdown()
    if result is not SpanExportResult.SUCCESS:
        raise SystemExit("The results could not be sent.")
    print(f"{passed} of {total} passed")

    if args.checkin and not args.dry_run:
        # To the project that is watched for alerts, which is not the one that shows the runs.
        res = httpx.post(
            os.environ["CHECKIN_ENDPOINT"],
            headers={"x-api-key": os.environ["CHECKIN_API_KEY"].strip()},
            json=checkin(args.checkin, time.time_ns()),
            timeout=30,
        )
        res.raise_for_status()


if __name__ == "__main__":
    asyncio.run(main())
