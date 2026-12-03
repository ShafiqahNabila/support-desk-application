"""STEP 8: order_app.py - the customer's chat. Sign in first, then the privacy notice is the first thing in the first chat.

   log in / create account / forgot password -> notice (choose: with AI / without AI)
   -> order number -> e-mail -> code -> order status and questions

   streamlit run order_app.py --server.port 8614 --server.address 127.0.0.1
   (serve it to customers only through an HTTPS reverse proxy, see the notes that came with this file)
"""
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

# Add parent directory to path to import backend modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
import streamlit as st

from backend import auth
from backend import chat
from backend import db
from backend import privacy
from backend import tools
from backend import verify
import staff_dashboard
from backend import tickets

# the words on the screen, in both languages (section 7(3): notice and choice in the national and English languages)
WORDS = {
    "en": {"title": "Check your order", "read": "Privacy notice", "choose": "First choose one of the buttons above",
           "agree": "Agree and chat with AI", "without": "Continue without AI", "end": "End chat",
           "ask_order": "What is your order number? For example RG-1003.",
           "bad_order": "I did not find an order number. Type it as written, for example RG-1003.",
           "ask_email": "What is the e-mail address on that order?",
           "bad_email": "That is not an e-mail address. Please type it again.",
           "sent": "If these details match an order, a 6-digit code is on its way to that e-mail address. Type the code. "
                   "Type NEW to start with other details.",
           "bad_code": "Type the 6-digit code, or NEW to start with other details.",
           "verified": "Verified. Here is your order:", "ask_ai": "You can now ask about this order.",
           "no_ai": "The AI chat is off, so here is your order from our records:",
           "turn_on": "Turn on the AI chat", "withdraw": "Withdraw my consent", "withdrawn": "Consent withdrawn. The AI chat is off.",
           "turned_on": "The AI chat is on. Ask about this order.", "download": "Download my data",
           "hint_order": "Order number", "hint_email": "E-mail address", "hint_code": "6-digit code",
           "hint_ask": "Ask about this order",
           # ---- sign-in
           "tab_login": "Log in", "tab_signup": "Create account", "tab_forgot": "Forgot password",
           "login": "Log in", "signup": "Create account", "send_link": "Send verification code",
           "password": "Password", "confirm": "Confirm password", "new_password": "New password",
           "reset_title": "Set a new password", "reset_button": "Save new password", "back_to_login": "Back to log in",
           "logout": "Log out", "signed_in_as": "Signed in as",
           "signup_note": "We keep your e-mail address and a scrambled form of your password (never the password itself) so you can log in.",
           "pw_rules": "Use at least {n} characters. Avoid common passwords.",
           "forgot_note": "Enter your account e-mail address. We will send a 6-digit verification code valid for {minutes} minutes.",
           "bad_login": "Wrong e-mail address or password.",
           "locked": "Too many failed attempts. Please wait {wait} seconds and try again.",
           "exists": "An account with this e-mail address already exists. Log in, or use Forgot password.",
           "signup_limit": "Too many accounts were created from this connection. Please try again later.",
           "reset_sent": "If this e-mail address has an account, a 6-digit verification code is on its way. Check your inbox.","verify_note": "Masukkan kod pengesahan 6 digit yang dihantar ke e-mel anda.",
            "verify_button": "Sahkan kod",
            "restart_reset": "Mula semula",
           "reset_limit": "Too many password reset requests today. Please try again tomorrow.",
           "link_invalid": "The verification code is invalid, has already been used, or has expired. Please request a new code.", "verify_note": "Enter the 6-digit verification code sent to your e-mail.",
            "verify_button": "Verify code","restart_reset": "Start over",
           "reset_done": "Password changed. Please log in with your new password.",
           "pw_short": "The password must have at least {n} characters.",
           "pw_long": "The password is too long (at most {m} characters).",
           "pw_common": "That password is too easy to guess. Choose another one.",
           "pw_email": "The password must not be the same as your e-mail address.",
           "pw_mismatch": "The two passwords are not the same.",
           "https_needed": "Log in is switched off because this connection is not secure (not HTTPS). Please contact the shop.",
           "idle": "You were logged out because of inactivity."},
    "ms": {"title": "Semak pesanan anda", "read": "Notis privasi", "choose": "Pilih satu butang di atas dahulu",
           "agree": "Setuju dan sembang AI", "without": "Teruskan tanpa AI", "end": "Tamatkan sembang",
           "ask_order": "Apakah nombor pesanan anda? Contohnya RG-1003.",
           "bad_order": "Nombor pesanan tidak dijumpai. Taip seperti yang tertulis, contohnya RG-1003.",
           "ask_email": "Apakah alamat e-mel pada pesanan itu?",
           "bad_email": "Itu bukan alamat e-mel. Sila taip semula.",
           "sent": "Jika butiran ini sepadan dengan pesanan, kod 6 digit sedang dihantar ke alamat e-mel tersebut. "
                   "Taip kod itu. Taip BARU untuk mula dengan butiran lain.",
           "bad_code": "Taip kod 6 digit, atau BARU untuk mula dengan butiran lain.",
           "verified": "Disahkan. Ini pesanan anda:", "ask_ai": "Anda boleh bertanya tentang pesanan ini.",
           "no_ai": "Sembang AI dimatikan, jadi ini pesanan anda daripada rekod kami:",
           "turn_on": "Hidupkan sembang AI", "withdraw": "Tarik balik persetujuan",
           "withdrawn": "Persetujuan ditarik balik. Sembang AI dimatikan.",
           "turned_on": "Sembang AI dihidupkan. Tanya tentang pesanan ini.", "download": "Muat turun data saya",
           "hint_order": "Nombor pesanan", "hint_email": "Alamat e-mel", "hint_code": "Kod 6 digit",
           "hint_ask": "Tanya tentang pesanan ini",
           # ---- sign-in
           "tab_login": "Log masuk", "tab_signup": "Cipta akaun", "tab_forgot": "Lupa kata laluan",
           "login": "Log masuk", "signup": "Cipta akaun", "send_link": "Hantar kod pengesahan",
           "password": "Kata laluan", "confirm": "Sahkan kata laluan", "new_password": "Kata laluan baharu",
           "reset_title": "Tetapkan kata laluan baharu", "reset_button": "Simpan kata laluan baharu",
           "back_to_login": "Kembali ke log masuk", "logout": "Log keluar", "signed_in_as": "Log masuk sebagai",
           "signup_note": "Kami menyimpan alamat e-mel anda dan bentuk kata laluan yang dikacau (bukan kata laluan itu sendiri) supaya anda boleh log masuk.",
           "pw_rules": "Guna sekurang-kurangnya {n} aksara. Elakkan kata laluan yang biasa.",
           "forgot_note": "Masukkan alamat e-mel akaun anda. Kami akan menghantar kod pengesahan 6 digit yang sah selama {minutes} minit.",
           "bad_login": "Alamat e-mel atau kata laluan salah.",
           "locked": "Terlalu banyak percubaan gagal. Sila tunggu {wait} saat dan cuba lagi.",
           "exists": "Akaun dengan alamat e-mel ini sudah wujud. Log masuk, atau guna Lupa kata laluan.",
           "signup_limit": "Terlalu banyak akaun dicipta daripada sambungan ini. Sila cuba lagi kemudian.",
           "reset_sent": "Jika alamat e-mel ini mempunyai akaun, kod pengesahan 6 digit sedang dihantar. Sila semak peti masuk anda.",
           "reset_limit": "Terlalu banyak permintaan tetapan semula kata laluan hari ini. Sila cuba lagi esok.",
           "link_invalid": "Pautan ini tidak sah, sudah digunakan, atau telah tamat tempoh. Sila minta pautan baharu.",
           "reset_done": "Kata laluan telah ditukar. Sila log masuk dengan kata laluan baharu.",
           "pw_short": "Kata laluan mesti sekurang-kurangnya {n} aksara.",
           "pw_long": "Kata laluan terlalu panjang (paling banyak {m} aksara).",
           "pw_common": "Kata laluan itu terlalu mudah diteka. Pilih yang lain.",
           "pw_email": "Kata laluan tidak boleh sama dengan alamat e-mel anda.",
           "pw_mismatch": "Kedua-dua kata laluan tidak sama.",
           "https_needed": "Log masuk dimatikan kerana sambungan ini tidak selamat (bukan HTTPS). Sila hubungi kedai.",
           "idle": "Anda telah dilog keluar kerana tidak aktif."},
}

