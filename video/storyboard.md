# Wnesny demo video: storyboard

Written by `make_video.py --storyboard` from `video/storyboard.py`. Planned length 4:57 (limit 4:40 to 5:00). Every scene is recorded from the real app running as a throwaway copy with demo accounts; nothing is mocked up.

| # | Scene | Starts | Length | Kind | Status |
|---|---|---|---|---|---|
| 0 | Title | 0:00 | 5 s | card | built |
| 1 | Account and profile | 0:04 | 39 s | single | built |
| 2 | Offer a ride | 0:43 | 27 s | single | built |
| 3 | Find a ride | 1:09 | 48 s | single | built |
| 4 | Accept and the trip | 1:57 | 66 s | split | built |
| 5 | Ride now and Drive now | 3:03 | 52 s | split | built |
| 6 | Privacy and reports | 3:54 | 24 s | single | built |
| 7 | AI results | 4:18 | 28 s | single | built |
| 8 | Phone view | 4:45 | 7 s | single | built |
| 9 | Closing | 4:52 | 5 s | card | built |

## 0. Title (5 s, starts 0:00)


**Narration:** Wnesny: ride sharing for Cairo and Giza, in the real app.

**If asked:** Everything shown is the real app running locally with seeded demo data; nothing is mocked up.

## 1. Account and profile (39 s, starts 0:04)

**Accounts:** new demo rider (registered in the scene, @demo.wnesny.test)
**Pages:** `/register`, `/welcome/interests`, `/profile/interests/suggestions`, `/profile`

**Captions** (timed against marks set during the recording):

- `register` +0.3 s, 5.5 s: Create an account: gender is never shown to other riders, and you choose how chatty you like a ride to be.
- `terms` +0.3 s, 3.6 s: You confirm you are 18 or older and accept the Terms and Privacy Policy.
- `questions` +0.3 s, 4 s: Five short questions about free time and favourite topics.
- `suggestions` +0.3 s, 6 s: Interests are suggested from the answers with a word list for Arabic, English and Franco-Arabic. Nothing is used until you keep it.
- `education` +0.3 s, 4.5 s: Education is optional, and private by default: “Only me”.

**Narration:** A new rider creates an account. Gender is asked once and never shown to other riders; it only matters if someone chooses to ride with their own gender. Five short questions turn into suggested interests, and the rider keeps or removes each one. Education is optional and stays private unless the rider changes who can see it.

**If asked:** The suggestions come from a hand-written word list with Arabic normalisation and character n-grams (app/services/interest_ai.py), not from the matching model.

**Claims checked in:** templates/auth/register.html (gender help text, terms checkbox); services/interest_ai.py (LocalSuggester); models/user.py education_visibility default 'private'; templates/profile/edit.html ('Every education field is optional').

## 2. Offer a ride (27 s, starts 0:43)

**Accounts:** karim@demo.wnesny.test (driver)
**Pages:** `/rides/new`, `/rides/<id>`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 5 s: A driver offers a ride: the start and the destination are chosen on the map.
- `covered` +0.3 s, 5 s: The shaded circles show the area the matching covers (231 points, 1.5 km).
- `details` +0.3 s, 5 s: Departure time, conversation style and an optional preferred field of study.
- `published` +0.3 s, 4 s: Published. One passenger per ride.

**Narration:** A driver offers a ride. Start and destination are picked on the map; the shaded circles show the covered area. The driver sets the time and, optionally, the conversation style. Each ride takes one passenger.

**If asked:** A ride outside the covered area is refused with the distance to the nearest supported point.

**Claims checked in:** templates/rides/new.html, static/js/map.js (coverage circles), services/ride_service.py.

> Routes and times come from the public OSRM routing server, approved for the recording; place names are typed, so no geocoding search is sent.

> There is no seat count: a ride takes exactly one passenger.

## 3. Find a ride (48 s, starts 1:09)

**Accounts:** mariam@demo.wnesny.test (rider)
**Pages:** `/rides`, `/rides/<id>`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 4.5 s: A rider marks a pickup and a drop-off on the map.
- `ranked` +0.3 s, 5 s: Only rides that pass all 12 rules are listed, best match first.
- `note` +0.3 s, 6 s: “Match” is a Naive Bayes estimate of a good trip, with reasons in plain words. It describes the trip, not the person.
- `request` +0.3 s, 4.6 s: She marks her own pickup and drop-off: the price for her part is shown before she sends the request.

**Narration:** The rider marks a pickup and a drop-off. Rides that break any of the twelve rules, for example a wrong direction or a long detour, are not shown. The rest are ranked by the model's estimate that the trip will be rated four or five stars, with the reasons in plain words.

**If asked:** The percentage is the Naive Bayes probability of a good trip (app/ai/naive_bayes.py, called in services/ai_matching.py); it was tested once on a held-out split, H1 supported.

**Claims checked in:** services/ai_matching.py (nb.predict after constraints.check_all); templates/rides/_macros.html MATCH_NOTE.

> The on-screen note reads: “Match = the model's expected chance of a good trip (rated 4 or 5) ... It describes the trip estimate only, not the person.” The caption keeps to the list's own note.

