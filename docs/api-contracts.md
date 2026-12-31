# VÉXORA Backend API Contracts

Base path: `/api`

## Authentication

Protected routes use bearer access tokens.

## Endpoints

### Authentication
- POST `/auth/register` — Register a business account.
- POST `/auth/login` — Log in.
- GET `/auth/me` — Get current user.

### Factories
- POST `/factories` — Create a factory.
- GET `/factories` — List factories.
- GET `/factories/{factory_id}` — Get factory details.
- PATCH `/factories/{factory_id}` — Update a factory.
- DELETE `/factories/{factory_id}` — Delete a factory.

### Machines
- POST `/factories/{factory_id}/machines` — Add a machine.
- GET `/factories/{factory_id}/machines` — List machines.
- PATCH `/factories/{factory_id}/machines/{machine_id}` — Update a machine.
- DELETE `/factories/{factory_id}/machines/{machine_id}` — Delete a machine.

### Manufacturing requests
- POST `/manufacturing-requests` — Create and analyse a request.
- GET `/manufacturing-requests` — List requests.
- GET `/manufacturing-requests/{request_id}` — Get request details.
- GET `/manufacturing-requests/{request_id}/factory-candidates` — Get preliminary factory candidates.

Request body: `{"description": "Manufacture aluminium components"}`

### Drawings
- POST `/manufacturing-requests/{request_id}/drawings` — Upload a drawing using multipart form field `file`.

### Orders
- POST `/orders` — Create an order.
- GET `/orders` — List orders.
- GET `/orders/{order_id}` — Get order details.
- PATCH `/orders/{order_id}/status` — Update order status.

Order statuses: `PENDING_REVIEW`, `ACCEPTED`, `IN_PRODUCTION`, `COMPLETED`, `CANCELLED`.

### Health
- GET `/health` — Backend health check.

## HTTP status codes
- 200 — Success
- 201 — Created
- 401 — Authentication required
- 403 — Permission denied
- 404 — Not found
- 409 — Conflict
- 413 — File too large
- 415 — Unsupported file type
- 422 — Validation or processing error
- 503 — Service unavailable

## Database
MongoDB collections: `users`, `factories`, `machines`, `manufacturing_requests`, `drawings`, `orders`.

Relationships use document identifiers. Backend routes enforce ownership.

## Rate limits
- Registration and login: 5 per minute
- Manufacturing request creation: 10 per minute
- Factory creation: 10 per minute
- Machine creation: 15 per minute
- Drawing upload: 5 per minute