st.set_page_config(page_title="Riverside Gadgets: check your order", page_icon=":speech_balloon:")
language = privacy.LANGUAGES[st.radio("Language / Bahasa", list(privacy.LANGUAGES), horizontal=True, key="language")]
T = WORDS[language]
st.title(T["title"])

@st.cache_resource(ttl=3600)
def housekeeping() -> None:
    privacy.purge()

# nothing is asked of the visitor until the database and the privacy settings are ready
if privacy.problems():
    st.error("This page is not set up yet. Run: python manage.py check-db")
    st.stop()
try:
    with db.connect() as conn:
        conn.execute("SELECT 1 FROM challenges, notices, acknowledgements, consents, access_log LIMIT 1")
    housekeeping()
except (psycopg.Error, RuntimeError) as error:
    st.error(f"Database error: {type(error).__name__}: {error}")
    st.stop()

state = st.session_state
SESSION_KEYS = ("step", "ref", "messages", "history", "order_id", "email", "challenge", "seen", "tick", "tick_later")


def end_chat() -> None:
    for name in SESSION_KEYS:
        state.pop(name, None)


def log_out(notice: str | None = None) -> None:
    """Wipes everything this browser tab knew (sign-in included), then the next run shows the log in page."""
    for name in list(state.keys()):
        if name != "language":                         # the language switch is a widget on this page
            state.pop(name, None)
    if notice:
        state.auth_notice = notice


