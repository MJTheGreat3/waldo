"""Fills Waldo with believable dummy data through its public api, as a browser would.

    SEED_PASSWORD=... python3 tests/demo/seed.py            # 8 accounts, 46 published listings
    SEED_PASSWORD=... python3 tests/demo/seed.py --delete   # removes them again

Eight accounts (seed-<name>@example.com, all with SEED_PASSWORD) publish 46 lost and found
listings across the categories, ten campus places and the last two weeks, each with a photo
from the matcher's evaluation set (services/matcher/eval/data, see its README for licences).
For twelve of the items both the lost and the found side are published, so the worker
matches them in the high band and notifies both owners. The astronaut and brick photos are
left out: docs/demo.md uses them. Running it again reuses the accounts and adds another set;
--delete removes the accounts through the api, with their listings and photo files.

Needs only the Python standard library. BASE_URL defaults to http://localhost:8080. The api
allows 10 registrations an hour from one address, which the 8 accounts fit.
"""

import http.cookiejar
import json
import os
import random
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

BASE = os.environ.get("BASE_URL", "http://localhost:8080") + "/api"
DATA = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "services", "matcher", "eval", "data"
)
random.seed(816)

PEOPLE = ["Priya", "Arjun", "Meera", "Rahul", "Sana", "Kiran", "Ananya", "Vikram"]
AREAS = [
    "Library 2nd floor",
    "Main canteen",
    "Lecture hall 3",
    "Hostel block B common room",
    "Sports complex changing room",
    "Computer lab 1",
    "Main gate bus stop",
    "Parking lot near admin block",
    "Seminar hall",
    "Cafeteria terrace",
]

# category, lost title, found title, lost description, found description
KINDS = {
    "book": (
        "books",
        "Textbook left behind",
        "Book found on a desk",
        "My textbook with notes in pencil in the margins. I think I left it after class.",
        "Found a textbook lying on a desk after the lecture. Handed it to the front office.",
    ),
    "bottle": (
        "accessories",
        "Water bottle missing",
        "Water bottle found",
        "My water bottle, I had it with me before lunch and lost track of it.",
        "Found a water bottle left on a bench. Keeping it at the reception desk.",
    ),
    "camera": (
        "electronics",
        "Lost my camera",
        "Camera found",
        "A compact camera in a small pouch. It has photos from the fest on it.",
        "Found a camera on a chair. It still has charge; I did not look through it.",
    ),
    "cup": (
        "other",
        "Coffee mug lost",
        "Mug left behind",
        "My mug, I use it every day. Left it somewhere between classes.",
        "Someone left their mug here. It is washed and waiting at the counter.",
    ),
    "laptop": (
        "electronics",
        "Laptop missing",
        "Laptop found",
        "My laptop in a grey sleeve. It has my project work on it, please get in touch.",
        "Found a laptop left behind after the session. It is locked; handed to security.",
    ),
    "shoe": (
        "clothing",
        "Lost a shoe after practice",
        "Shoe found in the changing room",
        "One of my sports shoes went missing after practice.",
        "A single shoe was left in the changing room. Kept aside for its owner.",
    ),
}
SEED = {  # extra items from the seed images
    "coffee": (
        "other",
        "lost",
        "Coffee cup with a lid",
        "A takeaway-style reusable cup with a lid, left on a table.",
    ),
    "coins": (
        "other",
        "found",
        "Some coins found near the vending machine",
        "A handful of coins found on the floor by the vending machine.",
    ),
    "rocket": (
        "other",
        "found",
        "Toy rocket model found",
        "A small rocket model, looks like part of a project. Found in the seminar hall.",
    ),
    "camera": (
        "electronics",
        "lost",
        "Old film camera lost",
        "A vintage film camera that belonged to my grandfather. Very important to me.",
    ),
}


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None

    def call(self, method, path, body=None, files=None):
        headers = {"Accept": "application/json"}
        if self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        data = None
        if files:
            boundary = uuid.uuid4().hex
            name, blob = files
            data = (
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
                    f"Content-Type: image/jpeg\r\n\r\n"
                ).encode()
                + blob
                + f"\r\n--{boundary}--\r\n".encode()
            )
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=60) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()[:200]


