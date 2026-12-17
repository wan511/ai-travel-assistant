"""Safe export renderers for the owner's saved version and public snapshots."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import math
import re
from html import escape
from pathlib import Path
from typing import Literal

from .schemas import PublicItinerary


ExportFormat = Literal["txt", "ics", "pdf", "geojson"]


class ExportRenderError(RuntimeError):
    """A dependency or renderer failure that is safe to expose to an API."""


def _safe_filename_title(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-")[:60] or "itinerary"


def _ical_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _activity_minutes(duration: str) -> int:
    numbers = re.findall(r"\d+", duration)
    if not numbers:
        return 60
    amount = int(numbers[0])
    return amount * 60 if "小时" in duration else amount


def render_itinerary_ical(title: str, itinerary: PublicItinerary) -> str:
    """Render real RFC 5545 events in UTC, avoiding ambiguous local offsets."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AI City Travel Assistant//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    for day in itinerary.days:
        for item in day.items:
            try:
                local_start = datetime.fromisoformat(f"{day.date}T{item.time}:00").replace(
                    tzinfo=timezone(timedelta(hours=8))
                )
            except ValueError:
                continue
            start = local_start.astimezone(timezone.utc)
            end = start + timedelta(minutes=_activity_minutes(item.duration))
            identity = sha256(f"{title}|{day.date}|{item.id}".encode("utf-8")).hexdigest()[:24]
            description = "\n".join(filter(None, [item.note, item.transport, item.cost, item.place.business_hours]))
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{identity}@ai-city-travel",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}",
                f"DTEND:{end.strftime('%Y%m%dT%H%M%SZ')}",
                f"SUMMARY:{_ical_escape(item.title)}",
                f"LOCATION:{_ical_escape(item.place.address or item.place.name)}",
                f"DESCRIPTION:{_ical_escape(description)}",
                "END:VEVENT",
            ])
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def render_itinerary_geojson(title: str, itinerary: PublicItinerary) -> bytes:
    """Create an importable map collection without exposing private chat data."""
    features = []
    for day in itinerary.days:
        for item in day.items:
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [item.place.location.longitude, item.place.location.latitude]},
                "properties": {
                    "title": item.title, "day": day.day, "date": day.date, "time": item.time,
                    "address": item.place.address, "type": item.type, "source": "amap-tools",
                },
            })
    payload = {
        "type": "FeatureCollection",
        "name": _safe_filename_title(title),
        "features": features,
    }
    import json
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def render_itinerary_pdf(title: str, itinerary: PublicItinerary, *, version_label: str) -> bytes:
    """Generate a concise Chinese PDF with a Windows-font and CID-font fallback."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover - guarded by deployment requirements
        raise ExportRenderError("PDF 导出组件未安装，请安装 reportlab 后重试。") from exc

    font_name = "STSong-Light"
    try:
        font_path = Path(r"C:\Windows\Fonts\simhei.ttf")
        if font_path.exists():
            font_name = "TravelExportCJK"
            pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
        else:
            pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    except Exception:
        # ReportLab's built-in CID font renders Simplified Chinese even on a
        # non-Windows deployment where a system CJK font is unavailable.
        font_name = "STSong-Light"
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=15 * mm, bottomMargin=15 * mm, title=title,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TravelTitle", parent=styles["Title"], fontName=font_name, fontSize=19, leading=26, textColor=colors.HexColor("#263A66"))
    meta_style = ParagraphStyle("TravelMeta", parent=styles["Normal"], fontName=font_name, fontSize=8.5, leading=13, textColor=colors.HexColor("#66758B"))
    heading_style = ParagraphStyle("TravelHeading", parent=styles["Heading2"], fontName=font_name, fontSize=13, leading=18, textColor=colors.HexColor("#314F9C"), spaceBefore=9, spaceAfter=5)
    cell_style = ParagraphStyle("TravelCell", parent=styles["Normal"], fontName=font_name, fontSize=8.5, leading=12, alignment=TA_LEFT, textColor=colors.HexColor("#33445C"))

    story = [
        Paragraph(escape(title), title_style),
        Spacer(1, 3 * mm),
        Paragraph(escape(f"目的地：{itinerary.city}　日期：{itinerary.start_date} 至 {itinerary.end_date}"), meta_style),
        Paragraph(escape(version_label), meta_style),
        Paragraph("地点与路线来自高德工具查询；营业、票务与实时交通请在出发前复核。", meta_style),
    ]
    for day in itinerary.days:
        day_heading = Paragraph(escape(f"第 {day.day} 天｜{day.date} {day.weekday}｜{day.theme}"), heading_style)
        day_summary = Paragraph(escape(day.summary), meta_style)
        table_rows = [[
            Paragraph("时间", cell_style), Paragraph("安排", cell_style), Paragraph("地点与说明", cell_style),
        ]]
        for item in day.items:
            safe_cost = (item.cost or "").replace("¥", "人民币 ").replace("￥", "人民币 ")
            details = "<br/>".join(escape(part) for part in filter(None, [item.place.address, item.note, item.transport, safe_cost]))
            table_rows.append([
                Paragraph(escape(item.time), cell_style),
                Paragraph(f"{escape(item.title)}（{escape(item.type)}）<br/>{escape(item.duration)}", cell_style),
                Paragraph(details or "待确认", cell_style),
            ])
        table = Table(table_rows, colWidths=[22 * mm, 48 * mm, 98 * mm], repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF0FF")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#DDE4F0")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(KeepTogether([day_heading, day_summary, Spacer(1, 2 * mm), table, Spacer(1, 3 * mm)]))

    def page_number(canvas, doc):
        canvas.saveState()
        canvas.setFont(font_name, 7)
        canvas.setFillColor(colors.HexColor("#8490A2"))
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"第 {doc.page} 页")
        canvas.restoreState()

    document.build(story, onFirstPage=page_number, onLaterPages=page_number)
    return buffer.getvalue()


def render_itinerary_text(title: str, itinerary: PublicItinerary, *, version_label: str) -> str:
    lines = [title, f"目的地：{itinerary.city}", f"日期：{itinerary.start_date} 至 {itinerary.end_date}",
             version_label, "地点与路线来源：高德工具查询结果；开放时间、票价和路况请在出发前确认。", ""]
    for day in itinerary.days:
        lines.extend([f"第 {day.day} 天｜{day.date} {day.weekday}｜{day.theme}", day.summary])
        for item in day.items:
            lines.extend([f"{item.time}  {item.title}（{item.type}，{item.duration}）",
                          f"  地址：{item.place.address or '暂无地址'}",
                          f"  安排：{item.note}"])
            if item.transport:
                lines.append(f"  交通：{item.transport}")
            if item.cost:
                lines.append(f"  费用：{item.cost}")
            if item.place.business_hours:
                lines.append(f"  开放时间：{item.place.business_hours}")
        names = {item.id: item.title for item in day.items}
        for route in itinerary.routes:
            if route.from_activity_id not in names or route.to_activity_id not in names:
                continue
            lines.append(f"路线：{names[route.from_activity_id]} → {names[route.to_activity_id]}，驾车 {route.distance_m} 米 / 约 {math.ceil(route.duration_s / 60)} 分钟")
            for step in route.steps:
                if instruction := step.get("instruction"):
                    lines.append(f"  {instruction}")
        lines.append("")
    # Plain text only, including user-supplied titles. No HTML or spreadsheet evaluation.
    return "\r\n".join(lines) + "\r\n"
