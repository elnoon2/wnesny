# Wnesny (ونسني) — Complete Project Overview

## 1. Project Overview

**Wnesny (ونسني)** is an interest-based ride-sharing web application that connects drivers and passengers traveling along compatible routes while considering shared interests, personal preferences, and optional educational backgrounds.

The main idea is to make ride-sharing about more than simply reaching a destination. Wnesny aims to help people find compatible travel companions who share similar interests, have suitable schedules, and feel comfortable communicating with each other.

Unlike traditional ride-sharing platforms that primarily focus on transportation logistics, Wnesny introduces a compatibility-based recommendation system to improve the overall shared-journey experience.

The platform is designed for the general public, not exclusively for university students.

**Main Concept:**
Find a suitable ride and a compatible companion.

---

## 2. The Problem We Are Solving

Traditional ride-sharing services focus mainly on:
- Pickup and destination locations.
- Departure times.
- Ride availability.
- Transportation logistics.

However, they do not necessarily consider whether the people sharing a journey are compatible.

For example:
- Two people may travel to the same destination but have completely different interests.
- One person may prefer a quiet journey, while another prefers talking.
- Two passengers may have similar interests and schedules but never discover each other through traditional matching systems.

Wnesny addresses this problem by introducing human compatibility into the ride-sharing experience.

---

## 3. Our Proposed Solution

Wnesny combines three main concepts:

1. **Ride-Sharing:** Users can offer rides or request to join existing rides.
2. **Social Compatibility:** The platform considers shared interests and conversation preferences.
3. **AI-Based Recommendations:** An intelligent matching system will rank suitable rides and explain why they are recommended.

The objective is to create a more personalized and comfortable ride-sharing experience.

---

## 4. Target Users

Wnesny targets the general public, including:
- University students.
- Employees and professionals.
- People commuting between cities.
- People traveling regularly between the same locations.
- Anyone interested in sharing transportation with compatible people.

The application is not restricted to students or a particular university.

---

## 5. How the Application Works

### A. User Registration and Profile

Users create one account and complete their profile.

The profile may include:
- Full name.
- Email and password.
- Short biography.
- Interests and hobbies.
- Educational level.
- Institution.
- Field of study.
- Academic year.
- Expected graduation year.
- Conversation preferences.

Educational information is optional, and users can control its visibility.

### B. Offering a Ride

A user can publish a ride by specifying:
- Origin.
- Destination.
- Departure date and time.
- Additional ride notes.

Location information is stored as textual addresses, with optional geographic coordinates.

### C. Finding a Ride

Passengers can browse available rides and discover journeys matching their travel requirements.

The planned matching system will consider:
- Route compatibility.
- Departure time.
- Shared interests.
- Optional educational information.
- Conversation preferences.

### D. Sending a Ride Request

A passenger can send a request to join a ride.

The driver can:
- View incoming requests.
- Accept a request.
- Reject requests.

**Important business rule:** The current MVP supports only one accepted passenger per ride.

### E. Private Chat

After a driver accepts a passenger's request, a private conversation becomes available between them.

Chat is restricted to the driver and the accepted passenger.

### F. Completing the Ride

After the ride is completed:
- Both participants can review each other.
- Users can submit ratings from 1 to 5.
- Reviews become part of the platform's history.

---

## 6. Core Features

The application is planned to include:

1. User Registration and Login.
2. User Profiles.
3. Interest Selection.
4. Offer a Ride.
5. Find a Ride.
6. AI-Based Compatibility Recommendations.
7. Ride Request Management.
8. Driver Approval and Rejection.
9. Private Chat.
10. Notifications.
11. Ride Cancellation.
12. Ride History.
13. Reviews and Ratings.
14. User Dashboard.
15. AI Matching Demonstration and Results Dashboard.

The platform will be a responsive web application. A native Android or iOS application is outside the current MVP scope.

---

## 7. AI-Based Compatibility Matching

One of the most important parts of Wnesny is its planned explainable compatibility recommendation engine.

Instead of recommending rides based only on location, the system will evaluate multiple dimensions.

### Matching Factors

**1. Shared Interests**

The system compares users' selected interests and calculates how many interests they have in common.

**2. Route Compatibility**

The system evaluates how well the passenger's requested journey matches the driver's route.

**3. Departure Time Compatibility**

The system checks whether the departure times are suitable.

**4. Educational Compatibility**

Optional educational information can contribute to matching when users choose to share it.

**5. Conversation Preferences**

Users can select one of three preferences:
- Talkative.
- Quiet.
- Depends.

The system can consider these preferences when recommending companions.

### Initial Proposed Matching Weights

An initial configurable scoring hypothesis is:

| Factor | Weight |
|---|---:|
| Shared Interests | 45% |
| Education Compatibility | 20% |
| Route Compatibility | 25% |
| Conversation Preferences | 10% |
| **Total** | **100%** |

The proposed formula is:

M = (0.45 × I) + (0.20 × E) + (0.25 × R) + (0.10 × P)

Where:
- I = Interests similarity.
- E = Education compatibility.
- R = Route compatibility.
- P = Conversation preference compatibility.

