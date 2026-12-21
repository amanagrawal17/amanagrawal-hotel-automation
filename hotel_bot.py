
import os
import time
import logging
import requests

BASE_URL = "https://ai-interview.azzurrohotels.com/api/hotel/v1"
API_KEY = os.getenv("HOTEL_API_KEY")

if not API_KEY:
    raise RuntimeError("Set HOTEL_API_KEY before starting.")

HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json"
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(message)s"
)

session = requests.Session()
session.headers.update(HEADERS)

cursor = 0
cleaned = set()
replied = set()
assigned = set()
cleaning = set()
repairing = set()




def api(method, endpoint, data=None):
    try:
        response = session.request(
            method,
            BASE_URL + endpoint,
            json=data,
            timeout=15
        )

        response.raise_for_status()

        if not response.content:
            return {}

        try:
            return response.json()
        except ValueError:
            return {}

    except requests.RequestException as e:
        logging.error("API error %s: %s", endpoint, e)

        if e.response is not None:
            logging.error("Server response: %s", e.response.text)

        return None




def get_list(data, key):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get(key, [])
    return []


def get_rooms():
    return get_list(api("GET", "/rooms"), "rooms")


def get_bookings():
    return get_list(api("GET", "/bookings"), "bookings")


def get_room_size(room):
    number = str(room.get("room", ""))

    if number.endswith("5"):
        return 3
    elif number.endswith(("3", "4")):
        return 2
    return 1


def get_required_size(booking):
    room_type = str(booking.get("room_type", "")).lower()

    if "family" in room_type:
        return 3
    if "double" in room_type:
        return 2
    return 1


def choose_room(booking, rooms):
    required = get_required_size(booking)
    step_free = booking.get("step_free", False)

    candidates = []

    for room in rooms:
        if room.get("occupied_by") not in (None, "", False):
            continue

        if room.get("clean") is not True:
            continue

        if room.get("cleaner_inside"):
            continue

        number = str(room.get("room", ""))
        floor = room.get("floor")

        if not floor and number:
            floor = int(number[0])

        if step_free and floor != 1:
            continue

        
        comment = str(booking.get("comment", "")).lower()

        if "floor 3 or higher" in comment and floor < 3:
            continue

        size = get_room_size(room)

        if size >= required:
            candidates.append((size, number))


    if not candidates:
        return None

    candidates.sort()
    return candidates[0][1]


def assign_room(booking_id):
    bookings = get_bookings()
    rooms = get_rooms()

    booking = next(
        (b for b in bookings
         if str(b.get("booking_id")) == str(booking_id)),
        None
    )

    if not booking:
        logging.warning("Booking not found: %s", booking_id)
        return

    room = choose_room(booking, rooms)

    if not room:
        logging.warning(
            "No suitable room available for booking %s",
            booking_id
        )
        return

    result = api("POST", "/assign", {
        "booking_id": booking_id,
        "room": room
    })

    if result:
        assigned.add(str(booking_id))
        logging.info(
            "Assigned room %s to %s",
            room,
            booking.get("guest")
        )



def clean_rooms():
    rooms = get_rooms()

    active_cleaners = sum(
        1 for r in rooms if r.get("cleaner_inside")
    )

    for room in rooms:
        number = str(room.get("room", ""))

        if not number:
            continue

        if room.get("clean") is not False:
            continue

        if room.get("occupied_by") not in (None, "", False):
            continue

        if room.get("cleaner_inside"):
            continue

        if number in cleaning:
            continue
        

        if active_cleaners >= 2:
            break

        result = api("POST", "/clean", {"room": number})

        if result is not None:
            cleaning.add(number)
            active_cleaners += 1
            logging.info("Cleaning accepted: room %s", number)
        else:
            logging.warning(
                "Cleaning request failed for room %s; will retry",
                number
            )



def classify_message(message):
    msg = message.lower()

    topics = set()

    safety_words = [
        "hurt", "injured", "fire", "smoke", "danger",
        "emergency", "unsafe", "electric shock",
        "gas leak", "bleeding"
    ]

    refund_words = [
        "refund", "money back", "reimburse", "compensation"
    ]

    repair_words = [
        "broken", "not working", "leaking", "leak",
        "no hot water", "blocked", "doesn't work"
    ]

    safety = any(word in msg for word in safety_words)
    refund = any(word in msg for word in refund_words)
    broken = any(word in msg for word in repair_words)

    if safety:
        topics.add("safety")

    if refund:
        topics.add("refund")

    if broken:
        topics.add("room_problem")

    if "noise" in msg or "loud" in msg:
        topics.add("noise")

    if "late" in msg or "arrival" in msg:
        topics.add("late_arrival")

    if "early check" in msg:
        topics.add("early_checkin")

    if "lost" in msg or "left behind" in msg:
        topics.add("lost_property")

    if not topics:
        topics.add("question")

    return list(topics), safety or refund, broken, safety


