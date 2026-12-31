"""python3 test_action.py: the action with a stand-in for loadcap, in a home of its own. Installs nothing. (.github/workflows/test.yml
does it with the real one.)"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import setup_loadcap as action

HERE = os.path.dirname(os.path.abspath(__file__))
STAND_IN = """#!/bin/sh
if [ "$1" = --version ]; then echo "loadcap %s"; exit 0; fi
echo "$@" >> "$HOME/calls"
if [ "$1" = status ]; then echo '{"jobs": [%s]}'; fi
exit %d
"""


def program(path, version="0.6.0", code=0, jobs=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(STAND_IN % (version, jobs, code))
    os.chmod(path, 0o755)
    return path


@unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
class Action(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = os.path.realpath(d.name)
        self.temp = os.path.join(self.home, "temp")
        os.mkdir(self.temp)
        self.env = {"HOME": self.home, "RUNNER_TEMP": self.temp, "RUNNER_OS": "Linux", "PATH": "/usr/bin:/bin", "LOADCAP_PORT": "9",
                    "GITHUB_PATH": os.path.join(self.home, "path"), "GITHUB_OUTPUT": os.path.join(self.home, "output")}
        self.link = os.path.join(self.temp, "loadcap-action", "loadcap")

    def step(self, **env):
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_loadcap.py")], env=dict(self.env, **env),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        return r.returncode, r.stdout.decode()

    def read(self, name):
        with open(os.path.join(self.home, name)) as f:
            return f.read()

    def test_uses_the_loadcap_that_is_there(self):
        there = program(os.path.join(self.home, "bin", "loadcap"))
        code, out = self.step(PATH=os.path.dirname(there) + ":/usr/bin:/bin")
        self.assertEqual(code, 0, out)
        self.assertEqual(os.readlink(self.link), there)
        self.assertEqual(self.read("calls"), "start\n")
        self.assertEqual(self.read("path"), os.path.dirname(self.link) + "\n")      # this folder, and not all of bin
        self.assertEqual(self.read("output"), "version=0.6.0\ninstalled=false\n")
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local")))

    def test_finds_it_outside_the_short_path_of_a_service(self):
        there = program(os.path.join(self.home, ".local", "bin", "loadcap"))
        code, out = self.step()
        self.assertEqual((code, os.readlink(self.link)), (0, there), out)

    def test_twice_in_one_job(self):
        there = program(os.path.join(self.home, ".local", "bin", "loadcap"))
        self.step()
        code, out = self.step(PATH=os.path.dirname(self.link) + ":/usr/bin:/bin")
        self.assertEqual((code, os.readlink(self.link)), (0, there), out)

    def test_warns_about_an_old_one(self):
        program(os.path.join(self.home, ".local", "bin", "loadcap"), "0.5.1")
        code, out = self.step()
        self.assertEqual(code, 0)
        self.assertIn("::warning title=loadcap::loadcap 0.5.1", out)

    def test_a_queue_that_does_not_start_fails_the_step(self):
        program(os.path.join(self.home, ".local", "bin", "loadcap"), code=1)
        code, out = self.step()
        self.assertEqual(code, 1)
        self.assertIn("::error title=loadcap::The queue does not run", out)
        self.assertFalse(os.path.lexists(self.link))

    def test_refuses_containers(self):
        code, out = self.step(JOB_CONTAINER="4f1c")
        self.assertEqual(code, 1)
        self.assertIn("::error", out)

    def install(self, result=True):
        """install() with a pip that only takes its time. -> how often it was called, what the callers got"""
        calls, got = [], []

        def call(*argv):
            calls.append(argv)
            if "pip" in argv and result:
                time.sleep(0.3)
                program(os.path.join(os.path.dirname(argv[0]), "loadcap"), action.wanted())
            return result

        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(action, "call", call):
            callers = [threading.Thread(target=lambda: got.append(action.install(action.wanted()))) for _ in range(3)]
            for c in callers:
                c.start()
            for c in callers:
                c.join()
        return calls, got

    def test_runners_that_come_at_once_install_it_once(self):
        calls, got = self.install()
        self.assertEqual(len(calls), 2)                     # venv and pip
        self.assertEqual(sorted(new for _, new in got), [False, False, True])
        self.assertEqual(len({path for path, _ in got}), 1)

    def after_an_update(self, running, jobs="", foreign=False):
        """The queue that runs has the version `running`. -> what the new loadcap was asked to do"""
        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"server": {"version": running, "pid": 1}}).encode())

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = os.path.join(self.home, ".local", "share", "loadcap-action", "0.8.0")
        new = program(os.path.join(env, "bin", "loadcap"), "0.8.0", jobs=jobs)
        with open(os.path.join(env, "bin", "python"), "w") as f:       # (it is asked whose process that is)
            f.write("#!/bin/sh\necho %s\n" % ("/usr/lib/python3" if foreign else os.path.join(env, "lib", "site-packages")))
        os.chmod(f.name, 0o755)
        with mock.patch.dict(os.environ, dict(self.env, LOADCAP_PORT=str(server.server_port)), clear=True):
            action.renew(new, "0.8.0")
        return self.read("calls").split("\n")[:-1] if os.path.exists(os.path.join(self.home, "calls")) else []

    def test_an_idle_queue_of_an_older_version_is_ended(self):
        self.assertEqual(self.after_an_update("0.6.2"), ["status --json", "shutdown"])

    def test_a_queue_with_jobs_goes_on(self):
        self.assertEqual(self.after_an_update("0.6.2", jobs="{}"), ["status --json"])

    def test_a_newer_queue_and_one_of_somebody_else_go_on(self):
        self.assertEqual(self.after_an_update("0.10.0"), [])
        self.assertEqual(self.after_an_update("0.6.2", foreign=True), [])

    def test_one_path_for_people_leads_to_the_newest(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            for version, leads_to in (("0.7.1", "0.7.1"), ("0.6.2", "0.7.1"), ("0.10.0", "0.10.0")):
                action.for_people(program(os.path.join(action.root(), version, "bin", "loadcap"), version), version)
                self.assertIn(leads_to, os.readlink(os.path.join(action.root(), "bin", "loadcap")))

    def test_a_broken_installation_is_made_anew(self):
        half = os.path.join(self.home, ".local/share/loadcap-action", action.wanted(), "bin", "loadcap")
        os.makedirs(os.path.dirname(half))
        os.symlink("/no/such/python", half)
        calls, got = self.install()
        self.assertEqual((len(calls), len(got)), (2, 3))

    def test_a_failed_installation_says_so(self):
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(action, "call", lambda *a: False), \
                mock.patch("builtins.print") as said, self.assertRaises(SystemExit):
            action.install(action.wanted())
        self.assertIn("python3-venv", str(said.call_args_list))



class Requirements(unittest.TestCase):
    def test_every_package_has_a_checksum(self):
        with open(os.path.join(HERE, "requirements.txt")) as f:
            text = f.read().replace("\\\n", " ")
        packages = [line for line in text.splitlines() if line[:1].isalpha()]
        self.assertGreater(len(packages), 10)
        self.assertEqual([p for p in packages if "--hash=sha256:" not in p], [])


if __name__ == "__main__":
    unittest.main()
