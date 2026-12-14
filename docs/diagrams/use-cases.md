# Use-case diagram

Use cases of the running Wnesny web application (M4). Each one is a page or action in `app/routes/` backed by a
service in `app/services/`. The written requirements are in [../requirements.md](../requirements.md).

```mermaid
flowchart LR
    M([Member])
    D([Driver])
    P([Passenger])
    A([Admin])
    AI[[AI matching engine]]
    D -. "is a member" .-> M
    P -. "is a member" .-> M
    A -. "is a member" .-> M

    subgraph System["Wnesny"]
        UC1(Register and log in)
        UC2(Edit profile and interests)
        UC3(Answer onboarding questions, accept suggested interests)
        UC4(Publish a scheduled ride)
        UC5(Search for a ride)
        UC6(Get a fare quote)
        UC7(Request to join a ride)
        UC8(Accept or reject a request)
        UC9(Go online for Ride now)
        UC10(Ask for a ride now)
        UC11(Accept or reject a Ride now offer)
        UC12(Run the trip: on the way, arrived, start with PIN, complete)
        UC13(Track the driver until pickup)
        UC14(Chat)
        UC15(Pay)
        UC16(Review the other person)
        UC17(Block or report a member)
        UC18(Read notifications and dashboard)
        UC19(Try the AI and view results)
        UC20(Resolve reports)
    end

    M --> UC1
    M --> UC2
    M --> UC3
    M --> UC17
    M --> UC18
    M --> UC19
    D --> UC4
    D --> UC8
    D --> UC9
    D --> UC11
    D --> UC12
    P --> UC5
    P --> UC6
    P --> UC7
    P --> UC10
    P --> UC13
    P --> UC15
    D --> UC14
    P --> UC14
    D --> UC16
    P --> UC16
    A --> UC20
    UC5 -. "uses" .-> AI
    UC10 -. "uses" .-> AI
    UC7 -. "scores the request" .-> AI
```

Rules: only the driver accepts, rejects, starts, completes or cancels a ride; the trip starts only with the
passenger's one-time PIN; chat, payment and reviews exist only for the accepted passenger and the driver; live
tracking is shown only to the accepted passenger and stops at pickup; a blocked member is never matched. Only an
admin (server-side flag) can resolve reports.
