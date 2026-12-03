"""Customer-facing authentication and support interface.

Three-tab structure:
1. Create Account - new customer registration
2. Login - existing customer login
3. Forgot Password - password reset flow
"""
import re
import sys
import streamlit as st
from datetime import datetime
from pathlib import Path

# Add parent directory to path to import backend modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import auth
from backend import privacy

# Security headers
st.set_page_config(
    page_title="Support Portal",
    page_icon="🎫",
    initial_sidebar_state="collapsed"
)

# Block browser back button after logout
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.user_id = None
    st.session_state.user_role = None
    st.session_state.user_email = None

def validate_email(email: str) -> bool:
    """Validate email format."""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def show_account_creation():
    """Tab 1: Account Creation"""
    st.subheader("Create Account")

    with st.form("create_account_form", clear_on_submit=True):
        email = st.text_input("Email Address", key="reg_email")

        col1, col2 = st.columns(2)
        with col1:
            password = st.text_input(
                "Password (minimum 8 characters)",
                type="password",
                key="reg_password"
            )
        with col2:
            show_password = st.checkbox("Show password", key="reg_show_pwd")
            if show_password:
                st.text(password if password else "")

        confirm_password = st.text_input("Confirm Password", type="password", key="reg_confirm")

        role = st.selectbox(
            "Account Type",
            options=["customer", "emp"],
            format_func=lambda x: "Customer" if x == "customer" else "Employee",
            key="reg_role"
        )

        submitted = st.form_submit_button("Create Account")

        if submitted:
            # Validation
            if not email:
                st.error("Email address is required")
                return

            if not validate_email(email):
                st.error("Invalid email format")
                return

            if len(password) < 8:
                st.error("Password must be at least 8 characters")
                return

            if password != confirm_password:
                st.error("Passwords do not match")
                return

            # Check if email exists
            try:
                email_hash = privacy.fingerprint(email.strip().lower())
                existing_user = auth.get_user_by_email_hash(email_hash)

                if existing_user:
                    st.error("Email existed in the system. Please log in.")
                    st.markdown("[Reset your password](#forgot-password)")
                    return

                # Register user
                result = auth.register_user(email.strip().lower(), password, role)
                if result["success"]:
                    st.success(result["message"])
                    st.info("Please go to the Login tab to sign in.")
                else:
                    st.error(result["message"])

            except Exception as e:
                st.error(f"Registration failed: {str(e)}")

def show_login():
    """Tab 2: Login"""
    st.subheader("Login")

    with st.form("login_form", clear_on_submit=False):
        email = st.text_input("Email Address", key="login_email")

        col1, col2 = st.columns(2)
        with col1:
            password = st.text_input("Password", type="password", key="login_password")
        with col2:
            show_password = st.checkbox("Show password", key="login_show_pwd")
            if show_password:
                st.text(password if password else "")

        submitted = st.form_submit_button("Login")

        if submitted:
            if not email:
                st.error("Email address is required")
                return

            if not validate_email(email):
                st.error("Invalid email format")
                return

            if len(password) < 8:
                st.error("Password must be at least 8 characters")
                return

            # Attempt login
            try:
                result = auth.login_user(email.strip().lower(), password)

                if result["success"]:
                    st.session_state.logged_in = True
                    st.session_state.user_id = result["user"]["id"]
                    st.session_state.user_role = result["user"]["role"]
                    st.session_state.user_email = email.strip().lower()
                    st.success("Login successful!")
                    st.rerun()
                else:
                    st.error(result["message"])

            except Exception as e:
                st.error(f"Login failed: {str(e)}")

    # Account deletion section
    st.markdown("---")
    st.markdown("### Delete Account")
    with st.expander("⚠️ Delete my account (irreversible)"):
        st.warning("This action cannot be undone. All your data will be permanently deleted.")

        with st.form("delete_account_form"):
            delete_email = st.text_input("Confirm your email", key="delete_email")
            delete_password = st.text_input("Confirm your password", type="password", key="delete_password")
            confirm_delete = st.checkbox("I understand this action is permanent", key="confirm_delete")

            delete_submitted = st.form_submit_button("Delete My Account")

            if delete_submitted:
                if not confirm_delete:
                    st.error("Please confirm you understand this action is permanent")
                    return

                if not delete_email or not delete_password:
                    st.error("Email and password are required")
                    return

                try:
                    # Get user_id from email
                    email_hash = privacy.fingerprint(delete_email.strip().lower())
                    user = auth.get_user_by_email_hash(email_hash)

                    if not user:
                        st.error("Account not found")
                        return

                    # Delete user with user_id
                    result = auth.delete_user(user["id"], delete_password)
                    if result["success"]:
                        st.success("Account deleted successfully")
                        # Clear session
                        if st.session_state.user_email == delete_email.strip().lower():
                            st.session_state.logged_in = False
                            st.session_state.user_id = None
                            st.session_state.user_role = None
                            st.session_state.user_email = None
                            st.rerun()
                    else:
                        st.error(result["message"])
                except Exception as e:
                    st.error(f"Deletion failed: {str(e)}")

