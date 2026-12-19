"""Replay Meta protocol and exercise actual finishing. No outside calls."""
import _test_env  # noqa: F401
import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from app.services import campaign_video as video, muse_video, media_allowances
from app.config import Settings, get_settings


class MuseTest(unittest.TestCase):
    def setUp(self):
        settings = get_settings()
        self.enterContext(patch.multiple(settings, video_model=muse_video.MODEL, video_fallback_model="gemini-omni-1.2-flash",
                                        campaign_video_enabled=True, meta_model_api_key="offline", gemini_api_key="google"))
        self.calls = []
        self.responses = []
        def respond(request):
            self.calls.append(request)
            result = self.responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        client = httpx.Client
        self.enterContext(patch.object(httpx, "Client", side_effect=lambda **kw: client(**{**kw, "transport": httpx.MockTransport(respond)})))
        self.enterContext(patch.object(muse_video.time, "sleep"))
        self.reserve = self.enterContext(patch.object(media_allowances, "reserve", return_value=42))
        self.settle = self.enterContext(patch.object(media_allowances, "settle"))
        self.enterContext(patch.object(video, "available", return_value=True))
        self.enterContext(patch.object(video, "finish_bytes", side_effect=lambda data, **kwargs: data))

    def generate(self, **kw):
        return video.generate(None, SimpleNamespace(id=1, user_id=29), {"creative_brief": {"assets":[{"description":"private"}]}},
                              {}, "quiet", "job", seconds=8, **kw)

    def test_local_export_failure_keeps_the_provider_charge(self):
        with patch.object(muse_video, "render", return_value=(b"video", "job_1")), \
                patch.object(video, "finish_bytes", side_effect=HTTPException(502, "export failed")), \
                self.assertRaises(HTTPException):
            self.generate()
        self.settle.assert_called_once()
        self.assertEqual(self.settle.call_args.kwargs["state"], "succeeded")
        self.assertAlmostEqual(self.settle.call_args.kwargs["cost_usd"], .64)

    def test_defaults_and_ceiling(self):
        self.assertEqual(Settings.model_fields["muse_image_model"].default, "muse-image-2.0")
        self.assertEqual(Settings.model_fields["video_model"].default, muse_video.MODEL)
        self.assertEqual(Settings.model_fields["video_fallback_model"].default, "gemini-omni-1.2-flash")
        self.assertEqual(media_allowances.image_ceiling("muse", "muse-image-2.0", ""), 10000)
        self.assertEqual(video.ceiling(muse_video.MODEL, 15), 1200000)
        self.assertEqual(video.ceiling(muse_video.MODEL, 5, True), 800000)
        with self.assertRaises(ValueError):
            video.ceiling(muse_video.MODEL, 6, True)

    def test_single_submit_then_poll_and_download(self):
        self.responses = [httpx.Response(202,json={"id":"job_1","status":"queued"}), httpx.ReadTimeout("slow"),
                          httpx.Response(200,json={"status":"completed","seconds":"8"}), httpx.Response(200,content=b"clip")]
        self.assertEqual(self.generate(), b"clip")
        self.assertEqual([r.method for r in self.calls], ["POST","GET","GET","GET"])
        self.assertEqual(self.calls[-1].url.path, "/v1/videos/job_1/content")
        body = json.loads(self.calls[0].content)
        self.assertEqual((body["duration"],body["model"],body["ratio"]), (8,muse_video.MODEL,"9:16"))
        self.assertNotIn("private",body["prompt"])
        self.assertEqual(self.reserve.call_args.kwargs["ceiling"],640000)
        self.assertEqual(self.settle.call_args.kwargs["cost_usd"],.64)

    def test_edit_supplies_only_local_bytes(self):
        self.responses = [httpx.Response(200,json={"id":"a","status":"completed","seconds":"5"}),httpx.Response(200,content=b"edited")]
        with patch.object(video,"probe",return_value=(5,720,1280)):
            self.assertEqual(self.generate(source_data=b"owner"),b"edited")
        body = json.loads(self.calls[0].content)
        self.assertIn("@Video1",body["prompt"])
        self.assertEqual(body["reference_videos"][0]["video_url"], "data:video/mp4;base64,b3duZXI=")
        self.assertEqual(self.reserve.call_args.kwargs["ceiling"],800000)

    def test_refusal_separate_google_reservation(self):
        done = {"status":"completed","steps":[{"type":"model_output","content":[
            {"type":"video","data":base64.b64encode(b"google").decode()}]}]}
        self.responses = [httpx.Response(429,json={}),httpx.Response(200,json=done)]
        self.assertEqual(self.generate(),b"google")
        self.assertEqual([c.kwargs["provider"] for c in self.reserve.call_args_list],["muse","google"])
        self.assertEqual([c.kwargs["state"] for c in self.settle.call_args_list],["failed","succeeded"])
        self.assertEqual(self.reserve.call_args.kwargs["key"],"job:fallback")
        self.assertNotIn("authorization",self.calls[1].headers)
        self.assertEqual(json.loads(self.calls[1].content)["response_format"]["duration"],"8s")

    def test_no_second_submission_when_billing_is_unclear(self):
        for failure in [httpx.ReadTimeout("timeout"),httpx.Response(408),httpx.Response(500),
                        httpx.Response(200,json={"id":"../x"}),httpx.Response(200,json={"id":"abc","status":"failed"})]:
            self.responses = [failure]
            self.calls.clear()
            with self.assertRaises(HTTPException):
                self.generate()
            self.assertEqual(len(self.calls),1)
            self.assertEqual(self.settle.call_args.kwargs["state"],"unknown")

    def test_no_submission_after_cap(self):
        self.reserve.side_effect=HTTPException(429,"limit")
        with self.assertRaises(HTTPException):
            self.generate()
        self.assertFalse(self.calls)


@unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
class FinishingTest(unittest.TestCase):
    def test_three_title_frames_music_and_silent_source(self):
        from test_campaign_video import VideoTest
        VideoTest.setUpClass()
        for track,source in [("pulse",VideoTest.clip),("warm",VideoTest.audio_clip)]:
            result=video.finish_bytes(source, titles=["בוקר טוב!", "A & B", "כתבו לנו"], music=track,
                                      colors={"accent":"#ff0000"}, title_style="clean", brand="חנות")
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"reel.mp4";path.write_bytes(result)
                self.assertAlmostEqual(video.probe(path)[0],2,delta=.1)
                self.assertIn(b"aac",subprocess.check_output(["ffprobe","-v","error","-show_streams",str(path)]))
                sample=subprocess.check_output(["ffmpeg","-v","error","-ss","1.65","-i",str(path),"-frames:v","1",
                                                "-vf","crop=4:4:94:891","-pix_fmt","rgb24","-f","rawvideo","-"])
                self.assertGreater(sample[0],210)
                self.assertLess(sample[1],45)
