// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import type { SessionProvider } from '@opentelemetry/browser-sdk/session';
import { browserSessionId } from './MonoscopeRUM';

// One session id for spans, logs, API baggage and the Monoscope replay: a replay is only
// reachable from a session when both carry the same id, and the Monoscope SDK owns its rotation.
export const sessionManager: SessionProvider = { getSessionId: browserSessionId };
