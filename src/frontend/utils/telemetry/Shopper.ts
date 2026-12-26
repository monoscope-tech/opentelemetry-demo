// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import SessionGateway from '../../gateways/Session.gateway';
import { AttributeNames } from '../enums/AttributeNames';
import { DEMO_TENANT } from './MonoscopeRUM';

const { userId } = SessionGateway.getSession();

// Every demo shopper is a headless browser in one cluster, so the address Monoscope sees is the
// same for all of them and its visitor map would be a single country. Each shopper instead keeps
// one public address from consumer ISPs around the world (checked against DB-IP, weighted towards
// the US as real traffic is), sent as client.address, which Monoscope places ahead of the sender.
const DEMO_ADDRESSES = [
  '8.8.8.8', '8.8.8.8', '8.8.8.8', '8.8.8.8', // US
  '81.2.69.142', '81.2.69.142', // GB
  '49.36.0.1', '49.36.0.1', // IN
  '95.91.0.1', // DE
  '62.210.0.1', // FR
  '51.15.0.1', // NL
  '89.160.20.112', // SE
  '105.112.0.1', // NG
  '41.0.0.1', // ZA
  '177.0.0.1', // BR
  '24.48.0.1', // CA
  '126.0.0.1', // JP
  '1.120.0.1', // AU
];

export const shopperAttributes: Record<string, string> = {
  [AttributeNames.ENDUSER_ID]: userId,
  // Monoscope's session fallback and user facet read user.id, not enduser.id.
  'user.id': userId,
  'tenant.id': DEMO_TENANT.id,
  'tenant.name': DEMO_TENANT.name,
  'client.address':
    DEMO_ADDRESSES[[...userId].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 0) % DEMO_ADDRESSES.length],
};