The final result is expressed as a percentage from 0 to 100.

These weights are initial design assumptions and must be tested and evaluated. Missing or private information should not automatically penalize users.

### Explainable Recommendations

The system should explain why a ride is recommended.

For example:
- You share three common interests.
- Your destinations are compatible.
- Your departure times are close.
- You have similar conversation preferences.

**Important:** The compatibility score is only a recommendation score. It must never be presented as a safety, trustworthiness, or personality score.

### As built (2026-11-29)

The weighted formula above was the proposal's starting hypothesis. It was implemented first, then evaluated and
**retired**. The site now matches in two steps (`app/ai/`, `app/services/ai_matching.py`):

1. **Hard constraints** (12 rules: supported area within 1.5 km, detour at most 10 minutes, pickup time within ±15
   minutes, direction, seat, blocks, gender preference, no overlapping confirmed trips, ...). A ride that breaks one
   is not shown.
2. **Naive Bayes ranking**: the match percentage is the model's expected chance of a good trip (rated 4 or 5), from
   shared interests, detour, time gap, busy hour, conversation preferences, education (only when both made it
   public) and trip length. Missing or private information is skipped, never a penalty.

One final run on the held-out simulated test split (protocol v1.2, 2026-11-28) supported hypothesis H1: Naive Bayes
ranked better than "route and time only" (+0.120 NDCG@3, 95% CI [0.090, 0.152], Holm p < 0.0001). Details are in
`docs/ai/FINAL_RESULTS.md`, and the logged-in Results page (`/matching-demo`) shows them. The old engine survives only
as an evaluation baseline (`ai_lab/legacy_engine.py`).

---

## 8. Important Business Rules

The application must enforce the following rules:

- A user cannot request their own ride.
- A ride cannot receive new requests if it is cancelled or completed.
- Each ride can have at most one accepted passenger.
- Accepting a request must automatically reject competing pending requests.
- Request acceptance must be handled transactionally.
- A conversation can only exist for an accepted request.
- Only the driver and accepted passenger can access the conversation.
- Messages cannot be sent through inactive conversations.
- Cancelling a ride must preserve its history.
- Cancelling a ride must deactivate its conversation and notify the accepted passenger.
- Reviews are allowed only after a completed ride.
- Reviews must be between actual ride participants.
- Users cannot review themselves.

---

## 9. Database Design

The current database foundation contains ten main tables.

| Table | Purpose |
|---|---|
| users | Stores user accounts |
| user_profiles | Stores profile and optional education information |
| interests | Stores predefined interests |
| user_interests | Connects users with their interests |
| rides | Stores published rides |
| ride_requests | Stores passenger requests |
| conversations | Stores conversations linked to accepted requests |
| messages | Stores chat messages |
| reviews | Stores ratings and reviews |
| notifications | Stores user notifications |

### Database Details

**users**
- id
- full_name
- email
- password_hash
- is_active
- created_at

**user_profiles**
- user_id
- bio
- education_level
- institution
- field_of_study
- academic_year
- graduation_year
- education_visibility

**interests**
- id
- name
- category

**user_interests**
- user_id
- interest_id

**rides**
- id
- driver_id
- origin_address
- destination_address
- origin_latitude
- origin_longitude
- destination_latitude
- destination_longitude
- departure_at
- notes
- status
- created_at

**ride_requests**
- id
- ride_id
- passenger_id
- status
- message
- created_at
- updated_at

**conversations**
- id
- ride_request_id
- created_at
- is_active

**messages**
- id
- conversation_id
- sender_id
- content
- sent_at
- is_read

**reviews**
- id
- ride_id
- reviewer_id
- reviewed_user_id
- rating
- comment
- created_at

**notifications**
- id
- user_id
- ride_id
- type
- title
- content
- is_read
- created_at

### Database Integrity

The database uses:
- Foreign keys.
- Unique constraints.
- Check constraints.
- Indexes.
- Composite primary keys.
- A partial unique index to ensure only one accepted request per ride.
- Transaction-safe service functions.
- SQLite foreign-key enforcement.

The database uses SQLite for development and testing, with a PostgreSQL-compatible design for future deployment.

---

## 10. Web Application Pages

The planned application will contain the following pages:

| Page | Description |
|---|---|
| Landing Page | Introduces Wnesny and explains the concept |
| Register | Creates a new user account |
| Login | Authenticates existing users |
| Dashboard | Shows relevant activity and recommendations |
| Find a Ride | Allows passengers to discover available rides |
| Offer a Ride | Allows drivers to publish rides |
| My Rides | Displays rides offered and requested |
| Ride Details | Displays ride information |
| Request Management | Allows drivers to manage incoming requests |
| Chat | Provides private communication |
| Profile | Allows users to manage their information and interests |
| Notifications | Displays important updates |
| AI Demo Page | Demonstrates the matching algorithm |
| Results Dashboard | Displays matching evaluation results |

---

## 11. Technology Stack

The project follows a balanced, modular architecture without unnecessary complexity.

### Backend
- Python 3.12+
- Flask 3
- Flask-SQLAlchemy
- SQLAlchemy 2
- Flask-Migrate
- Alembic
- Flask-Login
- Werkzeug
- python-dotenv

