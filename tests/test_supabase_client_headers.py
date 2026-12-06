from __future__ import annotations

import unittest
from unittest.mock import patch

import httpx
from supabase import ClientOptions, create_client as sdk_create_client

from inventory_agent.client import create_supabase_client


class SupabaseClientHeaderTests(unittest.TestCase):
    def _capture_postgrest_headers(self, key: str) -> httpx.Headers:
        captured: list[httpx.Headers] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request.headers)
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=[],
            )

        http_client = httpx.Client(transport=httpx.MockTransport(handler))

        def configured_sdk_client(url: str, api_key: str):
            return sdk_create_client(
                url,
                api_key,
                options=ClientOptions(httpx_client=http_client),
            )

        # These are inert placeholders. The mock transport prevents network access.
        with (
            patch.dict(
                "os.environ",
                {
                    "SUPABASE_URL": "https://example.invalid",
                    "SUPABASE_KEY": key,
                },
                clear=False,
            ),
            patch("supabase.create_client", side_effect=configured_sdk_client),
        ):
            client = create_supabase_client()
            client.schema("inventory").table("suppliers").select("*").limit(0).execute()

        self.assertEqual(len(captured), 1)
        return captured[0]

    def test_modern_secret_key_is_apikey_only_for_postgrest(self) -> None:
        key = "sb_secret_placeholder_only"
        headers = self._capture_postgrest_headers(key)

        self.assertEqual(headers.get("apikey"), key)
        self.assertNotIn("authorization", headers)

    def test_legacy_service_role_jwt_keeps_sdk_bearer_compatibility(self) -> None:
        key = "eyJhbGciOiJIUzI1NiJ9.placeholder.signature"
        headers = self._capture_postgrest_headers(key)

        self.assertEqual(headers.get("apikey"), key)
        self.assertEqual(headers.get("authorization"), f"Bearer {key}")


if __name__ == "__main__":
    unittest.main()
