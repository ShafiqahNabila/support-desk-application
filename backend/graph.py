"""
This is where we are going to build our langgraph state for the customer support agent workflow. 

Overview of the process we will build: 

START -> triage -> lookup -> policy -> draft -> risk check ---> send -> END 
START -> triage -> lookup -> policy -> draft -> risk check ---> human review -> send -> END 
START -> triage -> lookup -> policy -> draft -> risk check ---> human review -> escalate -> END
"""

import os
import uuid
import operator
import streamlit as st
from backend import db
from psycopg_pool import ConnectionPool
from langgraph.checkpoint.postgres import PostgresSaver
from dotenv import load_dotenv
from typing import Annotated, Literal, TypedDict
from langgraph.types import Command, interrupt
from langchain.chat_models import init_chat_model
from langgraph.graph import END,START,StateGraph
from pydantic import BaseModel, Field
from langchain_core.callbacks import get_usage_metadata_callback

from backend import tools
from backend import gmail_tool
from backend import validation

load_dotenv()

@st.cache_resource
def get_checkpointer():
    pool = ConnectionPool(
        db.conninfo(),
        min_size=1,
        max_size=5,
        kwargs={"autocommit": True},
        open=True,
    )

    checkpointer = PostgresSaver(pool)
    checkpointer.setup()

    return pool, checkpointer

REFUND_LIMIT_RM = 100 

NODE_TITLES = {
    "triage": "Triage the ticket", "lookup": "Look up the order", "policy": "Find the policy",
    "draft": "Draft a reply", "risk_check": "Check the risks", "delivery_decision": "Decide delivery method",
    "human_review": "Human review", "send":"Send the reply", "escalate": "Escalte to team lead",
}

def get_llm(): 
    return init_chat_model(
        model=os.environ["LLM_MODEL"],
        model_provider=os.environ["LLM_PROVIDER"],
    )

class SupportState(TypedDict, total=False):
    ticket: str
    customer_email: str
    category: str
    urgency: str
    sentiment: str
    summary: str
    refund_requested: bool
    order_id: str
    order: dict
    policy: str
    draft: str
    risk_reasons: list[str]
    needs_human: bool
    decision: str
    final_reply: str
    delivery: str
    log: Annotated[list[str], operator.add]
    # Usage tracking fields
    usage: dict  # Stores token counts and cost calculation
    # Validation fields
    validation_warnings: list[str]  # Input validation warnings
    output_issues: list[str]  # Draft validation issues

class Triage(BaseModel):
    category: Literal["shipping", "refund", "product_issue", "account","legal","other"]
    urgency: Literal["low","medium","high"]
    sentiment: Literal["positive", "neutral", "negative", "angry"]
    order_id: str | None = Field(default=None, description="The order number such as RG-1003 if the customer wrote one, otherwise null")
    refund_requested: bool = Field(description="True only if the customer asks for money back")
    summary: str = Field(description="One short sentence: What the customer wants")

class DeliveryChoice(BaseModel):
    delivery_method: Literal["email", "chatbox"] = Field(
        description="'email' for responses that require customer action or contain important information; 'chatbox' for simple acknowledgments and unimportant inquiries"
    )
    is_acknowledgment: bool = Field(
        description="True if this is a simple acknowledgment that can be auto-sent (e.g., 'got it', 'thanks for letting us know', 'we received your request')"
    )
    reasoning: str = Field(description="Brief explanation of why this delivery method was chosen")

