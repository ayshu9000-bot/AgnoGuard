/** Shapes returned by /release and /products/{id}/access. */

export interface GateFinding {
  fingerprint: string;
  capability: string;
  severity: string;
  title: string;
  exceptionId: string | null;
}

export interface Gate {
  releasable: boolean;
  verdict: string;
  approved: boolean;
  reasons: string[];
  artifactDigest: string | null;
  sourceDigest: string | null;
  findings: GateFinding[];
}

export interface RiskException {
  id: string;
  rationale: string;
  compensatingControl: string;
  status: string;
  requestedBy: string;
  expiresAt: string;
}

export interface Engagement {
  id: string;
  targetUrl: string;
  status: string;
  startsAt: string;
  endsAt: string;
  requestedBy: string;
}

export interface AccessSettings {
  restricted: boolean;
  memberIds: string[];
}

export interface GateToken {
  id: string;
  name: string;
  expiresAt: string;
  revoked: boolean;
}
