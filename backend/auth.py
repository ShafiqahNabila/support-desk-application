"""
Authentication module for user registration, login, password reset, and account management.
Follows Option B (Pure Privacy): stores only email_hash using privacy.fingerprint().

Rate limits:
- Login: 1 attempt per 1 minute per email
- Password reset: 3 requests per email per 24 hours
- Password reset code: 5 attempts, 30-minute expiry

Security:
- Passwords hashed with bcrypt (minimum 8 characters)
- Email addresses stored only as HMAC fingerprints
- Advisory locks for rate limiting enforcement
- Session security with HTTP cache control headers
"""

import os
import secrets
import hashlib
from datetime import datetime, timedelta, timezone
import bcrypt
import psycopg
from psycopg.rows import dict_row

from backend import db
from backend import privacy
from backend import gmail_tool


# --- Configuration ---
MIN_PASSWORD_LENGTH = 8
PASSWORD_MIN = MIN_PASSWORD_LENGTH
PASSWORD_MAX = 72  # bcrypt accepts at most 72 bytes; the UI also limits input
LOGIN_WAIT_SECONDS = 60
LOGIN_WINDOW_SECONDS = LOGIN_WAIT_SECONDS  # 1 attempt per 1 minute
RESET_PER_EMAIL_DAY = 3  # 3 password reset requests per 24 hours
RESET_CODE_TRIES = 5     # 5 attempts per reset code
RESET_EXPIRY_MINUTES = 30  # Reset tokens expire after 30 minutes
RESET_LINK_MINUTES = RESET_EXPIRY_MINUTES  # UI compatibility: this is a verification-code expiry
CODE_DIGITS = 6          # 6-digit verification codes


class AuthError(Exception):
    """Authentication error with a UI-friendly stable code."""
    def __init__(self, message: str, code: str = "bad_login"):
        super().__init__(message)
        self.code = code


class RateLimitError(AuthError):
    """Raised when rate limit is exceeded."""
    def __init__(self, message: str, code: str = "locked"):
        super().__init__(message, code)


class ValidationError(AuthError):
    """Raised when input validation fails."""
    def __init__(self, message: str, code: str = "bad_login"):
        super().__init__(message, code)


# --- Helper Functions ---

def _hash_password(password: str) -> str:
    """Hash password with bcrypt."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def _verify_password(password: str, password_hash: str) -> bool:
    """Verify password against bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except Exception:
        return False


def _generate_code() -> str:
    """Generate a 6-digit verification code."""
    return f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"


def _hash_code(code: str) -> str:
    """Hash verification code with SHA-256."""
    return hashlib.sha256(code.encode()).hexdigest()


def _generate_token() -> str:
    """Generate a secure random token for password reset."""
    return secrets.token_urlsafe(32)


def _validate_email(email: str) -> str:
    """Validate and normalize an e-mail address."""
    email = (email or "").strip().lower()
    if not gmail_tool.ONE_ADDRESS.fullmatch(email):
        raise ValidationError(f"'{email}' is not a valid email address.", "bad_login")
    return email


def _validate_password(password: str, email: str | None = None) -> None:
    """Validate password length, bcrypt byte limit, and common unsafe choices."""
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.", "pw_short")
    if len(password) > PASSWORD_MAX or len(password.encode("utf-8")) > 72:
        raise ValidationError(f"Password must be no more than {PASSWORD_MAX} characters for bcrypt.", "pw_long")
    if password.lower() in {"password", "password123", "12345678", "qwerty123", "letmein123"}:
        raise ValidationError("That password is too common. Choose another one.", "pw_common")
    if email and password.strip().lower() == email.strip().lower():
        raise ValidationError("Password must not be the same as your e-mail address.", "pw_email")


def _validate_role(role: str) -> None:
    """Validate role is either 'customer' or 'emp'."""
    if role not in ("customer", "emp"):
        raise ValidationError(f"Role must be 'customer' or 'emp', got '{role}'.")


# --- Public API ---

