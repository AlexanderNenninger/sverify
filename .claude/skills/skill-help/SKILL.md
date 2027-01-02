---
name: skill-help
description: "Find the right skill for a situation."
disable-model-invocation: true
---

# Skill help

Answer the question, give one prompt to copy, and link the skill. Read the skill
before you recommend it. Don't start the work, unless the message asks for it.

| You want to | Skill |
|---|---|
| do a task with full care | [work-mode](../work-mode/SKILL.md) |
| plan a large or odd one | [figure-it-out](../figure-it-out/SKILL.md) |
| see whether you were understood | [in-your-own-words](../in-your-own-words/SKILL.md) |
| get a better prompt | [sharpen](../sharpen/SKILL.md) |
| learn the proper terms | [reframe](../reframe/SKILL.md) |
| know how code works, or where it belongs | [how](../how/SKILL.md) |
| know why it is so | [why](../why/SKILL.md) |
| have it explained | [teach](../teach/SKILL.md) |
| see where a topic stands | [recall](../recall/SKILL.md) |
| stop, or take over a lane | [hand-over](../hand-over/SKILL.md) |
| settle a design | [architect](../architect/SKILL.md), or [arena](../arena/SKILL.md) for several attempts |
| cover many slices | [swarm](../swarm/SKILL.md) |
| fix a bug test-first | [tdd](../tdd/SKILL.md) |
| see what a change may break | [blast-radius](../blast-radius/SKILL.md) |
| attack your own change | [interrogate](../interrogate/SKILL.md) |
| review a PR | [review-pull-request](../review-pull-request/SKILL.md) |
| check a measurement | [benchmark-checklist](../benchmark-checklist/SKILL.md) |
| log a long run | [show-me-your-work](../show-me-your-work/SKILL.md) |
| drive sverify as a user | [create](../create-verification-skill/SKILL.md) and [maintain](../maintain-verification-skill/SKILL.md) a verification skill |
| check all cases of sverify's own code | [create](../create-formal-verification-skill/SKILL.md) and [maintain](../maintain-formal-verification-skill/SKILL.md) a formal one |
| see a proof or a state machine | [statechart](../statechart/SKILL.md) |
| write typed Python | [python-best-practices](../python-best-practices/SKILL.md) |
| clean up comments or text | [no-comments](../no-comments/SKILL.md), [unslop](../unslop/SKILL.md), [technical-writing](../technical-writing/SKILL.md) |
| end a repeated mistake | [stop-repeats](../stop-repeats/SKILL.md) |
| learn from a session | [reflect](../reflect/SKILL.md) |
| trim the instructions | [no-prose](../no-prose/SKILL.md) |
| write down your habits | [automate-me](../automate-me/SKILL.md) |
| choose models | [choose-models](../choose-models/SKILL.md) |
| look up a principle | [principles](../principles/SKILL.md) |

The project's own skills come first where they fit: `add-function`,
`engine-fact`, `query-semantics`, `prove-lean`, `spec-driven-development`,
`chaos-run`, `write-docs`, `create-pull-request`, `mergeq`, `measure-quality`,
`upstream-bug`, `upstream-report` and `release-sverify`.

Most skills in the table start only when you type `/name`.
`review-pull-request`, `stop-repeats` and `hand-over` also start by themselves.

If none fits, say so, and answer the question without one.
