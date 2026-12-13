import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    "procscan", Path(__file__).with_name("container-process-ioc-scan.py"))
procscan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(procscan)


class ClassifyTests(unittest.TestCase):
    def test_millenion_miner_chain_is_detected(self):
        self.assertEqual(procscan.classify("/memfd:kworkerd (deleted)", "redis-se", "redis-server re", True),
                         ["memfd_exe", "miner_name"])
        self.assertEqual(procscan.classify("/var/tmp/.guard", "[kworker/u16:2]", "kworker/u16:2", True),
                         ["tmp_exe", "kthread_masquerade"])
        self.assertEqual(procscan.classify("/var/lib/.kworkerd/.d/tor", "kworker -f .c", "kworker", True),
                         ["hidden_system_dir", "kthread_masquerade", "miner_name", "tor_in_container"])

    def test_normal_processes_are_clean(self):
        cases = [
            ("/nix/store/abc-nodejs-22.11.0/bin/node", "next-server (v15.5.29)", "next-server (v1", True),
            ("/usr/sbin/apache2", "apache2 -DFOREGROUND", "apache2", True),
            ("/usr/bin/python3.12 (deleted)", "/usr/bin/python3 /usr/share/unattended-upgrades/x", "python3", False),
            ("/root/.vscode-server/bin/node", "node server.js", "node", False),
            ("/usr/local/bin/redis-server", "redis-server *:6379", "redis-server", True),
        ]
        for exe, cmdline, comm, in_container in cases:
            with self.subTest(exe=exe):
                self.assertEqual(procscan.classify(exe, cmdline, comm, in_container), [])

    def test_tor_on_host_is_not_container_rule(self):
        self.assertEqual(procscan.classify("/usr/bin/tor", "tor", "tor", False), [])


if __name__ == "__main__":
    unittest.main()