def register_user(email: str, password: str, role: str = "customer") -> dict:
    """
    Register a new user account.

    Args:
        email: User's email address
        password: Plain text password (will be hashed)
        role: User role, either 'customer' or 'emp' (default: 'customer')

    Returns:
        dict with 'success', 'user_id', and 'message' keys

    Raises:
        ValidationError: If input validation fails
        AuthError: If email already exists or database error occurs
    """
    try:
        # Validate inputs
        email = _validate_email(email)
        _validate_password(password, email)
        _validate_role(role)

        # Compute email fingerprint
        email_hash = privacy.fingerprint(email)

        # Check if email already exists
        with db.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM users WHERE email_hash = %s",
                (email_hash,)
            ).fetchone()

            if existing:
                raise AuthError("Email already exists in the system. Please log in.", "exists")

            # Hash password
            password_hash = _hash_password(password)

            # Insert new user
            result = conn.execute(
                """INSERT INTO users (email_hash, password_hash, role, is_active, created_at, updated_at)
                   VALUES (%s, %s, %s, true, now(), now())
                   RETURNING id""",
                (email_hash, password_hash, role)
            ).fetchone()

            user_id = result["id"]

            return {
                "success": True,
                "user_id": user_id,
                "message": "Account created successfully."
            }

    except (ValidationError, AuthError):
        raise
    except Exception as e:
        raise AuthError(f"Registration failed: {str(e)}")


def check_login_rate_limit(email_hash: str) -> dict:
    """
    Check if login attempt is allowed based on rate limit (1 attempt per 1 minute).

    Args:
        email_hash: Hashed email address

    Returns:
        dict with 'allowed' (bool) and 'wait_seconds' (int) keys
    """
    with db.connect() as conn:
        # Use advisory lock to prevent race conditions
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (email_hash,))

        # Check for recent attempts within the last minute
        recent = conn.execute(
            """SELECT attempt_time
               FROM login_attempts
               WHERE email_hash = %s
                 AND attempt_time > now() - make_interval(secs => %s)
               ORDER BY attempt_time DESC
               LIMIT 1""",
            (email_hash, LOGIN_WAIT_SECONDS)
        ).fetchone()

        if recent:
            # Calculate wait time
            elapsed = (datetime.now(timezone.utc) - recent["attempt_time"]).total_seconds()
            wait_seconds = max(0, int(LOGIN_WAIT_SECONDS - elapsed))

            return {
                "allowed": False,
                "wait_seconds": wait_seconds
            }

        return {
            "allowed": True,
            "wait_seconds": 0
        }


def login_user(email: str, password: str, ip_address: str = None) -> dict:
    """Authenticate user; failed attempts are committed so the throttle can enforce them."""
    try:
        email = _validate_email(email)
        email_hash = privacy.fingerprint(email)
        failure = None
        result_user = None
        with db.connect() as conn:
            # Serialize attempts for this email and check/record within the same transaction.
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (email_hash,))
            recent = conn.execute(
                "SELECT attempt_time FROM login_attempts WHERE email_hash = %s "
                "AND attempt_time > now() - make_interval(secs => %s) ORDER BY attempt_time DESC LIMIT 1",
                (email_hash, LOGIN_WAIT_SECONDS)
            ).fetchone()
            if recent:
                elapsed = (datetime.now(timezone.utc) - recent["attempt_time"]).total_seconds()
                wait_seconds = max(0, int(LOGIN_WAIT_SECONDS - elapsed))
                raise RateLimitError(f"Too many login attempts. Please wait {wait_seconds} seconds.", "locked")

            user = conn.execute(
                "SELECT id, password_hash, role, is_active FROM users WHERE email_hash = %s",
                (email_hash,)
            ).fetchone()

            if not user or not user["is_active"] or not _verify_password(password or "", user["password_hash"] if user else ""):
                conn.execute(
                    "INSERT INTO login_attempts (email_hash, attempt_time, success, ip_address) VALUES (%s, now(), false, %s)",
                    (email_hash, ip_address)
                )
                failure = "Invalid email or password."
            else:
                conn.execute(
                    "INSERT INTO login_attempts (email_hash, attempt_time, success, ip_address) VALUES (%s, now(), true, %s)",
                    (email_hash, ip_address)
                )
                conn.execute("UPDATE users SET last_login = now() WHERE id = %s", (user["id"],))
                conn.execute(
                    "INSERT INTO access_log (email_hash, event, created_at) VALUES (%s, 'login', now())",
                    (email_hash,)
                )
                result_user = {"id": user["id"], "role": user["role"], "email_hash": email_hash}

        if failure:
            raise AuthError(failure, "bad_login")
        return {"success": True, "user": result_user, "message": "Login successful."}
    except (RateLimitError, ValidationError, AuthError):
        raise
    except Exception as e:
        raise AuthError(f"Login failed: {str(e)}")


