# Architecture and invariants

## State model

```mermaid
stateDiagram-v2
    [*] --> Scheduled
    Scheduled --> Active: start time
    Active --> AwaitingFinalization: end time
    AwaitingFinalization --> Sold: qualifying highest bid
    AwaitingFinalization --> Unsold: no bid or reserve unmet
    Sold --> [*]
    Unsold --> [*]
```

The database stores the sale outcome and finalization timestamp. Scheduled, active and awaiting-finalization are derived from UTC time rather than mutable flags. No public GET mutates auction state.

## Bid transaction

```mermaid
sequenceDiagram
    participant Client
    participant API
    participant PG as PostgreSQL
    Client->>API: Authenticated bid
    API->>PG: BEGIN; SELECT auction FOR UPDATE
    PG-->>API: Latest locked auction
    API->>API: Validate time, bidder, increment, bounds
    alt Accepted
        API->>PG: INSERT bid; UPDATE current price; COMMIT
        API-->>Client: 201
    else Rejected
        API->>PG: ROLLBACK
        API-->>Client: 409
    end
```

- Each bid and settlement uses a row lock on the same auction.
- Revalidate after the lock is acquired. The database constrains monetary values, auction time ordering, unique prices and settlement consistency.
- Settlement picks the highest bid only after the auction ends. It records a winner only if the reserve is met.
- Replay of settlement tasks is harmless; an already finalized auction is a no-op.
- Periodic batches bound the number of records per worker execution. Lost broker messages are recovered by the next sweep.
- Public views serialize neither seller/bidder identities nor reserves; owner queries are constrained by the authenticated user.
- The read-only admin for auction and bid records prevents bypassing the transaction service through routine admin CRUD. Category setup is administrative.
- PostgreSQL is mandatory for the concurrency guarantee. SQLite's select_for_update is ineffective; the test suite explicitly skips locking tests there.

## Trade-offs and future work

- This is a modular monolith; there is no unnecessary distributed transaction or cache-lock dependency.
- Price is bounded and uses integer minor units, not floating-point numbers.
- An auction's timeline, currency, reserve and starting amount are immutable through the public API.
- Refresh tokens are rotated and blacklisted, but existing access tokens remain valid until their short expiration.
- Rate limiting uses Redis-backed DRF throttles when configured. An edge limiter is required for denial-of-service resilience in production.
- Audit events, payment settlement, anti-fraud, seller moderation, websockets and durable notifications are possible future additions, not implemented guarantees.
