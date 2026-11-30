// Steady traffic through the frontend while tests/load/live-patch.sh restarts the pods.
// A deploy during traffic must not fail one request: any failed request fails the run.
import http from "k6/http";
import { check } from "k6";

const BASE = __ENV.BASE_URL || "http://waldo-control-plane:30080";
const RATE = Number(__ENV.RATE || 20);
const DURATION = __ENV.DURATION || "6m";

export const options = {
  scenarios: {
    steady: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: 20,
      maxVUs: 100,
    },
  },
  thresholds: {
    // Not a rate: one failure in thousands of requests is still a failed live patch.
    http_req_failed: ["count==0"],
    checks: ["rate==1"],
    http_req_duration: ["p(95)<2000"],
  },
};

// The page (served by the frontend pods) and the api behind it (through the frontend's proxy).
const PATHS = ["/", "/api/listings?page_size=20", "/api/listings?kind=lost", "/healthz"];

export default function () {
  const path = PATHS[Math.floor(Math.random() * PATHS.length)];
  const res = http.get(`${BASE}${path}`, { tags: { name: `GET ${path.split("?")[0]}` } });
  check(res, { "status 200": (r) => r.status === 200 });
}
