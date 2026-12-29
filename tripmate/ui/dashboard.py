"""Structured dashboard renders tool outputs, not untrusted HTML."""
import streamlit as st
from tripmate.ui.export import plain_text, budget_csv, pdf_bytes
from tripmate.ui.maps import render_trip_map
from tripmate.ui.weather import render_weather
from tripmate.ui.budget import render_budget
from tripmate.budget import has_known_prices

def render_dashboard(state,settings=None):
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
        if not state.research.attractions:
            st.error("No sourced attractions were successfully extracted. This is only a partial budget/schedule draft, not a usable sightseeing itinerary. Inspect actual search sources below or try Ask TripMate.")
        a,b,c=st.columns(3)
        a.metric("Trip budget",f"{r.currency} {r.budget:,.0f}")
        b.metric("Known cost + 10% allowance",f"{r.currency} {p.known_total:,.0f}" if has_known_prices(p) else "Not established")
        c.metric("Remaining budget","Unknown" if p.remaining is None else f"{r.currency} {p.remaining:,.0f}")
        if p.known_total>r.budget: st.error(f"Known estimated costs exceed the budget by {r.currency} {p.known_total-r.budget:,.2f}.")
        elif p.incomplete: st.warning("Budget incomplete — some costs are unknown. Verified estimates exclude unknown expenses, so no complete trip total is available.")
        else: st.success("Within estimated budget; verify prices before booking.")
        itinerary,weather,map_tab,budget,discover,packing=st.tabs(["Itinerary","Weather","Map","Budget","Discover","Packing"])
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
                    if slot.weather_note: details.caption(slot.weather_note)
                    if slot.map_place:
                        from tripmate.ui.maps import search_link
                        details.link_button("View location",search_link(f"{slot.map_place.latitude:.6f},{slot.map_place.longitude:.6f}"))
                    if slot.source_ids: details.caption("Sources: "+", ".join(slot.source_ids))
            st.write("Known daily cost: **"+("Unknown" if d.known_cost==0 and d.unknown_costs else f"{r.currency} {d.known_cost:,.2f}")+"**")
            if d.unknown_costs: st.caption("Unknown costs: "+", ".join(d.unknown_costs))
            if d.alternatives: st.write("Indoor alternatives: "+", ".join(d.alternatives))
        with weather:
            if settings and st.button("Refresh forecasts and rebuild schedule",width="stretch",key="refresh-weather"):
                from tripmate.tools.weather_checker import WeatherCheckerTool
                from tripmate.tools.itinerary_generator import ItineraryGeneratorTool
                with st.spinner("Refreshing actual forecasts and adjusting the itinerary…"):
                    state.weather=None; state.place_weather={}; state.recovery=True
                    WeatherCheckerTool(settings,state)._run(r.destination)
                    ItineraryGeneratorTool(state)._run("preferences")
                    state.recovery=False
                st.rerun()
            render_weather(state.weather,r.start_date,r.end_date,key="destination-weather")
            if state.place_weather:
                names=list(state.place_weather)
                name=st.selectbox("See weather at an individual mapped attraction",names,
                    format_func=lambda n:state.place_weather[n].location)
                render_weather(state.place_weather[name],r.start_date,r.end_date,key="site-weather",chart=False)
        with map_tab:
            render_trip_map(state)
        with budget:
            render_budget(p,state)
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
            st.link_button("Open source",src.url,key=f"research-source-{src.id}")
        st.caption("Search: Tavily · Forecast: Open-Meteo")
