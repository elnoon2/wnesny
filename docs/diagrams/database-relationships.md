# Entity-relationship diagram

This is the schema at migration `7192aa378266` (head). GitHub and most Markdown viewers render the Mermaid block.
Field details are in `../database-schema.md`.

```mermaid
erDiagram
    users ||--o{ rides : "drives"
    users ||--o{ ride_requests : "requests (passenger)"
    users }o--o{ interests : "user_interests (confirmed)"
    rides }o--o{ interests : "ride_preferred_interests"
    rides ||--o{ ride_requests : "receives"
    ride_requests ||--o{ messages : "chat"
    ride_requests |o--o| fare_quotes : "confirms (quote_id, unique)"
    ride_requests ||--o| payments : "paid by (unique)"
    rides ||--o{ reviews : "reviewed after completion"
    users ||--o{ reviews : "writes / receives"
    users ||--o{ notifications : "receives"
    users ||--o{ blocks : "blocks / is blocked"
    users ||--o{ reports : "reports / is reported / resolves (admin)"
    rides |o--o{ reports : "about"
    users ||--o{ fare_quotes : "asks"
    rides |o--o{ fare_quotes : "for"
    users ||--o{ onboarding_answers : "answers"
    users ||--o{ interest_suggestions : "gets"
    zones ||--o{ zone_routes : "from / to"

    users {
        int id PK
        string email UK
        string conversation_preference "talkative | quiet | depends"
        string field_of_study "optional"
        string education_visibility "public | matches | private"
        bool is_admin "NEW, server-side admin flag"
        string onboarding_status "NEW, null | skipped | completed"
    }
    interests {
        int id PK
        string name UK
        bool is_custom "NEW, added by a user"
    }
    rides {
        int id PK
        int driver_id FK
        string mode "scheduled | instant"
        string status "open | completed | cancelled"
        datetime departure_time
        int distance_m
        int duration_s
        string conversation_style "NEW, optional"
        string preferred_field "NEW, optional"
        string trip_stage "NEW, en_route | arrived | started | completed"
        datetime started_at "NEW, and en_route_at, arrived_at, completed_at"
    }
    ride_requests {
        int id PK
        int ride_id FK
        int passenger_id FK
        string status "pending | accepted | rejected | cancelled"
        bool is_instant
        int quote_id FK "NEW, unique"
        int confirmed_amount_piasters "NEW"
        int detour_s "NEW"
        string detour_status "NEW, ok | unverified"
        string pickup_pin "NEW, one-time, passenger only"
        int pin_attempts "NEW"
    }
    fare_quotes {
        int id PK
        int user_id FK
        int ride_id FK "null for a Ride now estimate"
        string ride_mode "shared | instant"
        int distance_m
        int duration_s
        int total_piasters
        string pricing_version
        string status "active | confirmed"
        datetime expires_at
    }
    payments {
        int id PK
        int request_id FK "unique"
        int amount_piasters
        string status "pending | paid | failed | refunded"
    }
    reports {
        int id PK
        int reporter_id FK
        int reported_id FK
        string status "open | reviewed | closed"
        int resolved_by_id FK "NEW"
        datetime resolved_at "NEW"
        string resolution_note "NEW"
    }
    onboarding_answers {
        int id PK
        int user_id FK
        string question_key "unique per user"
        string choice
        text text
    }
    interest_suggestions {
        int id PK
        int user_id FK
        string category
        string interest_name "unique per user"
        float confidence
        string snippet
        string model
        string status "suggested | accepted | removed"
    }
    zones {
        int id PK
        string slug UK
        string name_en
        string name_ar
        float lat
        float lng
    }
    zone_routes {
        int id PK
        int from_zone_id FK
        int to_zone_id FK
        int distance_m
        int duration_s
        bool is_graph_edge
        bool verified
    }
```

Database rules added in this release, on top of the existing ones:

- `uq_ride_requests_one_pending_instant`: a partial unique index on `ride_requests(passenger_id)` where
  `is_instant AND status = 'pending'`. A passenger has at most one pending "Ride now" offer, so two simultaneous
  dispatches can never ask two drivers.
- `ride_requests.quote_id` is unique, so a quote confirms at most one request.
- `fare_quotes.total_piasters > 0` and `ride_requests.confirmed_amount_piasters > 0` (when set). Money stays
  integer piasters.
- Check constraints on `rides.trip_stage`, `rides.conversation_style`, `ride_requests.detour_status`,
  `ride_requests.pin_attempts`, `interest_suggestions.status` and `interest_suggestions.confidence`.
- `zone_routes` has a unique `(from_zone_id, to_zone_id)`, no self-routes, and positive distance and duration.
