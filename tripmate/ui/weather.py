"""Forecast UI: every requested date is displayed, even when unavailable."""
from datetime import timedelta
import streamlit as st
import plotly.express as px

def weather_rows(w,start,end):
    by_date={d.date:d for d in w.days} if w else {}
    rows=[]
    for i in range((end-start).days+1):
        day=start+timedelta(days=i)
        d=by_date.get(day)
        available=bool(d and d.available)
        rows.append({"Date":day.strftime("%a %d %b"),"Forecast":d.condition if available else "Partial data" if d else "Unavailable",
            "High °C":d.high if d else None,"Low °C":d.low if d else None,
            "Snow cm":d.snowfall_cm if d else None,"Precip. %":d.rain_probability if d else None,
            "Wind km/h":d.wind_kmh if d else None,
            "Activity advice":("Snow/ice: avoid exposed walks; check roads" if d and d.snow_or_ice else
                               "Adverse: indoor/rest if access safe" if d and d.unfavorable else
                               "Outdoor possible; verify conditions" if available else "Tentative — check nearer travel")})
    return rows

def render_weather(w,start,end,key="weather",chart=True):
    if w:
        st.caption(f"{w.location or 'Destination'} · {w.message}")
        if w.retrieved_at: st.caption("Retrieved "+w.retrieved_at.replace("T"," ")[:19]+" UTC")
    else: st.info("Weather has not been retrieved.")
    rows=weather_rows(w,start,end)
    st.dataframe(rows,hide_index=True,width="stretch")
    if any("Snow/ice" in r["Activity advice"] for r in rows):
        st.warning("Snow or freezing precipitation is forecast. Avoid exposed walks and check official local road/weather advisories; indoor trips may also need postponement.")
    if any(r["Forecast"] in ("Unavailable","Partial data") for r in rows):
        st.info("Some dates are outside the available forecast or lack usable data. Open-Meteo forecasts extend up to 16 days; later dates cannot be honestly predicted.")
    if chart and any(r["High °C"] is not None for r in rows):
        fig=px.line(rows,x="Date",y=["High °C","Low °C"],markers=True,color_discrete_sequence=["#147D70","#D4A373"])
        fig.update_layout(height=290,margin=dict(t=10,b=10,l=10,r=10),legend_title_text="")
        st.plotly_chart(fig,width="stretch",key=key+"-chart")
    st.caption("Weather forecasts: Open-Meteo. Mountain forecasts can differ over short distances; these are model estimates, not safety guarantees.")
