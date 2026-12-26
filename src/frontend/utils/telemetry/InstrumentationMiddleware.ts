// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import { NextApiHandler } from 'next';
import { withMonoscopePagesRouter } from '@monoscopetech/next';
import {context, Exception, Span, SpanStatusCode, trace} from '@opentelemetry/api';
import {
  ATTR_HTTP_REQUEST_METHOD,
  ATTR_HTTP_RESPONSE_STATUS_CODE,
  ATTR_URL_PATH,
  SemanticAttributes,
} from '@opentelemetry/semantic-conventions';
import logger from './logger';

const withRequestLog = (handler: NextApiHandler): NextApiHandler => {
  return async (request, response) => {
    const span = trace.getSpan(context.active()) as Span;
    const urlPath = request.url?.split('?', 1)[0];

    let httpStatus = 200;
    try {
      await runWithSpan(span, async () => handler(request, response));
      httpStatus = response.statusCode;
      logger.info(
        {
          [ATTR_HTTP_REQUEST_METHOD]: request.method,
          [ATTR_URL_PATH]: urlPath,
          [ATTR_HTTP_RESPONSE_STATUS_CODE]: httpStatus,
        },
        'API request completed'
      );
    } catch (error) {
      span.recordException(error as Exception);
      span.setStatus({ code: SpanStatusCode.ERROR });
      httpStatus = 500;
      logger.error(
        {
          err: error,
          [ATTR_HTTP_REQUEST_METHOD]: request.method,
          [ATTR_URL_PATH]: urlPath,
          [ATTR_HTTP_RESPONSE_STATUS_CODE]: httpStatus,
        },
        'API request failed'
      );
      throw error;
    } finally {
      span.setAttribute(SemanticAttributes.HTTP_STATUS_CODE, httpStatus);
    }
  };
};

async function runWithSpan(parentSpan: Span, fn: () => Promise<unknown>) {
  const ctx = trace.setSpan(context.active(), parentSpan);
  return await context.with(ctx, fn);
}

/**
 * Wraps every /api route so Monoscope sees the request and response payloads.
 *
 * This is the SDK's own wrapper rather than a hand-rolled span hook, and the difference is
 * not stylistic. Monoscope only lifts bodies out of a span and into the Req/Resp Body tabs
 * when the span is one of its own — `monoscope.http` — and when the body attributes are
 * base64. A hook that sets `http.request.body` to raw JSON on the ambient span produces
 * attributes that are searchable but tabs that stay empty, which reads as the feature being
 * broken rather than as instrumentation that does not match the contract.
 *
 * The SDK composes with the OTel setup already in Instrumentation.js: it takes no exporter
 * configuration and writes to the ambient tracer, so the demo's collector routing is
 * untouched.
 */

// Recursive descent (`$..`) rather than fixed paths: the same field sits at different depths
// in a checkout request and in the order echoed back on the response, and a path that misses
// is indistinguishable from a field that was not there.
const SENSITIVE_PATHS = [
  '$..creditCard',
  '$..creditCardNumber',
  '$..creditCardCvv',
  '$..creditCardExpirationYear',
  '$..creditCardExpirationMonth',
  '$..email',
  '$..streetAddress',
  '$..zipCode',
];

const InstrumentationMiddleware = (handler: NextApiHandler): NextApiHandler =>
  withMonoscopePagesRouter(withRequestLog(handler), {
    serviceName: process.env.OTEL_SERVICE_NAME || 'frontend',
    captureRequestBody: true,
    captureResponseBody: true,
    redactHeaders: ['authorization', 'cookie', 'set-cookie', 'x-api-key'],
    // The same paths on both sides because the checkout payload is echoed back in the
    // order confirmation, so the response carries the address just as the request does.
    redactRequestBody: SENSITIVE_PATHS,
    redactResponseBody: SENSITIVE_PATHS,
  }) as NextApiHandler;

export default InstrumentationMiddleware;
