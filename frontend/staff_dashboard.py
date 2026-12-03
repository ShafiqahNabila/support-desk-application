
"""Staff dashboard backed by PostgreSQL support tickets."""

import sys
import streamlit as st
from pathlib import Path

# Add parent directory to path to import backend modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import db


ACTIVE_STATUSES = (
    "open",
    "in_progress",
    "pending_approval",
    "escalated",
)


def get_dashboard_data():
    """Retrieve ticket statistics and active tickets."""

    with db.connect() as conn:
        metrics = conn.execute(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE status = 'resolved'
                    AND resolved_at >= CURRENT_DATE - INTERVAL '6 days'
                    AND resolved_at < CURRENT_DATE + INTERVAL '1 day'
                ) AS completed_week,

                COUNT(*) FILTER (
                    WHERE status = 'resolved'
                    AND resolved_at::date = CURRENT_DATE - 1
                ) AS completed_yesterday,

                COUNT(*) FILTER (
                    WHERE status = 'resolved'
                    AND resolved_at::date = CURRENT_DATE
                ) AS completed_today,

                COUNT(*) FILTER (
                    WHERE status IN (
                        'open', 'in_progress',
                        'pending_approval', 'escalated'
                    )
                    AND created_at::date = CURRENT_DATE
                ) AS pending_today

            FROM support_tickets
            """
        ).fetchone()

        active_tickets = conn.execute(
            """
            SELECT
                ticket_ref,
                order_id,
                category,
                urgency,
                status,
                summary,
                created_at
            FROM support_tickets
            WHERE status IN (
                'open', 'in_progress',
                'pending_approval', 'escalated'
            )
            ORDER BY
                CASE urgency
                    WHEN 'high' THEN 1
                    WHEN 'medium' THEN 2
                    ELSE 3
                END,
                created_at ASC
            """
        ).fetchall()

        pending_approvals = conn.execute(
            """
            SELECT
                ticket_ref,
                order_id,
                category,
                urgency,
                summary,
                created_at
            FROM support_tickets
            WHERE status = 'pending_approval'
            ORDER BY created_at ASC
            """
        ).fetchall()

    return metrics, active_tickets, pending_approvals


def show_staff_dashboard(user_email: str, logout_callback):
    """Display the staff dashboard."""

    st.title("Staff Dashboard")
    st.write(f"Welcome, {user_email} (Staff)")

    col1, col2 = st.columns([3, 1])

    with col2:
        st.button(
            "Log out",
            on_click=logout_callback,
            width="stretch",
        )

    st.divider()

    dashboard_tab, approval_tab = st.tabs([
        "Dashboard",
        "Pending Approval",
    ])

    try:
        metrics, active_tickets, pending_approvals = (
            get_dashboard_data()
        )
    except Exception as error:
        st.error(
            f"Unable to load dashboard data: "
            f"{type(error).__name__}"
        )
        return

    with dashboard_tab:
        st.subheader("Job Statistics")

        col1, col2, col3, col4 = st.columns(4)

        col1.metric(
            "Completed This Week",
            metrics["completed_week"],
        )
        col2.metric(
            "Completed Yesterday",
            metrics["completed_yesterday"],
        )
        col3.metric(
            "Completed Today",
            metrics["completed_today"],
        )
        col4.metric(
            "Pending Today",
            metrics["pending_today"],
        )

        st.divider()
        st.subheader("Active Support Tickets")

        if active_tickets:
            st.dataframe(
                [dict(row) for row in active_tickets],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("There are currently no active tickets.")

    with approval_tab:
        st.subheader("Tickets Pending Approval")

        if pending_approvals:
            st.dataframe(
                [dict(row) for row in pending_approvals],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("There are no tickets pending approval.")
