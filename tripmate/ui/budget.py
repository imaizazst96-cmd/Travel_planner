"""Budget dashboard: evidence-backed estimates versus planning commitments."""
import streamlit as st
import plotly.express as px
from tripmate.budget import has_known_prices

def render_budget(plan,state):
    r=plan.request
    a=plan.allocation
    fmt=lambda n: "Unknown" if n is None else f"{r.currency} {n:,.2f}"
    if a:
        st.subheader("Recommended spending limits")
        st.caption("Total group budget • Caps are how much you may spend, not a promise of local prices.")
        c1,c2,c3=st.columns(3)
        c1.metric("Available budget",fmt(a.total_budget))
        c2.metric("Known estimated expenses",fmt(a.known_estimate) if has_known_prices(plan) else "Not established")
        c3.metric("Emergency / unallocated",fmt(a.lines[-1].cap))
        if a.known_shortfall>0:
            st.error(f"Known estimates exceed your entire budget by {fmt(a.known_shortfall)} before any unpriced costs. Revise the trip or raise the budget.")
        elif any(not line.complete for line in a.lines):
            st.warning("Provisional allocation: some actual prices could not be verified. Do not treat the spending limits as price estimates.")
        else:
            st.success("All planned expense categories have a price estimate or no paid expense planned. Verify availability and actual prices before booking.")
        rows=[]
        for line in a.lines:
            if line.estimate_low is None:
                price_range="—"
            elif line.estimate_low==line.estimate_high:
                price_range=fmt(line.estimate_low)
            else:
                price_range=f"{line.estimate_low:,.2f} – {line.estimate_high:,.2f}"
            rows.append({"Category":line.category,"Spending limit":line.cap,
                         "Known estimate":line.known_estimate,"Estimated range":price_range,
                         "Share":100*line.cap/a.total_budget if a.total_budget else 0,
                         "Evidence / status":line.basis,"Sources":", ".join(line.source_ids)})
        st.dataframe(rows,hide_index=True,width="stretch",column_config={
            "Spending limit":st.column_config.NumberColumn(f"Spending limit ({r.currency})",format="%.2f"),
            "Known estimate":st.column_config.NumberColumn(f"Known estimate ({r.currency})",format="%.2f"),
            "Share":st.column_config.ProgressColumn("Share of budget",min_value=0,max_value=100,format="%.0f%%"),
        })
        chart_rows=[x for x in rows if x["Spending limit"]>0]
        if chart_rows:
            fig=px.pie(chart_rows,names="Category",values="Spending limit",hole=.65,
                       color_discrete_sequence=["#123D36","#147D70","#D4A373","#7895A0","#8CB5A2"])
            fig.update_traces(textinfo="percent",hovertemplate="%{label}: %{value:,.2f} "+r.currency+"<extra></extra>")
            fig.update_layout(height=340,margin=dict(t=10,b=10,l=10,r=10))
            st.plotly_chart(fig,width="stretch",key="budget_allocation_chart")
        st.caption(f"Total allocated: {fmt(sum(line.cap for line in a.lines))}. Ranges cover known prices only, not missing expenses.")
        if r.days==1:
            st.caption("Day trip: no overnight accommodation budget required.")
        with st.expander("How the spending limits are calculated"):
            for note in a.notes: st.write(note)
    st.subheader("Researched costs and evidence")
    st.caption("Only literal, currency- and unit-checked quotes from retrieved source text contribute to the estimated cost. Search results can be outdated or incomplete, so check original sources.")
    rows=[]
    for line in plan.budget_lines:
        rows.append({"Expense":line.category,"Known estimate":line.amount if line.complete or line.amount else None,
                     "Range low":line.low if line.complete or line.amount else None,
                     "Range high":line.high if line.complete or line.amount else None,
                     "Status":"Estimated / excluded" if line.complete else "Partial / unknown",
                     "Calculation":line.note,"Sources":", ".join(line.source_ids)})
    st.dataframe(rows,hide_index=True,width="stretch",column_config={
        k:st.column_config.NumberColumn(f"{k} ({r.currency})",format="%.2f")
        for k in ("Known estimate","Range low","Range high")})
    st.write(f"**Known subtotal: {fmt(plan.known_subtotal) if has_known_prices(plan) else 'Not established'}**")
    st.caption("The emergency reserve shown above is a spending allocation, not an extra known expense. The older known-total metric includes a separate 10% allowance on known expenses.")
    for line in plan.budget_lines:
        if not line.quotes:
            continue
        with st.expander(f"{line.category} — price quotations"):
            for quote in line.quotes:
                st.write(quote)
            st.caption(line.note)
            for sid in line.source_ids:
                src=state.sources.get(sid)
                if src:
                    st.markdown(f"**{sid}** — {src.title}")
                    st.link_button("Verify original source",src.url,key=f"budget-source-{line.category}-{sid}")
    st.subheader("Known expenses by day")
    if not has_known_prices(plan):
        st.info("No verified prices available for a daily expense chart.")
        return
    fig=px.bar(x=[d.date.strftime("%d %b") for d in plan.days],y=[d.known_cost for d in plan.days],
               labels={"x":"Trip date","y":f"Known expenses ({r.currency})"},color_discrete_sequence=["#147D70"])
    fig.update_layout(height=280,margin=dict(t=10,b=10,l=10,r=10))
    st.plotly_chart(fig,width="stretch",key="budget_daily_chart")