def triage(state:SupportState):
    # Validate input first
    validation_result = validation.check_input(state['ticket'])

    # If input is blocked, return error immediately
    if validation_result.get("blocked"):
        return {
            "category": "other",
            "urgency": "medium",
            "sentiment": "neutral",
            "order_id": None,
            "refund_requested": False,
            "summary": "(ticket rejected: invalid input)",
            "validation_warnings": validation_result.get("warnings", []),
            "log": [f"❌ Input rejected: {validation_result['blocked']}"]
        }

    # Store warnings if any
    warnings = validation_result.get("warnings", [])

    try:
        result = get_llm().with_structured_output(Triage).invoke(
            "You will triage customer-support ticket for an oline electronics shop. Classify this ticker.\n\n"
            f"Ticket: \n{state['ticket']}")
        info= result.model_dump()
    except Exception as err:
        info={"category":"other", "urgency":"medium","sentiment":"neutral", "order_id":None,
              "refund_requested":False, "summary":"(triage failed, a person must read this ticket)"}
        return {**info, "validation_warnings": warnings, "log":[f"Triage failed ({type(err).__name__}); sent to a person."]}

    log_messages = [f"Category {info['category']},urgency {info['urgency']}, sentiment {info['sentiment']}."]
    if warnings:
        log_messages.extend(warnings)

    return {**info, "validation_warnings": warnings, "log": log_messages}
def lookup(state: SupportState): 
    order = tools.find_order(state.get("order_id"), state.get("customer_email"))
    return {"order":order, "log": [tools.describe_order(order)]}

def policy(state: SupportState): 
    text = tools.search_policy(state["category"], state["ticket"])
    return {"policy": text, "log": ["Policy found. " if text else "No policy text matches this ticket."]}

def draft(state: SupportState):
    reply = get_llm().invoke(
        "You are a polite support agent for Riverside Gadgets, an online gadgets shop in Malaysia (prices always in RM).\n"
        "Write a reply e-mail of 80-120 words. Rules: \n"
        "-use ONLY the order facts and the policy below. Never invent facts, dates, tracking number or promises.\n"
        "-You may approve a refund ONLY IF the policy allows it for the amount and the order is still inside the return window.\n"
        "-Do not ask for anything that the ticket or the order facts already contain. Ask only for the missing info needed.\n"
        "-If the ticket mentions a lawyer, legal action or a chargeback, DO NOT argue and DO NOT promise anything: Say a team will contact them for assistance.\n"
        f"- Start the e-mail with exactly: {tools.greeting(state.get('order'))}\n"
        "- Sign off 'Riverside Gadgets Support'.\n\n"
        f"Ticket:\n{state['ticket']}\n\n What the customer wants: {state['summary']}\n\n"
        f"Order facts:\n{tools.describe_order(state.get('order'))}\n\nPolicy:\n{state['policy'] or '(none)'}")

    draft_text = reply.content.strip()

    # Validate draft output
    output_issues = validation.check_output(draft_text, state.get('order'))

    # Check for unauthorized refund promises
    refund_issues = validation.validate_refund_promise(draft_text, state.get('order'), REFUND_LIMIT_RM)
    output_issues.extend(refund_issues)

    log_msg = ["Reply drafted."]
    if output_issues:
        log_msg.append(f"⚠️ Validation warnings: {len(output_issues)} issues detected")

    return {"draft": draft_text, "output_issues": output_issues, "log": log_msg}

def delivery_decision(state: SupportState):
    try:
        result = get_llm().with_structured_output(DeliveryChoice).invoke(
            "You will decide how to deliver a customer support response.\n\n"
            "Use 'email' if:\n"
            "- The response requires customer action (e.g., provide more info, confirm details, click a link)\n"
            "- The response contains important information (e.g., refund approval, tracking numbers, policy explanations)\n"
            "- The issue involves refunds, legal matters, or account issues\n\n"
            "Use 'chatbox' if:\n"
            "- The response is a simple acknowledgment (e.g., 'got it', 'thanks', 'we received your request')\n"
            "- The inquiry is unimportant or routine\n\n"
            "Mark is_acknowledgment as True ONLY for simple acknowledgments that can be auto-sent without human review.\n\n"
            f"Customer inquiry: {state['ticket']}\n\n"
            f"Summary: {state['summary']}\n\n"
            f"Draft reply: {state['draft']}\n\n"
            f"Category: {state['category']}, Urgency: {state['urgency']}, Sentiment: {state['sentiment']}")

        delivery_info = result.model_dump()
        return {
            "delivery": delivery_info["delivery_method"],
            "log": [f"Delivery method: {delivery_info['delivery_method']}. {delivery_info['reasoning']}"]
        }
    except Exception as err:
        return {"delivery": "email", "log": [f"Delivery decision failed ({type(err).__name__}); defaulting to email."]}


