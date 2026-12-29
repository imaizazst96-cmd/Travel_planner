"""Structured dashboard renders tool outputs, not untrusted HTML."""
import streamlit as st
import plotly.express as px
from tripmate.ui.export import plain_text, budget_csv, pdf_bytes

def render_dashboard(state):
    p=state.plan
    if state.notices:
        for n in state.notices: st.warning(n)
    if p is None:
        st.error("No itinerary was generated. Inspect the tool log below.")
    else:
        r=p.request
        st.divider()
        st.header(f"Your trip to {r.destination}")
        st.caption(f"{r.start_date:%d %b %Y} – {r.end_date:%d %b %Y}  ·  {r.days} days  ·  {r.travelers} traveler(s)")
        a,b,c=st.columns(3)
        a.metric("Trip budget",f"{r.currency} {r.budget:,.0f}")
        b.metric("Known estimated cost",f"{r.currency} {p.known_total:,.0f}")
        c.metric("Remaining budget","Unknown" if p.remaining is None else f"{r.currency} {p.remaining:,.0f}")
        if p.known_total>r.budget: st.error(f"Known estimated costs exceed the budget by {r.currency} {p.known_total-r.budget:,.2f}.")
        elif p.incomplete: st.warning("Budget incomplete — some costs are unknown. The displayed amount is a lower bound, not a confirmed total.")
        else: st.success("Within estimated budget; verify prices before booking.")
        itinerary,weather,budget,discover,packing=st.tabs(["Itinerary","Weather","Budget","Discover","Packing"])
        with itinerary:
            selected=st.selectbox("Choose day",range(len(p.days)),format_func=lambda i:f"Day {i+1} · {p.days[i].date:%a, %d %b}")
            d=p.days[selected]
            st.caption(d.weather_note)
            for slot in d.slots:
                with st.container(border=True):
                    col,details=st.columns([1,4])
                    col.caption(f"{slot.start} – {slot.end}")
                    details.subheader(slot.name)
                    details.write(slot.description or "Activity")
                    if slot.setting:
                        details.caption(f"{slot.setting.title()} • "+("Cost unknown" if slot.cost is None else f"{r.currency} {slot.cost:,.2f} group estimate"))
                    if slot.source_ids: details.caption("Sources: "+", ".join(slot.source_ids))
            st.write(f"Known daily cost: **{r.currency} {d.known_cost:,.2f}**")
            if d.unknown_costs: st.caption("Unknown costs: "+", ".join(d.unknown_costs))
            if d.alternatives: st.write("Indoor alternatives: "+", ".join(d.alternatives))
        with weather:
            w=state.weather
            if not w or not w.days:
                st.info(w.message if w else "Forecast unavailable.")
            else:
                st.caption(w.message+" Location: "+w.location)
                for i in range(0,len(w.days),4):
                    cols=st.columns(min(4,len(w.days)-i))
                    for col,day in zip(cols,w.days[i:i+4]):
                        with col.container(border=True):
                            st.caption(day.date.strftime("%a %d %b"))
                            st.markdown(f"**{day.condition}**")
                            st.metric("High / low °C",f"{day.high if day.high is not None else '—'} / {day.low if day.low is not None else '—'}")
                            st.caption(f"Rain: {day.rain_probability if day.rain_probability is not None else '—'}% · Wind: {day.wind_kmh if day.wind_kmh is not None else '—'} km/h")
                fig=px.line(x=[d.date for d in w.days],y=[[d.high for d in w.days],[d.low for d in w.days]],markers=True,labels={"x":"Date","value":"Temperature °C"})
                for trace,label,color in zip(fig.data,["High","Low"],["#147D70","#D4A373"]):
                    trace.name=label; trace.line.color=color
                fig.update_layout(legend_title_text="",height=320,margin=dict(t=10,b=10,l=10,r=10))
                st.plotly_chart(fig,width="stretch")
            st.caption("Weather data: Open-Meteo · Forecasts may change. Verify local advisories.")
        with budget:
            st.progress(min(1.0,p.known_total/r.budget),text=f"{p.known_total/r.budget:.0%} of budget in known expenses")
            rows=[{"Category":l.category,"Amount":l.amount,"Basis":l.note,"Sources":", ".join(l.source_ids)} for l in p.budget_lines]
            rows.append({"Category":"Contingency","Amount":p.contingency,"Basis":"10% of known subtotal","Sources":""})
            st.dataframe(rows,hide_index=True,width="stretch",column_config={"Amount":st.column_config.NumberColumn(r.currency,format="%.2f")})
            known=[x for x in rows if x["Amount"] is not None and x["Amount"]>0]
            if known:
                fig=px.pie(known,names="Category",values="Amount",hole=.65,color_discrete_sequence=["#123D36","#147D70","#D4A373","#7895A0","#8CB5A2","#B7A69A"])
                fig.update_layout(height=340,margin=dict(t=10,b=10,l=10,r=10))
                st.plotly_chart(fig,width="stretch")
            fig=px.bar(x=[d.date.strftime("%d %b") for d in p.days],y=[d.known_cost for d in p.days],
                       labels={"x":"Trip date","y":f"Known cost ({r.currency})"},color_discrete_sequence=["#147D70"])
            fig.update_layout(height=280,margin=dict(t=10,b=10,l=10,r=10))
            st.plotly_chart(fig,width="stretch")
        with discover:
            if not state.research.attractions: st.info("No validated attractions available. Consult the retrieved sources.")
            for a in state.research.attractions:
                with st.container(border=True):
                    st.markdown(f"**{a.name}**")
                    st.write(a.description)
                    st.caption(f"{a.setting.title()} · {a.minutes} min ({a.duration_note}) · Sources: {', '.join(a.source_ids)}")
            for title,notes in [("Accommodation",state.research.accommodation_notes),("Getting around",state.research.transport_notes),("Food",state.research.food_notes)]:
                if notes:
                    st.subheader(title)
                    for n in notes: st.write(n)
            st.caption("Agent summaries are based on search snippets and may need verification at the original source.")
        with packing:
            for i,item in enumerate(p.packing): st.checkbox(item,key=f"pack_{r.destination}_{r.start_date}_{i}")
            st.info("Always verify any entry requirements, local conditions and bookings yourself.")
        with st.expander("Important assumptions and limitations"):
            for note in p.warnings: st.write("• "+note)
        st.subheader("Take your plan with you")
        cols=st.columns(3)
        cols[0].download_button("Download PDF",pdf_bytes(p,state.sources.values()),"tripmate_plan.pdf","application/pdf",width="stretch")
        cols[1].download_button("Download budget CSV",budget_csv(p),"tripmate_budget.csv","text/csv",width="stretch")
        cols[2].download_button("Download JSON",p.model_dump_json(indent=2),"tripmate_plan.json","application/json",width="stretch")
        with st.expander("Plain text version (select and copy)"):
            st.text_area("Travel plan",plain_text(p),height=240,disabled=True)
    st.subheader("Sources & tool transparency")
    with st.expander(f"Behind your travel plan · {len(state.events)} actual tool events",expanded=False):
        if state.events:
            st.dataframe([{"Agent":e.agent,"Tool":e.tool,"Status":e.status,"Seconds":e.duration_seconds,
                          "Input":e.input_summary,"Result":e.summary,"App recovery":e.recovery} for e in state.events],
                         hide_index=True,width="stretch")
        else: st.warning("No tool was executed.")
    with st.expander(f"Research references · {len(state.sources)} sources"):
        for src in state.sources.values():
            st.markdown(f"**{src.id} · {src.title}**")
            st.write(src.snippet)
            st.link_button("Open source",src.url)
        st.caption("Search: Tavily · Forecast: Open-Meteo")
