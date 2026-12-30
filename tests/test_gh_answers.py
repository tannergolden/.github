"""How the settings script calls gh, and what it takes from each answer: its status, its body, every
page of a list, and the reason a call failed."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_api import load
from fake_gh import FAKE_GH, route


class GhAnswers(unittest.TestCase):
    """The real Api class, run against the fake gh, which prints each answer as gh prints it with
    --include: the status line and headers, a blank line, then the body. An answer of 300 or more
    comes back for the caller to read, since gh exits 1 on it, while gh exiting 1 after a success,
    as where the transfer is cut off mid-body, raises rather than give a part of the body as the
    whole, with what gh says on one line. A listing reads 100 at a time until a page comes back
    short."""

    PATH = "repos/o/x/contents/.github/workflows/ci.yml?ref=main"
    OK = "HTTP/2.0 200 OK\nContent-Type: application/json; charset=utf-8\r\n\r\n"

    def setUp(self):
        self.m = load()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        gh = self.folder / "gh"
        gh.write_text(f"#!{sys.executable}\n{FAKE_GH}", encoding="utf-8")
        gh.chmod(0o755)
        env = {
            "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_LOG": str(self.folder / "gh.log"),
            "FAKE_GH_ROUTES": str(self.folder / "routes.json"),
        }
        patched = mock.patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)

    def answer(self, *routes):
        """Has the fake gh answer each call from the first of ROUTES it matches."""
        (self.folder / "routes.json").write_text(json.dumps(routes), encoding="utf-8")

    def calls(self):
        """Each call's arguments after gh api, with a body sent on standard input last."""
        log = (self.folder / "gh.log").read_text(encoding="utf-8")
        return [json.loads(line)[1:] for line in log.splitlines()]

    def call(self, printed, said, code, graphql=False):
        """Api.call, or where GRAPHQL Api.graphql, where gh prints PRINTED and SAID on stderr, and
        exits with CODE."""
        method = "POST" if graphql else "GET"
        self.answer(route("", printed, method=method, status=code, stderr=said))
        if graphql:
            return self.m.Api().graphql("{ viewer { login } }")
        return self.m.Api.call("GET", self.PATH, accept="application/vnd.github.raw+json")

    def test_a_body_cut_off_after_a_success_raises(self):
        printed = (
            "HTTP/2.0 200 OK\nContent-Type: application/vnd.github.raw+json\r\n\r\n"
            "on:\n  pull_request:\njobs:\n  t"
        )
        with self.assertRaisesRegex(RuntimeError, "^unexpected EOF$"):
            self.call(printed, "unexpected EOF\n", 1)

    def test_graphql_errors_raise_on_one_line(self):
        # gh says each error on a line of its own, and the log would run one that starts with ::
        # as a workflow command.
        printed = (
            "HTTP/2.0 200 OK\nContent-Type: application/json\r\n\r\n"
            '{"data":null,"errors":[{"message":"first problem"},{"message":"::warning::second"}]}'
        )
        with self.assertRaises(RuntimeError) as raised:
            self.call(printed, "gh: first problem\n::warning::second\n", 1, graphql=True)
        self.assertEqual(str(raised.exception), "gh: first problem ::warning::second")

    def test_an_answer_of_300_or_more_comes_back_to_read(self):
        printed = (
            'HTTP/2.0 404 Not Found\nContent-Type: application/json\r\n\r\n{"message":"Not Found"}'
        )
        self.assertEqual(
            self.call(printed, "gh: Not Found (HTTP 404)\n", 1), (404, {"message": "Not Found"})
        )

    def test_a_whole_answer_comes_back(self):
        printed = "HTTP/2.0 200 OK\nContent-Type: application/vnd.github.raw+json\r\n\r\n"
        self.assertEqual(self.call(printed + "on: push\n", "", 0), (200, "on: push\n"))
        self.assertEqual(self.call(printed, "", 0), (200, None))

    def test_a_call_gives_gh_its_method_path_header_and_body(self):
        # The fake prints its answer whatever gh is given, so the arguments are checked here.
        # Without --include, gh would print no status line, and no answer would read as a success.
        self.answer(route(r"^repos/o/x/labels/7$", self.OK + '{"id": 7}', method="PUT"))
        status, data = self.m.Api.call(
            "PUT", "repos/o/x/labels/7", {"name": "bug"}, accept="application/json"
        )
        self.assertEqual((status, data), (200, {"id": 7}))
        self.assertEqual(
            self.calls(),
            [
                [
                    "--method",
                    "PUT",
                    "--include",
                    "repos/o/x/labels/7",
                    "--header",
                    "Accept: application/json",
                    "--input",
                    "-",
                    '{"name": "bug"}',
                ]
            ],
        )

    def test_no_content_comes_back_with_no_body(self):
        printed = "HTTP/2.0 204 No Content\nDate: Fri, 18 Dec 2026 15:00:00 GMT\r\n\r\n"
        self.assertEqual(self.call(printed, "", 0), (204, None))

    def test_the_head_ends_at_its_first_blank_line(self):
        # gh ends the status line in LF, and each header and the blank line after them in CRLF,
        # while a file's body may hold a blank line of its own.
        printed = "HTTP/2.0 200 OK\nContent-Type: application/vnd.github.raw+json\r\n\r\n"
        body = "on: push\n\njobs:\n  test: {}\n"
        self.assertEqual(self.call(printed + body, "", 0), (200, body))

    def test_gh_failing_with_no_answer_raises_what_it_says_on_one_line(self):
        # No status line: gh failed before GitHub answered.
        with self.assertRaises(RuntimeError) as raised:
            self.call("", "error connecting to the API\ncheck the connection\n", 1)
        self.assertEqual(str(raised.exception), "error connecting to the API check the connection")
        with self.assertRaisesRegex(RuntimeError, "^gh failed with no response$"):
            self.call("", "", 1)

    def test_an_answer_with_no_status_line_reads_as_status_0(self):
        # As where gh runs without --include. No caller takes 0 for a success.
        self.assertEqual(self.call("[]", "", 0), (0, None))

    def test_a_full_page_is_followed_by_the_next(self):
        first, last = [{"id": n} for n in range(100)], [{"id": 100}]
        self.answer(
            route(r"^repos/o/x/labels\?per_page=100&page=1$", self.OK + json.dumps(first)),
            route(r"^repos/o/x/labels\?per_page=100&page=2$", self.OK + json.dumps(last)),
        )
        self.assertEqual(self.m.Api().pages("repos/o/x/labels"), first + last)
        self.assertEqual(len(self.calls()), 2)

    def test_a_page_that_fails_stops_the_listing_with_github_s_reason(self):
        # A path with a query of its own takes the page after an &.
        failed = (
            "HTTP/2.0 502 Bad Gateway\nContent-Type: application/json\r\n\r\n"
            '{"message": "Server Error"}'
        )
        self.answer(
            route(r"\?affiliation=all&per_page=100&page=1$", self.OK + json.dumps([{}] * 100)),
            route(r"\?affiliation=all&per_page=100&page=2$", failed, status=1),
        )
        with self.assertRaisesRegex(RuntimeError, "^listing failed with 502: Server Error$"):
            self.m.Api().pages("repos/o/x/collaborators?affiliation=all")

    def test_graphql_sends_its_query_and_variables_and_gives_the_data(self):
        self.answer(
            route(r"^graphql$", self.OK + '{"data": {"node": {"id": "R_1"}}}', method="POST")
        )
        query = "query($id: ID!) { node(id: $id) { id } }"
        self.assertEqual(self.m.Api().graphql(query, id="R_1"), {"node": {"id": "R_1"}})
        *_, body = self.calls()[0]
        self.assertEqual(json.loads(body), {"query": query, "variables": {"id": "R_1"}})


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
