# Pakistan Navigation Engine: Methodology v4

## Where the app stands (22 December 2026)
Rasta is an iPhone app and nothing else, for the whole of Pakistan. The engine runs on the phone: no server, no account, one driver.
The sections below are the full design; this table says what is running today.

| Part | Built | Not built yet |
|---|---|---|
| Road graph | turn-aware graph of the country (5.7 million road directions, 11.7 million turns), private and closed roads, footpaths, flyovers and underpasses, 30 m terrain, passes that snow closes from November to April | the map knows only 130 turn bans in the country; few checkpoints and speed breakers |
| Whole country in a phone's memory | the network lies on disk, packed in 676 blocks (49 MB; lengths, turns and their angles are worked out again when a block is read); in memory is a window: the main roads of the whole country and every street around you, your destination and what you look at (about 320,000 road pieces, 0.9 s to build on a computer) | streets far from both ends of a trip: a route uses main roads there |
| Little memory held and thrown away | the router keeps only what a route needs and works out the rest when it draws one; what a way of travelling needs is let go after a minute without use, and an old window as soon as a new one stands. On the map, roads that look the same are one feature per 500 m square, areas you have left go, empty layers are hidden, and sources that ask for the same tiles share the answer | the first route after a minute's pause takes a moment longer |
| Map without internet | 380 MB for everything: every street, wood and river is kept once and cut into tiles on the phone (zoom 12 to 14), 51 million buildings as turned rectangles in steps of 50 cm, hills as what each zoom adds to the one before | building heights: hardly any are known, so they are estimates |
| Travel time | hourly traffic by road type, signals, weather, prayer and school times, road level, driver profile; each part of a long trip uses the traffic of the time you get there; live traffic from Mapbox (and TomTom with a key) | hourly history per road: grows with everybody's GPS trips |
| Search | CCH in Rust, checked against exact Dijkstra by `tests/`; an order worked out once for the country serves every window | CATCHUp (time-dependent index); the 10-minute slices above are the approximation used instead |
| Alternatives, rerouting | via-node alternatives; rerouting keeps your direction and your stops; a clearly faster route is offered, never forced | |
| Public transport | Metrobus and feeders with walking or cycling, opening hours | ULTRA / McRAPTOR, real timetables |
| Learning | road speeds shared by everybody who agreed (section Live); on the phone only: road speeds from your GPS track; from 5 finished trips an overall correction, from 50 also signals, speed breakers and U-turns | the neural models in section 6: they need thousands of trips |
| Left out on purpose | fleet coordination, live-location links | |

**Compared with Google Maps and Apple Maps.** Their advantage is live speeds from millions of phones; no method replaces that data, and nobody has yet
measured this app against them. What this app does that is specific to Pakistan: landmark instructions in Urdu, Islamabad's sector addresses, winter closures of the high passes, prayer-time and
market congestion, flood-prone roads in rain, motorway bans for motorcycles, fuel cost in rupees, and routing that works with no internet at all.
To settle it, drive the same 30 trips with both and compare predicted with actual times (section 8).

## 0. Design principles
- Use proven production patterns: separate the routing engine from the ML correction layer (Uber DeepETA, Google GNN).
- Every cost a road has must be updatable live without rebuilding the graph (CRP and CCH "customization").
- Arrival times are given as a probability distribution, not one number. Engine work is measured in microseconds; ETA accuracy is measured as % error.
- Excluded on purpose: gender as a cost input (replaced by personal driver profiles learned from trips) and area poverty level (replaced by objective road, lighting and incident measures). Using either would be discriminatory.

## 1. What existing systems do (verified)

| System | Backend method | Source |
|---|---|---|
| Bing / Azure Maps | CRP: partition into a multilevel overlay, apply new metric in under 1 s, supports turn costs | Delling et al., SEA'11; Bing blog 2012 |
| Google Maps (ETA) | Supersegments + Graph Neural Network; up to 40–50% fewer bad ETAs | DeepMind 2020; arXiv 2108.11482 |
| Google Maps (route choice) | RHIP inverse RL learns real driver preferences; +16–24% route match | ICLR 2024; arXiv 2305.11290 |
| Uber | Routing engine sum + DeepETA transformer learns the remaining error; latency of a few ms | Uber blog 2022 |
| KIT / BMW | CATCHUp: time-dependent CCH, small index, exact time-dependent routes, metric update in minutes | ESA 2020; arXiv 1910.12726 |
| Transit research | ULTRA + RAPTOR/McRAPTOR: unlimited walk/bike transfers + transit; delay-robust variants | arXiv 1906.04832, 2110.12954, 2310.20554 |
| OSRM | CH or MLD (CRP-style); MLD allows traffic updates | OSRM docs |
| Valhalla | Tiled bidirectional A*, time-aware costing, elevation | OSM wiki |
| GraphHopper | CH + landmarks, custom models, isochrones | GraphHopper docs |
| Waze | Crowdsourced probes + user reports (police, hazards, closures) | public product behaviour |

