"""Puts loadcap into the PATH of a job's later steps, and makes sure that its queue runs. A loadcap that is on the machine is used as
it is. Otherwise one is installed for the user of the runner, outside the runners' folders, because all of them share it."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIREMENTS = os.path.join(HERE, "requirements.txt")
FIRST_GOOD = (0, 6, 0)      # older ones don't end a build when GitHub cancels its step
# A runner that is a service often has a short PATH, without the folders that Homebrew, pipx and uv use
USUAL = ("~/.local/bin", "~/scoop/shims") if WINDOWS else \
    ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/home/linuxbrew/.linuxbrew/bin")
README = "https://github.com/Ibrahem-al/loadcap-action#"


def say(kind, text):
    print("::%s title=loadcap::%s" % (kind, text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")), flush=True)


def fail(text):
    say("error", text)
    sys.exit(1)


def version_of(program):
    """-> "0.6.0", or None when the program is not there or doesn't run."""
    try:
        r = subprocess.run([program, "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\d+(\.\d+)+", r.stdout.decode("utf-8", "replace"))
    return m.group(0) if r.returncode == 0 and m else None


def numbers(version):
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def root():
    """What this action installs lies here, for all runners of this user."""
    return os.path.join(os.path.expanduser("~"), ".local", "share", "loadcap-action")


def inside(env, name):
    return os.path.join(env, "Scripts", name + ".exe") if WINDOWS else os.path.join(env, "bin", name)


def link_folder():
    return os.path.join(os.environ["RUNNER_TEMP"], "loadcap-action")


def on_machine():
    """The loadcap that somebody has installed here -> (path, version) or None."""
    path = os.environ.get("PATH", "").split(os.pathsep) + [os.path.expanduser(d) for d in USUAL]
    for folder in path:
        # (our own link, when a job has this step twice, is no installation)
        program = shutil.which("loadcap", path=folder) if folder and folder != link_folder() else None
        version = program and version_of(program)
        if version:
            return os.path.abspath(program), version
    return None


def wanted():
    with open(REQUIREMENTS) as f:
        return re.search(r"/loadcap-(\d[\w.]*)-py3", f.read()).group(1)


def call(*argv):
    print("$ " + " ".join(argv), flush=True)
    r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode:
        print(r.stdout.decode("utf-8", "replace"), flush=True)
    return r.returncode == 0


def locked(file):
    """Wait until no other runner holds the lock. It goes with its process, also when a job is cancelled in the middle."""
    if not WINDOWS:
        return fcntl.flock(file, fcntl.LOCK_EX)
    while True:
        try:
            return msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            time.sleep(0.5)


def link(program, folder):
    """A folder with this one name in it. Homebrew's whole folder in the PATH could change which node or make the job gets."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, os.path.basename(program))
    if os.path.lexists(path):
        os.remove(path)
    if WINDOWS:         # (links need a right there that a runner seldom has; the copy knows its Python by the full path)
        shutil.copy(program, path)
    else:
        os.symlink(program, path)


def install(version):
    """-> (path, whether it was installed just now)"""
    env = os.path.join(root(), version)
    program = inside(env, "loadcap")
    os.makedirs(root(), exist_ok=True)
    with open(os.path.join(root(), "lock"), "w") as lock:       # two runners may come here at once
        locked(lock)
        new = version_of(program) != version    # (also when its Python has been removed, or the installation was broken off)
        if new:
            print("loadcap is not on this machine: installing %s in %s" % (version, env), flush=True)
            shutil.rmtree(env, ignore_errors=True)
            done = call(sys.executable, "-m", "venv", env) and \
                call(inside(env, "python"), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--only-binary", ":all:",
                     "--require-hashes", "-r", REQUIREMENTS)
            if not done or version_of(program) != version:
                shutil.rmtree(env, ignore_errors=True)
                fail("Could not install loadcap %s; the reason is above. On Debian and Ubuntu it is often the missing package python3-venv. "
                     "You can also install loadcap yourself: https://github.com/Ibrahem-al/loadcap#install" % version)
        renew(program, version)
        for_people(program, version)
        return program, new


def for_people(program, version):
    """One path that stays the same, for whoever types it on the machine: the newest one here."""
    folder = os.path.join(root(), "bin")
    old = version_of(os.path.join(folder, os.path.basename(program)))
    if old is None or numbers(old) < numbers(version):
        try:
            link(program, folder)
        except OSError as e:        # (Windows, while somebody uses it)
            print("%s stays as it is: %s" % (folder, e), flush=True)


def queue():
    """The queue that answers on this machine -> {"version": ..., "pid": ...}, or {}."""
    ask = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with ask.open("http://127.0.0.1:%s/state" % (os.environ.get("LOADCAP_PORT") or "7777"), timeout=10) as r:
            return json.loads(r.read().decode())["server"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def renew(program, version):
    """The queue outlives the jobs, so after an update of this action the old one would go on until the machine is restarted. End it when
    this action installed it, it is older, and nothing runs or waits in it. main() starts the new one."""
    old = queue()
    if not old or numbers(str(old.get("version"))) >= numbers(version):
        return
    # (Its command line may name another Python: on Windows and with Homebrew's a venv hands over to that one. loadcap puts its own
    # folder into the coordinator's PYTHONPATH.)
    r = subprocess.run([inside(os.path.dirname(os.path.dirname(program)), "python"), "-I", "-c",
                        "import psutil, sys; print(psutil.Process(int(sys.argv[1])).environ().get('PYTHONPATH', ''))", str(old.get("pid"))],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if os.path.normcase(os.path.join(root(), "")) not in os.path.normcase(r.stdout.decode("utf-8", "replace")):
        return
    r = subprocess.run([program, "status", "--json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        jobs = json.loads(r.stdout.decode("utf-8", "replace"))["jobs"]
    except (ValueError, KeyError, TypeError):
        return
    if jobs:
        print("The queue is still loadcap %s: it has %d job(s). The next job that finds it empty starts %s." % (
            old["version"], len(jobs), version), flush=True)
    else:
        call(program, "shutdown")


def like_a_service():
    """On Linux the runner makes its steps the first victims when memory runs out (oom_score_adj 500), and what a step starts inherits
    that. The queue outlives this job, and is not to be such a victim."""
    try:
        with open("/proc/self/oom_score_adj", "r+") as f:
            if int(f.read()) > 0:
                f.seek(0)
                f.write("0")
    except (OSError, ValueError):       # (macOS, or whoever started the runner forbids it)
        pass


def hints():
    """What makes trouble later, and can only be changed on the machine."""
    if not sys.platform.startswith("linux"):
        return
    try:
        other = os.stat("/proc/%d" % queue()["pid"]).st_uid not in (os.getuid(), 0)
    except (OSError, KeyError, TypeError):
        other = False
    if other:
        say("warning", "The queue belongs to another user of this machine. Steps wait for each other, but it can't stop or pause this user's. "
            "Better run all runners as one user: %slimits" % README)
    try:
        with open("/proc/self/cgroup") as f:
            unit = re.findall(r"/([^/\n]+\.service)(?=/|$)", f.read(), re.M)[-1]
        r = subprocess.run(["systemctl", "show", "-p", "OOMPolicy", unit], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, IndexError, subprocess.TimeoutExpired):
        return
    if unit.startswith("actions.runner.") and r.stdout.strip() == b"OOMPolicy=stop":
        say("notice", "If a build on this machine is killed because memory ran out, systemd stops this runner with it, and it stays offline. "
            "A few lines on the machine prevent that: %sthe-runner-goes-offline-when-memory-runs-out" % README)


def write(variable, line):
    with open(os.environ[variable], "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    if os.environ.get("JOB_CONTAINER"):
        fail("This job runs in a container. A queue in there would know nothing of the other runners' jobs.")
    if os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted":
        say("notice", "A runner hosted by GitHub has the machine to itself: there is nothing to wait for.")

    found = on_machine()
    if found:
        program, version, new = found[0], found[1], False
        if numbers(version) < FIRST_GOOD:
            say("warning", "loadcap %s is installed here. Before 0.6.0 a cancelled step could leave its build running: please upgrade it."
                % version)
    else:
        version = wanted()
        program, new = install(version)

    like_a_service()
    # loadcap gives its coordinator only a few variables of this step: not the job's secrets, and not RUNNER_TRACKING_ID, by which
    # the runner finds what it kills at the end of the job.
    if subprocess.run([program, "start"], stdin=subprocess.DEVNULL).returncode:
        fail("The queue does not run; the reason is above.")

    if found and WINDOWS:           # (Scoop's loadcap.exe works only in its own folder)
        folder = os.path.dirname(program)
    else:
        folder = link_folder()
        link(program, folder)
    write("GITHUB_PATH", folder)
    write("GITHUB_OUTPUT", "version=%s\ninstalled=%s" % (version, "true" if new else "false"))
    hints()
    print("loadcap %s (%s)" % (version, program), flush=True)


if __name__ == "__main__":
    main()