def check_reset_rate_limit(email_hash: str) -> dict:
    """
    Check if password reset request is allowed (3 requests per 24 hours).

    Args:
        email_hash: Hashed email address

    Returns:
        dict with 'allowed' (bool), 'count' (int), and 'limit' (int) keys
    """
    with db.connect() as conn:
        # Use advisory lock
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('reset-requests'))")

        # Count reset requests in the last 24 hours
        result = conn.execute(
            """SELECT count(*) as count
               FROM password_reset_tokens prt
               JOIN users u ON prt.user_id = u.id
               WHERE u.email_hash = %s
                 AND prt.created_at > now() - interval '24 hours'""",
            (email_hash,)
        ).fetchone()

        count = result["count"]

        return {
            "allowed": count < RESET_PER_EMAIL_DAY,
            "count": count,
            "limit": RESET_PER_EMAIL_DAY
        }


def request_password_reset(email: str) -> dict:
    """
    Request a password reset code sent to email (two-step verification).

    Args:
        email: User's email address

    Returns:
        dict with 'success', 'token' (for step 2), and 'message' keys

    Raises:
        RateLimitError: If daily limit exceeded
        AuthError: If user not found or email send fails
    """
    try:
        # Validate email
        email = _validate_email(email)

        # Compute email fingerprint
        email_hash = privacy.fingerprint(email)

        with db.connect() as conn:
            # Check if user exists
            user = conn.execute(
                """SELECT id FROM users
                   WHERE email_hash = %s AND is_active = true""",
                (email_hash,)
            ).fetchone()

            if not user:
                # Don't reveal whether email exists - same message for security
                raise AuthError("If the email exists in our system, a reset code will be sent.")

            # Check rate limit
            rate_check = check_reset_rate_limit(email_hash)
            if not rate_check["allowed"]:
                raise RateLimitError(
                    f"Password reset limit reached. You can request "
                    f"{rate_check['limit']} resets per 24 hours.", "reset_limit"
                )

            # Generate token and 6-digit code
            token = _generate_token()
            code = _generate_code()

            token_hash = hashlib.sha256(token.encode()).hexdigest()
            code_hash = _hash_code(code)

            # Insert reset token (expires in 30 minutes)
            conn.execute(
                """INSERT INTO password_reset_tokens
                   (user_id, token_hash, code_hash, tries, used, created_at, expires_at)
                   VALUES (%s, %s, %s, 0, false, now(), now() + make_interval(mins => %s))""",
                (user["id"], token_hash, code_hash, RESET_EXPIRY_MINUTES)
            )

            # Send verification code via email (in background thread)
            subject = "Password Reset Verification Code"
            body = f"""
Hello,

You requested to reset your password. Your verification code is:

{code}

This code will expire in {RESET_EXPIRY_MINUTES} minutes.

If you did not request this password reset, please ignore this email.

Best regards,
Support Team
"""

            try:
                gmail_tool.send_email(to=email, subject=subject, body=body)
            except Exception as e:
                raise AuthError(f"Failed to send reset code: {str(e)}")

            return {
                "success": True,
                "token": token,  # Return token for step 2 verification
                "message": f"Verification code sent to your email. Code expires in {RESET_EXPIRY_MINUTES} minutes."
            }

    except (RateLimitError, ValidationError, AuthError):
        raise
    except Exception as e:
        raise AuthError(f"Password reset request failed: {str(e)}")