## 2. Layered architecture
```
[Data ingest] -> [L1 Road graph] -> [L2 Cost model] -> [L3 Engines] -> [L4 ML + live] -> [App]
     ^                                                                     |
     +-------------------- probes, reports, feedback ---------------------+
```

## 3. L1: Road graph (turn-aware)
- Each node is one direction of a road segment. Each edge is a turn movement (from segment, to segment).
- Region: Pakistan with Azad Kashmir and Gilgit-Baltistan. Speeds: the posted limit or a default per road class, less for bends (1.8 m/s² sideways) and, on main roads, for side streets and shops along them (the Grand Trunk Road is slower than its limit, a motorway is not).
- Rush hour counts fully where streets are dense and about a third in the country.
- **Segment attributes:**
  - geometry: length, lanes, width, divided or undivided
  - rules: road class, speed limit, one-way, heavy-vehicle and motorcycle bans (motorways), time-based closures
  - terrain: slope and elevation (SRTM/ALOS)
  - condition: surface quality, construction flag
  - visibility: lighting score, night visibility, fog susceptibility
  - frictions: speed breaker count and type, flood-prone flag, vendor or market zone, bus stops on the segment, pedestrian crossings
  - safety: accident rate (Empirical Bayes-smoothed)
  - local knowledge: "local-shortcut" familiarity score
- **Point features:** traffic lights (cycle and green split), police checkpoints and checkposts, filling stations (petrol, diesel, CNG, EV), mosques, schools, markets, hospitals, Metro stations, bus depots, feeder stops.
- **Turn attributes:** turn angle, U-turn slot (median design), junction type (signal, roundabout, interchange, uncontrolled), prohibited turns.

## 4. L2: Cost model
Travel time on segment e, entered at time t, by vehicle v, driver d, in weather w:

```
T(e,t,v,d,w) = L_e / v_eff + D_e(t)

v_eff = min( v_cap(v,e),  v_hist(e, slot(t)) * live(e,t) )
        * f_weather(e,w) * f_slope(e,v) * f_cond(v) * f_lanes(e,t) * f_driver(d)

D_e(t) = n_breakers(e)*delay_breaker(v)
       + E[signal_wait(e,t)]          # from cycle/split + arrival distribution
       + checkpost(e,t)               # fixed + time-of-day probability of being active
       + crossings(e,t)
       + vendor_friction(e,t)         # market hours
       + bus_dwell(e,t)
       + namaz_surge(e,t)             # near mosques, prayer times computed daily; Jumu'ah peak

turn(a,b,t,v) = f(angle, junction_type, U-turn queue(t), vehicle length)
```

- **Time slots:** 96 per day × day type (weekday, Friday, Saturday, Sunday, Ramadan, Eid, holiday, school-closed).
- **Rush hours:** learned per segment, never hard-coded.
- **Vehicle profiles:** car (petrol, diesel, CNG, hybrid, EV), motorcycle, rickshaw, van, truck, bus, bicycle, walking. Each sets v_cap, breaker delay, slope penalty, permitted roads, fuel use per km and range.
- **Vehicle condition:** age, AC, tyres and brakes. This scales slope penalties and fuel use.
- **Weather:** rain intensity raises flood-segment penalties up to closure; fog lowers visibility speed; heat affects bike and walk comfort.
- **Driver factor:** a personal speed ratio, reaction time and turn hesitancy, learned with a Bayesian update from the driver's own trips (L4).
- **Objectives (vector cost):**
  - time
  - distance
  - fuel cost (by fuel type)
  - risk (accidents, lighting at night, visibility)
  - comfort (U-turns, turns, breakers, slope)
  - reliability (variance of travel time)

