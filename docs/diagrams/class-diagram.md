# Class diagram

Two views of the same system: the 15 SQLAlchemy model classes (the two other tables of the 17, `user_interests` and
`ride_preferred_interests`, are many-to-many link tables), and the main service and AI modules that use them.
Only the main attributes and functions are shown; the complete column list is in
[../database-schema.md](../database-schema.md) and the ER diagram in [database-relationships.md](database-relationships.md).

## 1. Domain model (`app/models/`)

```mermaid
classDiagram
    class User {
        +int id
        +str name
        +str email
        +str password_hash
        +str conversation_preference
        +str education_level
        +str field_of_study
        +str education_visibility
        +str gender
        +bool same_gender_only
        +str vehicle_model
        +bool is_admin
        +str onboarding_status
        +set_password(password)
        +check_password(password) bool
    }
    class Interest {
        +int id
        +str name
        +bool is_custom
    }
    class Ride {
        +int id
        +int driver_id
        +str origin
        +str destination
        +float origin_lat, origin_lng
        +float destination_lat, destination_lng
        +int distance_m
        +int duration_s
        +str mode  scheduled or instant
        +datetime departure_time
        +str status
        +str conversation_style
        +str trip_stage
        +float current_lat, current_lng
    }
    class RideRequest {
        +int id
        +int ride_id
        +int passenger_id
        +str status
        +float pickup_lat, pickup_lng
        +float dropoff_lat, dropoff_lng
        +bool is_instant
        +datetime offer_expires_at
        +int quote_id
        +int confirmed_amount_piasters
        +int detour_s
        +str pickup_pin
    }
    class FareQuote {
        +int id
        +int user_id
        +int ride_id
        +str ride_mode
        +int distance_m
        +int duration_s
        +int total_piasters
        +str pricing_version
        +str status
        +datetime expires_at
    }
    class Payment {
        +int id
        +int request_id
        +int payer_id
        +int payee_id
        +int amount_piasters
        +str method
        +str status
        +str reference
    }
    class Message {
        +int id
        +int ride_request_id
        +int sender_id
        +str body
    }
    class Review {
        +int id
        +int ride_id
        +int reviewer_id
        +int reviewee_id
        +int rating
        +str comment
    }
    class Notification {
        +int id
        +int user_id
        +str type
        +str text
        +str link
        +bool is_read
    }
    class Block {
        +int id
        +int blocker_id
        +int blocked_id
    }
    class Report {
        +int id
        +int reporter_id
        +int reported_id
        +int ride_id
        +str reason
        +str status
        +int resolved_by_id
    }
    class OnboardingAnswer {
        +int id
        +int user_id
        +str question_key
        +str choice
        +str text
    }
    class InterestSuggestion {
        +int id
        +int user_id
        +str interest_name
        +float confidence
        +str snippet
        +str status
    }
    class Zone {
        +int id
        +str slug
        +str name_en
        +str name_ar
        +float lat, lng
    }
    class ZoneRoute {
        +int id
        +int from_zone_id
        +int to_zone_id
        +int distance_m
        +int duration_s
        +bool is_graph_edge
    }

    User "*" -- "*" Interest : user_interests
    Ride "*" -- "*" Interest : ride_preferred_interests
    User "1" -- "*" Ride : drives
    Ride "1" -- "*" RideRequest : receives
    User "1" -- "*" RideRequest : passenger
    RideRequest "1" -- "*" Message : chat
    User "1" -- "*" Message : sends
    User "1" -- "*" FareQuote : asks
    Ride "0..1" -- "*" FareQuote : for
    RideRequest "0..1" -- "0..1" FareQuote : confirms
    RideRequest "1" -- "0..1" Payment : paid by
    User "1" -- "*" Payment : payer and payee
    Ride "1" -- "*" Review
    User "1" -- "*" Review : writes and receives
    User "1" -- "*" Notification
    User "1" -- "*" Block : blocks
    User "1" -- "*" Report : reports, resolves
    Ride "0..1" -- "*" Report : about
    User "1" -- "*" OnboardingAnswer
    User "1" -- "*" InterestSuggestion
    Zone "1" -- "*" ZoneRoute : from and to
```

## 2. Services and AI (`app/services/`, `app/ai/`)

Routes (Flask blueprints in `app/routes/`) only parse the request and call a service; the services hold the business
rules and use the models; the AI modules in `app/ai/` are pure Python (no Flask, no database) so they are tested on
their own and used the same way by the site and by `ai_lab/`.

```mermaid
classDiagram
    class ride_service {
        <<module>>
        +create_ride()
        +find_matching_rides(passenger, query)
        +cancel_ride()
        +complete_ride()
    }
    class request_service {
        <<module>>
        +create_request()
        +accept_request()
        +reject_request()
        +cancel_request()
    }
    class instant_service {
        <<module>>
        +go_online()
        +update_location()
        +request_now()
        +advance_dispatch()
        +cancel_instant()
    }
    class trip_service {
        <<module>>
        +mark_en_route()
        +mark_arrived()
        +start_trip(pin)
        +on_completed()
    }
    class fare_service {
        <<module>>
        +quote_price(distance_m, duration_s, mode, when)
        +can_price(ride, pickup, dropoff)
    }
    class payment_service {
        <<module>>
        +create_payment(request_id, user, method)
        +can_pay(request, user)
    }
    class ai_matching {
        <<module>>
        +rank_rides(passenger, rides, query, now)
        +rank_instant(passenger, rides, pickup, dropoff, now)
        +check_pair()
        +evidence_for()
        +score_existing(request, now)
    }
    class constraints {
        <<module app.ai>>
        +check_all(offer, request, model, limits)
        +first_violation()
        +12 constraint functions
    }
    class TravelTimeModel {
        <<app.ai.travel_time>>
        +snap to 231 stored points
        +leg minutes between points
    }
    class naive_bayes {
        <<module app.ai>>
        +load_params() checked by FNV-1a checksum
        +predict(params, evidence) Prediction
        +reasons_for()
        +match_percentage()
    }
    class csp {
        <<module app.ai, lab only>>
        +greedy(instance)
        +solve(instance, node_limit)
    }
    class interest_ai {
        <<module>>
        +LocalSuggester
        +KeywordBaseline
        +get_suggester()
    }

    ride_service ..> ai_matching : search
    instant_service ..> ai_matching : rank drivers
    request_service ..> ai_matching : score and detour
    ai_matching ..> constraints : filter
    ai_matching ..> naive_bayes : rank and explain
    constraints ..> TravelTimeModel
    request_service ..> fare_service
    request_service ..> payment_service
    instant_service ..> fare_service
    payment_service ..> fare_service
```
