"""Conversation UI: maintains context, sources, tools and location maps."""
import streamlit as st
from tripmate.chat import answer_question
from tripmate.geo import resolve_places
from tripmate.ui.maps import render_map
from tripmate.ui.weather import render_weather

def show_reply(answer,index,settings):
    r,state=answer.reply,answer.state
    st.markdown(r.answer)
    if r.places:
        st.markdown("**Places to explore**")
        for p in r.places:
            with st.container(border=True):
                st.markdown(f"**{p.name}**")
                st.caption(p.area or r.destination)
                st.write(p.description)
                st.caption("Sources: "+", ".join(p.source_ids))
        if not state.mapped_places and st.button("Show attraction locations on map",key=f"chat-map-btn-{index}"):
            with st.spinner("Looking up real OpenStreetMap coordinates…"):
                resolve_places(state,r.places,r.destination,settings.timeout)
        if state.mapped_places or state.unmapped_places:
            render_map(list(state.mapped_places.values()),state.unmapped_places,r.destination,key=f"chat-map-{index}")
    if answer.weather and answer.requested_start and answer.requested_end:
        render_weather(answer.weather,answer.requested_start,answer.requested_end,key=f"chat-weather-{index}")
    if state.sources:
        with st.expander(f"Live web sources · {len(state.sources)}"):
            for src in state.sources.values():
                st.markdown(f"**{src.id} · {src.title}**")
                st.write(src.snippet)
                st.link_button("Read source",src.url)
    if state.events:
        with st.expander("Actual tool activity"):
            st.dataframe([{"Tool":e.tool,"Status":e.status,"Result":e.summary,"App-directed recovery":e.recovery} for e in state.events],
                         hide_index=True,width="stretch")

def render_chat(settings):
    c1,c2=st.columns([4,1])
    c1.header("Ask TripMate")
    c1.caption("Ask travel questions or describe an entire trip. Complete trip requests open the travel planner automatically.")
    if c2.button("New chat",width="stretch"):
        st.session_state["chat_messages"]=[]
        st.rerun()
    messages=st.session_state.setdefault("chat_messages",[])
    prompt=None
    if not messages:
        with st.chat_message("assistant"):
            st.write("Hi! I can research places, check real forecasts, answer travel questions, plan a complete trip and help you understand your saved itinerary. Where would you like to go?")
        examples=["Give me 5 famous places in Swat","What is the weather in Gilgit tomorrow?","What should I know before visiting Hunza?"]
        for col,f in zip(st.columns(3),examples):
            if col.button(f,width="stretch",disabled=bool(settings.missing())): prompt=f
    for i,m in enumerate(messages):
        with st.chat_message(m["role"]):
            if m["role"]=="assistant" and "response" in m: show_reply(m["response"],i,settings)
            else: st.write(m["text"])
    typed=st.chat_input("Ask about destinations, weather, activities, travel costs…",disabled=bool(settings.missing()),max_chars=2500)
    prompt=typed or prompt
    if prompt:
        history=[{"role":m["role"],"text":m["text"]} for m in messages]
        messages.append({"role":"user","text":prompt})
        with st.chat_message("user"): st.write(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Researching your question using the available tools…"):
                try:
                    answer=answer_question(settings,prompt,history,st.session_state.get("result"))
                    messages.append({"role":"assistant","text":answer.reply.answer,"response":answer})
                    if answer.planning_prompt:
                        # Update navigation widgets BEFORE rendering them on the
                        # next run; Streamlit forbids mutating an active widget.
                        st.session_state["pending_trip_prompt"]=answer.planning_prompt
                except Exception:
                    messages.append({"role":"assistant","text":"The request failed. Check provider configuration or quota and retry. No result was fabricated."})
        st.rerun()