## 5. L3: Engines
| Need | Algorithm | Why |
|---|---|---|
| Car, bike, motorcycle routing | **CCH** (metric-independent order; customize in under 1 s) for live costs | proven Bing/CRP-class speed |
| Time-dependent routing | **CATCHUp** (TD-CCH) on historical profiles + live overlay for the next ~60 min | exact time-dependent routes, small index |
| Alternative routes | Via-node / plateau with local-optimality, sharing and stretch limits | 2–3 genuinely different routes |
| Multi-objective | Scalarised weights per user profile; optional Pareto set (bounded MCD) for "safe vs fast" | user choice |
| Transit + walk + bike | **ULTRA + McRAPTOR**, delay-robust variant; GTFS built for Red, Orange, Blue and Green lines + ~14 e-feeder routes | best multimodal method known |
| Fuel and charging stops | Route through a station chosen by range and price | low fuel or EV |
| Nearby places ("relative places") | PHAST/RPHAST one-to-many + isochrones | nearest open CNG, mosque, hospital by travel time |
| Rerouting mid-trip | Re-query from the current edge with hysteresis (switch only if more than X% better) | stable guidance |

## 6. L4: Live intelligence and learning
1. **Probes:** app GPS → HMM map-matching → per-segment speeds every 30–60 s.
2. **Incident detection:** sudden speed drops + clusters of user reports → closure or penalty (protests, containers, VIP movement, accidents, flooding).
3. **External feeds:** ITP alerts, CDA construction notices, weather and rainfall, prayer-time calculator, transit real-time if available.
4. **Other maps:** Google and Waze can only be used through their licensed APIs.
5. **Short-term traffic forecast:** spatio-temporal graph neural network over the road graph, 15–60 min ahead.
6. **ETA post-processing:** engine ETA + a transformer predicts the remaining error, giving P10/P50/P90 arrival times (Uber DeepETA pattern). Target: under 5 ms.
7. **Route preference:** RHIP-style inverse RL learns how locals actually drive, including intuitive shortcuts versus following the map.
8. **Personal driver model:** Bayesian per-driver factors (speed, reaction time, turns), opt-in, stored privately.
9. **Accident model:** Empirical Bayes risk per segment and junction, updated as new crashes are reported.

## 7. Data acquisition plan
| Data | Source | Status |
|---|---|---|
| Base graph | OpenStreetMap, Pakistan extract | done |
| Elevation | SRTM 1-arcsec | done |
| Businesses, phone numbers, addresses | Overture Maps | done |
| Transit | CDA / Metro routes and stops → hand-built GTFS | build |
| Prayer times | computed (University of Islamic Sciences, Karachi method) | compute |
| Weather | Open-Meteo API (PMD as reference) | API |
| Signals, checkpoints, breakers, vendors, lighting | field survey + crowd reports + inferred from GPS stop patterns | collect |
| Traffic history | our own probes (cold start: speeds by road class and hour) | collect |
| Accidents | Rescue 1122 / ITP if obtainable, else crowd reports | request |

## 8. Accuracy and evaluation
- **Engine:** query p50 under 1 ms, p99 under 10 ms; live update under 1 s.
- **ETA:** MAPE and the share of trips with more than 20% error; P10–P90 interval coverage of about 80%.
- **Route quality:** route-match rate against real GPS trips; rate at which users accept reroutes.
- **Fairness and safety audit:** no routing that systematically sends through-traffic into residential streets.

## 9. Tech stack
- Core: Rust (CCH / CATCHUp ported from kit-algo, MIT/BSD) with C++ RoutingKit as reference.
- The app: a Swift shell (location, voice, sharing, background guidance) around a web view with the map (Mapbox GL).
- The engine: Python 3.14 and NumPy inside the app, with the Rust router linked in. It answers the screens on 127.0.0.1 only.
- Preparation on a computer: SciPy and Shapely turn the raw map data into plain columns the phone reads in place, and places into one SQLite file (`tools/prepare.py`).

## 10. The screens and the 3D view
Decided once and kept in code, so there is nothing to tune: a setting exists only where drivers differ (vehicle, voice, light or dark, what to show on the map).
- **One meaning per colour** (`app.css`, `style.js`): cobalt is the way to go and what you can touch; amber and red are slow traffic; purple is up a flyover, turquoise down an underpass. Free roads are not painted.
- **Our own map** (`style.js`) from data inside the app, by day and by night, with few layers, English and Urdu city names, and exact colours whatever the light.
- **Buildings** of the whole country (51 million) are stored as turned rectangles, the big ones with their outline: 5 bytes each. The phone turns the squares around you into map tiles in about 10 ms
  (`engine/houses.py`). Heights are mostly guessed, one to three floors, because almost none are mapped.