def risk_check(state: SupportState):
    reasons=[]
    text = state['ticket'].lower()
    order = state.get('order')

    # Check if this is a simple acknowledgment that can be auto-sent
    # Get the delivery decision from the previous step
    try:
        result = get_llm().with_structured_output(DeliveryChoice).invoke(
            "You will decide how to deliver a customer support response.\n\n"
            "Use 'email' if:\n"
            "- The response requires customer action (e.g., provide more info, confirm details, click a link)\n"
            "- The response contains important information (e.g., refund approval, tracking numbers, policy explanations)\n"
            "- The issue involves refunds, legal matters, or account issues\n\n"
            "Use 'chatbox' if:\n"
            "- The response is a simple acknowledgment (e.g., 'got it', 'thanks', 'we received your request')\n"
            "- The inquiry is unimportant or routine (e.g., asking about delivery status when status shows delivered)\n\n"
            "Mark is_acknowledgment as True ONLY if the draft is a simple acknowledgment WITHOUT any decision outcome "
            "(e.g., NOT 'your refund is approved', but YES 'thank you for letting us know' or 'we have received your message').\n\n"
            f"Customer inquiry: {state['ticket']}\n\n"
            f"Summary: {state['summary']}\n\n"
            f"Draft reply: {state['draft']}\n\n"
            f"Category: {state['category']}, Urgency: {state['urgency']}, Sentiment: {state['sentiment']}")

        is_acknowledgment = result.is_acknowledgment
    except Exception:
        is_acknowledgment = False

    # If it's a simple acknowledgment, bypass human review regardless of other factors
    if is_acknowledgment:
        return {
            "risk_reasons": [],
            "needs_human": False,
            "log": ["Simple acknowledgment detected: auto-sending without human review."]
        }

    # Otherwise, perform normal risk checks
    if any(word in text for word in tools.LEGAL_WORDS):
        reasons.append("Legal or chargeback threat")
    if state['sentiment'] =="angry":
        reasons.append("Angry customer")
    if state['urgency']=="high":
        reasons.append("High urgency")
    if state['refund_requested'] and order is None:
        reasons.append("Refund requested but no matching order")
    if state['refund_requested'] and order and order['amount_rm'] > REFUND_LIMIT_RM:
        reasons.append(f"Refund of RM {order['amount_rm']:.2f} is above the RM {REFUND_LIMIT_RM} agent limit")
    if not state['policy']:
        reasons.append("Non policy text found for this question")
    return {"risk_reasons": reasons, "needs_human": bool(reasons),
            "log": [("Human review needed: " + "; ".join(reasons)) if reasons else "No risk found: the reply can go out automatically."]}

def human_review(state: SupportState): 
    answer = interrupt({"ticket": state['ticket'], "draft":state['draft'], "reasons": state['risk_reasons']})
    if answer['action']=="reject": 
        return {"decision":"rejected", "log": [f"Person incharge rejected the draft. Note: {answer.get('note') or '-'}"]}
    text = (answer.get("text") or state['draft']).strip()
    edited = text != state['draft'].strip()
    return {"decision": "edited" if edited else "approved", "final_reply":text,
            "log": ["Person edited the reply." if edited else "Person approved the reply."]}

def send(state: SupportState):
    reply = state.get("final_reply") or state['draft']
    delivery_method = state.get("delivery", "email")

    if delivery_method == "chatbox":
        # For chatbox delivery, don't send email - just return the reply
        return {
            "final_reply": reply,
            "decision": state.get('decision') or "auto",
            "delivery": "chatbox",
            "log": ["Reply sent via chatbox (no email sent)."]
        }

    # For email delivery, send via Gmail
    order = state.get("order")
    subject = "Your support request" + (f" - order {order['order_id']}" if order else "")
    delivery = gmail_tool.send_email(state['customer_email'], subject, reply)
    return {"final_reply": reply, "decision": state.get('decision') or "auto", "delivery": delivery, "log": [delivery]}