def reply_message(event):
    data = event.get("data", {})

    message_id = data.get("message_id")
    message = data.get("text", "")

    if message_id is None or str(message_id) in replied:
        return

    topics, escalate, broken, safety = classify_message(message)

    if safety:
        text = (
            "Thank you for informing us. Your safety is our priority. "
            "We are escalating this immediately to the hotel manager. "
            "Please contact reception immediately if you are in danger."
        )

    elif "refund" in topics:
        text = (
            "We are sorry for the inconvenience. Your refund request "
            "has been forwarded to the hotel manager for review. "
            "Only the manager can approve refunds."
        )

    elif broken:
        text = (
            "We apologize for the inconvenience. Our maintenance "
            "team has been notified and will attend to the issue."
        )

    elif "noise" in topics:
        text = (
            "We apologize for the disturbance. Our team will "
            "investigate and help make your stay comfortable."
        )

    elif "lost_property" in topics:
        text = (
            "Thank you for informing us. Reception will check "
            "the lost-property records and follow up."
        )

    elif "early_checkin" in topics:
        text = (
            "Thank you for your message. Reception will check "
            "room availability for an early check-in."
        )

    elif "late_arrival" in topics:
        text = (
            "Thank you for informing us. Your arrival details "
            "have been noted by our team."
        )

    else:
        text = (
            "Thank you for contacting us. Our hotel team has "
            "received your message and will assist you shortly."
        )

    result = api("POST", "/reply", {
        "message_id": message_id,
        "text": text,
        "topics": topics,
        "escalate": escalate
    })

    if result:
        replied.add(str(message_id))
        logging.info("Message answered: %s", message_id)

    # One repair person: only start a repair when available.
    if broken:
        start_repair(data.get("booking_id"))


def start_repair(booking_id):
    global repairing

    bookings = get_bookings()
    rooms = get_rooms()

    booking = next(
        (b for b in bookings
         if str(b.get("booking_id")) == str(booking_id)),
        None
    )

    room = booking.get("room") if booking else None

    if not room:
        return

    room = str(room)

    if room in repairing:
        return

    # Do not start overlapping jobs.
    if repairing:
        logging.warning("Repair person busy. Job queued for room %s", room)
        return

    result = api("POST", "/repair", {"room": room})

    if result:
        repairing.add(room)
        logging.info("Repair started for room %s", room)


def handle_event(event):
    event_type = event.get("type")
    data = event.get("data", {})

    if event_type == "guest.arrived":
        booking_id = str(data.get("booking_id"))

        if booking_id not in assigned:
            assign_room(data.get("booking_id"))

    
    elif event_type == "guest.checked_out":
        room = str(data.get("room"))

        if room:
            cleaned.discard(room)

        logging.info("Guest checked out from room %s", room)


    elif event_type == "message.received":
        reply_message(event)

    elif event_type == "cleaning.finished":
        room = str(data.get("room"))
        cleaning.discard(room)
        logging.info("Room %s is clean", room)

    elif event_type == "repair.finished":
        room = str(data.get("room"))
        repairing.discard(room)
        logging.info("Repair completed in room %s", room)

    elif event_type == "booking.cancelled":
        logging.info("Booking cancelled: %s", data)

    elif event_type == "booking.created":
        logging.info("New booking: %s", data)

    elif event_type == "booking.changed":
        logging.info("Booking changed: %s", data)

    elif event_type == "notice":
        logging.warning("=" * 50)
        logging.warning("HOTEL NOTICE: %s", data)
        logging.warning("CHECK THE DEADLINE AND TAKE ACTION!")
        logging.warning("=" * 50)




def main():
    global cursor

    logging.info("Hotel automation started!")

    while True:
        status = api("GET", "/status")

        if status is None:
            logging.warning("Could not retrieve hotel status. Retrying...")
            time.sleep(5)
            continue

        if status.get("finished") or status.get("day_finished"):
            logging.info("Hotel day completed!")
            break

        events_data = api("GET", f"/events?after={cursor}")

        if events_data is None:
            logging.warning("Could not retrieve events. Retrying...")
            time.sleep(3)
            continue

        events = get_list(events_data, "events")

        for event in events:
            try:
                seq = int(event.get("seq", 0))

                if seq <= cursor:
                    continue

                handle_event(event)
                cursor = max(cursor, seq)

            except Exception:
                logging.exception("Event processing failed")

        clean_rooms()
        time.sleep(3)


if __name__ == "__main__":
    main()
