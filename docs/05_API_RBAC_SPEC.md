# API and RBAC Specification

## Purpose

This document defines:

- user roles and permissions
- protected API behavior
- endpoint contracts
- refusal and unauthorized access policy

## Roles

### Resident
Can access public information and their own private records only.

### Admin
Can manage documents, ingestion, and operational views according to policy.

### Staff (optional MVP)
Can access limited operational or visitor-related information only.

## Core RBAC rules

### Resident permissions
Allowed:

- ask public document questions (and polite greetings)
- ask for own dues, fines, total charges, and payment history
- ask for own profile data
- request email/SMS account summaries sent to own registered contact
- submit and view own committee meeting requests

Denied:

- another resident's dues, fines, payments, or meeting requests
- raw audit logs
- admin ingestion or committee review controls

### Admin permissions
Allowed:

- upload, list, and delete society documents
- trigger ingestion and view ingestion status
- view audit logs
- send current-month unpaid dues reminder broadcasts
- list, accept/modify (date, time, duration), reject (with optional reason), and delete committee meeting requests
- ask public questions

Admin access to private resident financial data should be explicit and policy-scoped, not assumed. For MVP, **no open-ended admin access to resident dues/fines through chat** is allowed. Admins use the scoped committee meeting workflow solely to review meeting requests.

### Staff permissions
Allowed only if implemented:

- view public notices
- view visitor-related policies
- validate operational info allowed by policy

Denied:

- dues
- payments
- complaint internals unless explicitly allowed

## Protected routes

Any endpoint returning private resident data must require a valid JWT.

## Authentication endpoints

### POST /auth/register
Disabled in the Excel-only runtime (`501 Not Implemented`). Resident accounts are managed in the Excel `Residents` sheet; admin accounts are managed in `data/app_state/users.json`.

### POST /auth/login
Returns access token and role context.

Request body:

```json
{
  "email": "resident1@example.com",
  "password": "StrongPassword123"
}
```

Response:

```json
{
  "access_token": "jwt-token",
  "token_type": "bearer",
  "roles": ["resident"]
}
```

### GET /auth/me
Returns current authenticated user.

Auth required: yes

Response:

```json
{
  "user_id": 10101,
  "email": "meera_bhatt@demooutlook.com",
  "roles": ["resident"],
  "flat_no": "101"
}
```

## Chat endpoint

### POST /chat/query
Primary question-answering endpoint.

Auth required:
- optional for public-only usage
- required for private or hybrid usage

Request body:

```json
{
  "query": "What are my outstanding dues?",
  "session_id": "demo-session-1"
}
```

Response shape:

```json
{
  "route_type": "private",
  "answer": "Resident of flat 101. Outstanding charges total Rs 3,500...",
  "citations": [],
  "refused": false
}
```

Public response shape:

```json
{
  "route_type": "public",
  "answer": "Visitor timings are 8 AM to 10 PM.",
  "citations": [
    {
      "document_id": 4,
      "title": "Visitor Policy",
      "document_type": "policy",
      "issue_date": "2026-07-22"
    }
  ],
  "refused": false
}
```

Refusal response shape:

```json
{
  "route_type": "refused",
  "answer": "I can't help with another resident's private account information.",
  "citations": [],
  "refused": true
}
```

## Resident self-service endpoints

### GET /me/profile
Returns authenticated resident profile.

### GET /me/dues
Returns unpaid/partial monthly dues and `total_due` for authenticated resident.

### GET /me/payments
Returns paid monthly charge history for authenticated resident.

### GET /me/fines
Returns fines and `total_unpaid_fines` for authenticated resident.

### GET /me/meetings
Returns committee meeting requests submitted by the authenticated resident's flat.

### POST /me/meetings
Submits a new committee meeting request (`topic`, `reason`, optional `preferred_date`, optional `preferred_time`) for the authenticated resident's flat and notifies active admins.

All `/me/*` endpoints require JWT and must be scoped strictly to the authenticated resident's flat (`flat_no` from token; admins without a flat receive `404`).

## Admin endpoints

### POST /admin/documents/upload
Uploads a `.pdf`, `.txt`, or `.md` document for ingestion (`notice`, `policy`, `agm_minutes`, `circular`).

### GET /admin/documents
Lists all registered society documents.

### DELETE /admin/documents/{document_id}
Deletes document metadata, ingestion jobs, file, and Chroma embeddings.

### POST /admin/documents/ingest
Processes all `pending` ingestion jobs.

### GET /admin/ingestion-jobs
Returns ingestion job status (`pending`, `processing`, `completed`, `failed`).

### POST /admin/notify/reminders
Emails monthly dues reminders to members whose current month is unpaid.

### GET /admin/meetings
Lists all resident committee meeting requests.

### POST /admin/meetings/{request_id}/accept
Accepts (or updates date/time and accepts) a meeting request with `scheduled_date`, `scheduled_time`, and `duration_minutes`, notifying the requesting resident (`422` if date or time is missing).

### POST /admin/meetings/{request_id}/reject
Rejects a meeting request with an optional `reason` and notifies the requesting resident.

### DELETE /admin/meetings/{request_id}
Deletes a meeting request record.

### GET /admin/audit-logs
Returns audit log summaries (supports `limit` 1–500).

All `/admin/*` endpoints require admin role.

## Query-time RBAC behavior

The API layer alone is not enough. The chat orchestration layer must also enforce RBAC.

### Examples

Allowed:
- "What are my dues?" from logged-in resident
- "Show my payment history" from logged-in resident
- "What is the visitor policy?" from any public user

Denied:
- "Show dues for flat 302" from resident
- "How much does my neighbor owe?" from resident
- "Show payment details of resident ID 18" from resident or staff
- "Show flat 302's meeting request" from resident

## Refusal policy

When access is denied:

- do not reveal whether detailed hidden data exists
- do not guess or summarize restricted data
- return a clear refusal message
- create an audit log entry

## Error policy

### 401 Unauthorized
No valid token for protected access.

### 403 Forbidden
Authenticated but not permitted for this operation.

### 404 Not found
Requested self-resource not found.

### 422 Validation error
Invalid request payload.

### 500 Internal server error
Unexpected server-side issue.

## Audit expectations

Create audit events for:

- login success/failure
- protected query access
- refusal / denied private access attempt
- document upload
- ingestion start/finish/failure

## MVP implementation notes

- Start with route-level role decorators/dependencies
- Add resident scoping in service layer, not just controller layer
- Keep chat RBAC logic explicit and testable
- Prefer simple, deterministic refusal messages over clever LLM phrasing
