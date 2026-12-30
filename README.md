# Rasta for iPhone: navigation for all of Pakistan

An iPhone app and nothing else. The whole country is inside the app (about 400 MB): the map with its streets, water, parks and hills, every road
(2.8 million pieces), 396,000 places, 51 million buildings in 3D, 3D roads, search and routing. All of it works without internet; only carpool, live traffic from others and signing in need it.
Internet adds live traffic, today's weather and pictures from above.

## Put it on your iPhone
You need a Mac with [Xcode](https://apps.apple.com/app/xcode/id497799835) (free) and an iPhone with iOS 17 or later.

1. In Xcode, choose Settings > Accounts > + and sign in with your Apple ID (once).
2. On the iPhone, turn on Settings > Privacy & Security > Developer Mode (once), and connect it to the Mac with a cable.
3. Double-click `install.command`. If macOS blocks it, open Terminal in this folder and run `sh install.command`.
   The first time it downloads the map (380 MB) and about 60 MB of libraries, and builds for a few minutes.
4. The first time, allow the app on the iPhone: Settings > General > VPN & Device Management > your Apple ID > Trust.

With a free Apple ID an app stops opening after 7 days. Run `install.command` again to renew it: your places and everything it learned stay.
A paid [Apple Developer](https://developer.apple.com/support/compare-memberships/) account makes that a year.

## What it learns, and where that stays
Finished drives teach it how fast each road is at each hour and how far off its arrival times were. All of it stays on the phone
(holding "Hold to forget everything" for two seconds deletes it; push a trip, a saved or a recent place to the left to delete only that one). Demo drives teach nothing, are not kept in My trips, and switch off when the app is opened again. For live traffic and places it does not
know, the app asks Mapbox, TomTom and OpenStreetMap search, which then see the start and end, the words or the spot asked for.

**Live** is on for everybody (switch: "Live traffic" under You); the first screen says so. While the app is open, the phone sends how fast the roads under it are and where it is, without a name, and gets the
speeds everybody else measured. Other phones see only road speeds. Only the app's owner sees the positions, as dots; only the last one is kept, and the first and last 300 m of a trip are left out.
The nameless account behind it is new every day. Switching it off removes the dot and the speeds; the sums per road, which name nobody, stay.

## What is where
| File | What |
|---|---|
| `App/` | the iPhone side in Swift: start-up, location, voice, sharing, reminders, and guidance while another app is in front |
| `Card/` | the card on the lock screen during a drive |
| `web/` | the screens: map, search, directions, navigation, 3D roads. `style.js` draws the map and the buildings, `landmarks.js` the landmarks; `native.js` talks to the iPhone, `google.js` adds Google's places and live traffic (private tests only; needs `"google_key"` in `data/map_config.json`: one key for every phone, so set daily limits for it in the Google Cloud console) |
| `web/carpool.js`, `server/` | carpool: offering and asking for seats; `server/firestore.rules` says who may read what on the shared server (Firebase, free plan). Its project goes into `data/map_config.json` as `"carpool": {"project": …, "key": …}`; without it the screens show examples |
| `web/live.js`, `web/cloud.js` | Live: sharing positions and road speeds; `cloud.js` talks to the shared server. Whoever has a document `owners/<e-mail address>` there (made by hand in the Firebase console) and signs in with that address sees everybody as dots on the map |
| `App/Login.swift` | signing in with Google (a choice): `"google": "<iOS client ID>"` in the same place switches it on, after Google is switched on under Authentication in the Firebase console. Signing in with Apple needs a paid developer account |
| `engine/` | the engine in Python. `main.py` starts it, `server.py` answers the screens, `world.py` loads the streets you need, `core.py` has the travel-time model and routes |
| `rust/cch/` | the fast router; built copies for iPhone and simulator are in `libraries/Router.xcframework` |
| `data/` | the country, ready to use: `roads.bin`, `scenery.bin` (3D roads), `places.bin`, `words.bin` (search), `buildings.bin`, `map.bin` (the background map), `hills.bin`: columns of numbers in small packed blocks (`engine/pack.py`), unpacked only where you are. Made by `tools/`, or downloaded ready-made by `install.command`; only `transit_lines.json`, `secrets.json` and `map_config.json` are edited by hand |
| `libraries/` | `get.sh` downloads Python, NumPy and Requests for iPhone; `embed.sh` puts them into the app |
| `tools/` | downloads the map data (`fetch_data.py`) and turns it into `data/` (`prepare.py`, `buildings.py`, `basemap.py`, `hillmap.py`); `source/` has the raw files and your street survey |
| `tests/` | checks of routes, search, learning and the server: `python3 tests/test_rasta.py`; that every road is painted: `python3 tests/test_roads.py`; the rules of the shared server: `tests/test_carpool.py`, `tests/test_live.py` |
| `web/tour.js` | a test run on the phone itself: demo drives in 9 places, with the pictures per second it measured |

## Refresh the map data
`pip install numpy scipy shapely requests osmium pyarrow maturin`, install [Rust](https://rustup.rs), then in `rust/cch` run `maturin build --release` and
`pip install target/wheels/*.whl`. Also install [tippecanoe](https://github.com/felt/tippecanoe) 2.50 or newer. After that `python3 tools/fetch_data.py` downloads everything
(about 5 GB pass through) and prepares it (under an hour and 12 GB of memory). Then install the app again. The raw files are not kept in this folder: they are only needed for this.

## Build the router for iPhone again
`rustup target add aarch64-apple-ios aarch64-apple-ios-sim`, then in `rust/cch`, for each of the two targets:
`PYO3_NO_PYTHON=1 IPHONEOS_DEPLOYMENT_TARGET=17.0 cargo rustc --release --lib --target aarch64-apple-ios --crate-type staticlib`.
Shrink it with `llvm-strip -S libcch_router.a` (not `-x`: Apple's linker crashes on that) and copy it into the matching folder of `libraries/Router.xcframework`.

## What is not in the repository
- Keys. On a second computer, copy `data/map_config.json` and `data/secrets.json` from the first one, never through a public place. To start afresh, copy `data/map_config.example.json` to `data/map_config.json` and fill it in; the least it needs is `{"mapbox_token": "pk...."}` (a free [Mapbox](https://account.mapbox.com) token; needed to start the map) and `data/secrets.json` with
  `{}` or `{"tomtom": "..."}`. Keep both private: they are copied into the app.
- The seven large files in `data/`. They are ready-made on the branch [map-data](../../tree/map-data): `install.command` downloads them (380 MB, once), or run `sh tools/get_data.sh`. `tools/fetch_data.py` makes them from the sources.

## Where the data comes from
[OpenStreetMap](https://www.openstreetmap.org/copyright) (ODbL), [Overture Maps](https://overturemaps.org) (places CDLA-Permissive 2.0, buildings and borders ODbL), [Foursquare Open Source Places](https://opensource.foursquare.com/os-places/) (Apache 2.0),
SRTM heights (NASA, public domain), [Mapillary](https://www.mapillary.com) (CC BY-SA). The map is drawn with Mapbox GL JS under Mapbox's terms.
