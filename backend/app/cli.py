"""CI gate: `python -m app.cli gate <assessment id> --url https://agnoguard.example`.

The token is read from AGNOGUARD_TOKEN so it never appears in a process list or build log.
Exit codes: 0 releasable, 1 blocked, 2 the question could not be answered (treat as blocked).
"""

import argparse
import os
import sys
from urllib.parse import quote, urlparse

import httpx

RELEASABLE, BLOCKED, ERROR = 0, 1, 2


def gate(url: str, assessment_id: str, token: str, artifact_digest: str | None, client: httpx.Client) -> int:
    try:
        response = client.get(f"{url.rstrip('/')}/api/v1/release/assessments/{quote(assessment_id, safe='')}/gate", headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        body = response.json()
        releasable, verdict, reasons = body["releasable"] is True, body["verdict"], body["reasons"]
        tested = body["artifactDigest"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        print(f"AgnoGuard: could not get a decision: {exc}", file=sys.stderr)
        return ERROR
    if artifact_digest and artifact_digest.removeprefix("sha256:").lower() != tested:
        releasable = False
        reasons = [*reasons, f"The artifact being released is not the one that was tested ({tested})."]
    print(f"AgnoGuard: {'RELEASABLE' if releasable else 'BLOCKED'} (gate verdict: {verdict})")
    for reason in reasons:
        print(f"  - {reason}")
    return RELEASABLE if releasable else BLOCKED


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agnoguard")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("gate", help="Ask whether an assessed release may ship.")
    check.add_argument("assessment_id")
    check.add_argument("--url", default=os.environ.get("AGNOGUARD_URL", "http://127.0.0.1:8000"))
    check.add_argument("--artifact-digest", help="Also require that this is the image that was tested.")
    args = parser.parse_args(argv)

    token = os.environ.get("AGNOGUARD_TOKEN", "")
    if not token:
        print("AgnoGuard: set AGNOGUARD_TOKEN.", file=sys.stderr)
        return ERROR
    target = urlparse(args.url)
    if target.scheme != "https" and target.hostname not in ("127.0.0.1", "localhost", "::1"):
        print("AgnoGuard: use https, so the token is not sent in clear text.", file=sys.stderr)
        return ERROR
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        return gate(args.url, args.assessment_id, token, args.artifact_digest, client)


if __name__ == "__main__":
    sys.exit(main())
