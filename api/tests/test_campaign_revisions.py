"""Offline campaign versions: isolation, safe keep/undo and no duplicate generation."""
import _test_env  # noqa: F401
import copy
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy import create_engine
from app.db import Base, get_db, sqlite_pragmas
from app.deps import get_current_user
from app.main import app
from app.models import Asset, Business, CampaignRevision, Strategy, User
from app.services import campaign_revisions as revisions
from app.services.jsonutil import dumps


def post(uid, **kw):
    return {"uid": uid, "week": 1, "format": "image", "title": uid, "caption": "הנוסח הקודם", "cta": "להזמין",
            "content_language": "ru", "approval_status": "review", **kw}


class CampaignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.engine = sqlite_pragmas(create_engine(f"sqlite:///{Path(self.tmp.name)/'db.sqlite'}", connect_args={"check_same_thread": False}))
        self.addCleanup(self.engine.dispose); Base.metadata.create_all(self.engine)
        self.db = Session(self.engine); self.addCleanup(self.db.close)
        self.user = User(email="campaign@example.com", full_name="Campaign", trial_started_at=datetime.utcnow())
        self.db.add(self.user); self.db.commit()
        self.biz = Business(user_id=self.user.id, name="Shop", onboarding_complete=1)
        self.db.add(self.biz); self.db.commit()
        today = date.today()
        self.plan = Strategy(business_id=self.biz.id, year=today.year, month=today.month,
            roadmap_json=dumps({"roadmap": {"posts": [post("one"), post("two"), post("out", published_url="https://instagram.com/p/old")]}}))
        self.db.add(self.plan); self.db.commit()
        app.dependency_overrides[get_current_user] = lambda: self.user
        def database():
            with Session(self.engine) as db: yield db
        app.dependency_overrides[get_db] = database; self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.producer = mock.patch.object(revisions, "propose", side_effect=lambda db,b,s,p,k,i,r: {**copy.deepcopy(p), "caption": "נוסח חדש", "image_url": "/media/1/new.png"})
        self.fake = self.producer.start(); self.addCleanup(self.producer.stop)

    def create(self, uids=None, **kw):
        return self.client.post("/campaign/revisions", json={"request_id": "request_abcdefgh1234", "post_uids": uids or ["one"], "kind": "text", "instruction": "קצר יותר", **kw})

    def posts(self):
        self.db.expire_all()
        return revisions.posts_of(self.db.get(Strategy, self.plan.id))

    def change(self, uid, **kw):
        posts = self.posts(); next(p for p in posts if p["uid"] == uid).update(kw)
        self.plan.roadmap_json = dumps({"roadmap": {"posts": posts}}); self.db.commit()

    def original_upload(self, clip=None):
        import io
        from PIL import Image
        self.producer.stop()
        for module in ("assets", "campaign_video"):
            self.enterContext(mock.patch(f"app.services.{module}.media_root", return_value=Path(self.tmp.name)))
        self.change("one", content_language="he", channel="instagram",
                    outlet_captions={"instagram":"ישן", "facebook":"פייסבוק"})
        buffer = io.BytesIO()
        Image.new("RGB", (1250, 800), "green").save(buffer, "PNG")
        file = ("clip.mp4", clip, "video/mp4") if clip else ("mine.png", buffer.getvalue(), "image/png")
        result = self.client.post("/assets/upload", files={"file":file})
        self.assertEqual(result.status_code, 200, result.text)
        asset = self.db.get(Asset, result.json()["asset"]["id"])
        path = Path(self.tmp.name)/str(self.biz.id)/asset.filename
        self.assertEqual(path.read_bytes(), file[1])
        self.reserve = self.enterContext(mock.patch("app.services.media_allowances.reserve", side_effect=AssertionError))
        self.director = self.enterContext(mock.patch("app.services.gemini.strategy_json"))
        self.response = dict(fits=True, observation="עלה ירוק", rationale="מתחילים בפרט שנראה בצילום",
                             caption="עלה ירוק לקראת האביב", headline="צבע של אביב", placement="top",
                             titles=["ירוק טרי", "צבע של אביב", "להזמין"] if clip else [], title_style="clean")
        self.director.return_value = dumps(self.response)
        return asset, path

    def polish(self, asset, expected="ready", **options):
        before = self.posts()
        result = self.create(kind="polish", instruction="", options={"asset_id":asset.id, **options})
        self.assertEqual(result.status_code, 202, result.text)
        url = "/campaign/revisions/" + result.json()["id"]
        row = self.client.get(url).json()
        self.assertEqual(row["state"], expected, row)
        self.assertEqual(self.posts(), before)
        self.reserve.assert_not_called()
        if expected == "failed":
            return
        self.assertEqual(self.client.post(url+"/keep").status_code, 200)
        after = self.posts()[0]
        self.assertEqual(after["caption"], "עלה ירוק לקראת האביב\n\nלהזמין")
        self.assertEqual(after["outlet_captions"], {"facebook":"פייסבוק"})
        self.assertEqual(after["creative_direction"]["asset_ids"], [asset.id])
        self.assertEqual(self.client.post(url+"/undo").status_code, 200)
        self.assertEqual(self.posts()[0]["caption"], before[0]["caption"])
        return after

    def test_reference_is_style_only_and_brand_edits_override_plan(self):
        asset, path = self.original_upload()
        file = ("reference.png", path.read_bytes(), "image/png")
        other = self.client.post("/assets/upload", files={"file":file}).json()["asset"]["id"]
        self.assertNotEqual(other, asset.id)
        self.biz.scraped_profile_json = dumps({"brand_language":{"voice_examples":["שפה עדכנית"]}})
        self.plan.roadmap_json = dumps({"brand_language":{"voice_examples":["קול ישן"]},
                                        "roadmap":{"posts":revisions.posts_of(self.plan)}})
        self.db.commit()
        self.response.update(artwork=dict(layout="profile", focus_x=70, focus_y=35,
                                          detail_x=50, detail_y=30, label="אביב", support=""))
        self.director.return_value = dumps(self.response)
        after = self.polish(asset, inspiration_id=other)
        call = self.director.call_args
        self.assertEqual(len(call.kwargs["images"]), 2)
        self.assertIn("שפה עדכנית", call.args[0])
        self.assertNotIn("קול ישן", call.args[0])
        self.assertEqual(after["creative_direction"]["artwork"]["focus_x"], 70)
        self.assertEqual(after["image_asset_id"], asset.id)

    def test_only_another_owned_image_can_be_a_reference(self):
        asset, _ = self.original_upload()
        for ref, code in [(asset.id,422), (987654,404)]:
            result = self.create(kind="polish", options={"asset_id":asset.id, "inspiration_id":ref})
            self.assertEqual(result.status_code, code)
        self.director.assert_not_called()

    def test_current_inspiration_excludes_removed_accounts(self):
        from app.services.creative_brief import inspiration
        self.biz.instagram_handles_json = dumps(["studio"])
        patterns = [{"pattern":s, "sources":[{"handle":s}]} for s in ["studio","old",""]]
        with mock.patch("app.services.instagram_signal.signal_for",return_value={"brief":{"patterns":patterns}}):
            self.assertEqual([x["idea"] for x in inspiration(self.db,self.biz,self.plan)], ["studio"])

    def test_subtitles_are_opt_in_and_editable_without_another_model_call(self):
        from test_campaign_video import VideoTest
        from app.services import campaign_video
        VideoTest.setUpClass()
        if not VideoTest.audio_clip:
            self.skipTest("ffmpeg unavailable")
        asset, path = self.original_upload(VideoTest.audio_clip)
        segments = [dict(start=0.,end=.9,text="היום הראשון")]
        self.response.update(framing=[dict(focus_x=77,wide=False)], beats=[.6,1.2],
                             subtitles=["היום הראשון"])
        self.director.return_value = dumps(self.response)
        with mock.patch("app.services.original_shots.transcribe", return_value=segments) as voice:
            after = self.polish(asset, transcribe=True, start=.2, end=1.8)
            voice.assert_called_once_with(path.resolve(), .2, 1.6)
            self.assertEqual(after["creative_direction"]["edit"]["beats"], [.6,1.2])
            opts = dict(start=.2, end=1.8, titles=after["video_finish"]["titles"], subtitles=["מילה אחרת"])
            self.change("one", **{k:v for k,v in after.items() if k != "uid"})
            res = self.create(kind="finish", request_id="new_subtitle_version", options=opts)
            self.assertEqual(res.status_code, 202, res.text)
            row = self.client.get("/campaign/revisions/"+res.json()["id"]).json()
            self.assertEqual(row["state"], "ready", row)
            result = row["items"][0]["proposal"]
            self.assertEqual(result["creative_direction"]["edit"]["subtitles"][0]["text"], "מילה אחרת")
            self.assertEqual(result["video_raw_asset_id"], asset.id)
            self.director.assert_called_once()
            voice.assert_called_once()
            new = self.db.get(Asset, result["video_asset_id"])
            self.assertAlmostEqual(campaign_video.probe(path.parent/new.filename)[0], 1.6, delta=.1)
            with self.assertRaises(HTTPException):
                revisions.propose(self.db,self.biz,self.plan,after,"finish","","test:other:one",dict(opts,end=1.3))

    def test_silent_default_does_not_upload_audio(self):
        from test_campaign_video import VideoTest
        VideoTest.setUpClass()
        if not VideoTest.audio_clip:
            self.skipTest("ffmpeg unavailable")
        asset, _ = self.original_upload(VideoTest.audio_clip)
        with mock.patch("app.services.original_shots.transcribe", side_effect=AssertionError) as voice:
            self.polish(asset, transcribe=True, caption_only=True)
            voice.assert_not_called()

    def test_transcription_sends_excerpt_only_and_validates_word_times(self):
        from app.services import original_shots as shots
        words = [dict(word="Hello",start=0,end=.3),dict(word="world",start=.4,end=1.1)]
        with mock.patch.object(shots,"get_settings",return_value=mock.Mock(openai_api_key="test")), \
             mock.patch.object(shots,"extract",return_value=mock.Mock(stdout=b"excerpt")) as extract, \
             mock.patch.object(shots.httpx,"post") as request:
            request.return_value.json.return_value = dict(words=words)
            result = shots.transcribe(Path("clip.mp4"), 4, 2)
            self.assertEqual(result[0]["text"],"Hello world")
            self.assertEqual(extract.call_args.args[1:3], (4,2))
            self.assertEqual(request.call_args.kwargs["files"]["file"][1], b"excerpt")
            words[0]["start"] = -1
            with self.assertRaises(HTTPException):
                shots.transcribe(Path("clip.mp4"), 4, 2)

    def test_photo_polish_uses_original_bytes_and_only_a_small_vision_copy(self):
        import io
        from PIL import Image
        asset, path = self.original_upload()
        original = path.read_bytes()
        after = self.polish(asset)
        self.assertEqual(after["image_asset_id"], asset.id)
        self.assertFalse(after["image_edited"])
        self.assertEqual(after["overlay_headline"], self.response["headline"])
        self.assertEqual(path.read_bytes(), original)
        frame, = self.director.call_args.kwargs["images"]
        with Image.open(io.BytesIO(frame[0])) as image:
            self.assertEqual(max(image.size), 960)

    def test_clip_polish_samples_only_frames_and_keeps_original_with_audio(self):
        from test_campaign_video import VideoTest
        from app.services import campaign_video
        VideoTest.setUpClass()
        if not VideoTest.audio_clip:
            self.skipTest("ffmpeg unavailable")
        asset, path = self.original_upload(VideoTest.audio_clip)
        after = self.polish(asset, start=.2, end=1.8)
        frames = self.director.call_args.kwargs["images"]
        self.assertEqual([mime for _,mime in frames], ["image/jpeg"] * 3)
        self.assertEqual(after["video_raw_asset_id"], asset.id)
        self.assertEqual(after["video_finish"]["titles"], self.response["titles"])
        self.assertEqual(path.read_bytes(), VideoTest.audio_clip)
        saved = self.db.get(Asset, after["video_asset_id"])
        self.assertEqual(saved.source, "processed")
        output = path.parent/saved.filename
        self.assertAlmostEqual(campaign_video.probe(output)[0], 1.6, delta=.1)
        import subprocess
        self.assertIn(b"audio", subprocess.check_output(["ffprobe","-v","error","-show_streams",str(output)]))

    def test_caption_only_keeps_the_uploaded_clip_without_rendering(self):
        from test_campaign_video import VideoTest
        VideoTest.setUpClass()
        if not VideoTest.clip:
            self.skipTest("ffmpeg unavailable")
        asset, _ = self.original_upload(VideoTest.clip)
        with mock.patch("app.services.campaign_video.finish_bytes") as finish:
            after = self.polish(asset, caption_only=True)
        self.assertEqual(after["video_asset_id"], asset.id)
        self.assertNotIn("video_finish", after)
        finish.assert_not_called()

    def test_director_can_leave_a_busy_clip_clear_of_titles(self):
        from test_campaign_video import VideoTest
        VideoTest.setUpClass()
        if not VideoTest.clip:
            self.skipTest("ffmpeg unavailable")
        asset, _ = self.original_upload(VideoTest.clip)
        self.director.return_value = dumps({**self.response, "titles":[]})
        after = self.polish(asset)
        self.assertEqual(after["video_asset_id"], asset.id)
        self.assertNotIn("video_finish", after)

    def test_deleted_source_prevents_keeping_a_stale_proposal(self):
        asset, path = self.original_upload()
        rid = self.create(kind="polish", options={"asset_id":asset.id}).json()["id"]
        path.unlink()
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 422)
        self.assertEqual(self.posts()[0]["caption"], "הנוסח הקודם")

    def test_polish_rejects_unrelated_material_without_filling_in_a_replacement(self):
        asset, _ = self.original_upload()
        self.director.return_value = dumps({**self.response, "fits":False})
        self.polish(asset, "failed")

    def test_polish_rejects_invented_offers(self):
        asset, _ = self.original_upload()
        self.director.return_value = dumps({**self.response, "headline":"75% הנחה"})
        self.polish(asset, "failed")

    def test_polish_needs_an_available_owner_original(self):
        asset, path = self.original_upload()
        asset.source = "generated"
        self.db.commit()
        self.assertEqual(self.create(kind="polish",options={"asset_id":asset.id}).status_code,404)
        asset.source = "upload"
        self.db.commit()
        path.unlink()
        self.assertEqual(self.create(kind="polish",options={"asset_id":asset.id}).status_code,422)
        self.director.assert_not_called()
        self.reserve.assert_not_called()

    def test_no_layout_job_for_plain_photography_or_burned_video(self):
        for change in ({"has_overlay": False}, {"has_overlay": True, "design": {"text_mode": "photo_only"}},
                       {"has_overlay": True, "design": {}, "video_url": "/media/1/clip.mp4"}):
            self.change("one", **change)
            response = self.create(kind="layout")
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(self.db.query(CampaignRevision).count(), 0)
            self.fake.assert_not_called()

    def test_video_proposal_directs_before_generation_and_retains_the_plan_for_keep(self):
        from types import SimpleNamespace
        from app.services import campaign_video as video, designer
        from test_creative_director import creative
        self.producer.stop()
        value = creative(duration=5)
        value["direction"].update(version=1, channel="instagram", duration_seconds=5)
        with mock.patch.object(designer, "plan_post_design", return_value=value) as plan, \
             mock.patch.object(video, "generate", return_value=b"clip") as generate, \
             mock.patch.object(video, "finish_bytes", return_value=b"clip"), \
             mock.patch.object(video, "store", return_value=SimpleNamespace(id=77, filename="clip.mp4")):
            proposal = revisions.propose(self.db, self.biz, self.plan, self.posts()[0], "video", "פעולה אמיתית", "campaign:job:one")
        plan.assert_called_once(); generate.assert_called_once()
        self.assertEqual(plan.call_args.kwargs["duration"], 5)
        self.assertIn("shots", generate.call_args.args[2]["creative_direction"])
        self.assertIn("creative_direction", revisions.snapshot(proposal))
        self.assertEqual(proposal["caption"], "הנוסח הקודם")
        self.assertEqual(proposal["content_language"], "ru")

    def test_stage_keep_undo_preserves_other_posts_language_and_measurements(self):
        before = copy.deepcopy(self.posts()); result = self.create(["one", "two"])
        self.assertEqual(result.status_code, 202, result.text); rid = result.json()["id"]
        self.assertEqual(self.posts(), before)
        self.assertEqual(self.client.get(f"/campaign/revisions/{rid}").json()["state"], "ready")
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 200)
        self.assertEqual(self.posts()[0]["caption"], "נוסח חדש")
        self.assertEqual(self.posts()[0]["content_language"], "ru"); self.assertEqual(self.posts()[2], before[2])
        self.change("one", results={"value": 3})
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/undo").status_code, 200)
        self.assertEqual(self.posts()[0]["caption"], before[0]["caption"])
        self.assertEqual(self.posts()[0]["results"], {"value": 3})

    def test_one_stale_member_prevents_entire_batch_overwrite(self):
        rid = self.create(["one", "two"]).json()["id"]; self.change("two", caption="עריכה חדשה")
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 409)
        self.assertEqual(self.posts()[0]["caption"], "הנוסח הקודם"); self.assertEqual(self.posts()[1]["caption"], "עריכה חדשה")

    def test_video_result_needs_the_original_durable_job_before_any_file_write(self):
        from app.services import campaign_video as video
        old_id = self.biz.id
        self.db.query(Strategy).delete(); self.db.query(Business).delete(); self.db.commit()
        replacement = Business(user_id=self.user.id, name="Replacement")
        self.db.add(replacement); self.db.commit()
        self.assertEqual(replacement.id, old_id)
        with mock.patch.object(video, "store_asset_bytes") as write:
            with self.assertRaises(HTTPException): video.store(self.db, old_id, "deleted-job-uuid", b"clip", "private")
            write.assert_not_called()

    def test_real_text_revision_does_not_pretend_to_edit_burned_video_text(self):
        self.producer.stop()
        self.change("one", video_url="/backend/media/1/original.mp4", overlay_headline="הכיתוב שבסרטון", overlay_text="הכיתוב שבסרטון")
        original = self.posts()[0]
        from app.services import strategy as strategy_service
        with mock.patch.object(strategy_service, "rewrite_post", return_value={**original, "caption": "הנוסח החדש\nלהזמין", "overlay_text": "כיתוב חדש"}) as write:
            result = self.create()
        self.assertEqual(result.status_code, 202, result.text)
        row = self.client.get("/campaign/revisions/"+result.json()["id"]).json()
        self.assertEqual(row["state"], "ready", row)
        proposal = row["items"][0]["proposal"]
        self.assertEqual(proposal["overlay_headline"], original["overlay_headline"])
        self.assertEqual(proposal["caption"], "הנוסח החדש\nלהזמין")
        self.assertEqual(proposal["content_language"], "ru")
        self.assertEqual(write.call_args.args[0]["creative_brief"]["content_language"], "ru")
        self.assertEqual(self.posts()[0], original)

    def test_failed_image_edit_is_reported_without_silently_reusing_the_old_photo(self):
        self.producer.stop()
        extra = {"brand_language": {"tone": "רגוע"}, "roadmap": {"posts": self.posts()}}
        self.plan.roadmap_json = dumps(extra); self.db.commit()
        from app.routers import strategy as routes
        from app.services import designer
        with mock.patch.object(revisions.media_allowances, "status", return_value={"images":{"generation_available":True,"remaining":3}}), \
             mock.patch.object(designer, "design_and_generate_post", side_effect=lambda *args,**kw: kw["image_provider"](args[1])), \
             mock.patch.object(routes, "_produce_post_image", side_effect=RuntimeError("private provider detail")) as image:
            result = self.create(kind="image")
        row = self.client.get("/campaign/revisions/"+result.json()["id"]).json()
        self.assertEqual(row["state"], "failed")
        self.assertNotIn("private", row["items"][0]["error"])
        self.assertTrue(image.call_args.kwargs["strict"])
        self.assertEqual(self.posts()[0]["caption"], "הנוסח הקודם")

    def test_approved_scheduled_and_published_never_generated(self):
        for kw in ({"approval_status": "approved"}, {"scheduled_for": "2026-10-20"}, {"published_at": "2026-10-10"}):
            self.change("one", **{"approval_status": "review", "scheduled_for": "", "published_at": "", **kw})
            self.assertEqual(self.create().status_code, 409)
        self.fake.assert_not_called(); self.assertEqual(self.create(["out"]).status_code, 409)

    def test_approval_after_preview_prevents_keep_and_after_keep_prevents_undo(self):
        rid = self.create().json()["id"]; self.change("one", approval_status="approved")
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 409)
        self.change("one", approval_status="review")
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 200)
        self.change("one", published_url="https://instagram.com/p/new")
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/undo").status_code, 409)

    def test_retry_does_not_generate_again_or_change_scope(self):
        first = self.create().json(); again = self.create().json()
        self.assertEqual(first["id"], again["id"]); self.assertEqual(self.fake.call_count, 1)
        self.assertEqual(self.create(["two"]).status_code, 409)

    def test_history_and_choice_are_business_scoped(self):
        rid = self.create().json()["id"]
        user = User(email="other@example.com", full_name="Other"); self.db.add(user); self.db.commit()
        business = Business(user_id=user.id, name="Other", onboarding_complete=1)
        self.db.add(business); self.db.commit(); app.dependency_overrides[get_current_user] = lambda: user
        self.assertEqual(self.client.get(f"/campaign/revisions/{rid}").status_code, 404)
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 404)

    def test_exhaustion_blocks_producer_but_layout_remains_usable(self):
        with mock.patch.object(revisions.media_allowances, "status", return_value={"images": {"generation_available": False, "remaining": 0}}):
            self.assertEqual(self.create(kind="image").status_code, 429)
        self.fake.assert_not_called(); self.assertEqual(self.create(kind="layout", instruction="").status_code, 202)

    def test_reads_never_generate_and_failure_keeps_original(self):
        self.fake.side_effect = RuntimeError("private-provider-token"); before = self.posts(); rid = self.create().json()["id"]
        self.assertEqual(self.posts(), before); result = self.client.get(f"/campaign/revisions/{rid}")
        self.assertEqual(result.json()["state"], "failed"); self.assertNotIn("private-provider", result.text)
        self.client.get("/campaign/revisions"); self.assertEqual(self.fake.call_count, 1)
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 409)

    def test_partial_success_can_keep_only_completed_versions_and_undo_them(self):
        def partial(db,b,s,p,k,i,r):
            if p["uid"] == "two": raise RuntimeError("provider failure")
            return {**p, "caption": "partial"}
        self.fake.side_effect = partial
        rid = self.create(["one", "two"]).json()["id"]
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 200)
        self.assertEqual([p["caption"] for p in self.posts()[:2]], ["partial", "הנוסח הקודם"])
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/undo").status_code, 200)
        self.assertEqual(self.posts()[0]["caption"], "הנוסח הקודם")

    def test_free_footage_path_stages_a_real_mp4_and_undo_restores_format(self):
        from test_campaign_video import VideoTest
        from app.services import campaign_video as video
        if not video.shutil.which("ffmpeg"): self.skipTest("FFmpeg unavailable")
        VideoTest.setUpClass()
        folder = Path(self.tmp.name) / str(self.biz.id); folder.mkdir(exist_ok=True)
        (folder / "own.mp4").write_bytes(VideoTest.clip)
        asset = Asset(business_id=self.biz.id, filename="own.mp4", kind="video", mime="video/mp4")
        self.db.add(asset); self.db.commit()
        self.producer.stop()
        with mock.patch.object(video, "media_root", return_value=Path(self.tmp.name)), \
             mock.patch("app.services.assets.media_root", return_value=Path(self.tmp.name)), \
             mock.patch.object(video, "generate") as paid:
            result = self.create(kind="finish", instruction="", options={"asset_id":asset.id, "start":.5, "end":1.5})
        self.assertEqual(result.status_code,202,result.text); rid=result.json()["id"]
        paid.assert_not_called()
        row = self.client.get(f"/campaign/revisions/{rid}").json()
        self.assertEqual(row["state"],"ready",row)
        proposal=row["items"][0]["proposal"]
        self.assertEqual(proposal["format"],"reel"); self.assertIn(".mp4",proposal["video_url"])
        self.assertEqual(self.posts()[0]["format"],"image")
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code,200)
        self.assertEqual(self.posts()[0]["video_raw_asset_id"],asset.id)
        self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/undo").status_code,200)
        self.assertNotIn("video_url",self.posts()[0]); self.assertEqual(self.posts()[0]["format"],"image")

    def test_saved_directed_reel_can_be_refinished_without_spending_or_stacking_titles(self):
        from app.services import campaign_video as video
        from test_campaign_video import VideoTest
        if not video.shutil.which("ffmpeg"):
            self.skipTest("FFmpeg unavailable")
        VideoTest.setUpClass()
        folder = Path(self.tmp.name) / str(self.biz.id)
        folder.mkdir(exist_ok=True)
        (folder / "raw.mp4").write_bytes(VideoTest.clip)
        raw = Asset(business_id=self.biz.id, filename="raw.mp4", kind="video", mime="video/mp4")
        self.db.add(raw); self.db.commit()
        old = {"titles": ["old", "original", "text"], "music": "warm", "title_style": "block"}
        self.change("one", video_raw_asset_id=raw.id, video_finish=old, video_url="/media/1/finished.mp4", format="reel")
        new = {"titles": ["פתיחה", "לפי הקהל", "דברו איתנו"], "music": "minimal", "title_style": "editorial", "start": 0, "end": 1.5}
        self.producer.stop()
        with mock.patch.object(video, "media_root", return_value=Path(self.tmp.name)), \
             mock.patch("app.services.assets.media_root", return_value=Path(self.tmp.name)), \
             mock.patch.object(video.media_allowances, "reserve") as paid, \
             mock.patch("app.services.designer.strategy_json") as planner:
            result = self.create(kind="finish", instruction="", options=new)
            rid = result.json()["id"]
            row = self.client.get(f"/campaign/revisions/{rid}").json()
            self.assertEqual(row["state"], "ready", row)
            self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/keep").status_code, 200)
            self.assertEqual(self.posts()[0]["video_finish"], new)
            self.assertEqual(self.posts()[0]["video_raw_asset_id"], raw.id)
            self.assertEqual(self.client.post(f"/campaign/revisions/{rid}/undo").status_code, 200)
            self.assertEqual(self.posts()[0]["video_finish"], old)
            planner.assert_not_called()
            paid.assert_not_called()

    def test_video_gate_and_options_validation_do_not_submit_paid_work(self):
        self.assertEqual(self.create(kind="video").status_code, 429)
        self.assertEqual(self.create(kind="finish", options={"asset_id": 999}).status_code, 404)
        self.assertEqual(self.create(kind="finish", options={"start": -2}).status_code, 422)
        self.assertEqual(self.create(kind="finish", options={"overlay_png": "https://other/photo"}).status_code, 422)
        self.fake.assert_not_called()

    def test_video_length_is_checked_against_the_model_and_reaches_generation(self):
        from app.services import campaign_video as video
        from test_creative_director import creative
        allowance = {"videos": {"generation_available": True, "remaining": 2}}
        self.producer.stop()
        with mock.patch.object(revisions.media_allowances, "status", return_value=allowance), \
             mock.patch.object(revisions.design_dna, "dna_for_posts", return_value={"compositions":["full_bleed"]}), \
             mock.patch("app.services.designer.strategy_json", return_value=dumps(creative(duration=15))), \
             mock.patch.object(video, "generate", side_effect=HTTPException(502, "stub")) as paid:
            self.assertEqual(self.create(kind="video", options={"seconds": 16}).status_code, 422)
            with mock.patch.object(video.get_settings(), "video_model", "gemini-omni-1.1-flash"):
                self.assertEqual(self.create(kind="video", options={"seconds": 15}).status_code, 422)
            paid.assert_not_called()
            result = self.create(kind="video", options={"seconds": 15})
            self.assertEqual(result.status_code, 202, result.text)
        paid.assert_called_once()
        self.assertEqual(paid.call_args.kwargs["seconds"], 15)

    def test_interrupted_request_not_retried_by_reads_or_resubmit(self):
        self.fake.side_effect = RuntimeError("offline"); rid = self.create().json()["id"]
        row = self.db.get(CampaignRevision, rid); row.state = "working"; row.updated_at = datetime.utcnow() - timedelta(hours=1); self.db.commit()
        self.client.get(f"/campaign/revisions/{rid}"); self.assertEqual(self.fake.call_count, 1)
        self.create(); self.assertEqual(self.fake.call_count, 1)
        self.assertEqual(self.create(request_id="brand_new_request_1234").status_code, 202)


if __name__ == "__main__": unittest.main()
