# Queue for heavy steps on one machine

You have several self-hosted GitHub Actions runners on one machine. Each takes a job, all of them build at once, and the machine
swaps or kills a build. With this action a heavy step waits until enough cores and memory are free. Checkout, lint and upload go on
side by side.

```yaml
jobs:
  build:
    runs-on: self-hosted
    timeout-minutes: 90
    steps:
      - uses: actions/checkout@v7
      - uses: Ibrahem-al/loadcap-action@v1
      - name: Build
        shell: loadcap run --strict --max-wait 1800 --cpu 6 --ram 12 --label build -- bash -eo pipefail {0}
        run: |
          make -j6
          make test
```

You add two lines: `uses:` once in the job, and `shell:` in each heavy step. Nothing has to be set up on
the machine if it has Python 3.9 or newer. When there is no room, the log says so, and the step begins as soon as there is:

```text
loadcap run: queued, number 1 in the queue (waiting for CPU cores (4 of 4 asked for)); needs 4 cores and 1 GB, free for jobs: 0 cores and 10.4 GB; held by 'build' in r2/_work/... (running 0 s)
loadcap run: starting now, after 8 s in the queue
```

**Only one self-hosted runner on the machine, or GitHub's hosted runners?** Then you don't need this: nothing runs side by side. The same if
[a label is enough](#do-you-need-it).

| In the `shell:` line | |
|---|---|
| `--cpu 6 --ram 12` | what the step needs. It waits until 6 cores and 12 GB are free. This reserves, it doesn't limit: tell your build tool too (`-j6`). |
| `--max-wait 1800` | after 30 minutes in the queue the step fails with exit code 75 and says what it waited for. Waiting counts for `timeout-minutes`. |
| `--strict` | the step fails (exit code 69) if the queue is gone. Without it, the build runs without the queue. |
| `--label build` | the name in the log and in `loadcap status` |
| `--slot simulator` | also possible: [one at a time](https://github.com/Ibrahem-al/loadcap/blob/main/docs/run.md#things-only-one-job-may-use---slot), whatever its size |
| `--max-time 40m` | also possible, with loadcap 0.8.0 or newer: [a step that hangs](https://github.com/Ibrahem-al/loadcap/blob/main/docs/run.md#a-time-limit) is ended after 40 minutes, with exit code 124. Waiting doesn't count here. |

GitHub allows no `${{ }}` in `shell:`. The whole step's exit code, `$GITHUB_ENV`, `$GITHUB_OUTPUT` and so on work as before.

## Do you need it?

- **Every job is heavy:** use one runner. Jobs then wait at GitHub, and no minute counts for `timeout-minutes`.
- **A few heavy jobs:** give one runner a label of its own, and those jobs `runs-on: [self-hosted, heavy]`.
- **Jobs of different sizes, or several repositories on one machine:** that is what this is for.

## What it does to the machine

The queue is [loadcap](https://github.com/Ibrahem-al/loadcap), a small Python program by the same author.

- **It uses the loadcap that is there** and changes neither it nor its settings.
- **If there is none**, it installs one for the runner's user in `~/.local/share/loadcap-action`, without root. All runners of that user share it.
  On Debian and Ubuntu that needs the package `python3-venv`.
- **It starts the queue** if it isn't running. It goes on after the job, listens on `127.0.0.1:7777`, needs about 70 MB of memory and keeps its
  data in `~/.loadcap`. After a restart of the machine the next job starts it again. The secrets of your job are not in its environment.

As the runner's user you can look and change things there:

```sh
~/.local/share/loadcap-action/bin/loadcap status        # what runs, what waits
~/.local/share/loadcap-action/bin/loadcap limits 50%    # keep half of the machine for yourself
~/.local/share/loadcap-action/bin/loadcap shutdown      # to take it away: this, then delete ~/.local/share/loadcap-action and ~/.loadcap
```

**Which version?** The one in [requirements.txt](requirements.txt), with a checksum for every package. `@v1` moves to new releases after they have
passed the tests here. A full number such as `@v1.0.0`, or a commit, never changes. After an update the first job that finds the queue empty
replaces it by the new one.

## The runner goes offline when memory runs out

On Linux, when the kernel kills a build because memory ran out, systemd stops the runner's service with it. The runner stays offline until somebody
starts it, and the log only says "The runner has received a shutdown signal". Steps outside the queue can cause that too. Run this once on the
machine, and again after you add a runner:

```sh
for u in $(systemctl list-unit-files --no-legend 'actions.runner.*' | cut -d' ' -f1); do
  sudo mkdir -p "/etc/systemd/system/$u.d"
  printf '[Service]\nOOMPolicy=continue\n' | sudo tee "/etc/systemd/system/$u.d/oom.conf"
done
sudo systemctl daemon-reload
```

Then only the build fails, with exit code 137. The action says so in the job if a runner still needs it.

## When a job is cancelled

On macOS and Linux, GitHub signals only the first process of a step. With the `shell:` line above that is `loadcap run`: a step that waits leaves the queue, and
a build that runs is ended with its children. If it ignores the signals, GitHub kills `loadcap run` after 10 seconds and the build is killed
5 seconds later; until then it keeps its place. If you write `run: loadcap run -- make`
instead, `bash` gets the signal: the build, or its place in the queue, can stay until the runner cleans up at the end of the job.

## Windows

Tried less than the others, as [loadcap itself](https://github.com/Ibrahem-al/loadcap/blob/main/docs/faq.md#does-it-run-on-windows). The `shell:` line above is for steps
in Git's bash; the runner needs [Git for Windows](https://gitforwindows.org) for this action too. In a PowerShell step, put loadcap in front of the command:

```yaml
      - run: loadcap run --strict --max-wait 1800 --cpu 6 --ram 12 --label build -- dotnet build
```

There, a cancelled step ends the build in this form too. For a runner that is a service, `~` is the folder of its user, normally
`C:\Windows\ServiceProfiles\NetworkService`.

## Limits

- **All runners have to run as one user**, on the machine itself. A user only for that is fine. loadcap can't stop or slow down
  another user's jobs.
- **No containers:** a job with `container:` stops with an error, because its queue would know nothing of the others. Runners that are
  containers themselves have the same problem, and that is not noticed. On Linux, loadcap 0.8.0 can
  [share its queue with containers](https://github.com/Ibrahem-al/loadcap/blob/main/docs/containers.md). This action doesn't set that up, and it wasn't tried with a runner.
- **Only steps with the `shell:` line are counted.** Another step can still fill the memory.
- **Only for runners that trust each other.** loadcap has no password: any job on the machine can stop another one's. GitHub advises
  against self-hosted runners for [public repositories](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners) anyway.

## Tried

In December 2026, with two of GitHub's own runners (2.339.1) on one machine each: macOS, Ubuntu 24.04 (as systemd services of a user of
their own) and Windows Server (in a window, and as services of `NETWORK SERVICE`). A local program, [runner.server](https://github.com/ChristopherHX/runner.server), gave them their jobs in GitHub's place.
Both runners came to a machine without loadcap at once, two heavy steps took turns, steps were cut off by `timeout-minutes` while they ran and while
they waited, the queue went on after the jobs, and an update replaced it. That was with loadcap 0.6.2 and 0.7.1. With 0.8.0, [the tests here](.github/workflows/test.yml) ran on GitHub's hosted runners,
and on one Mac, without a runner, `loadcap run` got the signals with which GitHub cancels a step.

**Not tried:** a runner registered at GitHub, the Cancel button (the runner uses the same signals for a time limit), more than two runners, runners as
services on macOS. [Tell us](https://github.com/Ibrahem-al/loadcap-action/issues) how it goes.

## Licence

Apache-2.0. Written with the help of AI. Problems: [issues](https://github.com/Ibrahem-al/loadcap-action/issues).
