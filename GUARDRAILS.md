# dynamo-burst guardrails

Read this before dispatching any burst. These are hard rules, not suggestions.

## 1. Public-safe data ONLY

Everything in a burst — job prompts, model outputs, workflow logs, uploaded
artifacts — lives on public infrastructure:

- This repo is public, so committed shard files are world-readable.
- GitHub Actions logs are visible; avoid printing prompt contents in logs.
- Result artifacts are downloadable; treat them as published.
- Runners are shared, ephemeral VMs you do not control.

Therefore a burst must NEVER contain:

- Private notes, journals, messages, or anything from a private chat.
- Details about any real person, living or dead. Family research (names,
  dates, places, relationships, biographies) NEVER rides a burst.
- Credentials, API keys, tokens, passwords, or any secret.
- Personal identifiers: addresses, phone numbers, emails, account numbers.

The splitter (`tools/split.py`) refuses a job if its `sensitive` field is
truthy. This check only runs when jobs pass through the splitter; the worker
does not check the flag, and no code scans prompt contents for sensitive
information. This is a backstop, not a substitute for judgment: when in doubt,
keep the job on a private lane instead.

## 2. Repo-shaped batch work only

A burst is one workflow run over a fixed set of shard files: fan out, run,
collect, done. Guidance is to use it for occasional large batches (tens to
hundreds of small jobs); the code does not limit the total number of jobs or
jobs per shard. It is NOT for:

- Daemons, watchers, queues, or anything long-lived.
- Interactive work or jobs needing secrets at runtime.
- Anything that must finish by a deadline (runners are best-effort).

## 3. GitHub terms gray area

GitHub Actions is intended for CI/CD and automation tied to the repository.
Using it as a general-purpose compute farm is outside that intended use.
Public repos get generous minutes, but abnormal usage patterns can get a
repository or account flagged. Keep bursts occasional, keep them plausibly
tied to this repo's purpose (batch text processing), and never use bursts
to mine, spam, attack, or evade rate limits elsewhere.

## 4. Data handling after a burst

- Download result artifacts promptly; they expire after 7 days.
- Delete the run's artifacts from GitHub once collected.
- Do not commit result outputs back to the repo unless they are
  independently public-safe (assume they are not, by default).

## 5. Implementation limits

- `job_id` values must be 1–128 ASCII characters: the first must be a letter
  or digit; the rest may also contain `.`, `_`, or `-`. Due to the regex
  end-anchor behavior, one trailing newline is also accepted. IDs must be
  unique within the input batch.
- The splitter and workflow accept 1–256 shards. The splitter distributes
  jobs round-robin, so shard sizes differ by at most one job.
- `max_output_tokens` defaults to 4000 and is converted to an integer, then
  clamped to 1–32000 by both the splitter and worker.
- The workflow sets artifact retention to 7 days. Deleting artifacts after
  collection is a manual step; the workflow does not do it automatically.
- `tools/split.py` leaves existing files in `--out-dir` untouched unless
  `--clean-shards` is passed. That flag removes existing `shard-*.json` files
  before writing the new shard set; unrelated files are preserved.
- `tools/collect.py` rejects any result whose `job_id` is not present in the
  dispatched shard files. Unknown result IDs are an error, not silently
  ignored.

These checks do not enforce the public-safe content rules or the operational
guidance above. Burst operators must follow them themselves.