def verify_reset_code(token: str, code: str) -> dict:
    """Verify the 6-digit code, recording failed attempts even when verification fails."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    code_hash = _hash_code(code)
    error_message = None
    verified_user_id = None
    with db.connect() as conn:
        reset_token = conn.execute(
            """SELECT id, user_id, code_hash, tries, used, expires_at
               FROM password_reset_tokens
               WHERE token_hash = %s AND used = false FOR UPDATE""",
            (token_hash,)
        ).fetchone()
        if not reset_token:
            error_message = "Invalid or expired reset token."
        elif datetime.now(timezone.utc) > reset_token["expires_at"]:
            error_message = "Reset code has expired. Please request a new one."
        elif reset_token["tries"] >= RESET_CODE_TRIES:
            error_message = f"Maximum attempts ({RESET_CODE_TRIES}) exceeded. Please request a new reset code."
        else:
            conn.execute("UPDATE password_reset_tokens SET tries = tries + 1 WHERE id = %s", (reset_token["id"],))
            if code_hash != reset_token["code_hash"]:
                remaining = RESET_CODE_TRIES - (reset_token["tries"] + 1)
                error_message = f"Incorrect verification code. {remaining} attempts remaining."
            else:
                # Negative tries marks this token as code-verified; reset_password requires it.
                conn.execute("UPDATE password_reset_tokens SET tries = -1 WHERE id = %s", (reset_token["id"],))
                verified_user_id = reset_token["user_id"]
    if error_message:
        code_name = "link_invalid" if "expired" in error_message.lower() or "invalid" in error_message.lower() or "maximum" in error_message.lower() else "bad_login"
        raise AuthError(error_message, code_name)
    return {"success": True, "user_id": verified_user_id, "message": "Code verified. Please enter your new password."}


def reset_password(token: str, user_id: int, new_password: str) -> dict:
    """
    Reset user password after code verification.

    Args:
        token: Token from request_password_reset()
        user_id: User ID from verify_reset_code()
        new_password: New plain text password (will be hashed)

    Returns:
        dict with 'success' and 'message' keys

    Raises:
        ValidationError: If password validation fails
        AuthError: If token invalid or database error
    """
    try:
        # Validate new password
        _validate_password(new_password)

        token_hash = hashlib.sha256(token.encode()).hexdigest()

        with db.connect() as conn:
            # Verify token is still valid and belongs to user
            reset_token = conn.execute(
                """SELECT id, user_id, tries, expires_at FROM password_reset_tokens
                   WHERE token_hash = %s AND used = false AND user_id = %s""",
                (token_hash, user_id)
            ).fetchone()

            if not reset_token:
                raise AuthError("Invalid reset token.", "link_invalid")
            if datetime.now(timezone.utc) > reset_token["expires_at"]:
                raise AuthError("Reset token has expired.", "link_invalid")
            if reset_token["tries"] != -1:
                raise AuthError("Verification code has not been confirmed.", "link_invalid")

            # Hash new password
            password_hash = _hash_password(new_password)

            # Update password
            conn.execute(
                """UPDATE users
                   SET password_hash = %s, updated_at = now()
                   WHERE id = %s""",
                (password_hash, user_id)
            )

            # Mark token as used
            conn.execute(
                """UPDATE password_reset_tokens
                   SET used = true
                   WHERE id = %s""",
                (reset_token["id"],)
            )

            # Get email_hash for logging
            user = conn.execute(
                "SELECT email_hash FROM users WHERE id = %s",
                (user_id,)
            ).fetchone()

            # Log access event
            conn.execute(
                """INSERT INTO access_log (email_hash, event, created_at)
                   VALUES (%s, 'password_reset', now())""",
                (user["email_hash"],)
            )

            return {
                "success": True,
                "message": "Password reset successfully. Please log in with your new password."
            }

    except (ValidationError, AuthError):
        raise
    except Exception as e:
        raise AuthError(f"Password reset failed: {str(e)}")


def delete_user(user_id: int, password: str) -> dict:
    """
    Delete (deactivate) user account after password confirmation.

    Args:
        user_id: User ID to delete
        password: Current password for confirmation

    Returns:
        dict with 'success' and 'message' keys

    Raises:
        AuthError: If password incorrect or user not found
    """
    try:
        with db.connect() as conn:
            # Retrieve user
            user = conn.execute(
                """SELECT id, email_hash, password_hash, is_active
                   FROM users
                   WHERE id = %s""",
                (user_id,)
            ).fetchone()

            if not user:
                raise AuthError("User not found.")

            if not user["is_active"]:
                raise AuthError("Account is already inactive.")

            # Verify password
            if not _verify_password(password, user["password_hash"]):
                raise AuthError("Incorrect password. Account deletion cancelled.")

            # Deactivate account (preserve audit logs)
            conn.execute(
                """UPDATE users
                   SET is_active = false, updated_at = now()
                   WHERE id = %s""",
                (user_id,)
            )

            # Log access event
            conn.execute(
                """INSERT INTO access_log (email_hash, event, created_at)
                   VALUES (%s, 'account_deleted', now())""",
                (user["email_hash"],)
            )

            return {
                "success": True,
                "message": "Account deleted successfully."
            }

    except AuthError:
        raise
    except Exception as e:
        raise AuthError(f"Account deletion failed: {str(e)}")


def get_user_role(email: str) -> str | None:
    """
    Get user role by email address.

    Args:
        email: User's email address

    Returns:
        User role ('customer' or 'emp'), or None if user not found
    """
    try:
        email = _validate_email(email)
        email_hash = privacy.fingerprint(email)

        with db.connect() as conn:
            user = conn.execute(
                """SELECT role FROM users
                   WHERE email_hash = %s AND is_active = true""",
                (email_hash,)
            ).fetchone()

            return user["role"] if user else None

    except Exception:
        return None


def get_user_by_id(user_id: int) -> dict | None:
    """
    Get user information by user ID.

    Args:
        user_id: User ID

    Returns:
        dict with user data, or None if not found
    """
    try:
        with db.connect() as conn:
            user = conn.execute(
                """SELECT id, email_hash, role, is_active, created_at, last_login
                   FROM users
                   WHERE id = %s""",
                (user_id,)
            ).fetchone()

            return dict(user) if user else None

    except Exception:
        return None


def get_user_by_email_hash(email_hash: str) -> dict | None:
    """
    Get user information by email hash.

    Args:
        email_hash: Hashed email address (from privacy.fingerprint())

    Returns:
        dict with user data, or None if not found
    """
    try:
        with db.connect() as conn:
            user = conn.execute(
                """SELECT id, email_hash, role, is_active, created_at, last_login
                   FROM users
                   WHERE email_hash = %s""",
                (email_hash,)
            ).fetchone()

            return dict(user) if user else None

    except Exception:
        return None


# ---- Compatibility API used by the Streamlit front end ----
def login(email: str, password: str, ip_address: str = None) -> dict:
    result = login_user(email, password, ip_address)
    normalized = _validate_email(email)
    return {"id": result["user"]["id"], "role": result["user"]["role"],
            "email_hash": result["user"]["email_hash"], "email": normalized}

def create_account(email: str, password: str, ip_address: str = None) -> dict:
    normalized = _validate_email(email)
    result = register_user(normalized, password, role="customer")
    return {"id": result["user_id"], "role": "customer",
            "email_hash": privacy.fingerprint(normalized), "email": normalized}

def request_reset(email: str, ip_address: str = None) -> dict:
    """Returns a session-only token for code verification; unknown accounts get a generic response."""
    try:
        return request_password_reset(email)
    except AuthError as exc:
        if "if the email exists" in str(exc).lower():
            return {"success": True, "token": None, "message": str(exc)}
        raise

def reset_token_valid(token: str) -> bool:
    """Compatibility helper: true when token exists, unused, and unexpired."""
    if not token:
        return False
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT expires_at FROM password_reset_tokens WHERE token_hash = %s AND used = false",
                (token_hash,)
            ).fetchone()
        return bool(row) and datetime.now(timezone.utc) <= row["expires_at"]
    except Exception:
        return False

