"""Every setting of the simulated data in one frozen object, so a run is fully described by (Config, seed).

The latent model's coefficients live in ONE table (COEFFICIENTS). Each is an ASSUMPTION with a one-line reason:
there is no real data on ride-sharing compatibility in Cairo, so these numbers are chosen, not measured.
docs/ai/DATA_GENERATING_MODEL.md explains them.

The only "clock" is ANCHOR_MONDAY: every simulated time is on that day. Nothing reads the real time.
"""

from dataclasses import asdict, dataclass, replace
from datetime import date


@dataclass(frozen=True)
class Coefficient:
    """One term of the latent satisfaction u. `kind` is always "ASSUMPTION"."""

    name: str
    value: float
    unit: str
    reason: str
    kind: str = "ASSUMPTION"


# The latent satisfaction:
#   u = b0 + b1*jaccard + b2*detour_min + b3*peak + b4*|arrival gap| + b5*conversation_match
#       + b6*both_talkative*jaccard + b7*education_match + driver_effect + rider_effect + noise
# b0 is not in this table: it is calibrated so the share of good trips lands in POSITIVE_RATE_RANGE.
COEFFICIENTS = (
    Coefficient("b1_jaccard", 2.5, "per unit of Jaccard (0 to 1)",
                "shared interests make the ride pleasant; the main effect the product is built on"),
    Coefficient("b2_detour", -0.10, "per minute",
                "a longer detour annoys the driver and delays the rider"),
    Coefficient("b3_peak", -0.30, "if the pickup is in a peak hour",
                "traffic and stress at peak hours lower satisfaction a little"),
    Coefficient("b4_abs_gap", -0.06, "per minute of |arrival - wanted|",
                "waiting or being rushed both lower satisfaction"),
    Coefficient("b5_conversation", 0.8, "per unit of conversation match (1, 0.5 or 0)",
                "a talkative person with a quiet one is uncomfortable for both"),
    Coefficient("b6_talkative_x_jaccard", 1.5, "per unit of Jaccard, only when both are talkative",
                "an INTERACTION on purpose: two talkers with shared interests enjoy it much more; Naive Bayes "
                "cannot represent a product of two variables"),
    Coefficient("b7_education", 0.0, "if both have the same field or institution",
                "the CONTROL variable: education has NO true effect, so the model must find about zero evidence"),
    Coefficient("driver_effect_sd", 0.5, "standard deviation of a normal per-driver effect",
                "some drivers are simply better company or drive more smoothly (hidden from the model)"),
    Coefficient("rider_effect_sd", 0.4, "standard deviation of a normal per-rider effect",
                "some riders rate harder than others (pickiness, hidden from the model)"),
    Coefficient("noise_sd", 0.8, "standard deviation of normal noise per trip",
                "everything we do not model: mood, weather, the music on the radio"),
)

# Ordinal rating from u: rating = 1 + number of cut-points that u exceeds, so rating >= 4 means u > 1.0.
RATING_CUTPOINTS = (-1.0, 0.0, 1.0, 2.0)


@dataclass(frozen=True)
class Config:
    """All generator settings. Use Config() for the real run and Config.quick() in tests."""

    seed: int = 2026
    # Population and splits.
    n_drivers: int = 900
    two_rides_share: float = 0.5           # half of the drivers offer a second ride (the way back)
    n_riders: int = 3000
    split_fractions: tuple = (0.60, 0.20, 0.20)   # train, validation, test (people, not rows)
    # Time: one representative working day, the anchor Monday.
    anchor_monday: date = date(2026, 12, 7)
    day_start_hour: int = 6
    day_end_hour: int = 22
    peak_weekdays: tuple = (6, 0, 1, 2, 3)        # Python weekday numbers: Sunday to Thursday (Egyptian work week)
    peak_hours: tuple = ((7, 10), (16, 20))       # same peak as the app's fares (app/config.py PRICING)
    # Travel waves: (start hour, end hour, share of trips). Two peak commute waves and one off-peak midday wave; the
    # rest of the trips (1 - sum of shares) are anywhere in the service day.
    waves: tuple = ((7, 10, 0.30), (16, 20, 0.30), (12, 15, 0.30))
    wave_sd_min: float = 25.0                     # spread of a wave around the middle of its window
    # Places: trips follow a few busy corridors between zone hubs (each zone's first original point).
    n_corridors: int = 6                          # each used in both directions
    min_corridor_km: float = 5.0
    max_point_offset_km: float = 1.0              # a place is a hub plus up to this offset
    wanted_shift_min: tuple = (-20, 25)           # rider's wanted time around the reference ride's departure
    # Candidates.
    max_candidates: int = 12
    min_candidates: int = 3
    # People.
    n_communities: int = 5
    community_pool_size: int = 6
    from_community_share: float = 0.75
    min_interests: int = 3
    max_interests: int = 8
    hide_interests_rate: float = 0.20             # riders who hide their interests
    education_hidden_rate: float = 0.40           # people whose education is not public
    same_gender_only_rate: float = 0.10
    # Outcome.
    positive_rate_target: float = 0.62
    positive_rate_range: tuple = (0.50, 0.75)
    coefficients: tuple = COEFFICIENTS
    rating_cutpoints: tuple = RATING_CUTPOINTS
    # Snapping, as decided in step C (app/ai/constraints.py DEFAULT_MAX_SNAP_KM).
    max_snap_km: float = 1.5

    @classmethod
    def quick(cls, seed: int = 2026) -> "Config":
        """Small sizes for tests: the same rules, a few seconds to run."""
        return cls(seed=seed, n_drivers=200, n_riders=600, n_corridors=3)

    def with_seed(self, seed: int) -> "Config":
        return replace(self, seed=seed)

    def coef(self, name: str) -> float:
        """The value of one coefficient by name."""
        for coefficient in self.coefficients:
            if coefficient.name == name:
                return coefficient.value
        raise KeyError(name)

    def as_dict(self) -> dict:
        """Plain values only (dates as ISO text), for hashing and for the generation summary."""
        values = asdict(self)
        values["anchor_monday"] = self.anchor_monday.isoformat()
        return values
