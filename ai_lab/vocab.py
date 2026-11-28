"""The app's real vocabularies, copied here so ai_lab does not import Flask or SQLAlchemy.

A test (tests/test_ai_lab_generator.py) checks that every list below is equal to the app's own constant, so the copy
can never silently drift from the app.
"""

# app/services/interest_service.py DEFAULT_INTERESTS (the 20 predefined interests, in the app's order).
INTERESTS = (
    "Reading", "Football", "Technology", "Programming", "Music", "Travel", "Cooking", "Movies", "TV series",
    "Gaming", "Fitness", "Photography", "Art & drawing", "History", "Science", "Entrepreneurship", "Languages",
    "Podcasts", "Nature & hiking", "Anime",
)

# app/models/user.py CONVERSATION_PREFERENCES ("depends" is the app's default).
CONVERSATION_PREFERENCES = ("talkative", "quiet", "depends")

# app/models/user.py GENDERS (self-declared; the app requires one at registration).
GENDERS = ("female", "male")

# app/models/user.py EDUCATION_VISIBILITIES. Only "public" lets education reach matching in the app.
EDUCATION_VISIBILITIES = ("public", "matches", "private")

# app/services/validation.py EDUCATION_LEVEL_LABELS keys.
EDUCATION_LEVELS = ("high_school", "diploma", "bachelor", "master", "phd", "other")

# Simulated, generic names (the app stores free text here). No real person or record.
FIELDS_OF_STUDY = ("Computer Science", "Engineering", "Business", "Medicine", "Law", "Arts", "Pharmacy", "Media")
INSTITUTIONS = ("University A", "University B", "University C", "University D", "University E", "University F")
