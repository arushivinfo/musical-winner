import json
import os
from datetime import date, datetime

import pandas as pd
import plotly.express as px
import streamlit as st
from google import genai
from google.genai import types

st.set_page_config(
    page_title="Spend Reality Check",
    page_icon="💸",
    layout="wide",
    initial_sidebar_state="expanded",
)

CATEGORIES = [
    "Food & Dining",
    "Groceries",
    "Transport",
    "Shopping",
    "Bills & Utilities",
    "Health",
    "Entertainment",
    "Education",
    "Travel",
    "Personal Care",
    "Rent & Housing",
    "Other",
]

CURRENCY_SYMBOL = "₹"

# Add a NEW Gemini API key here after revoking the key shared in chat.
# Do not commit this file with a real key to GitHub or share it publicly.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AQ.Ab8RN6LbUKHLF1GbMAgDDjXZrCatMBeGS-w1FxY_QtBXp1W9nw")


def get_client(api_key: str):
    return genai.Client(api_key=api_key)


def money(value: float) -> str:
    return f"₹{value:,.2f}"


def ensure_state():
    if "expenses" not in st.session_state:
        st.session_state.expenses = []
    if "gemini_insights" not in st.session_state:
        st.session_state.gemini_insights = None
    if "receipt_draft" not in st.session_state:
        st.session_state.receipt_draft = None


def expenses_frame():
    if not st.session_state.expenses:
        return pd.DataFrame(
            columns=["date", "description", "category", "amount", "payment_method"]
        )
    frame = pd.DataFrame(st.session_state.expenses)
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce").fillna(0)
    return frame


def ask_gemini_for_receipt(client, uploaded_file):
    prompt = """
You are an expense receipt parser. Read this receipt image and extract the purchase.
Return ONLY valid JSON, with this exact structure:
{
  "description": "short merchant or purchase description",
  "date": "YYYY-MM-DD",
  "amount": 0.00,
  "category": "one of: Food & Dining, Groceries, Transport, Shopping, Bills & Utilities, Health, Entertainment, Education, Travel, Personal Care, Rent & Housing, Other",
  "payment_method": "Cash, UPI, Card, or Unknown",
  "items": ["optional item names"]
}
Use the final amount actually paid, not subtotal, tax, or change. If the date is unclear, use today's date.
If the amount cannot be confidently identified, set it to 0.
Do not guess a merchant or payment method.
"""
    image_part = types.Part.from_bytes(
        data=uploaded_file.getvalue(),
        mime_type=uploaded_file.type or "image/jpeg",
    )
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[prompt, image_part],
        config=types.GenerateContentConfig(temperature=0.1),
    )
    text = response.text.strip()
    text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(text)


def generate_spending_insights(client, frame, monthly_budget):
    records = frame.copy()
    records["date"] = records["date"].astype(str)
    summary = {
        "total_spent": round(float(records["amount"].sum()), 2),
        "transaction_count": int(len(records)),
        "category_totals": records.groupby("category")["amount"].sum().round(2).to_dict(),
        "daily_totals": records.groupby("date")["amount"].sum().round(2).to_dict(),
        "largest_expenses": records.sort_values("amount", ascending=False)
        .head(8)[["date", "description", "category", "amount"]]
        .to_dict(orient="records"),
        "monthly_budget": monthly_budget,
    }
    prompt = f"""
You are a practical, non-judgmental personal spending coach.
Analyze this user's expense summary. Currency is INR (Indian rupees).
Do not invent transactions or assume income. Be specific and concise.

Expense data:
{json.dumps(summary, ensure_ascii=False, default=str)}

Return a helpful response with these sections:
1. **Reality check**: what stands out in their spending.
2. **Top spending drivers**: explain the largest categories.
3. **Small changes**: give 3 realistic actions based only on the data.
4. **Budget check**: compare spending to the provided monthly budget if one exists.
5. **One thing to watch**: a pattern or missing piece worth tracking.

If there is too little data, say so and avoid strong conclusions.
Use Indian context where relevant, but do not stereotype.
"""
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.35),
    )
    return response.text


ensure_state()

