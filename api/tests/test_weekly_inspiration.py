"""Public creative leads are optional and separate from verified owner results."""
import _test_env  # noqa: F401
from datetime import date, datetime, timedelta
from unittest import mock

from test_research import DbCase, NOW, discovery
from app.services import creative_brief, instagram_signal as ig, meta, research, weekly_inspiration as weekly
from app.services.jsonutil import dumps


class WeeklyTest(DbCase):
    def test_editorial_feed_without_an_account(self):
        self.business.business_type = "fashion"
        data = [{"source": "https://ads.tiktok.com/creative/creativeCenter/trends/video?region=US&period=7",
                 "observed": NOW.date().isoformat(), "market": "US", "promotion": "sponsored",
                 "views_7d_display": "10M", "evidence": "one item", "adapt": {"fashion": "three looks",
                                                                            "nonprofit": "one action"}}]
        with mock.patch.object(weekly, "FEED") as feed:
            feed.read_text.return_value = dumps(data)
            refs = weekly.references(None, self.business, False, NOW)
            self.assertEqual(refs[0]["idea"], "three looks")
            self.assertEqual(refs[0]["promotion"], "sponsored")
            self.assertNotIn("10M", weekly.prompt(refs))
            self.assertEqual(weekly.references(None, self.business, False, NOW-timedelta(days=1)), [])
            self.assertEqual(weekly.references(None, self.business, False, NOW+timedelta(days=7)), [])
            self.business.business_type = "home"
            self.assertEqual(weekly.references(None, self.business, False, NOW), [])
            self.business.scraped_profile_json = dumps({"owner_context": {"research_journey": {"segment": "fundraising"}}})
            self.assertEqual(weekly.references(None, self.business, False, NOW)[0]["idea"], "one action")
            for invalid in ("[]", "{", dumps([{**data[0], "market": "IL"}]), dumps([{**data[0], "source": "https://example.org"}])):
                feed.read_text.return_value = invalid
                self.assertEqual(weekly.references(None, self.business, False, NOW), [])

    def test_current_feed_is_reviewable(self):
        from app.services.business_fields import fields
        from app.services.jsonutil import loads
        entries = loads(weekly.FEED.read_text(), None)
        self.assertIsInstance(entries, list)
        for row in entries:
            self.assertTrue(row["evidence"])
            self.assertIn(row["promotion"], ["sponsored", "organic", "unknown"])
            self.assertEqual(weekly.RANKING.fullmatch(row["source"])[1], row["market"])
            self.assertTrue(row["adapt"])
            for field, idea in row["adapt"].items():
                self.assertIn(field, {f.key for f in fields()} | {"nonprofit"})
                self.assertTrue(0 < len(idea) <= 320)
                self.assertEqual(set(row["reader"][field]), {"he", "en", "ar", "ru"})
                date.fromisoformat(row["observed"])

    def test_latest_valid_link_not_biggest_old_post(self):
        base = discovery()["media"]["data"][0]
        def entry(offset, link):
            return {**base, "timestamp": (NOW + timedelta(days=offset)).isoformat(), "permalink": link}
        for bad in (entry(-7, base["permalink"]), entry(1, base["permalink"]),
                    entry(0, "https://instagram.com.evil.org/p/1"), {**base, "timestamp": "bad"}):
            self.assertIsNone(weekly.recent_post(discovery(posts=[bad]), NOW))
        raw = discovery(posts=[entry(-1, "https://www.instagram.com/reel/a-b_1/?trk=q"), base])
        self.assertEqual(weekly.recent_post(raw, NOW)["source"], "https://www.instagram.com/reel/a-b_1/")

    def test_research_to_writer_and_director_then_disconnect_remove_expire(self):
        self.offline()
        self.connect_meta()
        self.business.instagram_handles_json = dumps(["rival.lingerie"])
        self.db.commit()
        now = datetime.utcnow()
        raw = discovery()
        top = raw["media"]["data"][0]
        top.update(timestamp=(now-timedelta(days=16)).isoformat(), like_count=50000)
        raw["media"]["data"][1].update(timestamp=(now-timedelta(hours=3)).isoformat(), caption="Latest\nBody")
        with mock.patch.object(meta, "business_discovery", return_value=raw) as fetch:
            research.run_research(self.db, self.business, sources=("competitors",), now=now, synthesize=lambda *_: "{}")
            signal = ig.signal_for(self.db, self.business)
            self.assertEqual(signal["weekly"][0]["opening"], "Latest")
            self.assertIn("Latest", ig.prompt_block(signal))
            self.assertIn("Latest", ig.prompt_block(signal, rewrite=True))
            self.assertEqual(creative_brief.inspiration(self.db, self.business, None)[0]["format"], "carousel")
            self.assertEqual(fetch.call_count, 1)
        for connected, when in ((False, now), (True, now+timedelta(days=7))):
            self.assertNotIn("Latest", str(weekly.references(self.db, self.business, connected, when)))
        self.business.instagram_handles_json = "[]"
        self.assertNotIn("Latest", str(creative_brief.inspiration(self.db, self.business, None)))
