import os
import threading
from collections import defaultdict

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from postgrest import APIError
from supabase import Client, create_client


load_dotenv()

app = Flask(__name__)

supabase: Client = create_client(
    os.environ["SUPABASE_URL"],
    os.environ["SUPABASE_PUBLISHABLE_KEY"],
)

# Serialize registration decisions per event. This keeps the existing API and
# schema intact while preventing simultaneous requests handled by this Flask
# process from both observing the same last available seat.
registration_locks = defaultdict(threading.Lock)


@app.after_request
def add_cors_headers(response):
    """Allow browser clients from any origin to call this public API."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


def error_response(message, status=400):
    return jsonify({"error": message}), status


def supabase_error_response(error):
    message = getattr(error, "message", str(error))
    return error_response(message, 500)


def event_with_counts(event, registrations):
    event = dict(event)
    applicant_count = sum(
        registration.get("event_id") == event.get("id")
        for registration in registrations
    )
    event["applicant_count"] = applicant_count
    event["available_seats"] = max(int(event.get("capacity") or 0) - applicant_count, 0)
    return event


def fetch_events():
    events = supabase.table("events").select("*").execute().data or []
    registrations = supabase.table("registrations").select("event_id").execute().data or []
    return [event_with_counts(event, registrations) for event in events]


@app.get("/")
def index():
    try:
        users = supabase.table("users").select("*").execute().data or []
    except APIError as error:
        return supabase_error_response(error)
    return jsonify({"message": "CampusConnect API", "users": users})


@app.get("/api/users")
def list_users():
    try:
        return jsonify(supabase.table("users").select("*").execute().data or [])
    except APIError as error:
        return supabase_error_response(error)


@app.get("/api/events")
def list_events():
    try:
        return jsonify(fetch_events())
    except APIError as error:
        return supabase_error_response(error)


@app.get("/api/events/<event_id>")
def get_event(event_id):
    try:
        result = (
            supabase.table("events")
            .select("*")
            .eq("id", event_id)
            .maybe_single()
            .execute()
        )
        if not result.data:
            return error_response("Event not found", 404)
        registrations = (
            supabase.table("registrations")
            .select("event_id")
            .eq("event_id", event_id)
            .execute()
            .data
            or []
        )
        return jsonify(event_with_counts(result.data, registrations))
    except APIError as error:
        return supabase_error_response(error)


@app.post("/api/events")
def create_event():
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title", "")).strip()
    if not title or payload.get("capacity") is None or not payload.get("organizer_id"):
        return error_response("title, capacity, and organizer_id are required")
    try:
        capacity = int(payload["capacity"])
    except (TypeError, ValueError):
        return error_response("capacity must be an integer")
    if capacity < 1:
        return error_response("capacity must be at least 1")

    row = {
        "title": title,
        "capacity": capacity,
        "organizer_id": payload["organizer_id"],
        "status": payload.get("status", "open"),
    }
    try:
        created = supabase.table("events").insert(row).execute().data
        return jsonify(created[0]), 201
    except APIError as error:
        return supabase_error_response(error)


@app.patch("/api/events/<event_id>")
def update_event(event_id):
    payload = request.get_json(silent=True) or {}
    updates = {}
    if "title" in payload:
        title = str(payload["title"]).strip()
        if not title:
            return error_response("title cannot be empty")
        updates["title"] = title
    if "capacity" in payload:
        try:
            updates["capacity"] = int(payload["capacity"])
        except (TypeError, ValueError):
            return error_response("capacity must be an integer")
        if updates["capacity"] < 1:
            return error_response("capacity must be at least 1")
    if "status" in payload:
        updates["status"] = payload["status"]
    if not updates:
        return error_response("No event fields to update")

    try:
        updated = (
            supabase.table("events").update(updates).eq("id", event_id).execute().data
        )
        if not updated:
            return error_response("Event not found", 404)
        return jsonify(updated[0])
    except APIError as error:
        return supabase_error_response(error)


@app.delete("/api/events/<event_id>")
def delete_event(event_id):
    try:
        supabase.table("registrations").delete().eq("event_id", event_id).execute()
        deleted = supabase.table("events").delete().eq("id", event_id).execute().data
        if not deleted:
            return error_response("Event not found", 404)
        return jsonify({"message": "Event deleted"})
    except APIError as error:
        return supabase_error_response(error)


@app.post("/api/registrations")
def create_registration():
    payload = request.get_json(silent=True) or {}
    user_id = payload.get("user_id")
    event_id = payload.get("event_id")
    if not user_id or not event_id:
        return error_response("user_id and event_id are required")

    with registration_locks[event_id]:
        try:
            event_result = (
                supabase.table("events")
                .select("*")
                .eq("id", event_id)
                .maybe_single()
                .execute()
            )
            event = event_result.data
            if not event:
                return error_response("Event not found", 404)
            if event.get("status") != "open":
                return error_response("Registration is closed for this event", 409)

            existing = (
                supabase.table("registrations")
                .select("id")
                .eq("user_id", user_id)
                .eq("event_id", event_id)
                .execute()
                .data
                or []
            )
            if existing:
                return error_response("User is already registered for this event", 409)

            count = (
                supabase.table("registrations")
                .select("id", count="exact")
                .eq("event_id", event_id)
                .execute()
            ).count or 0
            if count >= int(event.get("capacity") or 0):
                return error_response("Event is full", 409)

            created = (
                supabase.table("registrations")
                .insert({"user_id": user_id, "event_id": event_id})
                .execute()
                .data
            )
            return jsonify(created[0]), 201
        except APIError as error:
            return supabase_error_response(error)


@app.get("/api/me/registrations")
def current_user_registrations():
    user_id = request.args.get("user_id")
    if not user_id:
        return error_response("user_id query parameter is required")
    try:
        rows = (
            supabase.table("registrations")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
            .data
            or []
        )
        event_ids = [row["event_id"] for row in rows]
        events = {
            event["id"]: event
            for event in supabase.table("events").select("*").in_("id", event_ids).execute().data
        } if event_ids else {}
        all_registrations = supabase.table("registrations").select("event_id").execute().data or []
        for row in rows:
            event = events.get(row["event_id"])
            if event:
                row["event"] = event_with_counts(event, all_registrations)
        return jsonify(rows)
    except APIError as error:
        return supabase_error_response(error)


@app.get("/api/events/<event_id>/registrations")
def event_registrations(event_id):
    try:
        rows = (
            supabase.table("registrations")
            .select("*, user:users(*)")
            .eq("event_id", event_id)
            .order("created_at", desc=True)
            .execute()
            .data
            or []
        )
        return jsonify(rows)
    except APIError as error:
        return supabase_error_response(error)


@app.delete("/api/registrations/<registration_id>")
def delete_registration(registration_id):
    try:
        deleted = (
            supabase.table("registrations")
            .delete()
            .eq("id", registration_id)
            .execute()
            .data
        )
        if not deleted:
            return error_response("Registration not found", 404)
        return jsonify({"message": "Registration cancelled"})
    except APIError as error:
        return supabase_error_response(error)


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        debug=False,
    )
