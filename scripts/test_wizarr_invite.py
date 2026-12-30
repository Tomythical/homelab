import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "wizarr_invite_test", Path(__file__).with_name("wizarr-invite-test.py")
)
invite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(invite)


class EdgeCheckTests(unittest.TestCase):
    def run_check(self, root_status=404, with_code=False):
        code = "test-invite-code"
        calls = []

        def request(host, port, address, path):
            calls.append(path)
            if path in invite.DENIED_PATHS:
                return (root_status if path == "/" else 404), [], b""
            if path == "/static/css/main.css":
                return 200, [], b"css"
            if path == "/j/" + code:
                return 200, [("Set-Cookie", "session=value; Secure; HttpOnly")], (
                    b'<form><input type="hidden" name="csrf_token" value="token">'
                    b'<input name="username"></form>'
                )
            return 404, [], b""

        args = ["test", "invite.example.org", "--asset", "/static/css/main.css"]
        if with_code:
            args.append("--valid-code-stdin")
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", args), patch.object(sys, "stdin", io.StringIO(code + "\n")), \
                patch.object(invite, "request", side_effect=request), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = invite.main()
        return result, calls, stdout.getvalue() + stderr.getvalue()

    def test_strict_edge_and_stdin_code(self):
        result, calls, output = self.run_check(with_code=True)
        self.assertEqual(result, 0)
        self.assertIn("/", calls)
        self.assertIn("/static/css/main.css", calls)
        self.assertIn("/j/test-invite-code", calls)
        self.assertNotIn("test-invite-code", output)

    def test_root_redirect_is_failure(self):
        result, _, output = self.run_check(root_status=302)
        self.assertEqual(result, 1)
        self.assertIn("edge did not return 404 (/, HTTP 302)", output)

    def test_cookie_requires_secure_and_httponly(self):
        self.assertFalse(invite.safe_cookie([("Set-Cookie", "session=x; HttpOnly")]))
        self.assertFalse(invite.safe_cookie([("Set-Cookie", "session=x; Secure")]))


if __name__ == "__main__":
    unittest.main()
