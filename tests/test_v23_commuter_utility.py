"""Unit & integration tests for Arugil V2.3 Hub Interchange Guides & Background Web Push."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.boundary_check import check_api_routes, check_public_build
from public.build_public import build_public_dist
from tests.test_public_build import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_gtfs,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]
HUB_GUIDES_PATH = ROOT / "cities" / "chennai" / "hub_interchanges.json"


class V23CommuterUtilityTests(unittest.TestCase):
    def test_hub_interchanges_contract(self) -> None:
        self.assertTrue(HUB_GUIDES_PATH.is_file(), f"Missing {HUB_GUIDES_PATH}")
        data = json.loads(HUB_GUIDES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], "arugil-hub-interchanges/v1")
        self.assertEqual(data["city_id"], "in-tn-chennai")
        hubs = data["hubs"]
        self.assertGreaterEqual(len(hubs), 8)
        for hub in hubs:
            for key in ("hub_id", "name", "name_local", "tip_en", "tip_ta", "walk_min_range"):
                self.assertTrue(hub.get(key), f"Missing {key} in hub {hub.get('hub_id')}")
            self.assertTrue(12.80 <= float(hub["lat"]) <= 13.20)
            self.assertTrue(80.05 <= float(hub["lon"]) <= 80.32)

    def test_public_build_emits_interchanges_push_sw_and_passes_boundary(self) -> None:
        check_api_routes(ROOT / "api")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
            )
            self.assertTrue(summary["boundary_check_passed"])
            check_public_build(dist_dir)

            self.assertTrue((dist_dir / "data-public" / "hub_interchanges.json").is_file())
            self.assertTrue((dist_dir / "assets" / "modules" / "commute" / "interchange_guide.js").is_file())
            self.assertTrue((dist_dir / "assets" / "modules" / "commute" / "push_client.js").is_file())

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./data-public/hub_interchanges.json", sw_js)
            self.assertIn('self.addEventListener("push"', sw_js)
            self.assertIn('self.addEventListener("notificationclick"', sw_js)

    def test_interchange_guides_and_web_push_crypto_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        script = f"""
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import {{ findInterchangeNear, renderInterchangeGuideHtml }} from "file://{ROOT}/ui/commute/interchange_guide.js";
import {{ getPushSupportStatus }} from "file://{ROOT}/ui/commute/push_client.js";
import {{
  base64UrlEncode,
  createMemoryPushStore,
  encryptPushPayload,
  matchSubscriptionAlerts,
  processPushAction,
  signVapidJwt,
}} from "file://{ROOT}/api/push.js";

// 1. Interchange guide matching & EN/TA rendering
const hubDoc = JSON.parse(fs.readFileSync("{HUB_GUIDES_PATH}", "utf8"));
const centralHub = findInterchangeNear({{ lat: 13.0828, lon: 80.2709, hubGuides: hubDoc.hubs }});
assert.ok(centralHub && centralHub.hub_id === "central");
const noHub = findInterchangeNear({{ lat: 12.8200, lon: 80.0500, hubGuides: hubDoc.hubs }});
assert.equal(noHub, null);

const enCard = renderInterchangeGuideHtml(centralHub, "en", false);
assert.ok(enCard.includes("Interchange Guide"));
assert.ok(enCard.includes("Park Town MRTS"));
const taCompact = renderInterchangeGuideHtml(centralHub, "ta", true);
assert.ok(taCompact.includes("சென்ட்ரல்"));

// 2. Zero-dep VAPID ES256 JWT + RFC 8291 aes128gcm encryption
const vapidEcdh = crypto.createECDH("prime256v1");
vapidEcdh.generateKeys();
const vapidPub = base64UrlEncode(vapidEcdh.getPublicKey());
const vapidPriv = base64UrlEncode(vapidEcdh.getPrivateKey());

const jwt = signVapidJwt({{
  endpoint: "https://fcm.googleapis.com/fcm/send/sample-token",
  vapidPublicKey: vapidPub,
  vapidPrivateKey: vapidPriv,
}});
const parts = jwt.split(".");
assert.equal(parts.length, 3);
assert.equal(Buffer.from(parts[2].replace(/-/g, "+").replace(/_/g, "/"), "base64").length, 64);

const uaEcdh = crypto.createECDH("prime256v1");
uaEcdh.generateKeys();
const p256dh = base64UrlEncode(uaEcdh.getPublicKey());
const auth = base64UrlEncode(crypto.randomBytes(16));
const encrypted = encryptPushPayload({{
  payloadText: JSON.stringify({{ title: "Arugil", body: "OMR slow" }}),
  p256dh,
  auth,
}});
assert.ok(encrypted.length > 86); // 21-byte header + 65-byte AS public key + ciphertext+tag
assert.equal(encrypted.readUInt32BE(16), 4096);
assert.equal(encrypted.readUInt8(20), 65);

// 3. Push subscription store, alert matching & dispatch auth
const store = createMemoryPushStore();
const subRes = await processPushAction(
  {{
    action: "subscribe",
    subscription: {{ endpoint: "https://push.example.com/sub/1", keys: {{ p256dh, auth }} }},
    corridors: [{{ name: "Guindy", lat: 13.0067, lon: 80.2206 }}],
    routes: ["21G"],
    peakWindow: "am",
    lang: "en",
  }},
  store
);
assert.equal(subRes.status, 201);
assert.equal(await store.count(), 1);

const matched = matchSubscriptionAlerts(
  {{ corridors: [{{ name: "Guindy", lat: 13.0067, lon: 80.2206 }}], lang: "en" }},
  [{{ from_stop: "Guindy Estate", speed_now: 8.4, lat: 13.0070, lon: 80.2210 }}],
  []
);
assert.ok(matched && matched.body.includes("Guindy Estate"));

const unauth = await processPushAction(
  {{ action: "dispatch" }},
  store,
  {{ cronSecret: "secret-123", authHeader: "Bearer wrong", vapidPublicKey: vapidPub, vapidPrivateKey: vapidPriv }}
);
assert.equal(unauth.status, 401);

const unsubRes = await processPushAction(
  {{ action: "unsubscribe", endpoint: "https://push.example.com/sub/1" }},
  store
);
assert.equal(unsubRes.status, 200);
assert.equal(await store.count(), 0);

// 4. Push client graceful offline fallback
const offlineStatus = await getPushSupportStatus(async () => ({{ ok: false, status: 404 }}));
assert.equal(offlineStatus.offline, true);
assert.equal(offlineStatus.enabled, false);

console.log("NODE_V23_OK");
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node V2.3 test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("NODE_V23_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
