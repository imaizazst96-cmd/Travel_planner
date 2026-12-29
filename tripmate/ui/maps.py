"""Interactive map of verified OSM points and external navigation links."""
from urllib.parse import urlencode
import math
import plotly.express as px
import streamlit as st

def search_link(name,destination=""):
    return "https://www.google.com/maps/search/?"+urlencode({"api":1,"query":f"{name}, {destination}".strip(", ")})

def directions_link(points):
    """Google Maps Directions URL; we do not claim a computed road route."""
    if len(points)<2: return None
    coordinate=lambda p:f"{p.latitude:.6f},{p.longitude:.6f}"
    params={"api":1,"origin":coordinate(points[0]),"destination":coordinate(points[-1]),"travelmode":"driving"}
    if len(points)>2:
        params["waypoints"]="|".join(coordinate(p) for p in points[1:-1])
    return "https://www.google.com/maps/dir/?"+urlencode(params)

def render_map(points,unmapped=(),destination="",day_labels=None,key="map"):
    day_labels=day_labels or {}
    records=[{"name":p.name,"lat":p.latitude,"lon":p.longitude,
              "address":p.address,"Day":day_labels.get(p.name.casefold(),"Discovered")} for p in points]
    if records:
        lats=[r["lat"] for r in records]; lons=[r["lon"] for r in records]
        center={"lat":sum(lats)/len(lats),"lon":sum(lons)/len(lons)}
        span=max(max(lats)-min(lats),max(lons)-min(lons),0.01)
        zoom=max(2,min(13,math.log2(360/span)-1.4))
        fig=px.scatter_map(records,lat="lat",lon="lon",hover_name="name",hover_data={"address":True,"Day":True,"lat":False,"lon":False},
                           color="Day",center=center,zoom=zoom,map_style="carto-positron",
                           color_discrete_sequence=["#147D70","#D4A373","#5979A5","#A05D85","#CE7048","#456F5B"])
        fig.update_traces(marker={"size":15})
        fig.update_layout(height=490,margin=dict(t=0,b=0,l=0,r=0),legend_title_text="")
        st.plotly_chart(fig,width="stretch",key=key)
        st.caption("Coordinates: © OpenStreetMap contributors, ODbL. Base map: CARTO. Pins are mapped feature locations, not guaranteed entrances.")
        with st.expander("Place addresses and navigation"):
            for p in points:
                st.markdown(f"**{p.name}**")
                st.caption(p.address)
                if p.osm_url: st.link_button("Open on OpenStreetMap",p.osm_url)
                st.link_button("Navigate with Google Maps",search_link(f"{p.latitude:.6f},{p.longitude:.6f}"))
    else:
        st.info("No unambiguous mapped coordinates yet. Place names are never assigned guessed pins.")
    if unmapped:
        st.caption("Unresolved map locations — verify these directly:")
        for name in unmapped:
            st.link_button(f"Find {name} on Maps",search_link(name,destination))

def render_trip_map(state):
    plan=state.plan
    labels={}
    scheduled=set()
    for i,d in enumerate(plan.days if plan else []):
        for s in d.slots:
            if s.map_place:
                labels[s.map_place.name.casefold()]=f"Day {i+1}"
                scheduled.add(s.map_place.name.casefold())
    points=list(state.mapped_places.values())
    if state.origin_place: points.insert(0,state.origin_place); labels[state.origin_place.name.casefold()]="Departure"
    if state.destination_place: points.insert(0,state.destination_place); labels[state.destination_place.name.casefold()]="Destination"
    unique=list({(p.name.casefold(),round(p.latitude,6),round(p.longitude,6)):p for p in points}.values())
    st.caption(f"{len(scheduled)} scheduled attraction pins · {len(state.mapped_places)} mapped researched attractions")
    render_map(unique,state.unmapped_places,state.request.destination,labels,"trip-map")
    if state.origin_place and state.destination_place:
        st.link_button("Open departure-to-destination road directions",directions_link([state.origin_place,state.destination_place]))
    if plan:
        st.subheader("Daily navigation")
        for i,d in enumerate(plan.days):
            visits=[s.map_place for s in d.slots if s.map_place]
            if len(visits)>=2:
                st.link_button(f"Day {i+1} · {len(visits)} mapped stops in plan order",directions_link(visits))
            elif visits:
                st.link_button(f"Day {i+1} · {visits[0].name}",search_link(f"{visits[0].latitude:.6f},{visits[0].longitude:.6f}"))
        st.caption("Directions links open Google Maps for live road navigation. TripMate's displayed order is a suggested visit sequence, not a verified driving route.")
