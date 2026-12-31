"""Puts loadcap into the PATH of a job's later steps, and makes sure that its queue runs. A loadcap that is on the machine is used as
it is. Otherwise one is installed for the user of the runner, outside the runners' folders, because all of them share it."""
import fcntl
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIREMENTS = os.path.join(HERE, "requirements.txt")
FIRST_GOOD = (0, 6, 0)      # older ones don't end a build when GitHub cancels its step
# A runner that is a service often has a short PATH, without the folders that Homebrew, pipx and uv use
USUAL = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/home/linuxbrew/.linuxbrew/bin")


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
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode:
        print(r.stdout.decode("utf-8", "replace"), flush=True)
    return r.returncode == 0


def install(version):
    """-> (path, whether it was installed just now)"""
    root = os.path.expanduser("~/.local/share/loadcap-action")
    env = os.path.join(root, version)
    program = os.path.join(env, "bin", "loadcap")
    os.makedirs(root, exist_ok=True)
    # Two runners may come here at once. The lock goes with its process, also when a job is cancelled in the middle.
    with open(os.path.join(root, "lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if version_of(program) == version:      # (not when its Python has been removed, or the installation was broken off)
            return program, False
        print("loadcap is not on this machine: installing %s in %s" % (version, env), flush=True)
        shutil.rmtree(env, ignore_errors=True)
        python = os.path.join(env, "bin", "python")
        done = call(sys.executable, "-m", "venv", env) and \
            call(python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--only-binary", ":all:",
                 "--require-hashes", "-r", REQUIREMENTS)
        if not done or version_of(program) != version:
            shutil.rmtree(env, ignore_errors=True)
            fail("Could not install loadcap %s; the reason is above. On Debian and Ubuntu it is often the missing package python3-venv. "
                 "You can also install loadcap yourself: https://github.com/Ibrahem-al/loadcap#install" % version)
        return program, True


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


def write(variable, line):
    with open(os.environ[variable], "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    if os.environ.get("RUNNER_OS") not in ("macOS", "Linux"):
        fail("This action works on macOS and Linux only.")
    if os.environ.get("JOB_CONTAINER"):
        fail("This job runs in a container. A queue in there would know nothing of the other runners' jobs.")
    if os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted":
        say("notice", "A runner hosted by GitHub has the machine to itself: there is nothing to wait for.")

    found = on_machine()
    if found:
        program, version, new = found[0], found[1], False
        if tuple(int(n) for n in version.split(".")[:3]) < FIRST_GOOD:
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

    # A folder with this one name in it. Homebrew's whole folder in the PATH could change which node or make the job gets.
    folder = link_folder()
    os.makedirs(folder, exist_ok=True)
    link = os.path.join(folder, "loadcap")
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(program, link)
    write("GITHUB_PATH", folder)
    write("GITHUB_OUTPUT", "version=%s\ninstalled=%s" % (version, "true" if new else "false"))
    print("loadcap %s (%s)" % (version, program), flush=True)


if __name__ == "__main__":
    main()
