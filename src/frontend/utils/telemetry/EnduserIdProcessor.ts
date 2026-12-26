// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import { Span, SpanProcessor } from "@opentelemetry/sdk-trace";
import { shopperAttributes } from "./Shopper";

export class EnduserIdProcessor implements SpanProcessor {
    forceFlush(): Promise<void> {
        return Promise.resolve();
    }

    onStart(span: Span): void {
        span.setAttributes(shopperAttributes);
    }

    onEnd(): void {}

    shutdown(): Promise<void> {
        return Promise.resolve();
    }
}
