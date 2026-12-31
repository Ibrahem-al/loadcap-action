# Queue for heavy steps on one machine

You have several self-hosted GitHub Actions runners on one Mac or Linux machine. Each takes a job, all of them build at once, and the
machine swaps or kills a build. With this action a heavy step waits until enough cores and memory are free. Checkout, lint and
upload go on side by side.

```yaml
jobs:
  build:
    runs-on: self-hosted
    timeout-minutes: 90
    steps:
      - uses: actions/checkout@v4
      - uses: Ibrahem-al/loadcap-action@v1
      - name: Build
        shell: loadcap run --strict --max-wait 1800 --cpu 6 --ram 12 --label build -- bash -eo pipefail {0}
        run: |
          make -j6
          make test
```

Only the `shell:` line is added to your step. When there is no room, the log says so, and the step begins as soon as there is:

```text
loadcap run: queued, number 1 in the queue (waiting for CPU cores (4 of your cap of 4 asked for)); needs 4 cores and 1 GB, free for jobs: 0 cores and 19.5 GB; held by 'heavy' in r2/_work/... (running 0 s)
loadcap run: starting now, after 6 s in the queue
```

| In the `shell:` line | |
|---|---|
| `--cpu 6 --ram 12` | what the step needs. It waits until 6 cores and 12 GB are free. This reserves, it doesn't limit: tell your build tool too (`-j6`). |
| `--max-wait 1800` | after 30 minutes in the queue the step fails with exit code 75 and says what it waited for. Waiting counts for `timeout-minutes`. |
| `--strict` | the step fails (exit code 69) if the queue is gone. Without it, the build runs without the queue. |
| `--label build` | the name in the log and in `loadcap status` |
| `--slot simulator` | also possible: [one at a time](https://github.com/Ibrahem-al/loadcap/blob/main/docs/run.md#things-only-one-job-may-use---slot), whatever its size |

GitHub allows no `${{ }}` in `shell:`. The whole step's exit code, `$GITHUB_ENV`, `$GITHUB_OUTPUT` and so on work as before.

## Do you need it?

- **Every job is heavy:** use one runner. Jobs then wait at GitHub, and no minute counts for `timeout-minutes`.
- **A few heavy jobs:** give one runner a label of its own, and those jobs `runs-on: [self-hosted, heavy]`.
- **Jobs of different sizes, or several repositories on one machine:** that is what this is for.
- **GitHub's hosted runners** have a machine for each job. There is nothing to wait for.

## What it does to the machine

The queue is [loadcap](https://github.com/Ibrahem-al/loadcap), a small Python program by the same author.

- **It uses the loadcap that is there** and changes neither it nor its settings.
- **If there is none**, it installs the version in [requirements.txt](requirements.txt), with a checksum for every package, for the runner's
  user in `~/.local/share/loadcap-action`. All runners of that user share it. It needs Python 3.9 or newer (on Debian and Ubuntu with
  `python3-venv`) and no root.
- **It starts the queue** if it isn't running. It goes on after the job, listens on `127.0.0.1:7777`, needs about 70 MB of memory and keeps its
  data in `~/.loadcap`. After a restart of the machine the next job starts it again. The secrets of your job are not in its environment.
- **Take it away:** `~/.local/share/loadcap-action/*/bin/loadcap shutdown`, then delete that folder and `~/.loadcap`.

To keep part of the machine for yourself, run `loadcap limits 50%` there once.

## When a job is cancelled

GitHub signals only the first process of a step. With the `shell:` line above that is `loadcap run`: a step that waits leaves the queue, and
a build that runs is ended with its children (if it ignores that, it is killed 5 seconds later). If you write `run: loadcap run -- make`
instead, `bash` gets the signal: the build, or its place in the queue, can stay until the runner cleans up at the end of the job.

## Limits

- **All runners have to run as one user**, on the machine itself. loadcap can't stop or slow down another user's jobs.
- **No containers:** a job with `container:` stops with an error, because its queue would know nothing of the others. Runners that are
  containers themselves have the same problem, and that is not noticed.
- **Only steps with the `shell:` line are counted.** Another step can still fill the memory.
- **No Windows.**
- **Only for runners that trust each other.** loadcap has no password: any job on the machine can stop another one's. GitHub advises
  against self-hosted runners for [public repositories](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners) anyway.

## Tried

On macOS, with two of GitHub's own runners (2.339.1) on one Mac, in December 2026. A local program,
[runner.server](https://github.com/ChristopherHX/runner.server), gave them their jobs in GitHub's place: both runners came to a machine without
loadcap at once, two heavy steps took turns, steps were cut off by `timeout-minutes` while they ran and while they waited, and the queue
went on after the runner's clean-up at the end of the job. On Linux only [the action's own test](.github/workflows/test.yml) has run, on
GitHub's hosted runners. **With a self-hosted runner on Linux, and with runners that are services, it has not been tried yet.**
[Tell us](https://github.com/Ibrahem-al/loadcap-action/issues) how it goes.

## Licence

Apache-2.0. Written with the help of AI. Problems: [issues](https://github.com/Ibrahem-al/loadcap-action/issues).