# ---- back button: the page is built from the server's session, not from the browser's copy. Once the session is wiped,
# ---- a page that comes back from the browser's back/forward cache is reloaded, so it asks for the log in again.
st.html("""<script>
if (!window.__rgBackGuard) {
  window.__rgBackGuard = true;
  window.addEventListener('pageshow', function (e) { if (e.persisted) { window.location.reload(); } });
  window.addEventListener('unload', function () {});      // also keeps some browsers from caching the page at all
}
</script>""", unsafe_allow_javascript=True)

if "step" in state and time.time() - state.get("seen", 0) > privacy.IDLE_MINUTES * 60:
    log_out(T["idle"])


# ---------------------------------------------------------------- log in page
def client_ip() -> str:
    """The address the reverse proxy saw. The proxy must APPEND to X-Forwarded-For; the last entry is the one it wrote."""
    headers = st.context.headers
    forwarded = headers.get("X-Forwarded-For", "")
    return forwarded.split(",")[-1].strip() or headers.get("X-Real-Ip", "") or "unknown"


def secure_transport() -> bool:
    """Passwords are protected on the way to the server by HTTPS (TLS). Without it the page refuses to take one."""
    headers = st.context.headers
    if headers.get("X-Forwarded-Proto", "").lower() == "https":
        return True
    local = headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")
    return local and os.getenv("ALLOW_INSECURE_LOCAL") == "1"        # for developing on your own computer only


def show(error: auth.AuthError) -> None:
    text = T.get(error.code, T["bad_login"])
    st.error(text.format(n=auth.PASSWORD_MIN, m=auth.PASSWORD_MAX, minutes=auth.RESET_LINK_MINUTES,
                         wait=auth.LOGIN_WINDOW_SECONDS))

