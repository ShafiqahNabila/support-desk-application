
"""Migrate legacy users table to the current authentication schema."""

from backend import db
from backend import privacy


def migrate():
    with db.connect() as conn:
        columns = {
            row["column_name"]
            for row in conn.execute("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'users'
            """).fetchall()
        }

        if not columns:
            raise RuntimeError("The users table does not exist.")

        if "email" not in columns and "email_legacy" not in columns:
            raise RuntimeError("Cannot find the original email column.")

        # Add columns required by the current auth.py.
        conn.execute("""
            ALTER TABLE users
            ADD COLUMN IF NOT EXISTS email_hash TEXT,
            ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'customer',
            ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        """)

        # Convert original email addresses into keyed fingerprints.
        if "email" in columns:
            rows = conn.execute("""
                SELECT id, email
                FROM users
                WHERE email_hash IS NULL
                ORDER BY id
            """).fetchall()

            fingerprints = {}
            for row in rows:
                email = (row["email"] or "").strip().lower()
                if not email:
                    raise RuntimeError(
                        f"User ID {row['id']} has an empty email. "
                        "Resolve this account before migration."
                    )

                fingerprint = privacy.fingerprint(email)

                if fingerprint in fingerprints:
                    raise RuntimeError(
                        "Duplicate normalized email addresses detected. "
                        "Migration stopped without committing changes."
                    )

                fingerprints[fingerprint] = row["id"]

                conn.execute(
                    "UPDATE users SET email_hash = %s WHERE id = %s",
                    (fingerprint, row["id"])
                )

            # Preserve the old email column temporarily for rollback
            # and account verification.
            conn.execute("""
                ALTER TABLE users
                RENAME COLUMN email TO email_legacy
            """)

        # Ensure every account has a fingerprint.
        missing = conn.execute("""
            SELECT count(*) AS total
            FROM users
            WHERE email_hash IS NULL
        """).fetchone()["total"]

        if missing:
            raise RuntimeError(
                f"{missing} accounts have no email fingerprint."
            )

        # Enforce the new schema.
        conn.execute("""
            ALTER TABLE users
            ALTER COLUMN email_hash SET NOT NULL
        """)

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS users_email_hash_unique
            ON users (email_hash)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS users_by_role
            ON users (role)
            WHERE is_active = true
        """)

        print("User table migration completed.")
        print("Existing user IDs and password hashes were preserved.")
        print("Existing accounts were assigned the customer role.")
        print("Original emails are temporarily retained as email_legacy.")


if __name__ == "__main__":
    migrate()