def show_forgot_password():
    """Tab 3: Forgot Password (Two-step flow)"""
    st.subheader("Reset Password")

    # Initialize session state for password reset flow
    if "reset_stage" not in st.session_state:
        st.session_state.reset_stage = "request"  # request, verify, complete
        st.session_state.reset_email = None
        st.session_state.reset_token = None

    if st.session_state.reset_stage == "request":
        # Step 1: Request password reset
        st.write("Enter your email address to receive a verification code.")

        with st.form("request_reset_form"):
            email = st.text_input("Email Address", key="reset_request_email")
            submitted = st.form_submit_button("Send Verification Code")

            if submitted:
                if not email:
                    st.error("Email address is required")
                    return

                if not validate_email(email):
                    st.error("Invalid email format")
                    return

                try:
                    result = auth.request_password_reset(email.strip().lower())

                    if result["success"]:
                        st.session_state.reset_stage = "verify"
                        st.session_state.reset_email = email.strip().lower()
                        st.session_state.reset_token = result["token"]
                        st.success(result["message"])
                        st.rerun()
                    else:
                        st.error(result["message"])

                except Exception as e:
                    st.error(f"Request failed: {str(e)}")

    elif st.session_state.reset_stage == "verify":
        # Step 2: Verify code and set new password
        st.write(f"A 6-digit verification code has been sent to {st.session_state.reset_email}")
        st.info("Code expires in 30 minutes. You have 5 attempts.")

        with st.form("verify_reset_form"):
            code = st.text_input("Verification Code", max_chars=6, key="reset_code")

            col1, col2 = st.columns(2)
            with col1:
                new_password = st.text_input(
                    "New Password (minimum 8 characters)",
                    type="password",
                    key="reset_new_password"
                )
            with col2:
                show_password = st.checkbox("Show password", key="reset_show_pwd")
                if show_password:
                    st.text(new_password if new_password else "")

            confirm_password = st.text_input("Confirm New Password", type="password", key="reset_confirm_password")

            col_a, col_b = st.columns(2)
            with col_a:
                verify_submitted = st.form_submit_button("Reset Password")
            with col_b:
                cancel_submitted = st.form_submit_button("Cancel")

            if cancel_submitted:
                st.session_state.reset_stage = "request"
                st.session_state.reset_email = None
                st.session_state.reset_token = None
                st.rerun()

            if verify_submitted:
                if not code:
                    st.error("Verification code is required")
                    return

                if len(code) != 6 or not code.isdigit():
                    st.error("Verification code must be 6 digits")
                    return

                if len(new_password) < 8:
                    st.error("Password must be at least 8 characters")
                    return

                if new_password != confirm_password:
                    st.error("Passwords do not match")
                    return

                try:
                    # Verify code
                    verify_result = auth.verify_reset_code(st.session_state.reset_token, code)

                    if not verify_result["success"]:
                        st.error(verify_result["message"])
                        return

                    # Reset password
                    reset_result = auth.reset_password(st.session_state.reset_token, verify_result["user_id"], new_password)

                    if reset_result["success"]:
                        st.session_state.reset_stage = "complete"
                        st.success("Password reset successful!")
                        st.info("Please go to the Login tab to sign in with your new password.")
                        # Clear reset session
                        st.session_state.reset_email = None
                        st.session_state.reset_token = None
                        st.rerun()
                    else:
                        st.error(reset_result["message"])

                except Exception as e:
                    st.error(f"Password reset failed: {str(e)}")

    elif st.session_state.reset_stage == "complete":
        st.success("✅ Password reset complete!")
        st.info("Please go to the Login tab to sign in with your new password.")

        if st.button("Back to Login"):
            st.session_state.reset_stage = "request"
            st.rerun()

