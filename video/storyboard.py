"""The storyboard: every scene, its target length, its captions and its narration. ONE source of truth: make_video.py
records and edits from it, the tests check it, and `make_video.py --storyboard` writes video/storyboard.md from it.

A caption is timed against a MARK the recording sets when something happens on screen (for example "terms" when the
terms checkbox is ticked), so the text follows the real recording instead of a guessed clock.

Every claim in a caption was checked against the code; the note after each scene says where.
"""

from dataclasses import dataclass, field

TARGET_TOTAL_S = 297.4          # 4:57, the scene lengths below minus the cross-fades
MIN_TOTAL_S, MAX_TOTAL_S = 280, 300   # the finished video must stay between 4:40 and 5:00
FADE_S = 0.4                    # scenes overlap by this much (the cross-fade; same value as editing.FADE_S)


@dataclass(frozen=True)
class Caption:
    mark: str                   # the recording mark it starts at ("start" = the first frame of the scene)
    text: str
    seconds: float = 4.5        # how long it stays on screen
    offset: float = 0.3         # seconds after the mark


@dataclass(frozen=True)
class Scene:
    key: str
    number: int
    title: str
    seconds: int                # the length of its edited clip (recorded scenes: rounded to the second)
    kind: str                   # "card" (rendered HTML), "single" (one browser) or "split" (driver and rider side by side)
    captions: tuple[Caption, ...] = ()
    narration: str = ""
    if_asked: str = ""
    accounts: tuple[str, ...] = ()
    urls: tuple[str, ...] = ()
    checked_in: str = ""        # where the captions' claims were verified in the code
    status: str = "planned"     # "built" once recorded and edited
    notes: tuple[str, ...] = field(default=())
    split_labels: tuple[str, str] = ("", "")    # the two people of a "split" scene, left and right


