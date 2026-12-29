"""Local export helpers, no API."""
from io import BytesIO, StringIO
from csv import writer
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4

def budget_csv(plan):
    buf=StringIO()
    out=writer(buf)
    out.writerow(["Category",f"Known amount ({plan.request.currency})","Notes"])
    for line in plan.budget_lines: out.writerow([line.category,line.amount if line.amount is not None else "UNKNOWN",line.note])
    out.writerow(["Contingency",plan.contingency,"10% of known subtotal"])
    out.writerow(["Known total",plan.known_total,plan.status])
    out.writerow(["Remaining",plan.remaining if plan.remaining is not None else "UNKNOWN",""])
    return buf.getvalue()

def plain_text(plan):
    r=plan.request
    lines=[f"TripMate AI | {r.destination}",f"{r.start_date} to {r.end_date} · {r.travelers} traveler(s)",
           f"Known estimated total: {r.currency} {plan.known_total:,.2f} ({plan.status})"]
    for day in plan.days:
        lines.extend(["",str(day.date),day.weather_note])
        lines.extend(f"{s.start}–{s.end}  {s.name} — {s.description}" for s in day.slots)
        lines.append(f"Known daily cost: {r.currency} {day.known_cost:,.2f}")
        if day.unknown_costs: lines.append("Unknown: "+", ".join(day.unknown_costs))
    lines.extend(["","Budget breakdown"])
    for item in plan.budget_lines: lines.append(f"{item.category}: {item.amount if item.amount is not None else 'Unknown'}")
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
        style="Title" if index==0 else "Heading2" if line in ("Budget breakdown","Notes","Packing") or (len(line)==10 and line[4:5]=="-" and line[7:8]=="-") else "BodyText"
        story.append(Paragraph(escape(line),styles[style]))
    story.append(Paragraph("Sources",styles["Heading2"]))
    for source in sources:
        story.append(Paragraph(escape(f"{source.id} — {source.title}: {source.url}"),styles["BodyText"]))
    story.append(Paragraph("Weather: Open-Meteo; estimates are not booking quotes.",styles["BodyText"]))
    SimpleDocTemplate(buf,pagesize=A4,title="TripMate AI Travel Plan",author="TripMate AI").build(story)
    return buf.getvalue()
