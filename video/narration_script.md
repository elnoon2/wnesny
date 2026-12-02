# Wnesny demo video: narration script

Written by `make_video.py` from `video/storyboard.py`. Times are where each scene starts in `video/out/wnesny_demo.mp4` (4:58). Record it in your own voice at a calm pace (about 2.3 words a second); every paragraph fits its scene.

## 0:00 to 0:04: 0. Title

Wnesny: ride sharing for Cairo and Giza, in the real app.

*About 11 words, 5 s spoken, 5 s on screen.*

**If asked:** Everything shown is the real app running locally with seeded demo data; nothing is mocked up.

## 0:04 to 0:43: 1. Account and profile

A new rider creates an account. Gender is asked once and never shown to other riders; it only matters if someone chooses to ride with their own gender. Five short questions turn into suggested interests, and the rider keeps or removes each one. Education is optional and stays private unless the rider changes who can see it.

*About 57 words, 25 s spoken, 39 s on screen.*

**If asked:** The suggestions come from a hand-written word list with Arabic normalisation and character n-grams (app/services/interest_ai.py), not from the matching model.

## 0:43 to 1:09: 2. Offer a ride

A driver offers a ride. Start and destination are picked on the map; the shaded circles show the covered area. The driver sets the time and, optionally, the conversation style. Each ride takes one passenger.

*About 35 words, 15 s spoken, 26 s on screen.*

**If asked:** A ride outside the covered area is refused with the distance to the nearest supported point.

## 1:09 to 1:57: 3. Find a ride

The rider marks a pickup and a drop-off. Rides that break any of the twelve rules, for example a wrong direction or a long detour, are not shown. The rest are ranked by the model's estimate that the trip will be rated four or five stars, with the reasons in plain words.

*About 52 words, 23 s spoken, 48 s on screen.*

**If asked:** The percentage is the Naive Bayes probability of a good trip (app/ai/naive_bayes.py, called in services/ai_matching.py); it was tested once on a held-out split, H1 supported.

## 1:57 to 3:03: 4. Accept and the trip

The driver accepts. The trip then moves step by step: on the way, arrived, and the ride starts only when the driver types the rider's PIN. They can chat in the app. The payment is a demo with no real money, and both leave a rating at the end.

*About 49 words, 21 s spoken, 66 s on screen.*

**If asked:** The PIN is shown only to the accepted rider, checked with a constant-time compare, and locks after five wrong tries (services/trip_service.py).

## 3:03 to 3:54: 5. Ride now and Drive now

Drive now and Ride now are the instant mode. The driver goes online; the rider asks for a ride now; among the drivers who can reach the pickup within fifteen minutes, the best match gets the offer with a short countdown. After accepting, the trip runs on the same two screens, step by step, until the rider pays and rates.

*About 60 words, 26 s spoken, 52 s on screen.*

**If asked:** If a driver does not answer in time, the request moves to the next driver automatically.

## 3:54 to 4:18: 6. Privacy and reports

Any user can be blocked or reported, and an admin reviews the reports. A rider's pickup and drop-off are shown only to that rider and the ride's driver: another user sees the ride, but not her points.

*About 37 words, 16 s spoken, 24 s on screen.*

**If asked:** Blocking hides each person's rides from the other and is checked as one of the 12 rules.

## 4:18 to 4:46: 7. AI results

The results page shows the pre-registered evaluation: on simulated data, run once on a held-out split, the Naive Bayes ranking beat the route-and-time baseline. Anyone can try the model. A second page shows the fare and interest experiments, also on synthetic data.

*About 42 words, 18 s spoken, 28 s on screen.*

**If asked:** Simulated data supports the design but does not replace testing with real users; the page says so.

## 4:46 to 4:53: 8. Phone view

The same pages adapt to a phone.

*About 7 words, 3 s spoken, 7 s on screen.*

**If asked:** The layout is responsive; the map and the live sheet are built for small screens first.

## 4:53 to 4:58: 9. Closing

Hard rules, then a Naive Bayes estimate. That is Wnesny.

*About 10 words, 4 s spoken, 5 s on screen.*

**If asked:** The source, the tests and the evaluation protocol are in the repository.