def escalate(state: SupportState):
    return {"final_reply": "", "log": ["Case escalated to a team lead. No reply was sent."]}

def calculate_cost(input_tokens: int, output_tokens: int) -> dict:
    """Calculate cost based on token usage. Prices are for Claude Sonnet 4.6"""
    # Pricing per 1M tokens (USD)
    input_price = 0.000003  # $3 per 1M input tokens
    output_price = 0.000015  # $15 per 1M output tokens

    cost_usd = (input_tokens * input_price) + (output_tokens * output_price)

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_usd": round(cost_usd, 6),
        "cost_rm": round(cost_usd * 4.7, 4)  # Approximate USD to RM conversion
    }

def after_risk_check(state: SupportState): 
    return "human_review" if state['needs_human'] else "send"

def after_review(state: SupportState):
    return "escalate" if state['decision']=="rejected" else "send"

def build_graph():
    builder = StateGraph(SupportState)
    for name, function in [("triage", triage), ("lookup", lookup), ("policy", policy), ("draft",draft),
                           ("delivery_decision", delivery_decision), ("risk_check", risk_check),
                           ("human_review", human_review), ("send", send), ("escalate",escalate)]:
        builder.add_node(name, function)
    builder.add_edge(START, "triage")
    builder.add_edge("triage", "lookup")
    builder.add_edge("lookup","policy")
    builder.add_edge("policy","draft")
    builder.add_edge("draft", "delivery_decision")
    builder.add_edge("delivery_decision", "risk_check")
    builder.add_conditional_edges("risk_check", after_risk_check, ["human_review", "send"])
    builder.add_conditional_edges("human_review", after_review, ["send", "escalate"])
    builder.add_edge("send", END)
    builder.add_edge("escalate", END)
    _, checkpointer = get_checkpointer()
    return builder.compile(checkpointer=checkpointer)

def new_thread_id(): 
    return uuid.uuid4().hex

def _config(thread_id:str):
    return {"configurable": {"thread_id": thread_id}}

def start_case(graph, thread_id:str,ticket:str,email:str):
    """Start a support case with token usage tracking"""
    with get_usage_metadata_callback() as usage_tracker:
        yield from graph.stream({"ticket":ticket, "customer_email": email, "log": []}, _config(thread_id), stream_mode="updates")

    # After streaming completes, extract usage data
    total_input = 0
    total_output = 0
    for model, metadata in usage_tracker.usage_metadata.items():
        total_input += metadata.get("input_tokens", 0)
        total_output += metadata.get("output_tokens", 0)

    # Calculate cost and store in the state
    if total_input > 0 or total_output > 0:
        usage_data = calculate_cost(total_input, total_output)
        # Store usage in the graph state
        state = graph.get_state(_config(thread_id))
        if state and state.values:
            graph.update_state(_config(thread_id), {"usage": usage_data})

def resume_case(graph, thread_id:str, answer: dict):
    """Resume a support case after human review with usage tracking"""
    with get_usage_metadata_callback() as usage_tracker:
        yield from graph.stream(Command(resume=answer), _config(thread_id), stream_mode="updates")

    # After streaming completes, extract and add to existing usage data
    total_input = 0
    total_output = 0
    for model, metadata in usage_tracker.usage_metadata.items():
        total_input += metadata.get("input_tokens", 0)
        total_output += metadata.get("output_tokens", 0)

    # Add to existing usage data
    if total_input > 0 or total_output > 0:
        state = graph.get_state(_config(thread_id))
        if state and state.values:
            existing_usage = state.values.get("usage", {})
            existing_input = existing_usage.get("input_tokens", 0)
            existing_output = existing_usage.get("output_tokens", 0)

            # Calculate cumulative cost
            updated_usage = calculate_cost(existing_input + total_input, existing_output + total_output)
            graph.update_state(_config(thread_id), {"usage": updated_usage})

def case_state(graph, thread_id:str): 
    return graph.get_state(_config(thread_id)).values 

def pending_review(graph, thread_id:str): 
    for task in graph.get_state(_config(thread_id)).tasks: 
        if task.interrupts: 
            return task.interrupts[0].value
    return None




















