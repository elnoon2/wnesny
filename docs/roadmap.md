# Development Roadmap

This roadmap reflects the current state of the project: every planned phase is built and tested. What is left is future work.

```mermaid
flowchart LR
    A["Database foundation<br/>models, constraints, migrations"]:::done
    B["Authentication<br/>sessions, CSRF"]:::done
    C["HTTP routes<br/>23 blueprints"]:::done
    D["Frontend pages<br/>Bootstrap 5 + Jinja2, phone-first"]:::done
    E["AI matching engine<br/>constraints, Naive Bayes, CSP solver"]:::done
    F["Synthetic data and<br/>statistical analysis"]:::done
    G["Results dashboard and<br/>AI demo page"]:::done
    H["Evaluation against the<br/>four M1 objectives"]:::done
    I["Future work<br/>multi-passenger, real-time, Redis, real users"]:::planned

    A --> B --> C --> D
    C --> E
    E --> F --> G --> H
    D --> G
    H --> I

    classDef done fill:#d1fae5,stroke:#059669,color:#064e3b;
    classDef planned fill:#f3f4f6,stroke:#9ca3af,color:#374151,stroke-dasharray: 5 5;
```

## Status

| Phase | Scope | Status |
|-------|-------|--------|
| 1. Database foundation | Models, constraints, migrations, service layer, interest seed | Done |
| 2. Authentication | Login, sessions, CSRF, login rate limit | Done |
| 3. HTTP routes / API | Blueprints that call the service layer, JSON API for Ride now | Done |
| 4. Frontend | Pages with Bootstrap 5 + Jinja2, maps with Leaflet | Done |
| 5. AI matching engine | 12 hard constraints, Naive Bayes ranking and explanations, CSP assignment solver | Done |
| 6. Data and statistics | Synthetic data (M2 and the AI lab), M3 statistical analysis notebook | Done |
| 7. Dashboard and demo | Results dashboard (`/matching-demo`), AI demo page (`/ai-demo`) | Done |
| 8. Evaluation | One final run on the test split; the four M1 objectives are listed with honest statuses on the Results page | Done |
| 9. Hardening | Security headers, random development key, password limit, CI, phone link (`run_lan.py`) | Done |

## Future work

| Item | Why it is not done |
|------|--------------------|
| More than one passenger per ride | The one-accepted-passenger rule is in the schema (partial unique index) and in every service; changing it touches all of them |
| Rank 200 requests and measure the 5-second goal | The final run measured up to 80 riders; the solver took about 1.9 s at 80 |
| Mean-rating objective (+0.5) | The final protocol measures ranking quality (NDCG), not rating points |
| Real-time chat and tracking (SSE or WebSocket) | The pages poll; it works but sends more requests |
| Shared rate-limit store (Redis) | Limits are in memory, per process |
| Testing with real users | All results come from simulated data |
