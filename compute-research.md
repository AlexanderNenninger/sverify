# Cheapest compute for sverify's Lean builds and CI

Date: 8 December 2026. Research only: no accounts, spend, builds or config changes.

## Recommendation

1. Stay on GitHub's standard hosted runners. The repository is public, so they
   are [free and unlimited](https://docs.github.com/en/actions/reference/runners/github-hosted-runners),
   with 4 vCPU and 16 GB each.
2. Upgrade the account to GitHub Pro, which raises the
   [concurrent job limit from 20 to 40](https://docs.github.com/en/actions/reference/limits).
   The 20-job cap is the bottleneck, not compute.
3. Stop the Actions cache from overflowing its 10 GB.
4. Rent nothing else. Keep homelab for regens and benchmarks.

Expected cost: about $4 a month (GitHub Pro), or $0 if you only do step 3.

Check the Pro price before buying. $4 comes from GitHub's
[plan-change FAQ](https://docs.github.com/en/get-started/learning-about-github/faq-about-changes-to-githubs-plans);
today's [pricing page](https://github.com/pricing) no longer lists Pro, and the
[plans page](https://docs.github.com/en/get-started/learning-about-github/githubs-plans)
describes it without a price.

Two things in the brief are out of date. The AWS runners were torn down on
28 November and the Hetzner hosts on 30 November; today no self-hosted runner is
registered and `AWS_RUNNERS` and `HETZNER_RUNNERS` are `off`. CI already costs $0.

## Today's load

Measured from the GitHub API. Job figures cover 24 November to 8 December
(15 days, 23,793 jobs that got a runner); run counts cover 21 November to 8 December.

| Measure | Value |
|---|---|
| CI runs per day | 91 on average; 150–300 on busy days, 0–26 on quiet ones |
| Jobs per CI run | 23 (pull request, median), 28 (push) |
| Job-minutes per full pull request run | about 100 (93 since 4 December) |
| Wall time of a full pull request run | p50 26 min, p90 50 min; since 4 December 19 and 33 min |
| Job-minutes in the window | 98,000, so about 196,000 a month at this pace |
| Of which Linux x64 | about 185,000 a month (3,100 job-hours) |
| Busiest day | 29 November, 474 job-hours |
| By workflow | CI 69 %, Wheels 21 %, Docs 4 %, Fuzz 4 %, others 2 % |
| Hosted jobs at once | peak exactly 20; at 20 for 37 of 139 busy hours |
| Queue wait (without Fuzz) | p50 0.6 min, p90 11.7 min, p99 27 min |

Longest CI jobs:

| Job | Median min | p90 min | Share of CI minutes |
|---|---:|---:|---:|
| `dbt` | 15.0 | 18.5 | 12 % |
| `lean` | 14.1 | 23.7 | 10 % |
| `outside-repo` | 8.9 | 12.6 | 8 % |
| `test (duckdb)` | 7.7 | 12.7 | 8 % |
| `test (spark)`, 2 shards | 7.6 | 9 | 14 % |
| `evidence` | 7.7 | 12.5 | 6 % |
| `checker` | 1.9 | 9.4 | 4 % |

### Memory

- The largest module in recent CI builds peaks at 4.8 GB
  (`Sverify.Spark.Lift.Arith`), then `Sverify.DuckDB.LoweringOn.Arith` at 4.5 GB
  (five `lean-timings` artifacts, 7–8 December).
- Lake runs four modules at once on a hosted runner. Their peaks add up to
  13–14 GB. That is an upper bound: the peaks need not coincide, and shared
  pages count twice.
- The lowering regen peaks near 7.4 GB (CLAUDE.md). It runs on homelab, not CI.

So an 8 GB floor is too low for the `lean` job as it builds today. Plan on 16 GB
for it, or cap Lake's parallelism and add swap. Python jobs fit in less.

## What a higher limit buys

I replayed the recorded jobs (arrival time and duration) through a first-come
queue. On 4–8 December, when only hosted runners ran, the model gives p90 5.0 min
at 20 slots against 6.1 min observed, so it is close enough to compare limits.

| Slots | Whole window: p90 wait | p99 | 4–8 December: p90 | p99 |
|---:|---:|---:|---:|---:|
| 20 | 62 min | 105 min | 5.0 min | 12 min |
| 26 | 7.8 | 14.5 | 1.1 | 5.4 |
| 40 | 0.1 | 3.5 | 0.0 | 0.7 |
| 60 | 0.0 | 0.1 | 0.0 | 0.0 |

The whole-window row for 20 slots is worse than what you saw (12 min) because
Hetzner added six slots during the busiest days, and because the model keeps
arrivals fixed where real sessions would have slowed down. Read it as a trend:
40 slots removes nearly all queueing at this load. Faster CI may invite more
pushes.

Self-hosted jobs don't count against the limit: hosted and Hetzner jobs together
reached 26 at once.

## Ranked options

Monthly cost is for 185,000 Linux x64 job-minutes on 4 vCPU / 16 GB, or, for
fixed servers, for the capacity named. Prices read on 8 December 2026, excluding
VAT. Per vCPU-hour is the per-minute price × 60 ÷ vCPUs.

| # | Option | Per vCPU-hour | Per month | Memory per job | Jobs at once | Effort and risk |
|---:|---|---:|---:|---|---|---|
| 1 | GitHub standard, plus Pro | $0 | about $4 | 16 GB | 40 | one billing click |
| 2 | GitHub standard, Free (today) | $0 | $0 | 16 GB | 20 | none |
| 3 | Add 2 × Hetzner CX53 to GitHub | €0.003 | €60 | 4 × 16 GB | +4 | medium; self-hosted risk; stock |
| 4 | Add 1 × Hetzner AX42 | €0.0085 | €99 + €49 setup | 4 × 16 GB | +4 | medium; self-hosted risk |
| 5 | Add netcup RS 4000 | about €0.009 | about €78–89 | 2 × 16 GB | +2 | medium; self-hosted risk |
| 6 | RunsOn on our AWS | $0.023 | about $285 | 16 GB | AWS quota | medium; free licence for open source |
| 7 | Ubicloud Standard | $0.038 | about $460 | 16 GB | not stated | low |
| 8 | Our old AWS spot setup | about $0.06 | about $740 | 16 GB | 24 + 4 | config exists; credits only |
| 9 | Ubicloud Premium | $0.06 | about $740 | 16 GB | not stated | low |
| 10 | Blacksmith | $0.12 | about $1,460 | 16 GB | not stated | low; open-source programme |
| 11 | Namespace | $0.12 | about $1,480 | 16 GB | 8 (Developer), 16 (Team) | low |
| 12 | WarpBuild | $0.12 | about $1,480 | 16 GB | unlimited | low |
| 13 | Depot | $0.18 | about $2,200 + $20–200 | 16 GB | unlimited | low |
| 14 | GitHub larger runners | $0.18 | about $2,200 | 16 GB | 1,000 | needs a Team organisation |

Not options:

- Homelab as a runner: no cash cost, but about one 12 GB slot beside your
  services, and you ruled it out on 22 November.
- Oracle's free Arm tier: now
  [2 OCPUs and 12 GB](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm)
  in total, too small for `lean`.
- BuildJet: stopped running jobs on 31 March 2026
  ([WarpBuild's account](https://warpbuild.com/blog/buildjet-shutting-down); its
  own site no longer resolves).

Arm: GitHub's standard arm64 runners are also free here, but share the same
limit. GitHub, Blacksmith and WarpBuild price paid arm64 25–40 % below x64, which
still leaves them far above the free runners. Moving CI to arm64 would add a second set of Lean caches.

### Sources and caveats

| Provider | Rate used | Source |
|---|---|---|
| GitHub larger runners | $0.012/min x64, $0.008 arm64 (4-core) | [pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) |
| Hetzner Cloud | CX53 €29.99/month (16 vCPU, 32 GB) | [cost-optimised plans](https://www.hetzner.com/cloud/cost-optimized/) |
| Hetzner dedicated | AX42 €99 (8 cores, 64 GB) | [dedicated](https://www.hetzner.com/dedicated-rootserver) |
| netcup | RS 4000, 12 cores, 32 GB; VAT basis unclear on the page | [root servers](https://www.netcup.com/en/server/root-server) |
| RunsOn | $0.0015/min spot in us-east-1, plus about $7 | [pricing](https://runs-on.com/pricing/) |
| Ubicloud | $0.0025 Standard, $0.004 Premium; 30 GB cache free | [pricing](https://www.ubicloud.com/docs/about/pricing) |
| Blacksmith | $0.004/min shown for the base size; I assumed 4 vCPU costs twice that; 3,000 free minutes | [pricing](https://www.blacksmith.sh/pricing) |
| Namespace | $0.008 prepaid, $0.012 overage | [pricing](https://namespace.so/pricing) |
| WarpBuild | $0.008 x64, $0.006 arm64 | [pricing](https://warpbuild.com/pricing) |
| Depot | $0.006/min for 2 vCPU; 4 vCPU assumed twice that | [pricing](https://depot.dev/pricing) |

- Hetzner's cloud pages showed every plan as unavailable when read, and the CX
  and Arm types were sold out on 22 November. Availability may rule out row 3.
- The AWS figure is our own: about $45 a day gross on 19–21 November for roughly
  180 job-hours a day. I could not read AWS's price pages.
- Credits: November's gross spend was $145.96 of about $199, so about $53 may be
  left, little more than one busy day at $45. Check the console for the balance and
  expiry.
- GitHub announced a $0.002 per minute fee for self-hosted runners and
  [postponed it](https://www.theregister.com/2025/12/17/github_charge_dev_own_hardware/);
  public repositories were exempt in the announcement.
- Hetzner was no faster per job than GitHub on 24–30 November: `lean` 12.7 against
  14.6 min and `outside-repo` 8.9 against 9.9, but `dbt` 16.9 against 12.5 and
  `evidence` 10.6 against 8.7.

## Security of self-hosted runners

GitHub says they
[should almost never be used on public repositories](https://docs.github.com/en/actions/reference/security/secure-use).

The old setup relied on `if:` conditions in `ci.yml` to keep forks off the
runners. That is weaker than it reads: a fork's pull request runs its own copy of
the workflow, which can drop the condition and name the self-hosted label. The
guard is the approval setting, which is now `first_time_contributors`, so anyone
with one merged contribution runs without approval.

Nothing is exposed today, with no runner registered and no forks. Before any
self-hosted runner returns:

- require approval for all external contributors;
- keep one fresh container or VM per job, with single-use registration;
- keep no long-lived secret a job could reach, and no route from jobs to your
  tailnet or services.

## Caching and fewer minutes

These matter for wait time; they save no money while runners are free.

1. Cache overflow. The repository holds 11.5 GB of caches against a
   [10 GB default](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching),
   and eight Lean caches of 1.05 GB make up 8.4 GB. Eviction can drop `main`'s
   cache and leave pull requests building cold: `checker` takes 1.4 min warm and
   9.4 min at p90. Delete a pull request's caches when it closes, or save Lean
   caches from `main` only. Raising the limit also works, at $0.07 per GB-month
   ($0.70 for 10 GB more), and needs a payment method.
2. `dbt`. One step, "dbt packages' integration projects", takes 10–11 of its
   15 minutes. Splitting or caching it is the largest single saving.
3. `lean`. The checked build is about 10 minutes of the job, and
   [the build is bound by its longest import chain](docs/build-performance.md),
   so more cores won't help much. Cheaper generated modules will
   ([#2529](https://github.com/AlexanderNenninger/substrait-lean/issues/2529)).
4. Dormant routing. With Hetzner gone, `route` and `hetzner-probe` can be removed
   from `ci.yml`, which most other jobs there wait on.
5. Already in place: one shared `substrait-check` per run, the Lake and uv
   caches, path filters, and skipping pushes whose tree already passed.

## Migration sketch

| Step | Who | Change | Check | Undo |
|---:|---|---|---|---|
| 1 | you | GitHub Settings → Billing: upgrade to Pro, after confirming the price | more than 20 jobs run at once on a busy day | downgrade |
| 2 | a session | CLAUDE.md "Runner slots": 20 becomes 40 | review | revert |
| 3 | a session, one PR | cache clean-up (item 1) | `main`'s Lean cache survives a busy day | revert |
| 4 | a session, one PR | remove `route` and `hetzner-probe`; update the runner text in `docs/build-performance.md` | CI green | revert |
| 5 | you | uninstall GitHub App 5818685 if still installed (its webhook points at deleted AWS endpoints) | App list | — |

Revisit if p90 queue wait stays above 10 minutes for a week at 40 slots, or if
the repository turns private (standard runners then cost
[$0.006 per 2-core minute](https://docs.github.com/en/billing/reference/actions-runner-pricing)).
The first fallback is two or four Hetzner slots with the security conditions
above.

If Pro is no longer sold to you, the alternative with more slots is moving the
repository to a Team organisation (60 jobs at once, $4 per user a month on the
[pricing page](https://github.com/pricing)). That also moves URLs, secrets and
the PyPI publisher settings, so it is a bigger step.

No PR was opened. Steps 3 and 4 are worth one each.
