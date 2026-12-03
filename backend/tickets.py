
"""Database operations for customer support tickets."""

import uuid
from backend import db
from backend import privacy


def create_or_get_ticket(
    session_ref: str,
    customer_email: str,
    order_id: str,
    summary: str,
    category: str = "other",
    urgency: str = "medium",
) -> dict:
    """Create one active ticket per session and order.

    If an active ticket already exists, return that ticket instead.
    Customer email is stored as an HMAC fingerprint, not plain text.
    """

    if not session_ref or not customer_email or not order_id:
        raise ValueError("Verified session, email and order ID are required.")

    allowed_categories = {
        "shipping", "refund", "product_issue",
        "account", "legal", "other",
    }
    allowed_urgencies = {"low", "medium", "high"}

    if category not in allowed_categories:
        category = "other"

    if urgency not in allowed_urgencies:
        urgency = "medium"

    summary = privacy.redact((summary or "").strip())[:1000]
    if not summary:
        summary = "Customer requested human support."

    email_hash = privacy.fingerprint(customer_email.strip().casefold())

    with db.connect() as conn:
        # Return an existing active ticket if one already exists.
        existing = conn.execute(
            """
            SELECT id, ticket_ref, thread_id, status, summary
            FROM support_tickets
            WHERE session_ref = %s
              AND order_id = %s
              AND status IN (
                  'open', 'in_progress',
                  'pending_approval', 'escalated'
              )
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (session_ref, order_id),
        ).fetchone()

        if existing:
            return {**existing, "created": False}

        ticket_ref = "TKT-" + uuid.uuid4().hex[:10].upper()
        thread_id = uuid.uuid4().hex

        # The unique partial index protects against simultaneous requests.
        try:
            ticket = conn.execute(
                """
                INSERT INTO support_tickets (
                    ticket_ref, session_ref, email_hash,
                    order_id, thread_id, category,
                    urgency, summary, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'open')
                ON CONFLICT (session_ref, order_id)
                    WHERE status IN (
                        'open', 'in_progress',
                        'pending_approval', 'escalated'
                    )
                DO NOTHING
                RETURNING id, ticket_ref, thread_id, status, summary
                """,
                (
                    ticket_ref, session_ref, email_hash,
                    order_id, thread_id, category,
                    urgency, summary,
                ),
            ).fetchone()

            if ticket is None:
                ticket = conn.execute(
                    """
                    SELECT id, ticket_ref, thread_id, status, summary
                    FROM support_tickets
                    WHERE session_ref = %s
                      AND order_id = %s
                      AND status IN (
                          'open', 'in_progress',
                          'pending_approval', 'escalated'
                      )
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (session_ref, order_id),
                ).fetchone()

                if ticket is None:
                    raise RuntimeError("Unable to create or retrieve the ticket.")

                return {**ticket, "created": False}

            conn.execute(
                """
                INSERT INTO ticket_events (
                    ticket_id, event_type, description
                )
                VALUES (%s, %s, %s)
                """,
                (
                    ticket["id"],
                    "ticket_created",
                    "Customer requested human support.",
                ),
            )

            return {**ticket, "created": True}
        except Exception:
            raise