def show_customer_interface():
    """Customer chat interface after login"""
    st.title("Support Portal")
    st.write(f"Welcome, {st.session_state.user_email}!")

    col1, col2 = st.columns([3, 1])
    with col2:
        if st.button("Logout"):
            st.session_state.logged_in = False
            st.session_state.user_id = None
            st.session_state.user_role = None
            st.session_state.user_email = None
            st.cache_data.clear()
            st.cache_resource.clear()
            st.rerun()

    st.markdown("---")
    st.subheader("Submit Support Request")

    with st.form("support_ticket_form"):
        subject = st.text_input("Subject")
        message = st.text_area("Message", height=200)
        submitted = st.form_submit_button("Submit Ticket")

        if submitted:
            if not subject or not message:
                st.error("Please fill in both subject and message")
            else:
                # TODO: Integrate with LangGraph workflow to process ticket
                st.success("Ticket submitted successfully! We'll get back to you soon.")
                st.info("Ticket routing: This will be processed by our AI support system")

def show_staff_interface():
    """Staff dashboard after login"""
    st.title("Staff Dashboard")
    st.write(f"Welcome, {st.session_state.user_email} (Staff)")

    col1, col2 = st.columns([3, 1])
    with col2:
        if st.button("Logout"):
            st.session_state.logged_in = False
            st.session_state.user_id = None
            st.session_state.user_role = None
            st.session_state.user_email = None
            st.cache_data.clear()
            st.cache_resource.clear()
            st.rerun()

    st.markdown("---")

    # Create tabs for staff features
    staff_tab1, staff_tab2, staff_tab3 = st.tabs([
        "📊 Dashboard",
        "⏳ Pending Approval",
        "📈 Statistics"
    ])

    with staff_tab1:
        st.subheader("Job Statistics")

        col_a, col_b, col_c = st.columns(3)

        with col_a:
            st.metric("Completed Today", "0")  # TODO: Connect to database
        with col_b:
            st.metric("Completed Yesterday", "0")  # TODO: Connect to database
        with col_c:
            st.metric("Pending Today", "0")  # TODO: Connect to database

        st.markdown("---")
        st.subheader("Completed Jobs by Week")
        # TODO: Add chart/graph for weekly statistics
        st.info("Weekly statistics chart will be displayed here")

    with staff_tab2:
        st.subheader("Tickets Pending Approval")
        st.info("Tickets requiring human review will appear here")
        # TODO: Connect to LangGraph workflow's human_review interrupt

    with staff_tab3:
        st.subheader("Detailed Statistics")
        st.info("Additional analytics and reports will be displayed here")

def main():
    """Main application entry point"""

    # Apply security headers for cache control
    st.markdown(
        """
        <script>
            // Block browser back button after logout
            history.pushState(null, null, location.href);
            window.onpopstate = function () {
                history.go(1);
            };
        </script>
        """,
        unsafe_allow_html=True
    )

    # Check if user is logged in
    if st.session_state.logged_in:
        # Route based on role
        if st.session_state.user_role == "emp":
            show_staff_interface()
        else:
            show_customer_interface()
    else:
        # Show authentication interface
        st.title("🎫 Support Portal")

        tab1, tab2, tab3 = st.tabs(["Create Account", "Login", "Forgot Password"])

        with tab1:
            show_account_creation()

        with tab2:
            show_login()

        with tab3:
            show_forgot_password()

if __name__ == "__main__":
    main()