SCENES: tuple[Scene, ...] = (
    Scene("title", 0, "Title", 5, "card",
          narration="Wnesny: ride sharing for Cairo and Giza, in the real app.",
          if_asked="Everything shown is the real app running locally with seeded demo data; nothing is mocked up.",
          status="built"),
    Scene("account", 1, "Account and profile", 39, "single",
          captions=(
              Caption("register", "Create an account: gender is never shown to other riders, and you choose how "
                                  "chatty you like a ride to be.", 5.5),
              Caption("terms", "You confirm you are 18 or older and accept the Terms and Privacy Policy.", 3.6),
              Caption("questions", "Five short questions about free time and favourite topics.", 4.0),
              Caption("suggestions", "Interests are suggested from the answers with a word list for Arabic, English "
                                     "and Franco-Arabic. Nothing is used until you keep it.", 6.0),
              Caption("education", "Education is optional, and private by default: “Only me”.", 4.5),
          ),
          narration="A new rider creates an account. Gender is asked once and never shown to other riders; it only "
                    "matters if someone chooses to ride with their own gender. Five short questions turn into "
                    "suggested interests, and the rider keeps or removes each one. Education is optional and stays "
                    "private unless the rider changes who can see it.",
          if_asked="The suggestions come from a hand-written word list with Arabic normalisation and character "
                   "n-grams (app/services/interest_ai.py), not from the matching model.",
          accounts=("new demo rider (registered in the scene, @demo.wnesny.test)",),
          urls=("/register", "/welcome/interests", "/profile/interests/suggestions", "/profile"),
          checked_in="templates/auth/register.html (gender help text, terms checkbox); services/interest_ai.py "
                     "(LocalSuggester); models/user.py education_visibility default 'private'; "
                     "templates/profile/edit.html ('Every education field is optional').",
          status="built"),
    Scene("offer", 2, "Offer a ride", 27, "single",
          captions=(
              Caption("start", "A driver offers a ride: the start and the destination are chosen on the map.", 5.0),
              Caption("covered", "The shaded circles show the area the matching covers (231 points, 1.5 km).", 5.0),
              Caption("details", "Departure time, conversation style and an optional preferred field of study.", 5.0),
              Caption("published", "Published. One passenger per ride.", 4.0),
          ),
          narration="A driver offers a ride. Start and destination are picked on the map; the shaded circles show "
                    "the covered area. The driver sets the time and, optionally, the conversation style. Each ride "
                    "takes one passenger.",
          if_asked="A ride outside the covered area is refused with the distance to the nearest supported point.",
          accounts=("karim@demo.wnesny.test (driver)",),
          urls=("/rides/new", "/rides/<id>"),
          checked_in="templates/rides/new.html, static/js/map.js (coverage circles), services/ride_service.py.",
          notes=("Routes and times come from the public OSRM routing server, approved for the recording; "
                 "place names are typed, so no geocoding search is sent.",
                 "There is no seat count: a ride takes exactly one passenger."),
          status="built"),
    Scene("find", 3, "Find a ride", 48, "single",
          captions=(
              Caption("start", "A rider marks a pickup and a drop-off on the map.", 4.5),
              Caption("ranked", "Only rides that pass all 12 rules are listed, best match first.", 5.0),
              Caption("note", "“Match” is a Naive Bayes estimate of a good trip, with reasons in plain "
                              "words. It describes the trip, not the person.", 6.0),
              Caption("request", "She marks her own pickup and drop-off: the price for her part is shown before "
                                 "she sends the request.", 4.6),
          ),
          narration="The rider marks a pickup and a drop-off. Rides that break any of the twelve rules, for example "
                    "a wrong direction or a long detour, are not shown. The rest are ranked by the model's estimate "
                    "that the trip will be rated four or five stars, with the reasons in plain words.",
          if_asked="The percentage is the Naive Bayes probability of a good trip (app/ai/naive_bayes.py, called in "
                   "services/ai_matching.py); it was tested once on a held-out split, H1 supported.",
          accounts=("mariam@demo.wnesny.test (rider)",),
          urls=("/rides", "/rides/<id>"),
          checked_in="services/ai_matching.py (nb.predict after constraints.check_all); templates/rides/_macros.html "
                     "MATCH_NOTE.",
          notes=("The on-screen note reads: “Match = the model's expected chance of a good trip (rated 4 or 5) "
                 "... It describes the trip estimate only, not the person.” The caption keeps to the list's own "
                 "note.",
                 "The ride page prices the whole ride until the rider marks her own points: the search points are "
                 "not carried into the request form (templates/rides/detail.html builds it from a saved quote only). "
                 "The scene shows her marking them; this is reported as an app issue, not hidden."),
          status="built"),
    Scene("trip", 4, "Accept and the trip", 66, "split",
          captions=(
              Caption("start", "The driver sees the request and accepts it.", 4.5),
              Caption("stages", "The trip moves one step at a time: on the way, arrived.", 4.5),
              Caption("pin", "The ride starts only with the rider's 4-digit PIN.", 4.5),
              Caption("chat", "The two can chat inside the app.", 3.5),
              Caption("pay", "Demo payment: no real money is charged and no card details are stored.", 7.0),
              Caption("rate", "After the ride, both rate each other.", 6.0),
          ),
          narration="The driver accepts. The trip then moves step by step: on the way, arrived, and the ride starts "
                    "only when the driver types the rider's PIN. They can chat in the app. The payment is a demo "
                    "with no real money, and both leave a rating at the end.",
          if_asked="The PIN is shown only to the accepted rider, checked with a constant-time compare, and locks "
                   "after five wrong tries (services/trip_service.py).",
          accounts=("karim@demo.wnesny.test (driver)", "mariam@demo.wnesny.test (rider)"),
          split_labels=("Driver: Karim Hassan (demo account)", "Rider: Mariam Adel (demo account)"),
          urls=("/requests/incoming", "/rides/<id>", "/requests/<id>/chat"),
          checked_in="services/trip_service.py, templates/rides/detail.html, components/payment.html DEMO_NOTICE.",
          notes=("The detour and the arrival time on the rider's screen come from the OSRM routing server.",),
          status="built"),
    Scene("instant", 5, "Ride now and Drive now", 52, "split",
          captions=(
              Caption("start", "Drive now: the driver goes online at a position on the map.", 4.5),
              Caption("request", "Ride now: the rider asks for a ride right now.", 4.0),
              Caption("offer", "The best-matching driver who can reach the pickup within 15 minutes gets the "
                               "offer, with a countdown.", 5.0),
              Caption("steps", "After accepting, the trip runs on the same screens, step by step.", 5.0),
              Caption("done", "Done: pay and rate on the rider's screen.", 3.5),
          ),
          narration="Drive now and Ride now are the instant mode. The driver goes online; the rider asks for a ride "
                    "now; among the drivers who can reach the pickup within fifteen minutes, the best match gets the "
                    "offer with a short countdown. After accepting, the trip "
                    "runs on the same two screens, step by step, until the rider pays and rates.",
          if_asked="If a driver does not answer in time, the request moves to the next driver automatically.",
          accounts=("omar@demo.wnesny.test (driver)", "mariam@demo.wnesny.test (rider)"),
          split_labels=("Driver: Omar Fathy (demo account)", "Rider: Mariam Adel (demo account)"),
          urls=("/instant/drive", "/instant/ride"),
          checked_in="services/instant_service.py, static/js/instant_driver.js, static/js/instant_passenger.js.",
          notes=("The offer countdown (30 s in the app) is shortened in the scratch copy with INSTANT_OFFER_TTL_S; "
                 "the caption does not state its length.",),
          status="built"),
    Scene("safety", 6, "Privacy and reports", 24, "single",
          captions=(
              Caption("start", "Anyone can be reported or blocked from their profile.", 4.0),
              Caption("admin", "An admin reviews the reports.", 3.5),
              Caption("privacy", "Another user sees the ride, but not Mariam's pickup and drop-off: only she and "
                                 "the driver do.", 5.0),
          ),
          narration="Any user can be blocked or reported, and an admin reviews the reports. A rider's pickup and "
                    "drop-off are shown only to that rider and the ride's driver: another user sees the ride, but "
                    "not her points.",
          if_asked="Blocking hides each person's rides from the other and is checked as one of the 12 rules.",
          accounts=("mariam@demo.wnesny.test", "admin@demo.wnesny.test", "a third demo user"),
          urls=("/users/<id>/report", "/admin/reports", "/rides/<id>"),
          checked_in="routes/safety.py, routes/admin.py, services/request_service.private_points.",
          status="built"),
    Scene("ai", 7, "AI results", 28, "single",
          captions=(
              Caption("start", "The AI results page: the pre-registered test, run once on held-out simulated data.",
                      5.5),
              Caption("try", "Try the model: change the inputs and see the estimate and its reasons.", 5.0),
              Caption("fares", "The AI demo page: fare and interest experiments, also on synthetic data.", 5.0),
          ),
          narration="The results page shows the pre-registered evaluation: on simulated data, run once on a held-out "
                    "split, the Naive Bayes ranking beat the route-and-time baseline. Anyone can try the model. A "
                    "second page shows the fare and interest experiments, also on synthetic data.",
          if_asked="Simulated data supports the design but does not replace testing with real users; the page says so.",
          accounts=("mariam@demo.wnesny.test",),
          urls=("/matching-demo", "/ai-demo"),
          checked_in="templates/matching/demo.html NOTE; routes/zones.py ai_demo.",
          status="built"),
    Scene("phone", 8, "Phone view", 7, "single",
          captions=(Caption("start", "The same app on a phone.", 4.0),),
          narration="The same pages adapt to a phone.",
          if_asked="The layout is responsive; the map and the live sheet are built for small screens first.",
          accounts=("mariam@demo.wnesny.test",),
          urls=("/rides",),
          status="built"),
    Scene("closing", 9, "Closing", 5, "card",
          narration="Hard rules, then a Naive Bayes estimate. That is Wnesny.",
          if_asked="The source, the tests and the evaluation protocol are in the repository.",
          status="built"),
)


