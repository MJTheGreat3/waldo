// NFR-002: listing creation returns confirmation within 3 seconds (95th percentile), not
// counting asynchronous matching. Run it with tests/load/create.sh.
//
// A few throwaway accounts send listings at a steady rate: POST /listings (the measured
// call), then a photo upload to it. The listings stay drafts, so nothing is matched and nobody
// is notified; set PUBLISH=1 to publish them too, which queues real matching jobs and can
// notify real owners, so do that only on a cluster without real data. Every account, with its
// listings and photos, is deleted at the end.
import http from "k6/http";
import { check } from "k6";
import { Trend } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://waldo-frontend";
const USERS = Math.min(Number(__ENV.USERS || 6), 8); // register is limited to 10 an hour per client
const RATE = Number(__ENV.RATE || 2); // listings a second
const DURATION = __ENV.DURATION || "2m";
const PUBLISH = __ENV.PUBLISH === "1";
const PHOTO = open(__ENV.PHOTO || "../../services/matcher/tests/images/chelsea.jpg", "b");
const RUN = `${Date.now()}`;

const createTime = new Trend("listing_create_ms", true);
const uploadTime = new Trend("photo_upload_ms", true);
const publishTime = new Trend("listing_publish_ms", true);

export const options = {
  scenarios: {
    create: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: USERS,
      maxVUs: USERS * 4,
    },
  },
  thresholds: {
    // NFR-002.
    listing_create_ms: ["p(95)<3000"],
    // The upload and the publish are not in NFR-002, but a slow one would be noticed.
    photo_upload_ms: ["p(95)<5000"],
    ...(PUBLISH && { listing_publish_ms: ["p(95)<3000"] }),
    http_req_failed: ["rate<0.01"],
    checks: ["rate>0.99"],
  },
};

const json = { "Content-Type": "application/json" };

function iso(daysAgo) {
  return new Date(Date.now() - daysAgo * 86400000).toISOString();
}

export function setup() {
  const accounts = [];
  for (let i = 0; i < USERS; i++) {
    const email = `nfr002-${RUN}-${i}@example.com`;
    const password = `Nfr002-${RUN}-${i}-pass`;
    // Signing up starts a new session and ends the one the cookie holds, so each account
    // registers with an empty jar; otherwise only the last account would stay signed in.
    http.cookieJar().clear(BASE);
    const res = http.post(
      `${BASE}/api/auth/register`,
      JSON.stringify({ email, display_name: `NFR-002 ${i}`, password }),
      { headers: json, tags: { name: "setup register" } },
    );
    if (res.status !== 201) {
      throw new Error(`register ${i} failed with ${res.status}: ${res.body} (10 an hour per client)`);
    }
    accounts.push({
      email,
      password,
      session: res.cookies.waldo_session[0].value,
      csrf: res.json("csrf_token"),
    });
  }
  return { accounts };
}

export default function (data) {
  const me = data.accounts[(__VU - 1) % data.accounts.length];
  const jar = http.cookieJar();
  // k6 empties the jar between iterations, so the session goes in every time.
  jar.set(BASE, "waldo_session", me.session, { path: "/" });
  const headers = { ...json, "X-CSRF-Token": me.csrf };

  const created = http.post(
    `${BASE}/api/listings`,
    JSON.stringify({
      kind: "lost",
      title: `Load test umbrella ${__VU}-${__ITER}`,
      description: "A grey umbrella left near the library, created by the load test.",
      category: "other",
      area: "Library",
      occurred_from: iso(3),
      occurred_to: iso(2),
    }),
    { headers, tags: { name: "POST /api/listings" } },
  );
  createTime.add(created.timings.duration);
  if (!check(created, { "listing created": (r) => r.status === 201 })) return;
  const id = created.json("id");

  const uploaded = http.post(
    `${BASE}/api/listings/${id}/photos`,
    { file: http.file(PHOTO, "photo.jpg", "image/jpeg") },
    { headers: { "X-CSRF-Token": me.csrf }, tags: { name: "POST /api/listings/{id}/photos" } },
  );
  uploadTime.add(uploaded.timings.duration);
  check(uploaded, { "photo uploaded": (r) => r.status === 201 });

  if (PUBLISH) {
    const published = http.post(`${BASE}/api/listings/${id}/publish`, null, {
      headers,
      tags: { name: "POST /api/listings/{id}/publish" },
    });
    publishTime.add(published.timings.duration);
    check(published, { "listing published": (r) => r.status === 200 });
  }
}

export function teardown(data) {
  const jar = http.cookieJar();
  for (const me of data.accounts) {
    jar.set(BASE, "waldo_session", me.session, { path: "/" });
    http.del(`${BASE}/api/auth/me`, JSON.stringify({ password: me.password }), {
      headers: { ...json, "X-CSRF-Token": me.csrf },
      tags: { name: "teardown delete account" },
    });
  }
}
