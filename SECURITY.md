# Security policy

Report a vulnerability in sverify privately, so that a fix can ship before
the details of the vulnerability are public.

## What counts as a vulnerability

- A credential's value, or part of one, in a report, a record, a log, an
  error message or a lineage event ([Credentials](docs/how-to-credentials.md)).
- A credential sent unencrypted, or to a host your configuration doesn't
  name.
- A plan, a contract or a table that makes sverify run code, or read or
  write a file of its choosing.
- A flaw in the check action
  ([`distribution/github-action`](distribution/github-action)) or in the
  pipeline templates ([`docs/templates/pipelines`](docs/templates/pipelines))
  that exposes a token or runs someone else's code.

A proof that passes for a plan whose result breaks its contract is a
soundness bug. A soundness bug holds no credential and concerns every user at
once, so open a
[public issue](https://github.com/AlexanderNenninger/sverify/issues/new) for
it.

## Reporting a vulnerability

Open a private report under the repository's `Security` tab,
`Report a vulnerability`
([GitHub's guide to private reports](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).
Private reports are the only channel: sverify has no security email address.
Keep the vulnerability out of public issues and pull requests until a fix is
released.

Include:

- the sverify version (`sverify --version`) and how you installed it;
- what you did, what happened and what you expected, with the smallest
  example that shows the vulnerability;
- what someone could do with the vulnerability.

Use made-up values in the example. Never send a real credential.

## After you report

The maintainer answers in the private report as soon as they can. There is no
fixed deadline.

Fixes go into the next release. The latest release on
[PyPI](https://pypi.org/project/sverify/) is the supported one. The
[changelog](docs/CHANGELOG.md) and a
[GitHub security advisory](https://github.com/AlexanderNenninger/sverify/security/advisories)
announce each fix.