def total_seconds(scenes=SCENES) -> float:
    """The length of the finished cut: every clip, minus one cross-fade per join."""
    return round(sum(scene.seconds for scene in scenes) - FADE_S * (len(scenes) - 1), 1)


def scene(key: str) -> Scene:
    for item in SCENES:
        if item.key == key:
            return item
    raise KeyError(f"No scene named {key!r}. Use --list to see them.")


def start_times(scenes=SCENES) -> dict[str, float]:
    """Where each scene starts in the planned cut, in seconds (each join overlaps by one cross-fade)."""
    starts, clock = {}, 0.0
    for item in scenes:
        starts[item.key] = round(clock, 1)
        clock += item.seconds - FADE_S
    return starts


def mmss(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


WORDS_PER_SECOND = 2.3         # a calm speaking pace


def to_narration(starts: dict[str, float], total: float, scenes=SCENES) -> str:
    """video/narration_script.md: one paragraph per scene at its time in the finished video, for the team to record
    in their own voice, and what to say if asked."""
    lines = ["# Wnesny demo video: narration script", "",
             f"Written by `make_video.py` from `video/storyboard.py`. Times are where each scene starts in "
             f"`video/out/wnesny_demo.mp4` ({mmss(total)}). Record it in your own voice at a calm pace "
             f"(about {WORDS_PER_SECOND:g} words a second); every paragraph fits its scene.", ""]
    keys = [item.key for item in scenes]
    for index, item in enumerate(scenes):
        end = starts[keys[index + 1]] if index + 1 < len(keys) else total
        words = len(item.narration.split())
        lines += [f"## {mmss(starts[item.key])} to {mmss(end)}: {item.number}. {item.title}", "",
                  item.narration, "",
                  f"*About {words} words, {words / WORDS_PER_SECOND:.0f} s spoken, {end - starts[item.key]:.0f} s "
                  f"on screen.*", "", f"**If asked:** {item.if_asked}", ""]
    return "\n".join(lines)


def to_markdown(scenes=SCENES) -> str:
    """video/storyboard.md, written from this file."""
    starts = start_times(scenes)
    lines = ["# Wnesny demo video: storyboard", "",
             f"Written by `make_video.py --storyboard` from `video/storyboard.py`. Planned length "
             f"{mmss(total_seconds(scenes))} (limit 4:40 to 5:00). Every scene is recorded from the real app running "
             f"as a throwaway copy with demo accounts; nothing is mocked up.", "",
             "| # | Scene | Starts | Length | Kind | Status |", "|---|---|---|---|---|---|"]
    for item in scenes:
        lines.append(f"| {item.number} | {item.title} | {mmss(starts[item.key])} | {item.seconds} s | {item.kind} | "
                     f"{item.status} |")
    for item in scenes:
        lines += ["", f"## {item.number}. {item.title} ({item.seconds} s, starts {mmss(starts[item.key])})", ""]
        if item.accounts:
            lines.append("**Accounts:** " + "; ".join(item.accounts))
        if item.urls:
            lines.append("**Pages:** " + ", ".join(f"`{u}`" for u in item.urls))
        if item.captions:
            lines += ["", "**Captions** (timed against marks set during the recording):", ""]
            lines += [f"- `{c.mark}` +{c.offset:g} s, {c.seconds:g} s: {c.text}" for c in item.captions]
        lines += ["", f"**Narration:** {item.narration}", "", f"**If asked:** {item.if_asked}"]
        if item.checked_in:
            lines += ["", f"**Claims checked in:** {item.checked_in}"]
        for note in item.notes:
            lines += ["", f"> {note}"]
    return "\n".join(lines) + "\n"
