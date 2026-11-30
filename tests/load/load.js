// Load for the HPA demo and the NFR-001 check. Run it with tests/load/run.sh.
//
// browse: public listing search through the frontend's /api route, which is what the api
//         HPA sees. NFR-001: 95th percentile under 2 seconds.
// embed:  the matcher's /embed with a real photo, only when MATCHER_URL is set. The
//         matcher is not public, so run.sh reaches it with a port-forward.
import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://waldo-control-plane:30080";
const MATCHER = __ENV.MATCHER_URL || "";
const PEAK_VUS = Number(__ENV.PEAK_VUS || 40);
const HOLD = __ENV.HOLD || "3m";

const photo = open("../../services/matcher/tests/images/chelsea.jpg", "b");

// Short ramp up, a hold that gives the HPA time to add pods, then a drop to nothing.
const stages = [
  { duration: "1m", target: Math.ceil(PEAK_VUS / 4) },
  { duration: "2m", target: PEAK_VUS },
  { duration: HOLD, target: PEAK_VUS },
  { duration: "30s", target: 0 },
];

export const options = {
  scenarios: {
    browse: { executor: "ramping-vus", exec: "browse", stages },
    ...(MATCHER && {
      embed: {
        executor: "ramping-vus",
        exec: "embed",
        // The matcher is much heavier per request, so it needs far fewer clients.
        stages: stages.map((s) => ({ ...s, target: Math.max(1, Math.ceil(s.target / 8)) })),
      },
    }),
  },
  thresholds: {
    "http_req_duration{scenario:browse}": ["p(95)<2000"],
    "http_req_failed{scenario:browse}": ["rate<0.01"],
    ...(MATCHER && { "http_req_failed{scenario:embed}": ["rate<0.01"] }),
  },
};

const QUERIES = ["", "q=bag", "q=umbrella", "kind=lost", "kind=found", "q=keys&sort=newest"];

export function browse() {
  const q = QUERIES[Math.floor(Math.random() * QUERIES.length)];
  const res = http.get(`${BASE}/api/listings?page_size=20${q ? "&" + q : ""}`, {
    tags: { name: "GET /api/listings" },
  });
  check(res, { "status 200": (r) => r.status === 200 });
  sleep(0.2);
}

export function embed() {
  const res = http.post(`${MATCHER}/embed`, photo, {
    headers: { "Content-Type": "image/jpeg" },
    tags: { name: "POST /embed" },
    timeout: "30s",
  });
  check(res, { "status 200": (r) => r.status === 200 });
}
