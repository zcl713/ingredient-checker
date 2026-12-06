# Profile lives in the browser, not on the server

The **Profile** is edited in a panel separate from the chat and stored in the browser's `localStorage`. It is sent with every request and loaded into the run context. Cloud Run's disk and memory are wiped on every restart and every continuous-deployment push, so server-side storage would silently lose it; browser storage survives restarts and keeps the server stateless.

The chat can also change the **Profile** through a `save_profile` tool, whose result refreshes the panel so the two never diverge.

## Considered Options

- **In-memory on the server** (min and max one instance): lost on every deploy.
- **Firestore or Cloud SQL**: durable, but adds setup and cost for a single-user tool.

## Consequences

The **Profile** is lost if the user clears site data or changes browsers.