- **Places** come from OpenStreetMap, Overture and Foursquare, without doubles. Left out are places whose only position is "somewhere in the city": the route would lead you to the wrong spot.
- **Roads** never go missing: the base map's roads always stay underneath, and near the ground they take the asphalt colour of our own roads (`roads.js`), which add true widths and lanes, and draw a bend as a curve instead of a fold. Footpaths are hidden while you drive. A road below ground is darker and passes under the roads that cross it. `tests/test_roads.py` checks this in the drawn picture, at 32 places from city centres to mountain valleys.
- **The ground is flat.** Hills are shaded, not raised: raised ground had to be drawn twice for every picture, and roads, flyovers and the car never sat cleanly on it. Without it a picture needs 10 to 15 times fewer points.
- **The car** is drawn by our own layer (`street3d.js`) in the same step as the camera moves, so the two can't drift apart. 60 pictures a second, or an even 30 where the phone can't keep up.
- **The route appears first**, its alternatives and the times by motorcycle, bus, on foot and by bicycle after it, one by one: asked for together they held each other up.
- **Buildings** stand in 3D from street level. While you drive none is higher than two floors, so that they never hide the car or the turn. Where no height is mapped it is guessed at one to three floors. Buildings and roads come from different surveys: a building that reaches over a road is left out (`roads.js`).
- **Landmarks** (`landmarks.js`): 12 buildings people steer by, modelled by hand at their mapped place, floodlit at night. Heights and shapes are simplified; footprints come from OpenStreetMap where it has them.
- **Driving**: one card with the turn, the lanes and the turn after it. A line under it runs empty as the turn comes and the card turns cobalt when it is time to act. A strip above the bottom edge shows the whole trip with its slow parts.
- **Street lights and signals** stand along the roads in 3D, a little larger than life so that the driving camera sees them. In the dark the lamps glow and light the road. Main roads have them unless the map says unlit, on the median or, where it is too narrow, at the kerb; smaller roads only where a lamp is mapped or photographed. A signal shows all three colours: which one is lit is not known. About 480 signals are mapped in the whole country.
- **On the map** signals are marked, and you can switch on toll plazas, bus stops and parking. Speed cameras, checkpoints and speed breakers are too rarely mapped in Pakistan to be a layer you could trust; the ones we know are announced on your way.
- **Home** shows the minutes to Home and Work now; Work comes first before 1 pm, Home after.
- **The time left follows your speed.** The route's own time says how fast each part should go; `Pace` in `web/app.js` compares it with how fast you really are. The last minute counts for the next 4 km, the last ten minutes for the rest, so a red light adds little and a real jam adds a lot. On a long trip a stop counts for less. The arrival time stays put until it is 20 seconds out (a minute on a trip of hours), so it doesn't flicker. `App/Guide.swift` does the same sums for the lock screen and the small window.
- **Google** (`web/google.js`): with your own key in the settings, Google's places join the search, the nearby lists, the map and the place details, and its live traffic gives the time and the colours of your route. Points along the route keep Google on the same roads; if it still goes another way, its speed is used, and its jams where both ways share a road; otherwise Rasta's own idea of where it is slow stays. The route's colour flows from blue over green, yellow and orange to red (`Jam` in `web/app.js`). On the way it asks again every 5 minutes. A counter per day stops below the free amount, and without internet or key Rasta uses its own data. Google's terms forbid its content on another map and a substitute for Google Maps: this is for private tests and must come out before anybody else gets the app.
- **Emissions**: every route shows its CO₂, the week shows it per day under the minutes driven. It is the fuel your kind of vehicle uses on average times what a litre gives off (US EPA: petrol 2.32 kg, diesel 2.70 kg; CNG about 2.70 kg a kilogram; electricity 0.35 kg a kWh, Pakistan's mix in 2024), and 0.034 kg a kilometre for a bus passenger (EPA). An estimate: extra fuel in jams and uphill is not in it, nor is making the fuel.
- **Carpool** (`web/carpool.js`): the driver sets the price of a seat (inDrive lets both sides bid; here one price is said and the other side takes it or not). Rasta suggests the fuel shared by everybody in the car, as BlaBlaCar does, and who rides part of the way pays that part. An offer is shown when it passes both your ends in the right order, within the detour the driver allows, up to three hours after you want to leave. The driver sees what each pickup costs in time, worked out on the real roads, before saying yes; then both places become stops in driving order. Offers carry a first name and a rounded route without its ends. Exact places, phone numbers and the number plate open only after a yes, enforced by the server (`server/firestore.rules`), and a code on both phones shows it is the right person. Requests arrive only while Rasta is on the screen. Not there yet: checked phone numbers, ratings, messages, paying in the app, the driver's position on the rider's map. Before it goes public: whether taking a share of the costs in a private car needs a permit has to be checked for each province.
- **Live** (`web/live.js`, `engine/live.py`): phones that agreed share how much longer than the model each road took. For the last 20 minutes the middle value of all phones counts, fading with age; one phone counts a third, three count fully, so one wrong phone changes little. Every drive is also added to a sum per road and hour of the week. A prediction takes that hour first, then the same hour on similar days (Monday to Thursday, Friday, weekend) at half weight, and for roads nobody drove, what roads of the same kind within about 13 km do. In a made-up rush hour with 30% of the main roads driven, the mean error of the time per road fell from 0.81 to 0.08 on those roads and 0.20 on the others; on real traffic it is not measured yet. Limits: a web page sleeps, so nothing is shared while Rasta is not on the screen; somebody who changes the app could send wrong speeds; the history starts anew when the map file changes; the free server is enough for roughly 300 people driving half an hour a day. Before a public release the adding-up belongs on a server of its own.
- **Signing in** with Google is a choice and gives the carpool account a lasting owner. The account of Live is a separate, nameless one, so a dot never leads to a person's account.
- **Outside the app** a drive stays in sight (`App/RideShow.swift`): a card on the lock screen (a Live Activity, `Card/`) and a small window over other apps (picture in picture, drawn by the app, because iOS puts the map to sleep). Both show the next turn, the time left, the arrival time and the distance. `App/Guide.swift` works them out from the position alone. After leaving the route they say so: only the open app can find a new one. The small window can be switched off in the settings.
- **Movement** explains what happened and is over in less than 300 ms; the driving screen has none beyond the turn card. What cannot be taken back must be held until its button is full. Saving draws a tick, rows are deleted by pushing them to the left, and touch areas are larger than they look. Nearby shows the seven most wanted kinds first, the rest behind More.
- **Search** also takes a point somebody sent you: coordinates in the usual ways of writing them, or a long map link that has them in it. Short links would need the internet.

## 11. Build phases
1. OSM + elevation → turn-aware graph → CCH static routing (car, motorcycle, walk, bike).
2. Cost model with configurable penalties + prayer and weather modifiers.
3. GTFS for Metro + feeders → ULTRA-McRAPTOR.
4. Probe pipeline + live customization + incident detection.
5. ML: forecast, ETA post-processing, IRL preferences, personal profiles.
6. App: navigation UI, nearby places, reports.

## Sources
- DeepMind GNN ETA: https://deepmind.google/discover/blog/traffic-prediction-with-advanced-graph-neural-networks/ , https://arxiv.org/abs/2108.11482
- Google IRL (RHIP): https://arxiv.org/abs/2305.11290 , https://research.google/blog/world-scale-inverse-reinforcement-learning-in-google-maps/
- Uber DeepETA: https://www.uber.com/en-US/blog/deepeta-how-uber-predicts-arrival-times/
- CRP / Bing: https://www.microsoft.com/en-us/research/publication/customizable-route-planning/ , https://blogs.bing.com/maps/2012/01/05/bing-maps-new-routing-engine
- CATCHUp: https://arxiv.org/abs/1910.12726 , https://www.mdpi.com/1999-4893/14/3/90
- ULTRA: https://arxiv.org/pdf/1906.04832 , https://arxiv.org/pdf/2110.12954 , https://arxiv.org/pdf/2310.20554
- Islamabad Metro: https://en.wikipedia.org/wiki/Rawalpindi%E2%80%93Islamabad_Metrobus , https://propakistani.pk/2024/12/05/key-routes-and-stations-islamabad-red-orange-blue-and-green-metro-lines/
- Engine comparison: https://wiki.openstreetmap.org/wiki/Routing/OnlineRouters
