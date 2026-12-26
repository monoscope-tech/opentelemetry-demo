#!/usr/bin/env bash
# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
# Prints the demo's feature flags with one failure on at a time, on a clock: each problem below
# runs for 25 minutes, then the shop is healthy until the next one starts two hours after it.
# flagd itself evaluates the schedule, so nothing has to run in the cluster to flip flags.
#
#   ./schedule-failures.sh | kubectl create configmap flagd-scheduled \
#     --from-file=demo.flagd.json=/dev/stdin --dry-run=client -o yaml | kubectl apply -f -
#   kubectl rollout restart deployment/flagd   # it copies the file once, when it starts
#
# The first time a flag is scheduled, also restart the services that read it. They cache a fixed
# "off" for as long as they run, even across a flagd restart; scheduled answers are not cached:
#
#   kubectl rollout restart deployment/{ad,agent,cart,checkout,email,fraud-detection,frontend,load-generator,payment,product-catalog,recommendation,shipping}
#
# Re-run it when the chart version changes, so new flags are picked up. SHIFT moves the schedule
# by that many seconds, which is how to see a later problem now.
#
# Left out on purpose: flags whose damage outlives them or loads a whole node (emailMemoryLeak and
# recommendationCacheFailure run out of memory, kafkaQueueProblems also sends 1000 extra messages per
# order, adHighCpu, failedReadinessProbe, valkeyMemoryPressure, ...), leak data (emitRawPii) or spend
# model calls (aiRunawayAgent).
set -euo pipefail
jq --argjson shift "${SHIFT:-0}" '
  [ ["paymentFailure", "25%"],
    ["imageSlowLoad", "5sec"],
    ["productCatalogFailure", "on", {"==": [{"var": "product_id"}, "OLJCESPC7Z"]}],
    ["intlShippingSlowdown", "5sec"],
    ["aiSlowResponse", "10sec"],
    ["cartFailure", "50%"],
    ["productCatalogLockContention", "on"],
    ["adFailure", "on"]
  ] as $problems
  | 7200 as $every | 1500 as $lasts
  | {"%": [{"+": [{"var": "$flagd.timestamp"}, $shift]}, ($problems | length) * $every]} as $clock
  | reduce ($problems | to_entries[]) as {key: $i, value: [$flag, $variant, $only]} (.;
      if .flags[$flag].variants | has($variant) then . else error("\($flag) has no variant \($variant)") end
      | .flags[$flag].targeting = {"if": [
          {"and": ([{">=": [$clock, $i * $every]}, {"<": [$clock, $i * $every + $lasts]}] + [$only // empty])},
          $variant, .flags[$flag].defaultVariant]})
' "$(dirname "$0")/../src/flagd/demo.flagd.json"
