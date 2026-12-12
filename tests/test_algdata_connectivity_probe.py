import unittest

from scripts.probe_algdata_connectivity import classify


class AlgdataConnectivityProbeTests(unittest.TestCase):
    def test_classifies_dns_failure(self):
        self.assertEqual(classify({"dns": {"ok": False}}), "dns_failure")

    def test_classifies_tcp_failure_after_dns(self):
        self.assertEqual(classify({"dns": {"ok": True}, "tcp": {"ok": False}}),
                         "tcp_failure_after_dns")

    def test_classifies_tls_failure_after_tcp(self):
        self.assertEqual(classify({"dns": {"ok": True}, "tcp": {"ok": True},
                                   "tls": {"ok": False}}),
                         "tls_failure_after_tcp")

    def test_classifies_http_failure_after_tls(self):
        self.assertEqual(classify({"dns": {"ok": True}, "tcp": {"ok": True},
                                   "tls": {"ok": True}, "http": {"ok": False}}),
                         "http_failure_after_tls")

    def test_distinguishes_browser_failure_from_transport_success(self):
        self.assertEqual(classify({"dns": {"ok": True}, "tcp": {"ok": True},
                                   "tls": {"ok": True}, "http": {"ok": True},
                                   "browser": {"ok": False}}),
                         "browser_failure_after_http_success")

    def test_classifies_full_reachability(self):
        self.assertEqual(classify({"dns": {"ok": True}, "tcp": {"ok": True},
                                   "tls": {"ok": True}, "http": {"ok": True},
                                   "browser": {"ok": True}}), "reachable")


if __name__ == "__main__":
    unittest.main()
