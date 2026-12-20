"""Exercise seller checks, polling and reports without any network traffic."""
import unittest

import httpx

from app.trendyol import TrendyolClient, TrendyolError


class QuestionPages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        transport = httpx.MockTransport(lambda req: httpx.Response(self.status, content=self.body))
        http = httpx.AsyncClient(transport=transport)
        self.addAsyncCleanup(http.aclose)
        self.client = TrendyolClient("1234", "KEY", "SECRET", client=http)
        self.status = 200

    async def test_empty_and_populated_pages(self):
        self.body = b'{"content":[]}'
        self.assertEqual(await self.client.check(), 0)
        self.body = b'{"content":[{"id":"12"},{"id":13}]}'
        self.assertEqual(await self.client.check(), 2)

    async def test_invalid_responses_cannot_verify_a_store(self):
        for status, body in [
            (204, b""), (302, b'{"content":[]}'), (200, b"<html>SECRET</html>"),
            (200, b'{"error":"SECRET"}'), (200, b'[]'), (200, b'{"content":null}'),
            (200, b'{"content":{}}'), (200, b'{"content":[{"id":42},null]}'),
            (200, b'{"content":[{"id":"SECRET"}]}'),
            (200, b'{"content":[{"id":42,"creationDate":"SECRET"}]}'),
        ]:
            with self.subTest(status=status, body=body):
                self.status, self.body = status, body
                with self.assertRaises(TrendyolError) as exc:
                    await self.client.check()
                self.assertFalse(exc.exception.auth_failed)
                self.assertNotIn("SECRET", str(exc.exception))

    async def test_invalid_history_is_not_reported_as_empty(self):
        self.body = b'{}'
        with self.assertRaises(TrendyolError):
            await self.client.answered_questions()
        with self.assertRaises(TrendyolError):
            await self.client.questions_between(1000, 2000)
