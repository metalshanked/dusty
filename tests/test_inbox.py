import json
import unittest

from fastapi import HTTPException

from dusty.inbox import clear_messages, message_ids, summary


class FakeInbox:
    """Exercise both the arguments used to sign requests and the bytes sent."""

    def __init__(self):
        self.rows = {
            ("SYSTEM", None): list(range(1, 26)),
            ("SHARE", None): [26],
            ("WARNING", "dock"): [27],
            ("NOTIFICATION", "vac"): [28],
            ("MARKETING", None): [29],
        }
        self.writes = []
        self.keep_messages = False
        self.fail_batch = None
        self.arriving = None
        self.stuck_page = False

    def account(self):
        return self, "owner"

    async def devices(self):
        return [{"duid": "vac"}]

    def _rriot_request(self, user, path, params=None, body=None, extra_headers=None):
        assert user == "owner"
        self.signed = (path, params, body)
        return self

    async def request(self, method, path, params=None, data=None):
        assert self.signed == (path, params, json.loads(data) if data is not None else None)
        if path == "/user/inbox/latest/detail" and method == "GET":
            return {"success": True, "result": [{"trigger": "WARNING", "duid": "dock"}]}
        if path == "/user/inbox" and method == "GET":
            rows = self.rows.get((params["type"], params.get("duid")), [])
            offset = 0 if self.stuck_page else int(params["offset"])
            batch = rows[offset:offset + int(params["limit"])]
            return {"success": True, "result": {"list": [{"id": i} for i in batch]}}
        assert (method, path) == ("POST", "/user/inbox/delete")
        ids = json.loads(data)
        assert ids and all(isinstance(i, str) for i in ids)
        self.writes.append(ids)
        if len(self.writes) == self.fail_batch:
            return {"success": False}
        if not self.keep_messages:
            for rows in self.rows.values():
                rows[:] = [i for i in rows if str(i) not in ids]
        if self.arriving:
            self.rows[("SYSTEM", None)].append(self.arriving)
            self.arriving = None
        return {"success": True}


class InboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.cloud = FakeInbox()
        self.preview = summary(await message_ids(self.cloud))

    async def clear(self):
        return await clear_messages(self.cloud, self.preview["revision"])

    async def test_paged_inbox_and_concurrent_arrival(self):
        self.assertEqual(self.preview["count"], 28)
        self.cloud.arriving = 30
        self.assertEqual(await self.clear(), {"cleared": 28, "remaining": 1})
        self.assertEqual(set(sum(self.cloud.writes, [])), {str(i) for i in range(1, 29)})
        self.assertEqual(self.cloud.rows[("MARKETING", None)], [29])

    async def test_changed_preview_and_empty(self):
        self.cloud.rows.clear()
        with self.assertRaises(HTTPException) as failure:
            await self.clear()
        self.assertEqual(failure.exception.status_code, 409)
        self.preview = summary(await message_ids(self.cloud))
        self.assertEqual(await self.clear(), {"cleared": 0, "remaining": 0})
        self.assertEqual(self.cloud.writes, [])

    async def test_unconfirmed_write(self):
        self.cloud.keep_messages = True
        with self.assertRaisesRegex(HTTPException, "still lists 28"):
            await self.clear()

    async def test_partial_failure_can_be_retried(self):
        self.cloud.fail_batch = 2
        with self.assertRaisesRegex(HTTPException, "Some messages may have cleared"):
            await self.clear()
        self.preview = summary(await message_ids(self.cloud))
        self.assertEqual(self.preview["count"], 8)
        self.assertEqual(await self.clear(), {"cleared": 8, "remaining": 0})

    async def test_incomplete_or_repeated_page_cannot_clear(self):
        self.cloud.stuck_page = True
        with self.assertRaisesRegex(HTTPException, "during paging"):
            await self.clear()
        self.cloud.stuck_page = False
        self.cloud.rows[("WARNING", "dock")] = [None]
        with self.assertRaisesRegex(HTTPException, "usable ID"):
            await self.clear()
        self.assertEqual(self.cloud.writes, [])
