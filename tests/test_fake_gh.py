"""The fake gh the step tests run with: a call with --jq prints what gh would print from the JSON
the API sends, so each step's jq filter runs in its tests, and a call takes the method gh sends.
What it prints follows gh 2.89.0, which answered the same calls from a local server."""

import json
import shlex
import unittest

from fake_gh import route, run


def call(*args, answer, status=0, stderr="", **env):
    """Calls gh api with ARGS from a step with ENV, against a route that answers ANSWER. What gh
    prints on its standard output lands in the summary."""
    script = f'gh api {shlex.join(args)} >> "$GITHUB_STEP_SUMMARY"'
    return run(script, env, [route(r"^repos/owner/repo/", answer, status=status, stderr=stderr)])


class Jq(unittest.TestCase):
    def test_each_result_prints_as_gh_prints_it(self):
        # A string as it is, null as an empty line, a whole number with no point and any other to
        # two places, and an array or object as compact JSON, its keys sorted and <, > and &
        # escaped.
        answer = ["a<b>&c", None, 3, 1.5, True, {"b": 1, "a": "<x>"}, [1, "é"], "two\nlines"]
        result = call("repos/owner/repo/x", "--jq", ".[]", answer=answer)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            'a<b>&c\n\n3\n1.50\ntrue\n{"a":"\\u003cx\\u003e","b":1}\n[1,"é"]\ntwo\nlines\n',
        )
        self.assertEqual(
            call("repos/owner/repo/x", "-q", ".[0]", answer=answer).summary, "a<b>&c\n"
        )

    def test_the_filter_reads_the_step_s_environment(self):
        answer = [{"id": 4, "tag_name": "v1.1.0"}, {"id": 5, "tag_name": "v1.2.0"}]
        filter_ = ".[] | select(.tag_name == env.TAG) | .id"
        result = call("repos/owner/repo/releases", "--jq", filter_, answer=answer, TAG="v1.2.0")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.summary, "5\n")

    def test_a_paginated_call_runs_the_filter_on_each_page_on_its_own(self):
        pages = json.dumps([{"n": 1}, {"n": 2}]) + "\n" + json.dumps([{"n": 3}])
        result = call("--paginate", "repos/owner/repo/x", "--jq", "length", answer=pages)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.summary, "2\n1\n")
        result = call("repos/owner/repo/x", "--jq", "length", answer=pages)
        self.assertEqual(result.code, 1)
        self.assertIn("only a --paginate call reads pages", result.log)

    def test_an_answer_that_is_not_json_fails_the_call(self):
        # What a test once gave in place of the API's JSON: the filter's own output, or nothing.
        for answer in ("", "5\ttrue\t0\thttps://github.com/owner/repo\n", '["a"] x'):
            with self.subTest(answer=answer):
                result = call("repos/owner/repo/x", "--jq", ".", answer=answer)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.summary, "")
        self.assertIn(
            "unexpected end of JSON input", call("repos/owner/repo/x", "-q", ".", answer="").log
        )

    def test_a_filter_that_fails_on_the_answer_fails_the_call(self):
        result = call("repos/owner/repo/x", "--jq", "[.[].name]", answer=["status: ready"])
        self.assertEqual(result.code, 1)
        self.assertEqual(result.summary, "")

    def test_a_failed_call_prints_its_answer_unfiltered(self):
        # gh prints an error's body as it came, and its message on standard error.
        result = call(
            "repos/owner/repo/license",
            "--jq",
            ".license.spdx_id",
            answer='{"message":"Not Found"}',
            status=1,
            stderr="gh: Not Found (HTTP 404)\n",
        )
        self.assertEqual(result.code, 1)
        self.assertEqual(result.summary, '{"message":"Not Found"}')
        self.assertIn("gh: Not Found (HTTP 404)", result.log)

    def test_a_call_without_jq_prints_the_answer_as_it_came(self):
        result = call("repos/owner/repo/x", answer='[1, "<x>"]\n')
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.summary, '[1, "<x>"]\n')


class Method(unittest.TestCase):
    """gh sends the method after -X or --method. Without one, it sends POST where the call adds a
    parameter or sends a body with --input, and GET otherwise, so a route must name the method
    the real call sends."""

    def test_a_call_takes_the_method_gh_sends(self):
        rest = "repos/owner/repo/x"
        for args, method in (
            ((rest,), "GET"),
            ((rest, "--input", "-"), "POST"),
            (("graphql", "-f", "query={ viewer { login } }"), "POST"),
            ((rest, "-F", "count=2"), "POST"),
            ((rest, "--raw-field", "name=x"), "POST"),
            ((rest, "--field", "count=2"), "POST"),
            (("-X", "PATCH", rest, "-f", "name=x"), "PATCH"),
            (("--method", "GET", rest, "-f", "q=x"), "GET"),
        ):
            with self.subTest(args=args):
                # The route answers only the method gh sends, and the fake fails any other call.
                answer = route(r"^(repos/owner/repo/x|graphql)$", "{}", method=method)
                result = run(f"gh api {shlex.join(args)}", {}, [answer])
                self.assertEqual(result.code, 0, result.log)
                path = "graphql" if "graphql" in args else rest
                self.assertTrue(result.called(method, path), result.calls)


if __name__ == "__main__":
    unittest.main()
