"""Streamlit entry point. Run: streamlit run app.py"""
import os
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP","True")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY","true")
os.environ.setdefault("OTEL_SDK_DISABLED","true")
from pathlib import Path
from datetime import date,timedelta
import streamlit as st
from pydantic import ValidationError
from tripmate.config import Settings
from tripmate.models import TravelRequest
from tripmate.ui.dashboard import render_dashboard

st.set_page_config(page_title="TripMate AI · Travel Planner",page_icon="🧭",layout="wide")
st.markdown("<style>"+(Path(__file__).parent/"tripmate/ui/styles.css").read_text()+"</style>",unsafe_allow_html=True)
st.markdown("""<div class="hero"><div class="brand">TRIPMATE AI &nbsp; / &nbsp; TRAVEL PLANNER</div>
<h1>Your next adventure awaits.</h1><p>Ask travel questions, discover real destinations, explore interactive maps and build weather-aware itineraries.</p></div>""",unsafe_allow_html=True)
st.caption("Cover: Attabad Lake, Hunza — [Zawar sheikh / Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Attabad_lake,_Hunza_Valley,_Pakistan.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Cropped in display.")
try:
    settings=Settings.load(st.secrets)
except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
    settings=Settings.load()
except ValueError:
    st.error("Invalid MAX_SEARCH_CALLS, BUDGET_SEARCH_CALLS or REQUEST_TIMEOUT configuration."); st.stop()
if settings.missing():
    st.warning("Configure "+", ".join(settings.missing())+" in Streamlit Secrets or a local .env file before generating a trip.")
with st.sidebar:
    st.title("TripMate AI")
    st.caption("Multi-agent travel planning")
    st.divider()
    st.markdown("**Four specialized agents**")
    for name,desc in [("Travel Coordinator","Requirements & clarification"),("Destination Explorer","Tavily search"),("Weather Specialist","Open-Meteo"),("Itinerary Architect","Python scheduling")]:
        st.markdown(f"**{name}**")
        st.caption(desc)
    st.divider()
    st.caption("Model: "+settings.model)
    st.caption("Planning only — no bookings or payments.")

from tripmate.ui.chat import render_chat
# Chat can hand a complete request to the full planner without losing it.
# This runs before creating the navigation/text widgets.
pending=st.session_state.pop("pending_trip_prompt",None)
if pending:
    st.session_state["main_page"]="Plan a trip"
    st.session_state["planning_mode"]="Describe your trip"
    st.session_state["trip_request_text"]=pending
    st.session_state["trip_currency_hint"]="Auto"
    st.session_state["auto_understand"]=True
    st.session_state.pop("intake",None)
default_page=1 if "result" in st.session_state else 0
page=st.radio("Explore TripMate",["Ask TripMate","Plan a trip"],index=default_page,horizontal=True,key="main_page")
if page=="Ask TripMate":
    render_chat(settings)
    st.stop()

st.header("Plan your trip")
mode=st.radio("Planning mode",["Describe your trip","Customize your trip"],horizontal=True,key="planning_mode")
request=None
coordinator_done=False
coordinator_method="crewai"
if mode=="Describe your trip":
    text=st.text_area("Where would you like to go?",placeholder="Plan a 3-day trip from Mingora to Islamabad, Pakistan, starting 15 January for two people, PKR 50,000. Include nature and local food.",height=160,max_chars=2500,key="trip_request_text")
    hint=st.selectbox("Budget currency (if not stated above)",
                      ["Auto","PKR","USD","EUR","GBP","AED","SAR","CAD","AUD","TRY","INR","JPY","CNY"],
                      help="Auto infers PKR for clear domestic Pakistan trips, otherwise asks. Explicit currency in your request takes priority.",key="trip_currency_hint")
    auto=st.session_state.pop("auto_understand",False)
    if auto:
        st.info("I've moved your complete request to the trip planner. Review the extracted details before generating the itinerary.")
    understand_clicked=st.button("Understand my request",type="primary",disabled=bool(settings.missing()) or not text.strip(),width="stretch")
    if (understand_clicked or auto) and not settings.missing() and text.strip():
        st.session_state.pop("intake",None)
        with st.spinner("Travel Coordinator is extracting your preferences…"):
            try:
                from tripmate.workflow import understand, safe_error_message
                st.session_state["intake"]=understand(settings,text,None if hint=="Auto" else hint)
                st.session_state["intake_text"]=text
                st.session_state["intake_hint"]=hint
            except Exception as exc:
                # No provider payload, hidden reasoning or credentials in UI.
                from tripmate.workflow import safe_error_message
                st.error(safe_error_message(exc))
    intake=st.session_state.get("intake")
    if intake and st.session_state.get("intake_text")==text and st.session_state.get("intake_hint")==hint:
        if intake.execution=="groq_json":
            st.info("CrewAI's response formatting was recovered using Groq JSON mode. The extracted details still require your confirmation.")
        if intake.request is None:
            st.info(intake.question or "Please provide: "+", ".join(intake.missing))
            st.caption("Edit your request above or select a budget currency, then click Understand my request again.")
        else:
            r=intake.request
            st.success(f"{r.origin} → {r.destination} · {r.start_date:%d %b %Y} to {r.end_date:%d %b %Y} · {r.days} days · {r.travelers} travelers · {r.currency} {r.budget:,.2f} total")
            st.caption(f"Interests: {', '.join(r.interests) or 'Flexible'} · {r.pace} pace · {r.accommodation} accommodation · Transport: {r.transport}")
            st.caption(f"Rooms: {r.rooms if r.rooms else 'Auto'} · Include round-trip transport: {'Yes' if r.include_intercity else 'No'}")
            if r.notes:
                st.write("Additional requirements: "+r.notes)
            for line in intake.assumptions:
                st.caption("Assumption: "+line)
            st.caption("Please confirm the dates, group size, transport, and budget currency before continuing. Edit your request if any detail is wrong.")
            if st.button("Confirm & generate travel plan",type="primary",width="stretch",disabled=bool(settings.missing()),key="plan_btn"):
                request=r; coordinator_done=True; coordinator_method=intake.execution
