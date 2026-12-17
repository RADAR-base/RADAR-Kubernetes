"""Run with: python3 test/test_migrate_consent.py"""
import copy
import importlib.machinery
import importlib.util
import json
import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True
path = str(pathlib.Path(__file__).parent.parent / "bin" / "migrate-consent")
loader = importlib.machinery.SourceFileLoader("migrate_consent", path)
module = importlib.util.module_from_spec(importlib.util.spec_from_loader("migrate_consent", loader))
loader.exec_module(module)

SIGNED = {"data": True, "first_name": "Ada", "signature": "sig"}


def person(id, projects, metadata):
    return {"id": id, "traits": {"email": f"{id}@example.org", "projects": projects}, "metadata_admin": metadata}


def seed():
    return [
        person("none", [{"id": "s1", "consent": SIGNED}], None),
        person("other", [{"id": "s1", "consent": SIGNED}], {"mp": 1}),
        person("tasks", [{"id": "a/b~c", "consent": SIGNED}, {"id": "s2", "consent": SIGNED}],
               {"mp": 1, "study": {"a/b~c": {"status": "active", "tasks": {"t": 1}}}}),
        person("done", [{"id": "s1", "consent": SIGNED}], {"study": {"s1": {"consent": {"data": False}}}}),
        person("odd", [{"id": "s1", "consent": SIGNED}], {"study": "text"}),
        person("noconsent", [{"id": "s1"}], None),
        {"id": "staff", "traits": {"email": "staff@example.org"}},
    ]


class FakeKratos(BaseHTTPRequestHandler):
    store, writes = [], []

    def find(self):
        return next(i for i in self.store if i["id"] == urlsplit(self.path).path.split("/")[-1])

    def reply(self, body, link=None):
        self.send_response(200)
        if link:
            self.send_header("Link", link)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/admin/identities":
            return self.reply(self.find())
        start = int(parse_qs(url.query).get("page_token", ["0"])[0])  # pages of two
        more = start + 2 < len(self.store)
        self.reply(self.store[start:start + 2],
                   f'</admin/identities?page_size=2&page_token={start + 2}>; rel="next"' if more else None)

    def do_PATCH(self):
        identity = self.find()
        (op,) = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert op["op"] == "add"
        *parents, last = [p.replace("~1", "/").replace("~0", "~") for p in op["path"].split("/")[1:]]
        target = identity
        for parent in parents:
            target = target[parent]
        target[last] = op["value"]
        self.writes.append(identity["id"])
        self.reply(identity)

    def log_message(self, *args):
        pass


class MigrateConsentTest(unittest.TestCase):
    def setUp(self):
        FakeKratos.store, FakeKratos.writes, self.lines = seed(), [], []
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeKratos)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}/admin"

    def run_script(self, apply):
        return module.migrate(self.base, apply, self.lines.append)

    def test_dry_run_writes_nothing(self):
        counts = self.run_script(False)
        self.assertEqual((counts["identities"], counts["to_copy"], counts["copied"]), (7, 4, 0))
        self.assertEqual((FakeKratos.store, FakeKratos.writes), (seed(), []))

    def test_apply_copies_once_and_keeps_everything_else(self):
        counts = self.run_script(True)
        self.assertEqual((counts["copied"], counts["different"], counts["failed"]), (4, 1, 1))
        expected = copy.deepcopy(seed())
        expected[0]["metadata_admin"] = {"study": {"s1": {"consent": SIGNED}}}
        expected[1]["metadata_admin"] = {"mp": 1, "study": {"s1": {"consent": SIGNED}}}
        expected[2]["metadata_admin"]["study"]["a/b~c"]["consent"] = SIGNED
        expected[2]["metadata_admin"]["study"]["s2"] = {"consent": SIGNED}
        self.assertEqual(FakeKratos.store, expected)

        FakeKratos.writes.clear()
        self.assertEqual(self.run_script(True)["copied"], 0)
        self.assertEqual(FakeKratos.writes, [])
        for secret in ("Ada", "sig", "example.org"):
            self.assertNotIn(secret, "\n".join(self.lines))


if __name__ == "__main__":
    unittest.main()
