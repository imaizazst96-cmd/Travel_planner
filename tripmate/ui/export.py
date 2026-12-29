"""Local export helpers, no API."""
from io import BytesIO, StringIO
from csv import writer
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from tripmate.budget import has_known_prices

def budget_csv(plan):
    buf=StringIO()
    out=writer(buf)
    out.writerow(["Category",f"Known amount ({plan.request.currency})","Notes"])
    for line in plan.budget_lines: out.writerow([line.category,line.amount if line.amount is not None else "UNKNOWN",line.note])
    out.writerow(["Contingency",plan.contingency if has_known_prices(plan) else "UNKNOWN","10% of known subtotal"])
    out.writerow(["Known total",plan.known_total if has_known_prices(plan) else "UNKNOWN",plan.status])
    out.writerow(["Remaining",plan.remaining if plan.remaining is not None else "UNKNOWN",""])
    if plan.allocation:
        out.writerow([])
        out.writerow(["Spending allocation",f"Cap ({plan.request.currency})","Known estimate","Range low","Range high","Evidence status","Source IDs"])
        for line in plan.allocation.lines:
            out.writerow([line.category,line.cap,line.known_estimate if line.known_estimate is not None else "UNKNOWN",
                          line.estimate_low,line.estimate_high,line.basis,", ".join(line.source_ids)])
        out.writerow(["Total allocation",plan.allocation.total_budget])
        out.writerow(["Known shortfall",plan.allocation.known_shortfall])
        out.writerow(["These are planned spending caps, not market price claims."])
    return buf.getvalue()

def plain_text(plan):
    r=plan.request
    total=f"{r.currency} {plan.known_total:,.2f}" if has_known_prices(plan) else "Not established (no verified price)"
    lines=[f"TripMate AI | {r.destination}",f"{r.start_date} to {r.end_date} · {r.travelers} traveler(s)",
           f"Known estimated total: {total} ({plan.status})"]
    for day in plan.days:
        lines.extend(["",str(day.date),day.weather_note])
        lines.extend(f"{s.start}–{s.end}  {s.name} — {s.description}" for s in day.slots)
        lines.append("Known daily cost: "+("Unknown" if day.known_cost==0 and day.unknown_costs else f"{r.currency} {day.known_cost:,.2f}"))
        if day.unknown_costs: lines.append("Unknown: "+", ".join(day.unknown_costs))
    lines.extend(["","Budget breakdown"])
    for item in plan.budget_lines:
        lines.append(f"{item.category}: {item.amount if item.amount is not None else 'Unknown'}")
        if item.quotes:
            lines.append(f"Calculation: {item.note}; Sources: {', '.join(item.source_ids)}")
            lines.extend("Price evidence: "+quote for quote in item.quotes)
    if plan.allocation:
        lines.extend(["","Recommended spending limits",plan.allocation.status])
        for item in plan.allocation.lines:
            estimate="unknown" if item.known_estimate is None else f"{r.currency} {item.known_estimate:,.2f}"
            lines.append(f"{item.category}: cap {r.currency} {item.cap:,.2f}; known estimate {estimate}. {item.basis}")
        lines.append(f"Total allocated: {r.currency} {plan.allocation.total_budget:,.2f}")
        lines.extend(plan.allocation.notes)
    lines.extend(["","Notes",*plan.warnings,"","Packing",*plan.packing])
    return "\n".join(lines)

def pdf_bytes(plan,sources):
    buf=BytesIO()
    styles=getSampleStyleSheet()
    styles["Title"].textColor=HexColor("#123D36")
    styles["Heading2"].textColor=HexColor("#147D70")
    story=[]
    for index,line in enumerate(plain_text(plan).splitlines()):
        if not line: story.append(Spacer(1,8)); continue
        style="Title" if index==0 else "Heading2" if line in ("Budget breakdown","Recommended spending limits","Notes","Packing") or (len(line)==10 and line[4:5]=="-" and line[7:8]=="-") else "BodyText"
        story.append(Paragraph(escape(line),styles[style]))
    story.append(Paragraph("Sources",styles["Heading2"]))
    for source in sources:
        story.append(Paragraph(escape(f"{source.id} — {source.title}: {source.url}"),styles["BodyText"]))
    story.append(Paragraph("Weather: Open-Meteo; estimates are not booking quotes.",styles["BodyText"]))
    SimpleDocTemplate(buf,pagesize=A4,title="TripMate AI Travel Plan",author="TripMate AI").build(story)
    return buf.getvalue()