def login_page() -> None:
    if not secure_transport():
        st.error(T["https_needed"])
        st.stop()
    notice = state.pop("auth_notice", None)
    if notice:
        st.success(notice)
   
    tab_login, tab_signup, tab_forgot = st.tabs([T["tab_login"], T["tab_signup"], T["tab_forgot"]])

    with tab_login:
        with st.form("login", clear_on_submit=True):    # the password box is emptied after every try
            email = st.text_input(T["hint_email"], max_chars=254)
            password = st.text_input(T["password"], type="password", max_chars=auth.PASSWORD_MAX)
            go = st.form_submit_button(T["login"], type="primary")
        if go:
            try:
                state.user = auth.login(email, password, client_ip())
            except auth.AuthError as error:
                show(error)
            else:
                st.rerun()

    with tab_signup:
        with st.expander(T["read"]):
            st.markdown(privacy.notice(language))
        st.caption(T["signup_note"])
        st.caption(T["pw_rules"].format(n=auth.PASSWORD_MIN))
        with st.form("signup", clear_on_submit=True):
            email = st.text_input(T["hint_email"], max_chars=254)
            pw1 = st.text_input(T["password"], type="password", max_chars=auth.PASSWORD_MAX)
            pw2 = st.text_input(T["confirm"], type="password", max_chars=auth.PASSWORD_MAX)
            go = st.form_submit_button(T["signup"], type="primary")
        if go:
            if pw1 != pw2:
                st.error(T["pw_mismatch"])
            else:
                try:
                    state.user = auth.create_account(email, pw1, client_ip())
                except auth.AuthError as error:
                    show(error)
                else:
                    st.rerun()

    with tab_forgot:

        reset_stage = state.get("reset_stage")

        # -----------------------------------------
        # STAGE 1: REQUEST VERIFICATION CODE
        # -----------------------------------------
        if not reset_stage:

            st.caption(
                T["forgot_note"].format(
                    minutes=auth.RESET_EXPIRY_MINUTES
                )
            )

            with st.form("forgot", clear_on_submit=True):
                email = st.text_input(
                    T["hint_email"],
                    max_chars=254
                )
                go = st.form_submit_button(
                    T["send_link"],
                    type="primary"
                )

            if go:
                try:
                    result = auth.request_reset(email, client_ip())

                    # Keep the temporary token in server-side session state.
                    state.reset_token = result.get("token")
                    state.reset_stage = "verify"

                    st.success(T["reset_sent"])
                    st.rerun()

                except auth.AuthError as error:
                    show(error)

        # -----------------------------------------
        # STAGE 2: VERIFY SIX-DIGIT CODE
        # -----------------------------------------
        elif reset_stage == "verify":

            st.caption(T["verify_note"])

            with st.form("verify_reset_code", clear_on_submit=True):
                code = st.text_input(
                    T["hint_code"],
                    max_chars=6
                )

                verify_go = st.form_submit_button(
                    T["verify_button"],
                    type="primary"
                )

            if verify_go:
                try:
                    result = auth.verify_reset_code(
                        state.get("reset_token") or "",
                        code.strip()
                    )

                    state.reset_user_id = result["user_id"]
                    state.reset_stage = "new_password"

                    st.rerun()

                except auth.AuthError as error:
                    show(error)

            if st.button(T["restart_reset"]):
                state.pop("reset_stage", None)
                state.pop("reset_token", None)
                state.pop("reset_user_id", None)
                st.rerun()

        # -----------------------------------------
        # STAGE 3: SET NEW PASSWORD
        # -----------------------------------------
        elif reset_stage == "new_password":

            st.subheader(T["reset_title"])

            st.caption(
                T["pw_rules"].format(n=auth.PASSWORD_MIN)
            )

            with st.form("new_reset_password", clear_on_submit=True):

                new1 = st.text_input(
                    T["new_password"],
                    type="password",
                    max_chars=auth.PASSWORD_MAX
                )

                new2 = st.text_input(
                    T["confirm"],
                    type="password",
                    max_chars=auth.PASSWORD_MAX
                )

                reset_go = st.form_submit_button(
                    T["reset_button"],
                    type="primary"
                )

            if reset_go:

                if new1 != new2:
                    st.error(T["pw_mismatch"])

                else:
                    try:
                        auth.reset_password(
                            state.reset_token,
                            state.reset_user_id,
                            new1
                        )

                        # Clear temporary reset information.
                        state.pop("reset_stage", None)
                        state.pop("reset_token", None)
                        state.pop("reset_user_id", None)

                        state.auth_notice = T["reset_done"]

                        st.rerun()

                    except auth.AuthError as error:
                        show(error)

    st.stop()


if "user" not in state:
    login_page()                                       # does not return: st.stop() inside

# ---------------------------------------------------------------- role-based routing
user_role = state.user.get("role")

if user_role == "emp":
    staff_dashboard.show_staff_dashboard(
        user_email=state.user["email"],
        logout_callback=log_out
    )
    st.stop()

elif user_role != "customer":
    log_out()
    st.rerun()

# ---------------------------------------------------------------- customer chatbot
if "step" not in state:
    state.step, state.ref, state.messages, state.history = "notice", secrets.token_urlsafe(24), [], []
state.seen = time.time()


def say(text: str, who: str = "assistant") -> None:
    state.messages.append((who, text))


def mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def choose(ai: bool) -> None:
    if ai and not state.get("tick"):
        return
    privacy.record_choice(state.ref, language, ai)
    state.step = "order"
    say(WORDS[language]["ask_order"])


def current_order() -> dict | None:
    return verify.find_order(state.order_id, state.email)


def request_human_support() -> None:
    """Create or retrieve a support ticket using verified session details."""

    if state.get("step") != "ready":
        st.warning("Please verify your order before requesting human support.")
        return

    order = current_order()
    if not order:
        st.error("Your order could not be verified. Please verify it again.")
        return

    try:
        result = tickets.create_or_get_ticket(
            session_ref=state.ref,
            customer_email=state.email,
            order_id=state.order_id,
            summary="Customer explicitly requested human support.",
            category="other",
            urgency="medium",
        )

        if result["created"]:
            say(f"Your human support request has been submitted. Ticket reference: {result['ticket_ref']}")
        else:
            say(f"You already have an active support request. Ticket reference: {result['ticket_ref']}")

    except Exception as error:
        st.error(f"Unable to submit your support request ({type(error).__name__}). Please try again.")