# Styling
st.markdown(
    """
    <style>
    .block-container {padding-top: 1.7rem; padding-bottom: 2.5rem;}
    [data-testid="stMetric"] {
        background: rgba(128, 128, 128, 0.08);
        border: 1px solid rgba(128, 128, 128, 0.15);
        padding: 15px 18px;
        border-radius: 14px;
    }
    .hero {
        padding: 1.25rem 1.4rem;
        border-radius: 18px;
        background: linear-gradient(115deg, rgba(111, 88, 220, .16), rgba(39, 174, 146, .10));
        border: 1px solid rgba(128,128,128,.18);
        margin-bottom: 1rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.title("💸 Spend Reality Check")
    st.caption("Understand your spending. Make better money decisions.")
    st.divider()
    st.caption("Gemini AI is configured in app.py. Keep your API key private.")
    monthly_budget = st.number_input(
        "Monthly spending budget (₹)",
        min_value=0,
        value=20000,
        step=1000,
        help="Optional target used by the AI budget check.",
    )
    st.divider()
    st.caption("Privacy: expenses stay in this browser session only. Refreshing or closing the app may clear them. Nothing is written to a CSV or database.")

st.markdown(
    """
    <div class="hero">
      <h1 style="margin:0;">Where is your money actually going?</h1>
      <p style="margin:.45rem 0 0 0; opacity:.8;">
        Add expenses, scan receipts and let Gemini spot patterns you might be missing.
      </p>
    </div>
    """,
    unsafe_allow_html=True,
)

api_key = GEMINI_API_KEY
if not api_key:
    st.info("Set GEMINI_API_KEY to enable receipt scanning and AI spending insights. Manual expense entry still works.")
    client = None
else:
    client = get_client(api_key)

tab_dashboard, tab_add, tab_receipt, tab_insights = st.tabs(
    ["📊 Dashboard", "➕ Add expense", "🧾 Scan receipt", "✨ AI insights"]
)

with tab_add:
    st.subheader("Add an expense")
    with st.form("add_expense_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            expense_date = st.date_input("Date", value=date.today())
            description = st.text_input("What did you spend on?", placeholder="e.g. Lunch at office")
            category = st.selectbox("Category", CATEGORIES)
        with c2:
            amount = st.number_input("Amount (₹)", min_value=0.0, step=10.0, format="%.2f")
            payment_method = st.selectbox("Payment method", ["UPI", "Cash", "Card", "Net banking", "Other"])
        submitted = st.form_submit_button("Add expense", type="primary", use_container_width=True)
        if submitted:
            if amount <= 0:
                st.error("Enter an amount greater than zero.")
            elif not description.strip():
                st.error("Add a short description.")
            else:
                st.session_state.expenses.append(
                    {
                        "date": expense_date.isoformat(),
                        "description": description.strip(),
                        "category": category,
                        "amount": float(amount),
                        "payment_method": payment_method,
                    }
                )
                st.session_state.gemini_insights = None
                st.success("Expense added.")
                st.rerun()

with tab_receipt:
    st.subheader("Scan a receipt with Gemini")
    st.write("Upload a clear photo of a bill or receipt. Gemini will extract the expense details for you to review.")
    uploaded_receipt = st.file_uploader(
        "Upload receipt image",
        type=["png", "jpg", "jpeg", "webp"],
        key="receipt_uploader",
    )
    if uploaded_receipt:
        st.image(uploaded_receipt, caption="Uploaded receipt", width=360)
        if st.button("✨ Extract expense details", type="primary", disabled=client is None):
            try:
                with st.spinner("Gemini is reading the receipt..."):
                    parsed = ask_gemini_for_receipt(client, uploaded_receipt)
                parsed["date"] = datetime.strptime(parsed.get("date", date.today().isoformat()), "%Y-%m-%d").date()
                if parsed.get("category") not in CATEGORIES:
                    parsed["category"] = "Other"
                st.session_state.receipt_draft = parsed
                st.success("Receipt details extracted. Review them below before adding.")
            except Exception as exc:
                st.error(f"Could not read this receipt: {exc}")

    draft = st.session_state.receipt_draft
    if draft:
        st.divider()
        st.markdown("**Review extracted details**")
        with st.form("receipt_review_form"):
            r1, r2 = st.columns(2)
            with r1:
                draft_description = st.text_input("Description", value=str(draft.get("description", "")))
                draft_date = st.date_input("Date", value=draft.get("date", date.today()))
                draft_category = st.selectbox(
                    "Category",
                    CATEGORIES,
                    index=CATEGORIES.index(draft.get("category", "Other")),
                )
            with r2:
                draft_amount = st.number_input(
                    "Amount (₹)",
                    min_value=0.0,
                    value=float(draft.get("amount", 0) or 0),
                    step=10.0,
                )
                payment_options = ["UPI", "Cash", "Card", "Net banking", "Other", "Unknown"]
                extracted_payment = draft.get("payment_method", "Unknown")
                payment_index = payment_options.index(extracted_payment) if extracted_payment in payment_options else 5
                draft_payment = st.selectbox("Payment method", payment_options, index=payment_index)
            save_receipt = st.form_submit_button("Add this expense", type="primary", use_container_width=True)
            if save_receipt:
                if draft_amount <= 0 or not draft_description.strip():
                    st.error("Please check the description and amount.")
                else:
                    st.session_state.expenses.append(
                        {
                            "date": draft_date.isoformat(),
                            "description": draft_description.strip(),
                            "category": draft_category,
                            "amount": float(draft_amount),
                            "payment_method": draft_payment,
                        }
                    )
                    st.session_state.receipt_draft = None
                    st.session_state.gemini_insights = None
                    st.success("Receipt expense added.")
                    st.rerun()

with tab_dashboard:
    frame = expenses_frame()
    if frame.empty:
        st.info("No expenses yet. Add one manually or scan a receipt to see your spending dashboard.")
    else:
        today = date.today()
        current_month = frame[frame["date"].apply(lambda d: d.year == today.year and d.month == today.month)]
        total_all = float(frame["amount"].sum())
        total_month = float(current_month["amount"].sum())
        avg_day = total_month / max(today.day, 1)
        largest = float(frame["amount"].max())

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Spent this month", money(total_month))
        m2.metric("All recorded spending", money(total_all))
        m3.metric("Daily average this month", money(avg_day))
        m4.metric("Largest single expense", money(largest))

        if monthly_budget > 0:
            remaining = monthly_budget - total_month
            st.progress(min(total_month / monthly_budget, 1.0), text=f"{money(total_month)} of {money(monthly_budget)} monthly budget")
            if remaining >= 0:
                st.caption(f"{money(remaining)} left in your budget.")
            else:
                st.warning(f"You are {money(abs(remaining))} over your monthly budget.")

        left, right = st.columns(2)
        with left:
            st.markdown("#### Spending by category")
            category_totals = frame.groupby("category", as_index=False)["amount"].sum().sort_values("amount", ascending=False)
            fig = px.pie(category_totals, names="category", values="amount", hole=0.58)
            fig.update_layout(margin=dict(t=10, b=10, l=5, r=5), legend_title_text="")
            st.plotly_chart(fig, use_container_width=True)
        with right:
            st.markdown("#### Spending over time")
            daily = frame.groupby("date", as_index=False)["amount"].sum().sort_values("date")
            daily["date"] = pd.to_datetime(daily["date"])
            fig = px.line(daily, x="date", y="amount", markers=True)
            fig.update_layout(
                xaxis_title="Date",
                yaxis_title="Amount (₹)",
                margin=dict(t=10, b=10, l=5, r=5),
            )
            st.plotly_chart(fig, use_container_width=True)

        st.markdown("#### Recent expenses")
        display = frame.sort_values("date", ascending=False).copy()
        display["date"] = display["date"].astype(str)
        display["amount"] = display["amount"].map(money)
        st.dataframe(display, use_container_width=True, hide_index=True)

        with st.expander("Manage expenses"):
            options = {
                f'{row["date"]} · {row["description"]} · {money(row["amount"])}': idx
                for idx, row in enumerate(st.session_state.expenses)
            }
            selected_label = st.selectbox("Choose an expense to remove", list(options.keys()))
            if st.button("Delete selected expense"):
                del st.session_state.expenses[options[selected_label]]
                st.session_state.gemini_insights = None
                st.rerun()

with tab_insights:
    st.subheader("Your spending, explained by Gemini")
    frame = expenses_frame()
    if frame.empty:
        st.info("Add a few expenses first. Gemini needs actual spending data to find useful patterns.")
    elif client is None:
        st.warning("Add your Gemini API key in the sidebar to generate AI insights.")
    else:
        st.write("Gemini analyzes your recorded expenses and gives practical, data-grounded suggestions.")
        if st.button("Generate my spending reality check", type="primary"):
            try:
                with st.spinner("Gemini is analyzing your spending..."):
                    st.session_state.gemini_insights = generate_spending_insights(
                        client, frame, monthly_budget
                    )
            except Exception as exc:
                st.error(f"Gemini could not generate insights: {exc}")
        if st.session_state.gemini_insights:
            st.markdown(st.session_state.gemini_insights)

st.divider()
st.caption("Spend Reality Check · MVP · Your data is held in Streamlit session state and is not persisted to a file or database.")
