#!/usr/bin/env python3
"""DEP-01 behavioural test of the SES SMTP sender policy, without AWS and without mail.

Renders the policy exactly as Terraform would (``terraform console`` on
deploy/terraform: a pure local, no provider call, no credentials) for staging and
production, then evaluates send requests against it with a small model of the
IAM evaluation logic that the policy relies on, as documented by AWS:

- explicit Deny overrides Allow; no matching Allow is an implicit deny;
- all operators in a Condition block must match (AND); several policy values
  for one key match if any matches (OR);
- ``ses:Recipients`` is multivalued (To, Cc and Bcc):
  ``ForAllValues:<op>`` is true when the key is absent or every request value
  matches; ``ForAnyValue:<op>`` is false when the key is absent, otherwise true
  if at least one request value matches; a negated operator (``StringNotLike``)
  matches a value that matches none of the policy values;
- ``Null: "true"`` matches an absent key, ``Null: "false"`` a present one;
- ``StringLike`` is case-sensitive and knows only the wildcards ``*`` and ``?``.
Sources: docs.aws.amazon.com/ses/latest/dg/control-user-access.html and the IAM
User Guide "Single-valued vs. multivalued context keys" / "Null condition operator".

This is a MODEL of IAM, not IAM: it proves what the rendered policy means under
the documented semantics. Real enforcement by AWS stays UNVERIFIED until the
first staging send test (runbook section 6).

  python3 deploy/scripts/test_ses_policy.py [path/to/terraform]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

TF_DIR = Path(__file__).resolve().parents[1] / "terraform"
ALLOWED = ["tester-a@example.test", "tester-b@example.test"]
FROM = "no-reply@staging-mail.example.test"
PROD_FROM = "no-reply@mail.example.test"


def _like(value: str, pattern: str) -> bool:
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(rx, value, flags=re.DOTALL) is not None


def _match_one(op: str, value: str, wanted: list[str]) -> bool:
    if op == "StringEquals":
        return value in wanted
    if op == "StringLike":
        return any(_like(value, p) for p in wanted)
    if op == "StringNotLike":
        return not any(_like(value, p) for p in wanted)
    raise ValueError(f"operator not modelled: {op}")


def _condition(op: str, key: str, wanted, ctx: dict) -> bool:
    present = key in ctx and ctx[key] not in (None, [], "")
    wanted = wanted if isinstance(wanted, list) else [wanted]
    if op == "Null":
        return (not present) if wanted == ["true"] else present
    if op.startswith("ForAllValues:"):
        return (not present) or all(_match_one(op.split(":", 1)[1], v, wanted) for v in ctx[key])
    if op.startswith("ForAnyValue:"):
        return present and any(_match_one(op.split(":", 1)[1], v, wanted) for v in ctx[key])
    if not present:
        return False  # a plain operator on a missing key does not match
    values = ctx[key] if isinstance(ctx[key], list) else [ctx[key]]
    if len(values) != 1:
        raise ValueError(f"single-valued operator {op} on multivalued key {key}")
    return _match_one(op, values[0], wanted)


def _statement_matches(stmt: dict, action: str, ctx: dict) -> bool:
    actions = stmt["Action"] if isinstance(stmt["Action"], list) else [stmt["Action"]]
    if action not in actions:
        return False
    return all(_condition(op, k, v, ctx) for op, block in stmt.get("Condition", {}).items() for k, v in block.items())


def evaluate(policy: dict, action: str, ctx: dict) -> str:
    stmts = policy["Statement"]
    if any(s["Effect"] == "Deny" and _statement_matches(s, action, ctx) for s in stmts):
        return "DENY (explicit)"
    if any(s["Effect"] == "Allow" and _statement_matches(s, action, ctx) for s in stmts):
        return "ALLOW"
    return "DENY (implicit)"


def render(terraform: str, tfvars: str, extra: list[str]) -> dict:
    env = dict(os.environ, CHECKPOINT_DISABLE="1", AWS_EC2_METADATA_DISABLED="true")
    out = subprocess.run(
        [terraform, "console", f"-var-file={tfvars}", *extra],
        input="local.ses_smtp_policy\n", capture_output=True, text=True, cwd=TF_DIR, env=env, timeout=120, check=True,
    ).stdout.strip()
    return json.loads(json.loads(out))  # console prints the JSON string as an HCL string literal


def main() -> int:
    terraform = sys.argv[1] if len(sys.argv) > 1 else "terraform"
    staging = render(terraform, "env/staging.tfvars", [
        f"-var=mail_from_address={FROM}", "-var=mail_domain=staging-mail.example.test",
        f"-var=mail_recipient_allowlist={json.dumps(ALLOWED)}",
    ])
    production = render(terraform, "env/production.tfvars", [f"-var=mail_from_address={PROD_FROM}"])
    # Defence in depth: the same staging policy with an EMPTY allowlist (refused by
    # the Terraform validation; shown here to deny everything if it ever got through).
    empty = json.loads(json.dumps(staging).replace(json.dumps(ALLOWED), "[]"))

    send = "ses:SendRawEmail"
    cases = [
        # (name, policy, action, context, expected)
        ("staging: one allowlisted recipient", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ["tester-a@example.test"]}, "ALLOW"),
        ("staging: all recipients allowlisted (To + Cc)", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ALLOWED}, "ALLOW"),
        ("staging: unauthorised recipient", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ["learner@example.org"]}, "DENY (explicit)"),
        ("staging: mixed allowlisted + unauthorised", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ["tester-a@example.test", "learner@example.org"]}, "DENY (explicit)"),
        ("staging: unauthorised Bcc next to an allowlisted To", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ["tester-b@example.test", "hidden@example.org"]}, "DENY (explicit)"),
        ("staging: no recipient key", staging, send, {"ses:FromAddress": FROM}, "DENY (explicit)"),
        ("staging: empty recipient list", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": []}, "DENY (explicit)"),
        ("staging: case variant of an allowlisted address", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ["Tester-A@example.test"]}, "DENY (explicit)"),
        ("staging: look-alike suffix", staging, send, {"ses:FromAddress": FROM, "ses:Recipients": ["tester-a@example.test.evil.example"]}, "DENY (explicit)"),
        ("staging: wrong From, allowlisted recipient", staging, send, {"ses:FromAddress": "admin@staging-mail.example.test", "ses:Recipients": ["tester-a@example.test"]}, "DENY (implicit)"),
        ("staging: no From, allowlisted recipient", staging, send, {"ses:Recipients": ["tester-a@example.test"]}, "DENY (implicit)"),
        ("staging: SendEmail API is not allowed", staging, "ses:SendEmail", {"ses:FromAddress": FROM, "ses:Recipients": ["tester-a@example.test"]}, "DENY (implicit)"),
        ("staging, empty allowlist: allowlisted-looking recipient", empty, send, {"ses:FromAddress": FROM, "ses:Recipients": ["tester-a@example.test"]}, "DENY (explicit)"),
        ("production: any learner recipient", production, send, {"ses:FromAddress": PROD_FROM, "ses:Recipients": ["learner@example.org"]}, "ALLOW"),
        ("production: wrong From", production, send, {"ses:FromAddress": FROM, "ses:Recipients": ["learner@example.org"]}, "DENY (implicit)"),
    ]
    # Model self-check against the AWS IAM guide example (ForAllValues + Null false).
    doc = {"Statement": [{"Effect": "Allow", "Action": "ec2:DeleteTags", "Condition": {
        "ForAllValues:StringEquals": {"aws:TagKeys": ["environment", "cost-center"]}, "Null": {"aws:TagKeys": "false"}}}]}
    cases += [
        ("model: IAM guide example, subset of keys", doc, "ec2:DeleteTags", {"aws:TagKeys": ["environment"]}, "ALLOW"),
        ("model: IAM guide example, extra key", doc, "ec2:DeleteTags", {"aws:TagKeys": ["environment", "dept"]}, "DENY (implicit)"),
        ("model: IAM guide example, no key", doc, "ec2:DeleteTags", {}, "DENY (implicit)"),
    ]
    failed = 0
    for name, policy, action, ctx, expected in cases:
        got = evaluate(policy, action, ctx)
        ok = got == expected
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {got}" + ("" if ok else f" (expected {expected})"))
    if any(stmt.get("Condition", {}).get("StringEquals", {}).get("ses:FromAddress") != FROM
           for stmt in staging["Statement"] if stmt["Effect"] == "Allow"):
        print("FAIL  staging Allow lost the From restriction"); failed += 1
    print(f"\ntest_ses_policy: {len(cases) - failed} passed, {failed} failed (IAM model, not AWS)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
