# Rasta on the web

One small server gives people a landing page (`/`) with two choices: the web app (`/app/`) or the Android app (`/download/Rasta.apk`).
It uses `engine/` and `web/` unchanged. What differs on the web is in `serve.py` and `client/`.

## Try it on this computer
`pip install numpy requests`, build and install the router (see the main README), then `python webapp/serve.py` and open http://localhost:8080.
Checks, while it runs: `python webapp/test_web.py`.

## Put it online
Any host that runs a container from `webapp/Dockerfile` (build context: the project's folder) and gives it an https address will do. Phones share their location only with https pages.
Start with 8 GB of memory and 2 processor cores: the checks (5 cities and a trip across the country at once) reached 6 GB. For less, lower `WINDOW_ROADS` to 330000, the value of the phone app.

| Setting | What |
|---|---|
| `MAPBOX_TOKEN` | required: a public Mapbox token (`pk.…`). Make one only for the website and limit it to your web address in your Mapbox account |
| `APK_URL` | the https address of the APK, for example of a GitHub Release. Without it the page says "Coming soon" |
| `APK_MB` | the size shown on the page (408 by default) |
| `TRUST_PROXY` | how many proxies stand in front of the server (1 on most hosts; 2 with Cloudflare in front of that). Wrong values make the limit per visitor useless |
| `CARPOOL` | optional: `{"project": "…", "key": "…"}`; without it carpool shows examples and Live is off |
| `TOMTOM_KEY`, `WINDOW_ROADS` | optional: live incidents; how many roads stay in memory (660000) |

Run one copy, not several small ones: the roads in memory are what makes it fast.
Open-Meteo's free weather and OpenStreetMap's public search are for small, non-commercial use. A popular or paid service needs its own plans there.

## What is kept
Nothing about visitors: no cookies, no log of requests. Ratings, notes, prices, cameras and reports stay in the visitor's browser.
Without `CARPOOL` GPS tracks are never sent. With it Live is on, as in the phone apps: the page says so before it asks for the location, leaves out the first and last 300 m of a trip,
the server turns the rest into speeds per road without keeping it (`crowd.py`), and the page shares those speeds and its position, without a name, on the Firebase project.

## Not on the web
Signing in with Google, and with it the owner's dots: Google only answers to web addresses registered with it, and the free link is a new one each time. The Google key (`google_key`): every visitor could read it.
The host you choose may keep logs of its own.