> The ride page prices the whole ride until the rider marks her own points: the search points are not carried into the request form (templates/rides/detail.html builds it from a saved quote only). The scene shows her marking them; this is reported as an app issue, not hidden.

## 4. Accept and the trip (66 s, starts 1:57)

**Accounts:** karim@demo.wnesny.test (driver); mariam@demo.wnesny.test (rider)
**Pages:** `/requests/incoming`, `/rides/<id>`, `/requests/<id>/chat`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 4.5 s: The driver sees the request and accepts it.
- `stages` +0.3 s, 4.5 s: The trip moves one step at a time: on the way, arrived.
- `pin` +0.3 s, 4.5 s: The ride starts only with the rider's 4-digit PIN.
- `chat` +0.3 s, 3.5 s: The two can chat inside the app.
- `pay` +0.3 s, 7 s: Demo payment: no real money is charged and no card details are stored.
- `rate` +0.3 s, 6 s: After the ride, both rate each other.

**Narration:** The driver accepts. The trip then moves step by step: on the way, arrived, and the ride starts only when the driver types the rider's PIN. They can chat in the app. The payment is a demo with no real money, and both leave a rating at the end.

**If asked:** The PIN is shown only to the accepted rider, checked with a constant-time compare, and locks after five wrong tries (services/trip_service.py).

**Claims checked in:** services/trip_service.py, templates/rides/detail.html, components/payment.html DEMO_NOTICE.

> The detour and the arrival time on the rider's screen come from the OSRM routing server.

## 5. Ride now and Drive now (52 s, starts 3:03)

**Accounts:** omar@demo.wnesny.test (driver); mariam@demo.wnesny.test (rider)
**Pages:** `/instant/drive`, `/instant/ride`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 4.5 s: Drive now: the driver goes online at a position on the map.
- `request` +0.3 s, 4 s: Ride now: the rider asks for a ride right now.
- `offer` +0.3 s, 5 s: The best-matching driver who can reach the pickup within 15 minutes gets the offer, with a countdown.
- `steps` +0.3 s, 5 s: After accepting, the trip runs on the same screens, step by step.
- `done` +0.3 s, 3.5 s: Done: pay and rate on the rider's screen.

**Narration:** Drive now and Ride now are the instant mode. The driver goes online; the rider asks for a ride now; among the drivers who can reach the pickup within fifteen minutes, the best match gets the offer with a short countdown. After accepting, the trip runs on the same two screens, step by step, until the rider pays and rates.

**If asked:** If a driver does not answer in time, the request moves to the next driver automatically.

**Claims checked in:** services/instant_service.py, static/js/instant_driver.js, static/js/instant_passenger.js.

> The offer countdown (30 s in the app) is shortened in the scratch copy with INSTANT_OFFER_TTL_S; the caption does not state its length.

## 6. Privacy and reports (24 s, starts 3:54)

**Accounts:** mariam@demo.wnesny.test; admin@demo.wnesny.test; a third demo user
**Pages:** `/users/<id>/report`, `/admin/reports`, `/rides/<id>`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 4 s: Anyone can be reported or blocked from their profile.
- `admin` +0.3 s, 3.5 s: An admin reviews the reports.
- `privacy` +0.3 s, 5 s: Another user sees the ride, but not Mariam's pickup and drop-off: only she and the driver do.

**Narration:** Any user can be blocked or reported, and an admin reviews the reports. A rider's pickup and drop-off are shown only to that rider and the ride's driver: another user sees the ride, but not her points.

**If asked:** Blocking hides each person's rides from the other and is checked as one of the 12 rules.

**Claims checked in:** routes/safety.py, routes/admin.py, services/request_service.private_points.

## 7. AI results (28 s, starts 4:18)

**Accounts:** mariam@demo.wnesny.test
**Pages:** `/matching-demo`, `/ai-demo`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 5.5 s: The AI results page: the pre-registered test, run once on held-out simulated data.
- `try` +0.3 s, 5 s: Try the model: change the inputs and see the estimate and its reasons.
- `fares` +0.3 s, 5 s: The AI demo page: fare and interest experiments, also on synthetic data.

**Narration:** The results page shows the pre-registered evaluation: on simulated data, run once on a held-out split, the Naive Bayes ranking beat the route-and-time baseline. Anyone can try the model. A second page shows the fare and interest experiments, also on synthetic data.

**If asked:** Simulated data supports the design but does not replace testing with real users; the page says so.

**Claims checked in:** templates/matching/demo.html NOTE; routes/zones.py ai_demo.

## 8. Phone view (7 s, starts 4:45)

**Accounts:** mariam@demo.wnesny.test
**Pages:** `/rides`

**Captions** (timed against marks set during the recording):

- `start` +0.3 s, 4 s: The same app on a phone.

**Narration:** The same pages adapt to a phone.

**If asked:** The layout is responsive; the map and the live sheet are built for small screens first.

## 9. Closing (5 s, starts 4:52)


**Narration:** Hard rules, then a Naive Bayes estimate. That is Wnesny.

**If asked:** The source, the tests and the evaluation protocol are in the repository.
