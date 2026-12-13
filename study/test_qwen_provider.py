import unittest
from unittest.mock import patch

from inference import InferenceError
from qwen_provider import EndpointPool, LOCAL_ORIGIN, LocalQwen


REMOTE_ORIGIN = "http://qwen-secondary.invalid:8080"


class EndpointPoolTest(unittest.TestCase):
    def test_routes_generation_by_observed_service_and_inflight_load(self):
        pool = EndpointPool()
        origins = (REMOTE_ORIGIN, LOCAL_ORIGIN)
        self.assertEqual(pool.acquire(origins, set(), generation=True), REMOTE_ORIGIN)
        pool.release(REMOTE_ORIGIN, False, sample=0.04)
        self.assertEqual(pool.acquire((LOCAL_ORIGIN,), set(), generation=True), LOCAL_ORIGIN)
        pool.release(LOCAL_ORIGIN, False, sample=0.03)
        self.assertEqual(pool.acquire(origins, set(), generation=True), LOCAL_ORIGIN)
        self.assertEqual(pool.acquire(origins, set(), generation=True), REMOTE_ORIGIN)

    def test_model_name_match_does_not_admit_a_different_tokenizer(self):
        api = LocalQwen([])

        def control(path, body, origin, timeout):
            values = {"/v1/models": {"data": [{"id": "Qwen4-35B-A3B"}]},
                      "/apply-template": {"prompt": "<think>"},
                      "/tokenize": {"tokens": [1 if origin == LOCAL_ORIGIN else 2]}}
            return values[path]

        with patch("qwen_provider.REMOTE_VERIFIED", set()), \
                patch("qwen_provider.REMOTE_PROBE_RETRY", {}), \
                patch.object(api, "control_request", side_effect=control) as call:
            with self.assertRaisesRegex(InferenceError, "compatibility probe failed"):
                api.verify_remote(REMOTE_ORIGIN)
            with self.assertRaisesRegex(InferenceError, "cooling down"):
                api.verify_remote(REMOTE_ORIGIN)
            self.assertEqual(call.call_count, 5)

    def test_concurrent_requests_spread_and_failures_cool_down(self):
        pool = EndpointPool()
        origins = (REMOTE_ORIGIN, LOCAL_ORIGIN)
        self.assertEqual(pool.acquire(origins, set()), REMOTE_ORIGIN)
        self.assertEqual(pool.acquire(origins, set()), LOCAL_ORIGIN)
        pool.release(REMOTE_ORIGIN, failed=True)
        pool.release(LOCAL_ORIGIN, failed=False)
        self.assertEqual(pool.acquire(origins, set()), LOCAL_ORIGIN)

    def test_failed_remote_probe_falls_back_to_local(self):
        api = LocalQwen([])
        api.origins = (REMOTE_ORIGIN, LOCAL_ORIGIN)
        with patch("qwen_provider.POOL", EndpointPool()), \
                patch.object(api, "verify_remote", side_effect=InferenceError("remote unavailable")), \
                patch("inference.DeepSeek.request", return_value={"choices": []}) as request:
            self.assertEqual(api.request("test", "/v1/completions"), {"choices": []})
        self.assertEqual(request.call_args.kwargs["origin"], LOCAL_ORIGIN)


class NativeInlinePrefixTest(unittest.TestCase):
    def test_native_inline_requires_its_own_closure(self):
        api = LocalQwen([])
        choice = dict(finish_reason="stop", text="section", stop_reason="</fork>")
        with patch.object(api, "render", return_value="PREFIX"), patch.object(
            api, "generate", return_value={"choices": [choice]}
        ):
            self.assertEqual(api.prefix("leaf", [], [], "", 100, "</fork>"), "section</fork>")
            choice["stop_reason"] = None
            with self.assertRaisesRegex(InferenceError, "missing native branch closure"):
                api.prefix("leaf", [], [], "", 100, "</fork>")
            self.assertEqual(api.prefix("leaf", [], [], "", 100, "\n## "), "section")
