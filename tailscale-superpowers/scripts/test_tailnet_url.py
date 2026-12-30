import contextlib
import importlib.machinery
import io
import json
import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock


SCRIPT = pathlib.Path(__file__).with_name("tailnet-url")
tailnet_url = importlib.machinery.SourceFileLoader("tailnet_url", str(SCRIPT)).load_module()


class App(BaseHTTPRequestHandler):
    health_status = 200

    def do_GET(self):
        if self.path == "/api/health":
            self.send_response(self.health_status)
        elif self.path == "/":
            self.send_response(307)
            self.send_header("Location", "https://unserved.example.ts.net:3421/")
        elif self.path == "/docs":
            self.send_response(301)
            self.send_header("Location", "/docs/")
        elif self.path == "/alias":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/docs/")
        elif self.path == "/canonical" and self.headers.get("Host", "").startswith("127.0.0.1:"):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/canonical")
        elif self.path == "/canonical":
            self.send_response(200)
        elif self.path in ("/docs/", "/dashboard", "/ready"):
            self.send_response(200)
        else:
            self.send_response(404)
        self.end_headers()

    def log_message(self, *_args):
        pass


class TailnetUrlTest(unittest.TestCase):
    def setUp(self):
        App.health_status = 200
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), App)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.base = f"https://home.example.ts.net:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def run_script(self, path, responses, health_path=None):
        real_probe = tailnet_url.probe
        commands = []
        checks = []

        def probe(url):
            checks.append(url)
            if url.startswith(self.base):
                return responses.get(url[len(self.base):], (404, None))
            return real_probe(url)

        def tailscale(*args):
            commands.append(args)
            if args == ("status", "--json"):
                return json.dumps({"Self": {"DNSName": "home.example.ts.net."}})
            if args == ("serve", "status", "--json"):
                return "{}"
            return ""

        argv = ["tailnet-url", str(self.port), path]
        if health_path:
            argv.append(health_path)
        output = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(tailnet_url, "probe", side_effect=probe), \
                mock.patch.object(tailnet_url, "tailscale", side_effect=tailscale), \
                contextlib.redirect_stdout(output):
            tailnet_url.main()
        return output.getvalue().strip(), commands, checks

    def test_tailnet_redirect_uses_nonredirecting_health(self):
        self.assertEqual(tailnet_url.probe(f"http://127.0.0.1:{self.port}/")[0], 307)
        output, commands, checks = self.run_script("/", {
            "/": (307, "https://auth.example.com/login"),
            "/api/health": (200, None),
        })
        self.assertEqual(output, self.base + "/")
        self.assertIn(self.base + "/api/health", checks)
        self.assertIn(("serve", "--bg", f"--https={self.port}", f"http://127.0.0.1:{self.port}"), commands)

    def test_same_origin_directory_redirect_needs_no_health_endpoint(self):
        App.health_status = 404
        output, _, checks = self.run_script("/docs", {
            "/docs": (301, "/docs/"),
            "/docs/": (200, None),
        })
        self.assertEqual(output, self.base + "/docs")
        self.assertNotIn(self.base + "/api/health", checks)

    def test_localhost_alias_redirect_stays_on_loopback(self):
        App.health_status = 404
        output, _, checks = self.run_script("/alias", {
            "/alias": (302, "/docs/"),
            "/docs/": (200, None),
        })
        self.assertEqual(output, self.base + "/alias")
        self.assertIn(f"http://localhost:{self.port}/docs/", checks)

    def test_canonical_loopback_host_does_not_loop(self):
        App.health_status = 404
        output, _, checks = self.run_script("/canonical", {
            "/canonical": (200, None),
        })
        self.assertEqual(output, self.base + "/canonical")
        self.assertIn(f"http://localhost:{self.port}/canonical", checks)

    def test_equivalent_default_https_port_is_same_origin(self):
        url = "https://EXAMPLE.ts.net/docs"
        with mock.patch.object(tailnet_url, "probe", side_effect=[
            (301, "https://example.ts.net:443/docs/"), (200, None),
        ]) as probe:
            self.assertEqual(tailnet_url.same_origin_destination(url), "https://example.ts.net:443/docs/")
        self.assertEqual(probe.call_count, 2)

    def test_requested_served_path_404_fails_even_when_health_passes(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
            self.run_script("/", {"/": (404, None), "/api/health": (200, None)})

    def test_served_only_same_origin_redirect_is_accepted(self):
        output, _, checks = self.run_script("/dashboard", {
            "/dashboard": (302, "/dashboard/"),
            "/dashboard/": (200, None),
        })
        self.assertEqual(output, self.base + "/dashboard")
        self.assertIn(self.base + "/dashboard/", checks)

    def test_local_same_origin_and_served_external_redirect_uses_health_path(self):
        output, _, checks = self.run_script("/docs", {
            "/docs": (302, "https://auth.example.com/login"),
            "/ready": (200, None),
        }, "/ready")
        self.assertEqual(output, self.base + "/docs")
        self.assertIn(f"http://127.0.0.1:{self.port}/ready", checks)
        self.assertIn(self.base + "/ready", checks)

    def test_redirecting_health_fails_before_sharing(self):
        App.health_status = 307
        with mock.patch.object(sys, "argv", ["tailnet-url", str(self.port)]), \
                mock.patch.object(tailnet_url, "tailscale") as tailscale:
            with self.assertRaisesRegex(RuntimeError, "health path .* must return 2xx"):
                tailnet_url.main()
        tailscale.assert_not_called()


if __name__ == "__main__":
    unittest.main()