### Frontend
- HTML5
- CSS3
- JavaScript
- Bootstrap 5
- Jinja2

### Database
- SQLite for development and testing.
- PostgreSQL-compatible schema for future deployment.

### Testing
- Pytest.

### Data Analysis and Evaluation
- NumPy.
- pandas.
- SciPy.
- statsmodels.
- Matplotlib.

The architecture should remain simple and understandable. The project does not require microservices, blockchain, unnecessary cloud infrastructure, or complex machine-learning models for the initial version.

---

## 12. System Architecture

Wnesny follows a modular Flask architecture using the Application Factory pattern.

The application separates responsibilities into:

- **Models:** Database entities and relationships.
- **Services:** Business logic and transactional operations.
- **Routes:** HTTP endpoints and application workflows.
- **Templates:** Frontend pages using Jinja2.
- **Static:** CSS, JavaScript, and frontend assets.
- **Migrations:** Database schema versioning.
- **Tests:** Unit and integration testing.

Business rules should remain in the service layer rather than being duplicated across routes and models.

---

## 13. Privacy and Security

Privacy is an important part of Wnesny.

The application should follow these principles:

- Store passwords as secure hashes.
- Never expose password hashes through the frontend.
- Normalize email addresses.
- Make educational information optional.
- Support three education visibility settings:
  - Public.
  - Matches only.
  - Private.
- Keep location coordinates optional.
- Avoid continuous live GPS tracking.
- Restrict conversations to authorized participants.
- Validate user inputs.
- Protect authenticated routes.
- Use CSRF protection for forms.
- Keep secrets and credentials in environment variables.

The application should collect only information necessary for its functionality.

---

## 14. Academic Project and Evaluation Objectives

Wnesny is developed as an Integrated Mega Project for Fall 2026 at the School of Computing and Data Science, Badya University.

Related courses:
- AI 306.
- CS 312.
- CO 208.

### Academic Evaluation Targets

The project proposal defines four main objectives:

**Objective 1 — Matching Quality**

Improve the mean simulated trip-compatibility rating by at least 0.5 points compared with random matching across at least 1,000 simulated requests.

**Objective 2 — Constraint Satisfaction**

Satisfy hard matching constraints in at least 95% of generated matches.

The proposal includes:
- Pickup detour of no more than 10 minutes.
- Departure time within ±15 minutes.
- Available seats.

The current database supports one accepted passenger per ride, so the initial implementation treats ride capacity as one passenger.

**Objective 3 — Performance and Feasibility**

- Match at least 90% of feasible requests.
- Rank 200 requests in under five seconds.

**Objective 4 — Application Delivery**

Deliver a working web application containing:
- At least four pages.
- A results dashboard.
- An AI demonstration page usable by a non-technical person.

These are evaluation targets, not achieved results.

---

## 15. Current Development Status

The current development milestone is the database foundation.

### Implemented

- Flask application factory.
- Application configuration.
- SQLAlchemy and Flask-Migrate setup.
- Ten database models.
- Database relationships.
- Constraints and indexes.
- Initial database migration.
- Database service layer.
- Ride request management.
- Transaction-safe request acceptance.
- Ride cancellation.
- Conversation and messaging business rules.
- Reviews and notifications.
- Seed data containing 32 interests across 8 categories.
- Database testing suite.

The README currently reports 42 passing tests. This result should be verified by running the test suite in the current repository.

### Planned

- Authentication and user sessions.
- Registration and login pages.
- HTTP routes.
- Frontend development.
- Dashboard.
- Find and offer ride workflows.
- AI compatibility matching engine.
- Synthetic data generation.
- Statistical evaluation.
- AI demonstration page.
- Results dashboard.

The database should not be rebuilt unnecessarily. Future development must preserve the existing migration history and database integrity.

---

## 16. Project Scope and Development Philosophy

The project aims to deliver a professional, modern, balanced web application that is achievable within the academic project timeline.

Important development decisions:

- Web application only.
- One account can act as both driver and passenger.
- One accepted passenger per ride in the current MVP.
- Simple, explainable compatibility algorithm.
- Modular Flask architecture.
- No unnecessary overengineering.
- No real payment processing in the initial MVP.
- No live GPS tracking.
- No native mobile application.
- No microservices.
- No blockchain.
- No advanced ML models unless justified by evaluation results.

The priority is to build a working, understandable, testable application rather than an unnecessarily complicated system.

---

## 17. Team

| Member | Responsibility |
|---|---|
| Youssef Essam | Project Manager |
| Nour Elkassy | Data and Statistics Lead |
| Mohamed Osama | AI Lead |
| Toqa Waleed | Database and Web Development Lead |
| Nada Moataz | Quality Assurance and Documentation Lead |

---

## 18. Final Vision

Wnesny aims to create a different ride-sharing experience by combining transportation with social compatibility.

The platform is not simply about finding someone traveling to the same destination. It is about finding someone whose route, schedule, interests, and communication preferences make the journey more compatible.

**Wnesny — Not just sharing a ride, sharing a better journey.**