def password():
    pw = os.environ.get("SEED_PASSWORD", "")
    if len(pw) < 10:
        sys.exit("set SEED_PASSWORD (10 or more characters) for the seed accounts")
    return pw


def sign_in(name, pw):
    c = Client()
    email = f"seed-{name.lower()}@example.com"
    st, body = c.call(
        "POST", "/auth/register", {"email": email, "password": pw, "display_name": name}
    )
    if st == 409:
        st, body = c.call("POST", "/auth/login", {"email": email, "password": pw})
    if st not in (200, 201):
        sys.exit(f"{email}: {st} {body}")
    c.csrf = body["csrf_token"]
    return c


def when(days_ago):
    end = datetime.now(timezone.utc) - timedelta(days=days_ago, hours=random.randint(0, 8))
    return (end - timedelta(hours=random.randint(1, 5))).isoformat(), end.isoformat()


def publish(c, kind, category, title, description, area, days, photo):
    start, end = when(days)
    st, listing = c.call(
        "POST",
        "/listings",
        {
            "kind": kind,
            "title": title,
            "description": description,
            "category": category,
            "area": area,
            "occurred_from": start,
            "occurred_to": end,
        },
    )
    assert st == 201, (st, listing)
    with open(photo, "rb") as f:
        blob = f.read()
    st, p = c.call(
        "POST", f"/listings/{listing['id']}/photos", files=(os.path.basename(photo), blob)
    )
    assert st == 201, (st, p)
    st, published = c.call("POST", f"/listings/{listing['id']}/publish")
    assert st == 200, (st, published)
    return listing["id"]


def main():
    pw = password()
    if "--delete" in sys.argv:
        for name in PEOPLE:
            c = Client()
            st, body = c.call(
                "POST", "/auth/login", {"email": f"seed-{name.lower()}@example.com", "password": pw}
            )
            if st != 200:
                print("skip", name, st)
                continue
            c.csrf = body["csrf_token"]
            print("delete", name, c.call("DELETE", "/auth/me", {"password": pw})[0])
        return
    users = {n: sign_in(n, pw) for n in PEOPLE}
    pairs = sorted(
        {f[: -len("-lost.jpg")] for f in os.listdir(f"{DATA}/objectron") if f.endswith("-lost.jpg")}
    )
    by_kind = {}
    for p in pairs:
        by_kind.setdefault(p.split("-")[0], []).append(p)
    made, matched = 0, 0
    for kind, (cat, lost_t, found_t, lost_d, found_d) in KINDS.items():
        for i, pair in enumerate(by_kind[kind][:5]):
            owner, finder = random.sample(PEOPLE, 2)
            area = random.choice(AREAS)
            days = random.randint(1, 13)
            both = i < 2  # the first two of each kind: both sides, so the matcher pairs them
            if both or i % 2 == 0:
                photo = f"{DATA}/objectron/{pair}-lost.jpg"
                publish(users[owner], "lost", cat, lost_t, lost_d, area, days, photo)
                made += 1
            if both or i % 2 == 1:
                found_area = area if both else random.choice(AREAS)
                photo = f"{DATA}/objectron/{pair}-found.jpg"
                publish(
                    users[finder],
                    "found",
                    cat,
                    found_t,
                    found_d,
                    found_area,
                    max(0, days - 1),
                    photo,
                )
                made += 1
            matched += both
    for name, (cat, kind, title, desc) in SEED.items():
        who = random.choice(PEOPLE)
        photo = f"{DATA}/{name}-{kind}.jpg"
        publish(
            users[who], kind, cat, title, desc, random.choice(AREAS), random.randint(1, 10), photo
        )
        made += 1
    print(
        f"published {made} listings by {len(PEOPLE)} accounts;"
        f" {matched} lost/found pairs should match"
    )


if __name__ == "__main__":
    main()
