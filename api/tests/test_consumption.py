"""Offline provider receipts, account limits and admin reporting."""
import _test_env  # noqa: F401

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Base, sqlite_pragmas
from app.errors import CodedError
from app.models import Business, ImageUsage, MediaAllowance, MediaAttempt, ModelUsage, Strategy, User
from app.services import backoffice, gemini, media_allowances as caps, model_usage as usage, openai_text


class ConsumptionTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = sqlite_pragmas(create_engine(f"sqlite:///{Path(tmp) / 'test.sqlite'}",
                                                   connect_args={"check_same_thread": False}))
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.db = self.enterContext(Session(self.engine, expire_on_commit=False))
        self.user = User(full_name="Tester", email="tester@example.com", trial_started_at=datetime.utcnow() - timedelta(hours=1))
        self.stranger = User(full_name="Tester", email="other@example.com")
        self.db.add_all([self.user, self.stranger])
        self.db.flush()
        self.a, self.b = [Business(user_id=self.user.id, name=name) for name in ("Store", "Services")]
        self.db.add_all([self.a, self.b])
        self.db.flush()
        self.plan = Strategy(business_id=self.a.id, year=2027, month=4, roadmap_json=json.dumps(
            {"roadmap": {"posts": [{"uid": "p1", "caption": "SECRET-COPY"}, {"uid": "p2"}]}}))
        self.db.add(self.plan)
        self.db.commit()

    def test_upgrade_is_repeatable_and_keeps_legacy_spend(self):
        from app import db as database
        self.db.add(ModelUsage(business_id=self.a.id, model="old", est_cost_usd=.42))
        self.db.commit()
        with self.engine.begin() as conn:
            for table, fields in {
                "media_attempts": ("campaign_month", "post_uid", "operation", "basis", "input_tokens", "output_tokens", "seconds"),
                "model_usage": ("attempt_id",), "image_usage": ("attempt_id",), "payments": ("live",),
            }.items():
                for field in fields:
                    conn.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN {field}")
        with patch.object(database, "engine", self.engine):
            database.migrate_db()
            database.migrate_db()
        detail = backoffice.account_detail(self.db, self.user)
        self.assertEqual(detail["cost_this_month_usd"], .42)
        self.assertEqual(detail["campaign_costs"][0]["campaign"], "")

    def test_linked_calls_once_and_account_isolation(self):
        with usage.attributed(self.a.id, self.engine):
            with usage.activity("plan", self.plan), usage.metered("gpt-6.1-sol", output=300) as receipt:
                receipt["usage"] = dict(prompt_tokens=1000, output_tokens=90, thinking_tokens=10)
            with usage.activity("image", self.plan, "p2"):
                ticket = caps.reserve(self.db, self.a.id, kind="image", key="private",
                                      provider="muse", model="muse-image-2.0", ceiling=10000)
                caps.settle(self.db, ticket, state="succeeded", cost_usd=.01, provider_ref="SECRET-REF")
                caps.settle(self.db, ticket, state="succeeded", cost_usd=.02)
                self.db.add(ImageUsage(business_id=self.a.id, model="muse-image-2.0", provider="muse",
                                       post_uid="p2", est_cost_usd=.01, attempt_id=ticket))
                self.db.commit()
            with usage.activity("polish", self.plan, "p1"), usage.metered("whisper-1", audio_seconds=7.6) as r:
                r["audio"] = True
            with usage.metered("gpt-6.1-sol", output=50) as r:
                r["usage"] = dict(prompt_tokens=1000)
        self.db.add(ImageUsage(business_id=self.b.id, provider="muse", model="legacy", est_cost_usd=.01))
        self.db.commit()
        detail = backoffice.account_detail(self.db, self.user)
        self.assertEqual(self.db.query(ModelUsage).count(), 2)
        self.assertEqual(detail["cost_this_month_usd"], .0258)
        cell = detail["costs"][0]
        self.assertEqual((cell["image_calls"], cell["audio_calls"], cell["model_calls"]), (2, 1, 2))
        groups = detail["campaign_costs"]
        self.assertAlmostEqual(sum(g["total_usd"] for g in groups), .0258)
        campaign = next(g for g in groups if g["campaign"] == "2027-04")
        self.assertEqual(campaign["total_usd"], .0138)
        self.assertEqual({i["number"]: i["cost_usd"] for i in campaign["items"]},
                         {None: .003, 1: .0008, 2: .01})
        self.assertEqual(sum(i["input_tokens"] for i in campaign["items"]), 1000)
        self.assertEqual(sum(i["output_tokens"] for i in campaign["items"]), 100)
        self.assertEqual(sum(i["seconds"] for i in campaign["items"]), 8)
        self.assertEqual(backoffice.list_accounts(self.db, sort="cost")[0]["id"], self.user.id)
        self.assertNotIn("SECRET", json.dumps(detail))
        self.assertEqual(backoffice.account_detail(self.db, self.stranger)["campaign_costs"], [])
        self.assertEqual({r["id"]: r["cost_this_month_usd"] for r in backoffice.list_accounts(self.db)},
                         {self.user.id: .0258, self.stranger.id: 0})

    def test_racing_workspaces_share_money_cap_before_dispatch(self):
        def call(business):
            try:
                with usage.attributed(business, self.engine), usage.metered("whisper-1", audio_seconds=8) as r:
                    r["audio"] = True
                return "paid"
            except CodedError as exc:
                return exc.code
        with patch.dict(caps.ASSISTANT_POLICY, trial=(100, 200, 900)), ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(call, [self.a.id, self.b.id] * 3))
        self.assertEqual(results.count("paid"), 1)
        self.assertEqual(results.count("assistant_allowance_exhausted"), 5)
        self.assertEqual(self.db.query(MediaAttempt).count(), 1)

    def test_unknown_keeps_hold_rejection_releases_only_unit(self):
        with usage.attributed(self.a.id, self.engine), patch.dict(caps.ASSISTANT_POLICY, trial=(10, 2, 100000)):
            with self.assertRaises(TimeoutError), usage.metered("gpt-6-luna", output=100):
                raise TimeoutError()
            with usage.metered("gpt-6-luna", output=100) as r:
                r["rejected"] = True
            with self.assertRaises(CodedError), usage.metered("gpt-6-luna", output=100):
                self.fail("reached provider after attempt limit")
            detail = backoffice.account_detail(self.db, self.user)
            cell = detail["costs"][0]
            self.assertEqual((cell["pending"], cell["failed"], cell["total_usd"]), (1, 1, 0))
            budget = next(b for b in detail["budget"]["buckets"] if b["kind"] == "assistant")
            self.assertEqual((budget["reserved"], budget["attempts"], budget["used"]), (1, 2, 0))
            self.assertGreater(cell["held_usd"], 0)
            self.assertEqual(budget["held_usd"], cell["held_usd"])

    def test_unpriced_and_preexisting_spend_block_dispatch(self):
        self.db.add(ModelUsage(business_id=self.a.id, model="old", est_cost_usd=1.9999))
        self.db.commit()
        with usage.attributed(self.b.id, self.engine):
            for model, expected in [("new-model", "unpriced_request"), ("gpt-6.1-sol", "assistant_allowance_exhausted")]:
                with self.assertRaises(CodedError) as raised, usage.metered(model, output=300):
                    self.fail("unbudgeted dispatch")
                self.assertEqual(raised.exception.code, expected)
        self.assertEqual(self.db.query(MediaAttempt).count(), 0)

    def test_fallback_separate_from_rejected_attempt_and_parse_failure(self):
        settings = Settings(_env_file=None, text_provider="openai", text_fallback_provider="gemini", openai_api_key="test", gemini_api_key="test")
        self.enterContext(patch.object(gemini, "get_settings", return_value=settings))
        self.enterContext(patch.object(openai_text, "get_settings", return_value=settings))
        client = self.enterContext(patch.object(openai_text.httpx, "Client")).return_value.__enter__.return_value
        client.post.return_value = httpx.Response(401, json={"error": {}})
        google = self.enterContext(patch.object(gemini, "_client")).return_value
        google.models.generate_content.return_value = SimpleNamespace(text='{"ok":true}', usage_metadata=SimpleNamespace(
            prompt_token_count=1000, candidates_token_count=100, thoughts_token_count=0))
        with usage.attributed(self.a.id, self.engine), usage.activity("rewrite", self.plan, "p1"):
            gemini.strategy_json("private", {"type": "object"})
            client.post.return_value = httpx.Response(200, json={"output": [], "usage": {
                "input_tokens": 1000, "output_tokens": 100}})
            with self.assertRaises(openai_text.OpenAITextError):
                gemini.strategy_json("private", {"type": "object"})
        rows = self.db.query(MediaAttempt).order_by(MediaAttempt.id).all()
        self.assertEqual([r.state for r in rows], ["failed", "succeeded", "succeeded"])
        self.assertEqual([r.provider for r in rows], ["openai", "gemini", "openai"])
        self.assertEqual({r.post_uid for r in rows}, {"p1"})
        self.assertEqual(rows[2].cost_microusd, 3000)
        self.assertEqual(self.db.query(MediaAllowance).one().used, 2)

    def test_signed_in_without_business_and_unconfirmed_video(self):
        self.user.trial_started_at = datetime.utcnow() - timedelta(days=45)
        from app.models import Subscription, Payment
        self.enterContext(patch.multiple(caps.paypal.settings(), paypal_env="live", paypal_plan_id="P-TEST"))
        self.db.add(Subscription(user_id=self.user.id, provider_subscription_id="I-TEST", plan_id="P-TEST",
                                 status="ACTIVE", next_billing_time=datetime.utcnow()+timedelta(days=12)))
        self.db.add(Payment(user_id=self.user.id, provider_subscription_id="I-TEST", live=True,
                            provider_payment_id="TEST-01", amount="99.00", raw_status="completed"))
        self.db.commit()
        with usage.scoped():
            usage.note_user(self.user.id, self.engine)
            with usage.metered("gpt-6.1-sol", output=20) as r:
                r["usage"] = dict(prompt_tokens=500)
        for i, cost in enumerate([.1, None]):
            ticket = caps.reserve(self.db, self.a.id, kind="video", provider="gemini", model="test",
                                  key=f"video-{i}", ceiling=200000)
            caps.settle(self.db, ticket, state="succeeded", cost_usd=cost)
        detail = backoffice.account_detail(self.db, self.user)
        cell = detail["costs"][0]
        self.assertEqual((cell["total_usd"], cell["videos_usd"], cell["ceiling_usd"]), (.101, .1, .2))
        self.assertEqual(sum(b["cap_usd"] for b in detail["budget"]["buckets"]), 12)
        self.assertEqual(detail["budget"]["tier"], "regular")
