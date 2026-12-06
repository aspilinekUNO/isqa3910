import json
import unittest

import requests

from tree_tools.verify_resource_links import (
    load_targets,
    render_report,
    summarize,
    verify_url,
)


class FakeCookies:
    def clear(self):
        return None


class FakeResponse:
    def __init__(self, status, headers=None, body=b""):
        self.status_code = status
        self.headers = headers or {}
        self.body = body
        self.closed = False

    def iter_content(self, chunk_size):
        for start in range(0, len(self.body), chunk_size):
            yield self.body[start : start + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, replies):
        self.replies = list(replies)
        self.cookies = FakeCookies()
        self.trust_env = False
        self.calls = []
        self.closed = False

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def close(self):
        self.closed = True


def public_resolver(host, port):
    return ["8.8.8.8"]


class VerifyResourceLinksTests(unittest.TestCase):
    def verify(self, replies, url="https://www.mpsomaha.org/resource"):
        session = FakeSession(replies)
        result = verify_url(
            url,
            candidate_id="CAND-123",
            session=session,
            resolver=public_resolver,
            timeout=1,
        )
        return result, session

    def test_follows_redirects_and_samples_final_page(self):
        result, session = self.verify(
            [
                FakeResponse(302, {"Location": "/destination"}),
                FakeResponse(200, {"Content-Type": "text/html"}),
                FakeResponse(
                    200,
                    {"Content-Type": "text/html; charset=utf-8"},
                    b"<!doctype html><html><body>Current resource page</body></html>",
                ),
            ]
        )

        self.assertEqual(result["verification_state"], "reachable")
        self.assertEqual(
            result["final_url"],
            "https://www.mpsomaha.org/destination",
        )
        self.assertEqual([call[0] for call in session.calls], ["HEAD", "HEAD", "GET"])
        self.assertTrue(all(call[2]["allow_redirects"] is False for call in session.calls))

    def test_403_is_access_restricted(self):
        result, _session = self.verify(
            [
                FakeResponse(403),
                FakeResponse(403, {"Content-Type": "text/html"}, b"Access denied"),
            ]
        )

        self.assertEqual(result["verification_state"], "access_restricted")
        self.assertTrue(result["authentication_or_sharing_may_be_required"])
        self.assertFalse(result["destination_reachable"])
        rendered = render_report(
            {"summary": summarize([result]), "results": [result]}
        )
        self.assertIn("| False | True |", rendered)

    def test_login_page_with_http_200_is_not_reported_as_reachable(self):
        result, _session = self.verify(
            [
                FakeResponse(200, {"Content-Type": "text/html"}),
                FakeResponse(
                    200,
                    {"Content-Type": "text/html"},
                    b"<!doctype html><html><body>Sign in to continue. You need access.</body></html>",
                ),
            ],
            url="https://docs.google.com/document/d/example/view",
        )

        self.assertEqual(result["verification_state"], "access_restricted")
        self.assertEqual(result["response_kind"], "login_page")
        self.assertTrue(result["authentication_or_sharing_may_be_required"])

    def test_google_viewer_shell_is_inconclusive_even_when_page_returns_200(self):
        result, _session = self.verify(
            [
                FakeResponse(200, {"Content-Type": "text/html"}),
                FakeResponse(
                    200,
                    {"Content-Type": "text/html"},
                    b"<!doctype html><html><body>Google document viewer shell</body></html>",
                ),
            ],
            url="https://docs.google.com/document/d/example/view",
        )

        self.assertEqual(result["verification_state"], "inconclusive")
        self.assertTrue(result["destination_reachable"])
        self.assertIsNone(result["authentication_or_sharing_may_be_required"])
        self.assertEqual(result["diagnostic_code"], "google_viewer_content_not_verified")

    def test_pdf_download_requires_a_recognized_file_signature(self):
        result, session = self.verify(
            [
                FakeResponse(200, {"Content-Type": "application/pdf"}),
                FakeResponse(
                    206,
                    {"Content-Type": "application/pdf"},
                    b"%PDF-1.7\nsample document bytes",
                ),
            ],
            url="https://www.mpsomaha.org/resource.pdf",
        )

        self.assertEqual(result["verification_state"], "reachable")
        self.assertEqual(result["response_kind"], "actual_resource")
        self.assertFalse(result["resource_identity_verified"])
        self.assertNotIn("sample document bytes", json.dumps(result))
        self.assertEqual(
            session.calls[-1][2]["headers"]["Range"],
            "bytes=0-4095",
        )

    def test_office_download_signature_is_recognized(self):
        result, _session = self.verify(
            [
                FakeResponse(
                    200,
                    {
                        "Content-Type": (
                            "application/vnd.openxmlformats-officedocument."
                            "wordprocessingml.document"
                        )
                    },
                ),
                FakeResponse(
                    206,
                    {
                        "Content-Type": (
                            "application/vnd.openxmlformats-officedocument."
                            "wordprocessingml.document"
                        )
                    },
                    b"PK\x03\x04office file sample",
                ),
            ],
            url="https://www.mpsomaha.org/resource.docx",
        )

        self.assertEqual(result["verification_state"], "reachable")
        self.assertEqual(result["content_type"], "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    def test_failed_requests_are_request_failed(self):
        result, _session = self.verify(
            [requests.Timeout(), requests.ConnectionError()]
        )

        self.assertEqual(result["verification_state"], "request_failed")
        self.assertFalse(result["destination_reachable"])

    def test_initial_private_ip_is_rejected_without_network_request(self):
        session = FakeSession([])
        result = verify_url(
            "http://127.0.0.1/admin",
            session=session,
            resolver=public_resolver,
        )

        self.assertEqual(result["verification_state"], "request_failed")
        self.assertEqual(result["diagnostic_code"], "public_destination_rejected")
        self.assertEqual(session.calls, [])

    def test_redirect_to_private_ip_is_rejected_before_requesting_it(self):
        session = FakeSession(
            [FakeResponse(302, {"Location": "http://127.0.0.1/private"})]
        )
        result = verify_url(
            "https://www.mpsomaha.org/resource",
            session=session,
            resolver=public_resolver,
        )

        self.assertEqual(result["verification_state"], "request_failed")
        self.assertEqual(len(session.calls), 1)

    def test_hostname_resolving_to_private_ip_is_rejected(self):
        session = FakeSession([])
        result = verify_url(
            "https://internal.example/resource",
            session=session,
            resolver=lambda _host, _port: ["10.0.0.8"],
        )

        self.assertEqual(result["verification_state"], "request_failed")
        self.assertEqual(session.calls, [])

    def test_credential_query_parameters_are_not_requested_or_reported(self):
        session = FakeSession([])
        result = verify_url(
            "https://www.mpsomaha.org/resource?access_token=secret",
            session=session,
            resolver=public_resolver,
        )

        self.assertEqual(result["verification_state"], "request_failed")
        self.assertEqual(session.calls, [])
        self.assertNotIn("secret", json.dumps(result))
        self.assertIn("[REDACTED]", result["original_url"])

    def test_target_selection_uses_approved_decisions_by_default(self):
        candidates = {
            "candidates": [
                {
                    "candidate_id": "CAND-A",
                    "source_url": "https://example.org/a",
                    "title": "Resource A",
                    "document_type": "md_page",
                },
                {
                    "candidate_id": "CAND-B",
                    "source_url": "https://example.org/b",
                    "title": "Resource B",
                    "document_type": "md_page",
                },
            ]
        }
        decisions = {
            "decisions": {
                "CAND-A": {"status": "approved"},
                "CAND-B": {"status": "pending"},
            }
        }
        catalog = {"resources": []}

        approved = load_targets(candidates, decisions, catalog)
        all_candidates = load_targets(
            candidates, decisions, catalog, all_candidates=True
        )

        self.assertEqual([target["candidate_id"] for target in approved], ["CAND-A"])
        self.assertEqual(len(all_candidates), 2)


if __name__ == "__main__":
    unittest.main()