def received() -> None:
    """One message from the customer. Before verification, plain code reads it: nothing goes to the AI.
    The transcript never keeps the raw text, only the part that was used, masked or redacted."""
    text = (state.typed or "").strip()
    state.seen = time.time()
    if state.step in ("email", "code") and text.upper() in ("NEW", "BARU"):
        state.step = "order"
        say(text.upper(), "user")
        say(T["ask_order"])
    elif state.step == "order":
        found = re.search(r"\b[A-Za-z]{2}-\d{3,10}\b", text)
        say(found.group().upper() if found else "...", "user")
        if not found:
            say(T["bad_order"])
            return
        state.order_id, state.step = found.group().upper(), "email"
        say(T["ask_email"])
    elif state.step == "email":
        found = re.search(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}", text)
        email = found.group().lower().rstrip(".") if found else ""
        say(mask(email) if email else "...", "user")
        if not email:
            say(T["bad_email"])
            return
        try:
            state.challenge = verify.request_code(state.order_id, email)
            state.email, state.step = email, "code"
            say(T["sent"])
        except verify.VerifyError as error:
            say(str(error))
    elif state.step == "code":
        found = re.search(r"(?<!\d)\d{6}(?!\d)", text)
        say("••••••" if found else "...", "user")
        if not found:
            say(T["bad_code"])
            return
        try:
            state.order_id = verify.confirm(state.challenge, found.group(), state.email)
        except verify.VerifyError as error:
            say(f"{error} {T['bad_code']}")
            return
        privacy.link(state.ref, state.email, state.order_id)
        state.step = "ready"
        say(f"{T['verified']}\n{tools.describe_order(current_order())}")
        if privacy.has_consent(state.ref):
            say(T["ask_ai"])
    elif state.step == "ready":
        order = current_order()
        if not order:
            end_chat()
        elif not privacy.has_consent(state.ref):          # straight from the records: no AI, nothing sent abroad
            say(privacy.redact(text), "user")
            say(f"{T['no_ai']}\n{tools.describe_order(order)}")
        else:
            try:
                with st.spinner("..."):
                    sent, reply = chat.ask(order, state.email, state.ref, text, state.history)
                say(sent, "user")
                say(reply)
                state.history += [{"role": "customer", "content": sent}, {"role": "agent", "content": reply}]
            except chat.ChatError as error:
                say(str(error))


def turn_on() -> None:
    if state.get("tick_later"):
        privacy.give_consent(state.ref, state.email, state.order_id, language)
        say(WORDS[language]["turned_on"])


def take_back() -> None:
    privacy.withdraw(state.ref, state.email, state.order_id)
    state.history = []
    state.pop("tick", None)
    state.pop("tick_later", None)
    say(WORDS[language]["withdrawn"])


who_col, out_col = st.columns([3, 1])
who_col.caption(f"{T['signed_in_as']} {state.user['email']}")
out_col.button(T["logout"], on_click=log_out, width="stretch")
if state.step != "notice":
    st.button(T["end"], on_click=end_chat)

window = st.container(height=460)
with window:
    with st.chat_message("assistant"):                 # the first message of every chat is the notice
        if state.step == "notice":
            st.markdown(privacy.notice(language))
        else:
            with st.expander(T["read"]):
                st.markdown(privacy.notice(language))
    for who, text in state.messages:
        with st.chat_message(who):
            st.text(text)                              # st.text: shown as it is, never as a page

if state.step == "notice":
    st.checkbox(privacy.consent_wording(language), key="tick")             # never ticked in advance
    agree, without = st.columns(2)
    agree.button(T["agree"], type="primary", on_click=choose, args=(True,), disabled=not state.get("tick"), width="stretch")
    without.button(T["without"], on_click=choose, args=(False,), width="stretch")
    st.chat_input(T["choose"], disabled=True)          # nothing can be typed before the notice and a choice
    st.stop()

if state.step == "ready":
    order = current_order()
    if not order:
        end_chat()
        st.rerun()
    
    st.button(
        "Request Human Support",
        key="request_human_support",
        on_click=request_human_support,
        type="primary",
        width="stretch",
    )
       
    if privacy.has_consent(state.ref):
        st.button(T["withdraw"], on_click=take_back)
    else:
        st.checkbox(privacy.consent_wording(language), key="tick_later")
        st.button(T["turn_on"], on_click=turn_on, disabled=not state.get("tick_later"))
    st.download_button(T["download"], json.dumps(privacy.export(state.email, order), indent=2, ensure_ascii=False),
                       "my_data.json", "application/json", on_click=privacy.log,
                       args=(state.email, state.order_id, "data_downloaded"))

st.chat_input(T[{"order": "hint_order", "email": "hint_email", "code": "hint_code", "ready": "hint_ask"}[state.step]],
              key="typed", on_submit=received, max_chars=chat.MAX_QUESTION)
