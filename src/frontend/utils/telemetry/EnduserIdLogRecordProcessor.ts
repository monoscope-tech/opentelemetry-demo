// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import { LogRecordProcessor, ReadWriteLogRecord } from "@opentelemetry/sdk-logs";
import { shopperAttributes } from "./Shopper";

export class EnduserIdLogRecordProcessor implements LogRecordProcessor {
    forceFlush(): Promise<void> {
        return Promise.resolve();
    }

    onEmit(logRecord: ReadWriteLogRecord): void {
        logRecord.setAttributes(shopperAttributes);
    }

    shutdown(): Promise<void> {
        return Promise.resolve();
    }
}