else:
    with st.form("trip_form"):
        col1,col2=st.columns(2)
        origin=col1.text_input("Departure city",placeholder="Mingora, Pakistan",max_chars=120)
        dest=col2.text_input("Destination city or town, country",placeholder="Islamabad, Pakistan",max_chars=120)
        col1,col2,col3=st.columns(3)
        start=col1.date_input("Start date",value=date.today()+timedelta(days=7),min_value=date.today())
        days=col2.number_input("Trip days (inclusive)",1,14,3)
        travelers=col3.number_input("Travelers",1,20,2)
        col1,col2,col3=st.columns(3)
        currency=col1.selectbox("Currency",["PKR","USD","EUR","GBP","AED","SAR","CAD","AUD","TRY","INR","JPY","CNY"])
        budget=col2.number_input("Total group budget",min_value=1.0,max_value=1e9,value=50000.0,step=500.0)
        rooms=col3.number_input("Rooms (0 = auto)",0,20,0)
        interests=st.multiselect("Travel interests",["Nature","Adventure","History","Culture","Local food","Shopping","Photography","Family","Relaxation","Religious tourism","Beaches","Mountains"],default=["Nature","Local food"])
        a,b,c=st.columns(3)
        pace=a.selectbox("Travel pace",["Relaxed","Balanced","Packed"],index=1)
        accommodation=b.selectbox("Accommodation",["Budget","Standard","Premium","Luxury"],index=1)
        transport=c.selectbox("Transport preference",["Flexible","Public transport","Road (flexible)","Private car","Taxi","Train","Flight"])
        include=st.checkbox("Include round-trip transport in budget",value=True)
        notes=st.text_area("Additional preferences (dietary, accessibility, children, arrival times)",max_chars=1000)
        submit=st.form_submit_button("Generate my travel plan",type="primary",width="stretch",disabled=bool(settings.missing()))
    if submit:
        try:
            request=TravelRequest(origin=origin,destination=dest,start_date=start,days=days,travelers=travelers,
                budget=budget,currency=currency,rooms=rooms or None,interests=interests,pace=pace,
                accommodation=accommodation,transport=transport,include_intercity=include,notes=notes)
        except ValidationError as e:
            st.error("Check your trip details: "+ "; ".join(" / ".join(map(str,it["loc"]))+": "+it["msg"] for it in e.errors()))
if request:
    st.session_state.pop("result",None)
    with st.status("Planning your journey…",expanded=True) as status:
        panels={name:st.empty() for name in ("Travel Coordinator","Destination Explorer","Weather Specialist","Itinerary Architect")}
        for name,panel in panels.items(): panel.caption(name+" · Waiting")
        def progress(name,message):
            panels[name].write(f"**{name}** · {message}")
        try:
            from tripmate.workflow import plan_trip
            result=plan_trip(settings,request,progress,coordinator_done,coordinator_method)
            result.progress=lambda a,s:None
            st.session_state["result"]=result
            partial=bool(result.notices or not result.plan or result.plan.incomplete or not result.research.attractions or not result.weather or result.weather.status!="available")
            status.update(label="No sourced attractions — incomplete draft" if result.plan and not result.research.attractions else "Plan available with limitations" if partial and result.plan else "Your travel plan is ready" if result.plan else "Planning failed",
                          state="complete" if result.plan and result.research.attractions else "error",expanded=partial)
        except Exception:
            status.update(label="Planning could not finish",state="error")
            st.error("Check your API configuration, model access and service quota. No fabricated result was produced.")
if "result" in st.session_state:
    render_dashboard(st.session_state["result"],settings)
else:
    st.divider()
    st.subheader("How your trip comes together")
    for col,(title,desc) in zip(st.columns(3),[("01 · Discover","Real destination research with source links."),("02 · Check conditions","Daily forecasts when available."),("03 · Build your plan","Python schedules activities and adds expenses.")]):
        with col.container(border=True):
            st.markdown(f"**{title}**")
            st.write(desc)
