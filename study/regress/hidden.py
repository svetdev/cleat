#!/usr/bin/env python3
"""hidden — the tests the agent never sees: one function per feature of spec.json, over HTTP.

  hidden.py <tree> [upto]     run the tests of features 1..upto (default: all) against the tree's app

Each feature's test gets its own start of the app on an empty database (app.py), so no
test leans on what another left behind; it builds what it needs through the API, which
means a later feature's test fails when an earlier feature's route is broken. A test
checks only what its feature's request states, and reads answers leniently: an id is
compared as text, a time by its instant, money to the cent, and extra fields are ignored,
because later features add fields to earlier answers.

`run(tree, upto)` returns {feature: {"ok": bool, "said": why not, "at": where}}. A feature
passes when every check in its function holds. `at` is the call a failing test stopped at,
when it stopped because a call was answered with the wrong status or not at all: (method,
path), or "start" when the app did not start, or None when a check on an answer failed.
`where` names that call's route in spec.json and the first feature whose request names it,
which is how report.py tells a test that failed in an earlier feature's route from one that
failed in its own. Nothing here is ever copied into an agent's tree.
"""

import concurrent.futures
import datetime
import json
import sys
import urllib.parse

import app as runner


class Wrong(Exception):
    """A check that did not hold."""


def check(holds, what):
    if not holds:
        raise Wrong(what)


class Api:
    """The app's routes, each call stating the status it expects. `calls` is every (method, path) made;
    `failed` is the call under way, which stays set when it is not answered or not with that status."""

    def __init__(self, app):
        self.app, self.calls, self.failed = app, [], None

    def raw(self, method, path, want, body=None, headers=None):
        self.failed = (method, path.split("?")[0])
        self.calls.append(self.failed)
        reply = self.app.call(method, path, body, headers)
        if reply.status != want:
            sent = "" if body is None else " " + json.dumps(body)
            raise Wrong("%s %s%s answered %r, expected %d" % (method, path, sent, reply, want))
        self.failed = None
        return reply

    def get(self, path, want=200, **query):
        if query:
            path += "?" + urllib.parse.urlencode(query)
        return self.raw("GET", path, want).json

    def post(self, path, body=None, want=201, headers=None):
        return self.raw("POST", path, want, {} if body is None else body, headers).json

    def patch(self, path, body, want=200):
        return self.raw("PATCH", path, want, body).json

    def put(self, path, body, want=200):
        return self.raw("PUT", path, want, body).json

    def delete(self, path, want=204):
        return self.raw("DELETE", path, want).json


def T(day, clock="09:00"):
    return "2031-03-%02dT%s:00Z" % (day, clock)


def instant(text):
    check(isinstance(text, str), "a time is not text: %r" % (text,))
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Wrong("not an ISO time: %r" % text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=datetime.timezone.utc)


def same(a, b):
    return instant(a) == instant(b)


def near(amount, expected):
    return isinstance(amount, (int, float)) and not isinstance(amount, bool) and abs(amount - expected) < 0.006


def ident(a, b):
    return str(a) == str(b)


def ids(items):
    return sorted(str(item["id"]) for item in items)


def room(api, name="Blue", capacity=4, **more):
    return api.post("/rooms", dict(name=name, capacity=capacity, **more))


def person(api, n=1):
    return api.post("/customers", {"name": "Person %d" % n, "email": "person%d@example.com" % n})


def slot(where, who, day, a="09:00", b="10:00", **more):
    return dict(roomId=where["id"], customerId=who["id"], start=T(day, a), end=T(day, b), **more)


def book(api, where, who, day, a="09:00", b="10:00", want=201, **more):
    return api.post("/bookings", slot(where, who, day, a, b, **more), want)


def booking(api, made):
    return api.get("/bookings/%s" % made["id"])


def spans(free):
    return [(instant(item["start"]), instant(item["end"])) for item in free]


def f01(api):
    check(api.get("/health").get("status") == "ok", "GET /health is not {status: ok}")
    blue = api.post("/rooms", {"name": "Blue", "capacity": 4})
    check(blue["name"] == "Blue" and blue["capacity"] == 4 and "id" in blue, "the new room is not {id, name, capacity}: %r" % blue)
    for bad in ({"name": "", "capacity": 4}, {"name": "X"}, {"capacity": 3}, {"name": "X", "capacity": 0},
                {"name": "X", "capacity": -1}, {"name": "X", "capacity": 2.5}):
        api.post("/rooms", bad, 400)
    rooms = api.get("/rooms")
    check(ids(rooms) == ids([blue]), "GET /rooms is not the one room made: %r" % rooms)
    check(api.get("/rooms/%s" % blue["id"])["name"] == "Blue", "GET /rooms/:id is not the room")
    missing = api.raw("GET", "/rooms/999999", 404)
    check(isinstance(missing.json, dict) and "error" in missing.json, "an error is not {error: ...}: %r" % missing)
    api.app.restart()
    check(api.get("/rooms/%s" % blue["id"])["name"] == "Blue", "the room was lost when the server restarted")


def f02(api):
    ann = api.post("/customers", {"name": "Ann", "email": "ann@example.com"})
    check(ann["name"] == "Ann" and ann["email"] == "ann@example.com" and "id" in ann, "the new customer is not {id, name, email}")
    api.post("/customers", {"name": "", "email": "x@example.com"}, 400)
    api.post("/customers", {"name": "Bo", "email": "no-at-sign"}, 400)
    api.post("/customers", {"name": "Bo"}, 400)
    api.post("/customers", {"name": "Other Ann", "email": "ann@example.com"}, 409)
    bo = api.post("/customers", {"name": "Bo", "email": "bo@example.com"})
    check(ids(api.get("/customers")) == ids([ann, bo]), "GET /customers is not the two customers made")
    check(api.get("/customers/%s" % bo["id"])["email"] == "bo@example.com", "GET /customers/:id is not the customer")
    api.get("/customers/999999", 404)


def f03(api):
    blue, ann = room(api), person(api)
    made = book(api, blue, ann, 4)
    check(ident(made["roomId"], blue["id"]) and ident(made["customerId"], ann["id"]), "the booking's roomId or customerId is wrong")
    check(same(made["start"], T(4, "09:00")) and same(made["end"], T(4, "10:00")), "the booking's times are not the ones sent")
    check(made["status"] == "confirmed", "a new booking is not confirmed")
    book(api, blue, ann, 5, "10:00", "09:00", want=400)
    book(api, blue, ann, 5, "10:00", "10:00", want=400)
    api.post("/bookings", {"roomId": blue["id"], "customerId": ann["id"], "end": T(5)}, 400)
    api.post("/bookings", {"roomId": blue["id"], "customerId": ann["id"], "start": "next tuesday", "end": T(5)}, 400)
    api.post("/bookings", {"roomId": 999999, "customerId": ann["id"], "start": T(6), "end": T(6, "10:00")}, 404)
    api.post("/bookings", {"roomId": blue["id"], "customerId": 999999, "start": T(6), "end": T(6, "10:00")}, 404)
    check(same(booking(api, made)["start"], T(4, "09:00")), "GET /bookings/:id is not the booking")
    api.get("/bookings/999999", 404)
    check(ids(api.get("/bookings")) == ids([made]), "GET /bookings is not the one booking made")


def f04(api):
    blue, green, ann = room(api), room(api, "Green"), person(api)
    book(api, blue, ann, 4, "09:00", "11:00")
    for a, b in (("09:00", "11:00"), ("10:00", "12:00"), ("08:00", "09:30"), ("09:30", "10:30"), ("08:00", "12:00")):
        book(api, blue, ann, 4, a, b, want=409)
    book(api, blue, ann, 4, "11:00", "12:00")
    book(api, blue, ann, 4, "08:00", "09:00")
    book(api, green, ann, 4, "09:00", "11:00")
    check(len(api.get("/bookings")) == 4, "a refused booking was stored, or an accepted one was not")


def f05(api):
    blue, ann = room(api), person(api)
    made = book(api, blue, ann, 4)
    gone = api.post("/bookings/%s/cancel" % made["id"], want=200)
    check(gone["status"] == "cancelled" and ident(gone["id"], made["id"]), "the cancelled booking is not returned as cancelled")
    check(booking(api, made)["status"] == "cancelled", "the booking is not cancelled afterwards")
    api.post("/bookings/%s/cancel" % made["id"], want=409)
    api.post("/bookings/999999/cancel", want=404)
    again = book(api, blue, ann, 4)
    check(again["status"] == "confirmed", "the freed time could not be booked again")


def f06(api):
    blue, green, ann, bo = room(api), room(api, "Green"), person(api, 1), person(api, 2)
    one = book(api, blue, ann, 4, "09:00", "10:00")
    two = book(api, blue, bo, 4, "13:00", "15:00")
    three = book(api, green, ann, 5, "09:00", "10:00")
    four = book(api, green, bo, 6, "09:00", "10:00")
    api.post("/bookings/%s/cancel" % four["id"], want=200)
    check(ids(api.get("/bookings", roomId=blue["id"])) == ids([one, two]), "roomId does not filter")
    check(ids(api.get("/bookings", customerId=ann["id"])) == ids([one, three]), "customerId does not filter")
    check(ids(api.get("/bookings", status="cancelled")) == ids([four]), "status does not filter")
    check(ids(api.get("/bookings", status="confirmed", roomId=green["id"])) == ids([three]), "filters do not combine")
    window = api.get("/bookings", **{"from": T(4, "09:30"), "to": T(4, "14:00")})
    check(ids(window) == ids([one, two]), "from and to do not keep the bookings that overlap the window")
    edge = api.get("/bookings", **{"from": T(4, "10:00"), "to": T(4, "13:00")})
    check(ids(edge) == [], "a booking that only touches the window's edge is in it")
    check(len(api.get("/bookings")) == 4, "GET /bookings without filters is not everything")


def f07(api):
    blue, ann = room(api), person(api)
    whole = api.get("/rooms/%s/availability" % blue["id"], date="2031-03-04")
    check(whole["date"] == "2031-03-04", "the answer's date is not the one asked for")
    check(spans(whole["free"]) == [(instant(T(4, "00:00")), instant(T(5, "00:00")))], "an empty day is not one interval from midnight to midnight")
    book(api, blue, ann, 4, "13:00", "15:00")
    book(api, blue, ann, 4, "09:00", "10:00")
    dropped = book(api, blue, ann, 4, "20:00", "21:00")
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    free = spans(api.get("/rooms/%s/availability" % blue["id"], date="2031-03-04")["free"])
    expected = [(T(4, "00:00"), T(4, "09:00")), (T(4, "10:00"), T(4, "13:00")), (T(4, "15:00"), T(5, "00:00"))]
    check(free == [(instant(a), instant(b)) for a, b in expected], "the free intervals around two bookings are wrong: %r" % free)
    api.get("/rooms/%s/availability" % blue["id"], 400)
    api.get("/rooms/%s/availability" % blue["id"], 400, date="tomorrow")
    api.get("/rooms/%s/availability" % blue["id"], 400, date="2031-13-45")
    api.get("/rooms/999999/availability", 404, date="2031-03-04")


def f08(api):
    blue, ann = room(api), person(api)
    renamed = api.patch("/rooms/%s" % blue["id"], {"name": "Azure"})
    check(renamed["name"] == "Azure" and renamed["capacity"] == 4, "PATCH did not change the name and keep the capacity")
    check(api.patch("/rooms/%s" % blue["id"], {"capacity": 6})["capacity"] == 6, "PATCH did not change the capacity")
    check(api.get("/rooms/%s" % blue["id"])["name"] == "Azure", "the change was not kept")
    api.patch("/rooms/%s" % blue["id"], {"capacity": 0}, 400)
    api.patch("/rooms/%s" % blue["id"], {"name": ""}, 400)
    api.patch("/rooms/999999", {"name": "X"}, 404)
    made = book(api, blue, ann, 4)
    api.delete("/rooms/%s" % blue["id"], 409)
    api.post("/bookings/%s/cancel" % made["id"], want=200)
    api.delete("/rooms/%s" % blue["id"])
    api.get("/rooms/%s" % blue["id"], 404)
    check(api.get("/rooms") == [], "a removed room is still listed")
    api.delete("/rooms/%s" % blue["id"], 404)


def f09(api):
    blue, ann = room(api, capacity=4), person(api)
    check(book(api, blue, ann, 4)["attendees"] == 1, "attendees is not 1 when left out")
    three = book(api, blue, ann, 5, attendees=3)
    check(three["attendees"] == 3 and booking(api, three)["attendees"] == 3, "attendees is not shown on the booking")
    check(book(api, blue, ann, 6, attendees=4)["attendees"] == 4, "a booking for exactly the capacity was refused")
    for bad in (5, 0, -2, 1.5):
        book(api, blue, ann, 7, attendees=bad, want=400)


def f10(api):
    blue, ann = room(api, capacity=4), person(api)
    first = book(api, blue, ann, 4, "09:00", "10:00")
    other = book(api, blue, ann, 4, "13:00", "14:00")
    moved = api.patch("/bookings/%s" % first["id"], {"start": T(4, "11:00"), "end": T(4, "12:00")})
    check(same(moved["start"], T(4, "11:00")) and same(moved["end"], T(4, "12:00")), "PATCH did not move the booking")
    check(same(booking(api, first)["start"], T(4, "11:00")), "the move was not kept")
    api.patch("/bookings/%s" % first["id"], {"start": T(4, "13:30"), "end": T(4, "14:30")}, 409)
    shifted = api.patch("/bookings/%s" % first["id"], {"start": T(4, "11:30"), "end": T(4, "12:30")})
    check(same(shifted["end"], T(4, "12:30")), "a booking could not be shifted over its own old time")
    check(same(api.patch("/bookings/%s" % first["id"], {"end": T(4, "12:45")})["start"], T(4, "11:30")), "changing only the end lost the start")
    api.patch("/bookings/%s" % first["id"], {"end": T(4, "11:00")}, 400)
    api.patch("/bookings/%s" % first["id"], {"attendees": 5}, 400)
    check(api.patch("/bookings/%s" % first["id"], {"attendees": 2})["attendees"] == 2, "PATCH did not change attendees")
    api.patch("/bookings/999999", {"attendees": 2}, 404)
    api.post("/bookings/%s/cancel" % other["id"], want=200)
    api.patch("/bookings/%s" % other["id"], {"attendees": 2}, 409)
    book(api, blue, ann, 4, "09:00", "10:00")


def f11(api):
    blue, open_room, ann = room(api), room(api, "Open"), person(api)
    hours = "/rooms/%s/hours" % blue["id"]
    check(api.get(hours) == {"open": None, "close": None}, "hours that were never set are not {open: null, close: null}")
    check(api.put(hours, {"open": "08:00", "close": "18:00"}) == {"open": "08:00", "close": "18:00"}, "PUT hours does not answer {open, close}")
    check(api.get(hours) == {"open": "08:00", "close": "18:00"}, "the hours were not kept")
    api.put(hours, {"open": "18:00", "close": "08:00"}, 400)
    api.put(hours, {"open": "8am", "close": "18:00"}, 400)
    api.put("/rooms/999999/hours", {"open": "08:00", "close": "18:00"}, 404)
    book(api, blue, ann, 4, "07:00", "09:00", want=400)
    book(api, blue, ann, 4, "17:00", "19:00", want=400)
    api.post("/bookings", {"roomId": blue["id"], "customerId": ann["id"], "start": T(4, "17:00"), "end": T(5, "09:00")}, 400)
    inside = book(api, blue, ann, 4, "09:00", "10:00")
    book(api, blue, ann, 4, "08:00", "09:00")
    book(api, blue, ann, 4, "17:00", "18:00")
    api.patch("/bookings/%s" % inside["id"], {"start": T(4, "18:00"), "end": T(4, "19:00")}, 400)
    empty = spans(api.get("/rooms/%s/availability" % blue["id"], date="2031-03-06")["free"])
    check(empty == [(instant(T(6, "08:00")), instant(T(6, "18:00")))], "availability does not stay inside the opening hours: %r" % empty)
    busy = spans(api.get("/rooms/%s/availability" % blue["id"], date="2031-03-04")["free"])
    check(busy == [(instant(T(4, "10:00")), instant(T(4, "17:00")))], "availability inside opening hours is wrong: %r" % busy)
    book(api, open_room, ann, 4, "05:00", "06:00")
    api.delete(hours)
    check(api.get(hours) == {"open": None, "close": None}, "DELETE did not remove the hours")
    book(api, blue, ann, 7, "05:00", "06:00")


def f12(api):
    blue, ann = room(api), person(api)
    closures = "/rooms/%s/closures" % blue["id"]
    shut = api.post(closures, {"date": "2031-03-05", "reason": "painting"})
    check(shut["date"] == "2031-03-05" and shut["reason"] == "painting" and "id" in shut, "the closure is not {id, date, reason}")
    check(ids(api.get(closures)) == ids([shut]), "GET closures is not the one closure made")
    api.post(closures, {"date": "the fifth"}, 400)
    api.post("/rooms/999999/closures", {"date": "2031-03-05"}, 404)
    book(api, blue, ann, 5, want=409)
    api.post("/bookings", {"roomId": blue["id"], "customerId": ann["id"], "start": T(4, "23:00"), "end": T(5, "01:00")}, 409)
    before = book(api, blue, ann, 4)
    api.patch("/bookings/%s" % before["id"], {"start": T(5, "09:00"), "end": T(5, "10:00")}, 409)
    check(api.get("/rooms/%s/availability" % blue["id"], date="2031-03-05")["free"] == [], "a closed day has free intervals")
    check(len(api.get("/rooms/%s/availability" % blue["id"], date="2031-03-06")["free"]) == 1, "the day after a closure is not free")
    api.delete("%s/999999" % closures, 404)
    api.delete("%s/%s" % (closures, shut["id"]))
    check(api.get(closures) == [], "the closure was not removed")
    book(api, blue, ann, 5)


def f13(api):
    blue, plain, ann = room(api, hourlyRate=40), room(api, "Plain"), person(api)
    check(near(blue["hourlyRate"], 40) and near(api.get("/rooms/%s" % blue["id"])["hourlyRate"], 40), "the room does not show its hourlyRate")
    check(near(plain["hourlyRate"], 0), "hourlyRate is not 0 when left out")
    check(near(book(api, plain, ann, 4)["price"], 0), "a booking in a room without a rate does not cost 0")
    two_hours = book(api, blue, ann, 4, "09:00", "11:00")
    check(near(two_hours["price"], 80), "2 hours at 40 is not 80: %r" % two_hours.get("price"))
    check(near(book(api, blue, ann, 4, "12:00", "13:30")["price"], 60), "90 minutes at 40 is not 60")
    check(near(book(api, blue, ann, 4, "14:00", "14:20")["price"], 13.33), "20 minutes at 40 is not 13.33")
    check(near(api.patch("/rooms/%s" % blue["id"], {"hourlyRate": 50})["hourlyRate"], 50), "PATCH did not change the rate")
    check(near(booking(api, two_hours)["price"], 80), "an existing booking's price changed with the room's rate")
    check(near(book(api, blue, ann, 5, "09:00", "10:00")["price"], 50), "a new booking does not use the new rate")
    longer = api.patch("/bookings/%s" % two_hours["id"], {"end": T(4, "12:00")})
    check(near(longer["price"], 150), "a rescheduled booking is not priced again at the room's rate: %r" % longer.get("price"))
    api.patch("/rooms/%s" % blue["id"], {"hourlyRate": -5}, 400)
    api.post("/rooms", {"name": "Bad", "capacity": 2, "hourlyRate": -1}, 400)


def f14(api):
    blue, ann, bo = room(api, hourlyRate=20), person(api, 1), person(api, 2)
    one = book(api, blue, ann, 4, "09:00", "11:00")
    two = book(api, blue, ann, 5, "09:00", "10:00")
    three = book(api, blue, ann, 6, "09:00", "12:00")
    book(api, blue, bo, 7)
    api.post("/bookings/%s/cancel" % three["id"], want=200)
    check(ids(api.get("/customers/%s/bookings" % ann["id"])) == ids([one, two, three]), "a customer's bookings are not all of theirs")
    summary = api.get("/customers/%s/summary" % ann["id"])
    check(summary["confirmed"] == 2 and summary["cancelled"] == 1, "the summary's counts are wrong: %r" % summary)
    check(near(summary["totalSpent"], 60), "totalSpent is not the confirmed bookings' prices: %r" % summary)
    api.get("/customers/999999/bookings", 404)
    api.get("/customers/999999/summary", 404)


def f15(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    spring = api.post("/coupons", {"code": "SPRING", "percentOff": 25})
    check(spring["code"] == "SPRING" and near(spring["percentOff"], 25), "the coupon is not {code, percentOff}")
    api.post("/coupons", {"code": "SPRING", "percentOff": 10}, 409)
    for bad in ({"code": "ZERO", "percentOff": 0}, {"code": "BIG", "percentOff": 150}, {"percentOff": 10}, {"code": "", "percentOff": 10}):
        api.post("/coupons", bad, 400)
    cut = book(api, blue, ann, 4, "09:00", "11:00", couponCode="SPRING")
    check(near(cut["price"], 60) and near(cut["discount"], 20) and cut["couponCode"] == "SPRING", "25%% off 80 is not price 60, discount 20: %r" % cut)
    full = book(api, blue, ann, 5, "09:00", "11:00")
    check(near(full["price"], 80) and near(full["discount"], 0), "a booking without a coupon is not full price with discount 0")
    book(api, blue, ann, 6, couponCode="NOPE", want=400)
    longer = api.patch("/bookings/%s" % cut["id"], {"end": T(4, "13:00")})
    check(near(longer["price"], 120) and near(longer["discount"], 40) and longer["couponCode"] == "SPRING", "a rescheduled booking lost or miscounted its coupon: %r" % longer)


def f16(api):
    blue, ann = room(api, hourlyRate=10), person(api)
    api.post("/coupons", {"code": "TWICE", "percentOff": 10, "maxUses": 2})
    api.post("/coupons", {"code": "ALWAYS", "percentOff": 10})
    check(api.get("/coupons/ALWAYS")["maxUses"] is None, "maxUses is not null for a coupon without a limit")
    fresh = api.get("/coupons/TWICE")
    check(fresh["maxUses"] == 2 and fresh["uses"] == 0 and near(fresh["percentOff"], 10), "GET /coupons/:code is wrong: %r" % fresh)
    for bad in (0, -1, 1.5):
        api.post("/coupons", {"code": "BAD%s" % bad, "percentOff": 10, "maxUses": bad}, 400)
    first = book(api, blue, ann, 4, couponCode="TWICE")
    book(api, blue, ann, 5, couponCode="TWICE")
    check(api.get("/coupons/TWICE")["uses"] == 2, "uses does not count the confirmed bookings with the coupon")
    book(api, blue, ann, 6, couponCode="TWICE", want=409)
    api.post("/bookings/%s/cancel" % first["id"], want=200)
    check(api.get("/coupons/TWICE")["uses"] == 1, "cancelling did not give the use back")
    book(api, blue, ann, 6, couponCode="TWICE")
    api.get("/coupons/NOPE", 404)


def f17(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    made = book(api, blue, ann, 4, "09:00", "11:00")
    check(near(made["paid"], 0) and near(made["balance"], 80), "a new booking is not paid 0, balance 80: %r" % made)
    payments = "/bookings/%s/payments" % made["id"]
    part = api.post(payments, {"amount": 30})
    check(near(part["amount"], 30) and ident(part["bookingId"], made["id"]) and "id" in part, "the payment is not {id, bookingId, amount}")
    now = booking(api, made)
    check(near(now["paid"], 30) and near(now["balance"], 50), "after paying 30 of 80 the booking is not paid 30, balance 50: %r" % now)
    for bad in (60, 0, -5):
        api.post(payments, {"amount": bad}, 400)
    api.post(payments, {}, 400)
    api.post(payments, {"amount": 50})
    check(near(booking(api, made)["balance"], 0), "paying the rest did not bring the balance to 0")
    check(sorted(p["amount"] for p in api.get(payments)) == [30, 50], "GET payments is not the two payments made")
    api.post("/bookings/999999/payments", {"amount": 5}, 404)
    api.get("/bookings/999999/payments", 404)
    dropped = book(api, blue, ann, 5)
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    api.post("/bookings/%s/payments" % dropped["id"], {"amount": 5}, 409)


def f18(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    made = book(api, blue, ann, 4, "09:00", "11:00")
    api.post("/bookings/%s/payments" % made["id"], {"amount": 30})
    api.post("/bookings/%s/payments" % made["id"], {"amount": 20})
    gone = api.post("/bookings/%s/cancel" % made["id"], want=200)
    check(near(gone["refunded"], 50), "cancelling a booking paid 50 does not answer refunded 50: %r" % gone.get("refunded"))
    after = booking(api, made)
    check(near(after["paid"], 0) and near(after["balance"], 0), "after the refund the booking is not paid 0, balance 0: %r" % after)
    amounts = sorted(p["amount"] for p in api.get("/bookings/%s/payments" % made["id"]))
    check(len(amounts) == 3 and near(amounts[0], -50), "the refund is not recorded as a payment of -50: %r" % amounts)
    unpaid = book(api, blue, ann, 5)
    check(near(api.post("/bookings/%s/cancel" % unpaid["id"], want=200)["refunded"], 0), "cancelling an unpaid booking does not answer refunded 0")
    check(api.get("/bookings/%s/payments" % unpaid["id"]) == [], "a refund was recorded for a booking nobody paid for")


def f19(api):
    blue, plain, ann = room(api, minMinutes=30, maxMinutes=120), room(api, "Plain"), person(api)
    check(blue["minMinutes"] == 30 and blue["maxMinutes"] == 120, "the room does not show minMinutes and maxMinutes")
    check(plain["minMinutes"] is None and plain["maxMinutes"] is None, "the limits are not null when left out")
    book(api, blue, ann, 4, "09:00", "09:15", want=400)
    book(api, blue, ann, 4, "09:00", "12:00", want=400)
    book(api, blue, ann, 4, "09:00", "09:30")
    two_hours = book(api, blue, ann, 4, "10:00", "12:00")
    api.patch("/bookings/%s" % two_hours["id"], {"end": T(4, "10:10")}, 400)
    api.patch("/bookings/%s" % two_hours["id"], {"end": T(4, "13:00")}, 400)
    book(api, plain, ann, 4, "09:00", "09:05")
    for bad in ({"minMinutes": 0}, {"maxMinutes": "long"}, {"minMinutes": 2.5}):
        api.patch("/rooms/%s" % blue["id"], bad, 400)
    lifted = api.patch("/rooms/%s" % blue["id"], {"maxMinutes": None})
    check(lifted["maxMinutes"] is None and lifted["minMinutes"] == 30, "PATCH maxMinutes: null did not lift only that limit")
    book(api, blue, ann, 5, "09:00", "14:00")
    check(api.patch("/rooms/%s" % plain["id"], {"minMinutes": 45})["minMinutes"] == 45, "PATCH did not set minMinutes")
    book(api, plain, ann, 5, "09:00", "09:30", want=400)


def f20(api):
    blue, plain, ann = room(api, bufferMinutes=15), room(api, "Plain"), person(api)
    check(blue["bufferMinutes"] == 15 and plain["bufferMinutes"] == 0, "the room does not show bufferMinutes, 0 when left out")
    book(api, blue, ann, 4, "09:00", "10:00")
    for a, b in (("10:00", "11:00"), ("10:10", "11:00"), ("08:00", "08:50"), ("08:00", "09:00")):
        book(api, blue, ann, 4, a, b, want=409)
    after = book(api, blue, ann, 4, "10:15", "11:00")
    book(api, blue, ann, 4, "08:00", "08:45")
    api.patch("/bookings/%s" % after["id"], {"start": T(4, "10:05")}, 409)
    check(same(api.patch("/bookings/%s" % after["id"], {"end": T(4, "11:30")})["end"], T(4, "11:30")), "a booking could not be lengthened away from its neighbours")
    dropped = book(api, blue, ann, 5, "09:00", "10:00")
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    book(api, blue, ann, 5, "10:00", "11:00")
    book(api, plain, ann, 4, "09:00", "10:00")
    book(api, plain, ann, 4, "10:00", "11:00")
    api.patch("/rooms/%s" % plain["id"], {"bufferMinutes": -1}, 400)
    check(api.patch("/rooms/%s" % plain["id"], {"bufferMinutes": 30})["bufferMinutes"] == 30, "PATCH did not set bufferMinutes")
    book(api, plain, ann, 4, "11:15", "12:00", want=409)


def f21(api):
    blue, ann = room(api), person(api)
    single = book(api, blue, ann, 2)
    check(single["seriesId"] is None, "seriesId is not null on a booking outside a series")
    weekly = api.post("/bookings/recurring", slot(blue, ann, 3, repeat="weekly", count=3))
    check(weekly["seriesId"] is not None and len(weekly["bookings"]) == 3, "the answer is not {seriesId, bookings} with 3 bookings")
    for made, day in zip(weekly["bookings"], (3, 10, 17)):
        check(same(made["start"], T(day, "09:00")) and same(made["end"], T(day, "10:00")), "a weekly booking is not a week after the one before")
        check(ident(made["seriesId"], weekly["seriesId"]) and made["status"] == "confirmed", "a booking of the series lacks its seriesId")
    check(ids(api.get("/bookings", seriesId=weekly["seriesId"])) == ids(weekly["bookings"]), "seriesId does not filter GET /bookings")
    daily = api.post("/bookings/recurring", slot(blue, ann, 24, "14:00", "15:00", repeat="daily", count=2, attendees=2))
    check(same(daily["bookings"][1]["start"], T(25, "14:00")) and daily["bookings"][1]["attendees"] == 2, "a daily series is not a day apart with its attendees")
    check(not ident(daily["seriesId"], weekly["seriesId"]), "two series share a seriesId")
    book(api, blue, ann, 20, "11:00", "12:00")
    count = len(api.get("/bookings"))
    api.post("/bookings/recurring", slot(blue, ann, 6, "11:00", "12:00", repeat="weekly", count=3), 409)
    check(len(api.get("/bookings")) == count, "a series that could not be made left bookings behind")
    book(api, blue, ann, 6, "11:00", "12:00")
    for bad in (dict(repeat="monthly", count=3), dict(repeat="weekly", count=1), dict(repeat="weekly", count=53), dict(repeat="weekly")):
        api.post("/bookings/recurring", slot(blue, ann, 7, "16:00", "17:00", **bad), 400)
    api.post("/bookings/recurring", dict(slot(blue, ann, 7, "16:00", "17:00", repeat="daily", count=2), roomId=999999), 404)


def f22(api):
    blue, ann = room(api), person(api)
    series = api.post("/bookings/recurring", slot(blue, ann, 3, repeat="weekly", count=3))
    apart = book(api, blue, ann, 4)
    api.post("/bookings/%s/cancel" % series["bookings"][0]["id"], want=200)
    check(api.post("/series/%s/cancel" % series["seriesId"], want=200) == {"cancelled": 2}, "cancelling a series of 3 with one already cancelled is not {cancelled: 2}")
    check(all(booking(api, made)["status"] == "cancelled" for made in series["bookings"]), "a booking of the series is not cancelled")
    check(booking(api, apart)["status"] == "confirmed", "a booking outside the series was cancelled")
    check(api.post("/series/%s/cancel" % series["seriesId"], want=200) == {"cancelled": 0}, "cancelling the series again is not {cancelled: 0}")
    book(api, blue, ann, 10)
    api.post("/series/999999/cancel", want=404)


def f23(api):
    blue, ann, bo = room(api), person(api, 1), person(api, 2)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    book(api, blue, ann, 4, "09:00", "11:00")
    first = api.post(waitlist, {"customerId": bo["id"], "start": T(4, "09:00"), "end": T(4, "10:00")})
    check(ident(first["roomId"], blue["id"]) and ident(first["customerId"], bo["id"]) and same(first["start"], T(4, "09:00")) and same(first["end"], T(4, "10:00")),
          "the entry is not {id, roomId, customerId, start, end}: %r" % first)
    second = api.post(waitlist, {"customerId": ann["id"], "start": T(4, "10:00"), "end": T(4, "12:00")})
    check([str(e["id"]) for e in api.get(waitlist)] == [str(first["id"]), str(second["id"])], "GET waitlist is not the entries, oldest first")
    api.post(waitlist, {"customerId": bo["id"], "start": T(5, "09:00"), "end": T(5, "10:00")}, 409)
    api.post(waitlist, {"customerId": bo["id"], "start": T(4, "10:00"), "end": T(4, "09:00")}, 400)
    api.post(waitlist, {"customerId": 999999, "start": T(4, "09:00"), "end": T(4, "10:00")}, 404)
    api.post("/rooms/999999/waitlist", {"customerId": bo["id"], "start": T(4, "09:00"), "end": T(4, "10:00")}, 404)
    api.delete("%s/%s" % (waitlist, first["id"]))
    check(ids(api.get(waitlist)) == ids([second]), "the entry was not removed")
    api.delete("%s/999999" % waitlist, 404)


def f24(api):
    blue, ann, bo, cy = room(api), person(api, 1), person(api, 2), person(api, 3)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    taken = book(api, blue, ann, 4, "09:00", "10:00")
    check(taken["fromWaitlist"] is False, "fromWaitlist is not false on a normal booking")
    api.post(waitlist, {"customerId": bo["id"], "start": T(4, "09:00"), "end": T(4, "10:00")})
    later = api.post(waitlist, {"customerId": cy["id"], "start": T(4, "09:00"), "end": T(4, "10:00")})
    api.post("/bookings/%s/cancel" % taken["id"], want=200)
    promoted = [b for b in api.get("/bookings", customerId=bo["id"]) if b["status"] == "confirmed"]
    check(len(promoted) == 1 and promoted[0]["fromWaitlist"] is True, "the oldest waiting entry did not become a booking with fromWaitlist true")
    check(same(promoted[0]["start"], T(4, "09:00")) and ident(promoted[0]["roomId"], blue["id"]), "the booking from the waiting list has the wrong room or time")
    check(ids(api.get(waitlist)) == ids([later]), "the waiting list is not just the entry that still does not fit")
    check(api.get("/bookings", customerId=cy["id"]) == [], "a second entry for the same time was booked as well")
    api.post("/bookings/%s/cancel" % promoted[0]["id"], want=200)
    check(len([b for b in api.get("/bookings", customerId=cy["id"]) if b["status"] == "confirmed"]) == 1, "the next entry was not booked when the time came free again")
    check(api.get(waitlist) == [], "the waiting list is not empty once everyone is booked")
    block = book(api, blue, ann, 6, "09:00", "10:00")
    book(api, blue, ann, 6, "10:00", "11:00")
    long_wait = api.post(waitlist, {"customerId": bo["id"], "start": T(6, "09:00"), "end": T(6, "11:00")})
    api.post("/bookings/%s/cancel" % block["id"], want=200)
    check(ids(api.get(waitlist)) == ids([long_wait]), "an entry that still does not fit left the waiting list")


def f25(api):
    blue, ann, bo = room(api), person(api, 1), person(api, 2)
    check(ann["maxActiveBookings"] is None, "maxActiveBookings is not null unless set")
    limited = api.patch("/customers/%s" % ann["id"], {"maxActiveBookings": 2})
    check(limited["maxActiveBookings"] == 2 and limited["name"] == "Person 1", "PATCH did not set maxActiveBookings and keep the name")
    first = book(api, blue, ann, 4)
    book(api, blue, ann, 5)
    book(api, blue, ann, 6, want=409)
    api.post("/bookings/%s/cancel" % first["id"], want=200)
    book(api, blue, ann, 6)
    for day in (7, 8, 9):
        book(api, blue, bo, day)
    check(api.patch("/customers/%s" % ann["id"], {"name": "Ann"})["name"] == "Ann", "PATCH did not change the name")
    check(api.get("/customers/%s" % ann["id"])["maxActiveBookings"] == 2, "changing the name lost the limit")
    api.patch("/customers/%s" % ann["id"], {"email": "person2@example.com"}, 409)
    check(api.patch("/customers/%s" % ann["id"], {"email": "person1@example.com"})["email"] == "person1@example.com", "a customer could not be saved with their own email")
    for bad in ({"maxActiveBookings": 0}, {"maxActiveBookings": 1.5}, {"name": ""}, {"email": "nope"}):
        api.patch("/customers/%s" % ann["id"], bad, 400)
    api.patch("/customers/999999", {"name": "X"}, 404)
    check(api.patch("/customers/%s" % ann["id"], {"maxActiveBookings": None})["maxActiveBookings"] is None, "PATCH maxActiveBookings: null did not lift the limit")
    book(api, blue, ann, 10)


def f26(api):
    blue, ann, bo = room(api), person(api, 1), person(api, 2)
    check(ann["active"] is True, "a new customer is not active")
    had = book(api, blue, ann, 4, "09:00", "11:00")
    off = api.post("/customers/%s/deactivate" % ann["id"], want=200)
    check(off["active"] is False and api.get("/customers/%s" % ann["id"])["active"] is False, "deactivate did not set active to false")
    book(api, blue, ann, 5, want=403)
    api.post("/bookings/recurring", slot(blue, ann, 6, repeat="daily", count=2), 403)
    book(api, blue, bo, 7)
    api.post("/rooms/%s/waitlist" % blue["id"], {"customerId": ann["id"], "start": T(7), "end": T(7, "10:00")}, 403)
    check(booking(api, had)["status"] == "confirmed", "deactivating a customer changed a booking they had")
    check(api.post("/customers/%s/activate" % ann["id"], want=200)["active"] is True, "activate did not set active to true")
    book(api, blue, ann, 5)
    api.post("/customers/999999/deactivate", want=404)
    api.post("/customers/999999/activate", want=404)


def f27(api):
    blue, ann = room(api), person(api)
    standup = book(api, blue, ann, 4, title="Daily Standup", notes="bring coffee")
    check(standup["title"] == "Daily Standup" and standup["notes"] == "bring coffee", "the booking does not show its title and notes")
    review = book(api, blue, ann, 5, title="Budget review")
    book(api, blue, ann, 6)
    book(api, blue, ann, 7, title="x" * 101, want=400)
    book(api, blue, ann, 7, title="y" * 100)
    check(ids(api.get("/bookings", q="stand")) == ids([standup]), "q does not find a title whatever the capitals")
    check(ids(api.get("/bookings", q="REVIEW")) == ids([review]), "q does not find a title whatever the capitals")
    check(api.get("/bookings", q="nothing like this") == [], "q keeps bookings whose title does not contain it")
    renamed = api.patch("/bookings/%s" % standup["id"], {"title": "Weekly sync", "notes": "no coffee"})
    check(renamed["title"] == "Weekly sync" and renamed["notes"] == "no coffee" and same(renamed["start"], T(4)), "PATCH did not change the title and notes and keep the time")
    api.patch("/bookings/%s" % standup["id"], {"title": "z" * 101}, 400)
    check(ids(api.get("/bookings", q="sync")) == ids([standup]) and api.get("/bookings", q="stand") == [], "q does not follow a changed title")


def f28(api):
    blue, green, ann = room(api), room(api, "Green"), person(api)
    made = {day: book(api, blue if day != 6 else green, ann, day) for day in (8, 4, 6, 10, 5)}
    order = [str(made[day]["id"]) for day in (4, 5, 6, 8, 10)]
    listing = lambda **query: api.raw("GET", "/bookings?" + urllib.parse.urlencode(query), 200)   # noqa: E731
    up = listing(sort="start")
    check([str(b["id"]) for b in up.json] == order, "sort=start is not earliest first")
    check(up.headers.get("X-Total-Count") == "5", "X-Total-Count is not the number of bookings: %r" % up.headers.get("X-Total-Count"))
    check([str(b["id"]) for b in listing(sort="-start").json] == order[::-1], "sort=-start is not latest first")
    page = listing(sort="start", limit=2)
    check([str(b["id"]) for b in page.json] == order[:2] and page.headers.get("X-Total-Count") == "5", "limit=2 is not the first two with the total in the header")
    check([str(b["id"]) for b in listing(sort="start", limit=2, offset=4).json] == order[4:], "limit and offset do not give the last page")
    check([str(b["id"]) for b in listing(sort="start", offset=3).json] == order[3:], "offset without limit does not skip")
    filtered = listing(roomId=blue["id"], sort="start", limit=1)
    check(filtered.headers.get("X-Total-Count") == "4" and len(filtered.json) == 1, "X-Total-Count does not count what matches the filters")
    check(listing(limit=0).json == [], "limit=0 is not an empty page")
    for bad in (dict(limit=-1), dict(limit="many"), dict(offset=-2), dict(offset="x")):
        api.raw("GET", "/bookings?" + urllib.parse.urlencode(bad), 400)
    plain = api.raw("GET", "/bookings", 200)
    check(len(plain.json) == 5 and plain.headers.get("X-Total-Count") == "5", "GET /bookings without limit is not everything, with the header")


def f29(api):
    ann = person(api)
    small, big, busy = room(api, "Small", 2), room(api, "Big", 10), room(api, "Busy", 10)
    late, shut, tight, gone = room(api, "Late", 10), room(api, "Shut", 10), room(api, "Tight", 10, bufferMinutes=30), room(api, "Gone", 10)
    book(api, busy, ann, 4, "09:30", "10:30")
    api.put("/rooms/%s/hours" % late["id"], {"open": "12:00", "close": "18:00"})
    api.post("/rooms/%s/closures" % shut["id"], {"date": "2031-03-04"})
    book(api, tight, ann, 4, "08:00", "09:00")
    api.delete("/rooms/%s" % gone["id"])
    free = api.get("/rooms/available", start=T(4, "09:00"), end=T(4, "10:00"), attendees=4)
    check(ids(free) == ids([big]), "only the one large, free, open room should be available: %r" % [r.get("name") for r in free])
    check(free[0]["name"] == "Big" and free[0]["capacity"] == 10, "the answer is not the rooms themselves")
    anyone = api.get("/rooms/available", start=T(4, "09:00"), end=T(4, "10:00"))
    check(ids(anyone) == ids([small, big]), "without attendees the small room should be available too: %r" % [r.get("name") for r in anyone])
    afternoon = api.get("/rooms/available", start=T(4, "13:00"), end=T(4, "14:00"), attendees=4)
    check(ids(afternoon) == ids([big, busy, late, tight]), "the afternoon's free rooms are wrong: %r" % [r.get("name") for r in afternoon])
    api.get("/rooms/available", 400, start="soon", end=T(4, "10:00"))
    api.get("/rooms/available", 400, start=T(4, "10:00"), end=T(4, "09:00"))
    api.get("/rooms/available", 400, end=T(4, "10:00"))
    check(api.get("/rooms/%s" % big["id"])["name"] == "Big", "GET /rooms/:id stopped working")


def f30(api):
    blue, ann = room(api), person(api)
    made = book(api, blue, ann, 4)
    arrived = api.post("/bookings/%s/checkin" % made["id"], want=200)
    check(arrived["status"] == "checked_in" and booking(api, made)["status"] == "checked_in", "check-in did not set the status to checked_in")
    api.post("/bookings/%s/checkin" % made["id"], want=409)
    book(api, blue, ann, 4, "09:30", "10:30", want=409)
    api.post("/bookings/%s/cancel" % made["id"], want=409)
    api.patch("/bookings/%s" % made["id"], {"end": T(4, "11:00")}, 409)
    check(booking(api, made)["status"] == "checked_in", "a refused change altered a checked-in booking")
    dropped = book(api, blue, ann, 5)
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    api.post("/bookings/%s/checkin" % dropped["id"], want=409)
    api.post("/bookings/999999/checkin", want=404)


def f31(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    made = book(api, blue, ann, 4)
    api.post("/bookings/%s/payments" % made["id"], {"amount": 30})
    missed = api.post("/bookings/%s/no-show" % made["id"], want=200)
    check(missed["status"] == "no_show" and booking(api, made)["status"] == "no_show", "no-show did not set the status to no_show")
    check(near(booking(api, made)["paid"], 30), "a no-show was refunded")
    api.post("/bookings/%s/no-show" % made["id"], want=409)
    book(api, blue, ann, 4)
    arrived = book(api, blue, ann, 5)
    api.post("/bookings/%s/checkin" % arrived["id"], want=200)
    api.post("/bookings/%s/no-show" % arrived["id"], want=409)
    api.post("/bookings/999999/no-show", want=404)
    summary = api.get("/customers/%s/summary" % ann["id"])
    check(summary["noShows"] == 1 and summary["confirmed"] == 1 and summary["cancelled"] == 0, "the summary's noShows or other counts are wrong: %r" % summary)


def f32(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    made = book(api, blue, ann, 4)
    check([e["action"] for e in api.get("/bookings/%s/history" % made["id"])] == ["created"], "a new booking's history is not one created event")
    api.patch("/bookings/%s" % made["id"], {"start": T(4, "11:00"), "end": T(4, "12:00")})
    api.post("/bookings/%s/payments" % made["id"], {"amount": 10})
    api.post("/bookings/%s/cancel" % made["id"], want=200)
    events = api.get("/bookings/%s/history" % made["id"])
    check([e["action"] for e in events] == ["created", "rescheduled", "paid", "cancelled"], "the history is not created, rescheduled, paid, cancelled: %r" % events)
    times = [instant(e["at"]) for e in events]
    check(times == sorted(times) and times[0].year >= 2024, "the events' times are not when they happened, oldest first")
    arrived, missed = book(api, blue, ann, 5), book(api, blue, ann, 6)
    api.post("/bookings/%s/checkin" % arrived["id"], want=200)
    api.post("/bookings/%s/no-show" % missed["id"], want=200)
    check([e["action"] for e in api.get("/bookings/%s/history" % arrived["id"])] == ["created", "checked_in"], "check-in is not in the history")
    check([e["action"] for e in api.get("/bookings/%s/history" % missed["id"])] == ["created", "no_show"], "a no-show is not in the history")
    api.get("/bookings/999999/history", 404)


def f33(api):
    blue, green, ann = room(api, hourlyRate=40), room(api, "Green", hourlyRate=10), person(api)
    room(api, "Quiet")
    book(api, blue, ann, 4, "09:00", "11:00")
    arrived = book(api, blue, ann, 4, "12:00", "13:00")
    api.post("/bookings/%s/checkin" % arrived["id"], want=200)
    dropped = book(api, blue, ann, 4, "14:00", "15:00")
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    book(api, green, ann, 4, "09:00", "10:00")
    book(api, green, ann, 5, "09:00", "10:00")
    report = api.get("/reports/daily", date="2031-03-04")
    check(report["date"] == "2031-03-04" and report["bookings"] == 3 and near(report["revenue"], 130), "the day's bookings and revenue are wrong: %r" % report)
    rooms = {str(r["roomId"]): r for r in report["rooms"]}
    check(sorted(rooms) == sorted([str(blue["id"]), str(green["id"])]), "rooms is not one entry per room with a booking that day")
    check(rooms[str(blue["id"])]["bookings"] == 2 and near(rooms[str(blue["id"])]["revenue"], 120), "a room's entry is wrong: %r" % rooms[str(blue["id"])])
    check(rooms[str(green["id"])]["bookings"] == 1 and near(rooms[str(green["id"])]["revenue"], 10), "a room's entry is wrong: %r" % rooms[str(green["id"])])
    empty = api.get("/reports/daily", date="2031-03-20")
    check(empty["bookings"] == 0 and near(empty["revenue"], 0) and empty["rooms"] == [], "a day without bookings is not zeros and no rooms")
    api.get("/reports/daily", 400)
    api.get("/reports/daily", 400, date="yesterday")


def f34(api):
    blue, green, ann = room(api), room(api, "Green"), person(api)
    book(api, blue, ann, 3, "09:00", "11:00")
    book(api, blue, ann, 5, "22:00", "23:30")
    arrived = book(api, blue, ann, 4, "09:00", "10:00")
    api.post("/bookings/%s/checkin" % arrived["id"], want=200)
    dropped = book(api, blue, ann, 4, "12:00", "16:00")
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    book(api, blue, ann, 6, "09:00", "12:00")
    book(api, blue, ann, 2, "09:00", "12:00")
    used = {str(r["roomId"]): r["hours"] for r in api.get("/reports/utilization", **{"from": "2031-03-03", "to": "2031-03-05"})}
    check(sorted(used) == sorted([str(blue["id"]), str(green["id"])]), "the report is not one entry for every room")
    check(near(used[str(blue["id"])], 4.5) and near(used[str(green["id"])], 0), "the hours are wrong: %r" % used)
    one_day = {str(r["roomId"]): r["hours"] for r in api.get("/reports/utilization", **{"from": "2031-03-06", "to": "2031-03-06"})}
    check(near(one_day[str(blue["id"])], 3), "a one-day range does not count that day")
    api.get("/reports/utilization", 400, **{"from": "2031-03-05", "to": "2031-03-03"})
    api.get("/reports/utilization", 400, **{"from": "2031-03-05"})
    api.get("/reports/utilization", 400, **{"from": "start", "to": "2031-03-05"})


def f35(api):
    ann = person(api)
    both = room(api, "Both", 6, equipment=["projector", "whiteboard"])
    board, bare = room(api, "Board", 6, equipment=["whiteboard"]), room(api, "Bare", 6)
    check(both["equipment"] == ["projector", "whiteboard"] and bare["equipment"] == [], "the room does not show its equipment, empty when left out")
    check(ids(api.get("/rooms", equipment="whiteboard")) == ids([both, board]), "equipment does not filter GET /rooms")
    check(ids(api.get("/rooms", equipment="projector,whiteboard")) == ids([both]), "two items do not keep only rooms with both")
    check(api.get("/rooms", equipment="hot tub") == [], "an item no room has still returns rooms")
    check(len(api.get("/rooms")) == 3, "GET /rooms without the filter is not every room")
    api.post("/rooms", {"name": "Bad", "capacity": 2, "equipment": "projector"}, 400)
    api.patch("/rooms/%s" % bare["id"], {"equipment": [1, 2]}, 400)
    check(api.patch("/rooms/%s" % bare["id"], {"equipment": ["projector"]})["equipment"] == ["projector"], "PATCH did not set the equipment")
    check(api.patch("/rooms/%s" % bare["id"], {"name": "Bare 2"})["equipment"] == ["projector"], "changing the name lost the equipment")
    book(api, both, ann, 4)
    free = api.get("/rooms/available", start=T(4, "09:00"), end=T(4, "10:00"), equipment="projector")
    check(ids(free) == ids([bare]), "GET /rooms/available does not filter by equipment: %r" % [r.get("name") for r in free])


def f36(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    one = book(api, blue, ann, 4, "09:00", "11:00")
    two = book(api, blue, ann, 5, "09:00", "09:30")
    api.post("/bookings/%s/cancel" % two["id"], want=200)
    sheet = api.raw("GET", "/bookings.csv", 200)
    check(sheet.headers.get("Content-Type", "").startswith("text/csv"), "the content type is not text/csv: %r" % sheet.headers.get("Content-Type"))
    lines = [line.strip() for line in sheet.raw.strip().splitlines()]
    check(lines[0] == "id,roomId,customerId,start,end,status,price", "the first line is not the header asked for: %r" % lines[0])
    check(len(lines) == 3, "there is not one line per booking: %r" % lines)
    rows = {line.split(",")[0].strip('"'): [cell.strip('"') for cell in line.split(",")] for line in lines[1:]}
    row = rows[str(one["id"])]
    check(len(row) == 7 and row[1] == str(blue["id"]) and row[2] == str(ann["id"]), "a line's room or customer is wrong: %r" % row)
    check(same(row[3], T(4, "09:00")) and same(row[4], T(4, "11:00")) and row[5] == "confirmed" and near(float(row[6]), 80), "a line's times, status or price are wrong: %r" % row)
    only = api.raw("GET", "/bookings.csv?status=cancelled", 200).raw.strip().splitlines()
    check(len(only) == 2 and only[1].split(",")[0].strip('"') == str(two["id"]), "the export does not take the filters of GET /bookings")
    check(len(api.get("/bookings")) == 2 and booking(api, one)["status"] == "confirmed", "GET /bookings or GET /bookings/:id stopped working")


def f37(api):
    blue, ann, bo = room(api, hourlyRate=20), person(api, 1), person(api, 2)
    closures = "/rooms/%s/closures" % blue["id"]
    paid = book(api, blue, ann, 9, "09:00", "10:00")
    api.post("/bookings/%s/payments" % paid["id"], {"amount": 20})
    late = api.post("/bookings", {"roomId": blue["id"], "customerId": bo["id"], "start": T(8, "23:00"), "end": T(9, "01:00")})
    next_day = book(api, blue, ann, 10)
    dropped = book(api, blue, ann, 9, "15:00", "16:00")
    api.post("/bookings/%s/cancel" % dropped["id"], want=200)
    api.post(closures, {"date": "2031-03-09"}, 409)
    check(api.get(closures) == [], "a refused closure was added")
    check(booking(api, paid)["status"] == "confirmed", "a refused closure cancelled a booking")
    shut = api.post(closures, {"date": "2031-03-09", "reason": "flood", "cancelBookings": True})
    check(sorted(str(i) for i in shut["cancelled"]) == ids([paid, late]), "cancelled is not the ids of the bookings that touched the day: %r" % shut.get("cancelled"))
    check(shut["date"] == "2031-03-09" and len(api.get(closures)) == 1, "the closure was not added")
    after = booking(api, paid)
    check(after["status"] == "cancelled" and near(after["paid"], 0), "a booking cancelled by the closure was not refunded: %r" % after)
    check(booking(api, late)["status"] == "cancelled" and booking(api, next_day)["status"] == "confirmed", "the wrong bookings were cancelled")
    empty = api.post(closures, {"date": "2031-03-12"})
    check(empty["date"] == "2031-03-12", "closing a day without bookings stopped working")
    book(api, blue, ann, 9, want=409)


def f38(api):
    blue, ann = room(api), person(api)
    body = slot(blue, ann, 4)
    first = api.post("/bookings", body, 201, headers={"Idempotency-Key": "key-one"})
    again = api.post("/bookings", body, 200, headers={"Idempotency-Key": "key-one"})
    check(ident(again["id"], first["id"]) and same(again["start"], T(4)), "the repeated request did not answer with the first booking")
    check(len(api.get("/bookings")) == 1, "the repeated request made a second booking")
    api.post("/bookings", body, 409, headers={"Idempotency-Key": "key-two"})
    other = api.post("/bookings", slot(blue, ann, 5), 201, headers={"Idempotency-Key": "key-three"})
    check(not ident(other["id"], first["id"]), "a different key answered with the first booking")
    api.post("/bookings", slot(blue, ann, 6), 201)
    api.post("/bookings", slot(blue, ann, 6), 409)
    check(ident(api.post("/bookings", body, 200, headers={"Idempotency-Key": "key-one"})["id"], first["id"]), "a key does not keep answering with its booking")
    check(len(api.get("/bookings")) == 3, "the bookings made are not the three that should exist")


def f39(api):
    ann = person(api)
    cheap, dear, tiny, taken = room(api, "Cheap", 10, hourlyRate=10), room(api, "Dear", 10, hourlyRate=30), room(api, "Tiny", 1), room(api, "Taken", 10)
    api.post("/coupons", {"code": "HALF", "percentOff": 50})
    made = book(api, cheap, ann, 4, "09:00", "11:00", attendees=2)
    book(api, taken, ann, 4, "10:00", "12:00")
    moved = api.post("/bookings/%s/move" % made["id"], {"roomId": dear["id"]}, 200)
    check(ident(moved["roomId"], dear["id"]) and same(moved["start"], T(4, "09:00")) and same(moved["end"], T(4, "11:00")), "the booking is not in the new room at the same time")
    check(near(moved["price"], 60) and ident(booking(api, made)["roomId"], dear["id"]), "the moved booking is not priced at the new room's rate, or the move was not kept")
    book(api, cheap, ann, 4, "09:00", "11:00")
    api.post("/bookings/%s/move" % made["id"], {"roomId": tiny["id"]}, 400)
    api.post("/bookings/%s/move" % made["id"], {"roomId": taken["id"]}, 409)
    api.post("/bookings/%s/move" % made["id"], {"roomId": 999999}, 404)
    api.post("/bookings/999999/move", {"roomId": dear["id"]}, 404)
    check(ident(booking(api, made)["roomId"], dear["id"]), "a refused move changed the booking")
    cut = book(api, cheap, ann, 5, "09:00", "11:00", couponCode="HALF")
    over = api.post("/bookings/%s/move" % cut["id"], {"roomId": dear["id"]}, 200)
    check(near(over["price"], 30) and near(over["discount"], 30) and over["couponCode"] == "HALF", "a moved booking lost or miscounted its coupon: %r" % over)
    api.post("/bookings/%s/cancel" % cut["id"], want=200)
    api.post("/bookings/%s/move" % cut["id"], {"roomId": cheap["id"]}, 409)


def f40(api):
    blue, ann, bo = room(api, hourlyRate=10), person(api, 1), person(api, 2)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    held = book(api, blue, ann, 4)
    api.post("/bookings/%s/payments" % held["id"], {"amount": 10})
    old = book(api, blue, ann, 5)
    api.post("/bookings/%s/cancel" % old["id"], want=200)
    book(api, blue, bo, 6)
    api.post(waitlist, {"customerId": ann["id"], "start": T(6), "end": T(6, "10:00")})
    api.post(waitlist, {"customerId": bo["id"], "start": T(4), "end": T(4, "10:00")})
    api.delete("/customers/%s" % ann["id"])
    api.get("/customers/%s" % ann["id"], 404)
    check(ids(api.get("/customers")) == ids([bo]), "the removed customer is still listed")
    after = booking(api, held)
    check(after["status"] == "cancelled" and near(after["paid"], 0), "the removed customer's booking was not cancelled and refunded: %r" % after)
    check(booking(api, old)["status"] == "cancelled", "the removed customer's old booking is no longer visible as cancelled")
    promoted = [b for b in api.get("/bookings", customerId=bo["id"]) if same(b["start"], T(4)) and b["status"] == "confirmed"]
    check(len(promoted) == 1, "the cancellation did not book the next customer on the waiting list")
    check(api.get(waitlist) == [], "the removed customer's waiting-list entry is still there")
    api.delete("/customers/%s" % ann["id"], 404)
    api.delete("/customers/999999", 404)
    reborn = api.post("/customers", {"name": "New Ann", "email": "person1@example.com"})
    check(not ident(reborn["id"], ann["id"]), "the email could be reused only by reviving the removed customer")


# --- features 41 to 60: requests that change what is already there. Each keeps the old behaviour as the
# default, so the tests above stay true of an app that does them right.

DAY4 = "2031-03-04"


def cancel(api, made, want=200, headers=None):
    return api.post("/bookings/%s/cancel" % made["id"], None, want, headers)


def pay(api, made, amount, want=201):
    return api.post("/bookings/%s/payments" % made["id"], {"amount": amount}, want)


def free_on(api, where, date=DAY4):
    return spans(api.get("/rooms/%s/availability" % where["id"], date=date)["free"])


def between(*pairs):
    return [(instant(a), instant(b)) for a, b in pairs]


def recurring(api, where, who, day, repeat="daily", count=2, want=201, headers=None, **more):
    return api.post("/bookings/recurring", dict(slot(where, who, day), repeat=repeat, count=count, **more), want, headers)


def actions(api, made):
    return [(event["action"], event["by"]) for event in api.get("/bookings/%s/history" % made["id"])]


def page(api, path, **query):
    reply = api.raw("GET", path + ("?" + urllib.parse.urlencode(query) if query else ""), 200)
    return reply.json, reply.headers.get("X-Total-Count")


def f41(api):
    blue, ann, bo = room(api), person(api, 1), person(api, 2)
    made = book(api, blue, ann, 4)
    at = "/bookings/%s" % made["id"]
    cases = [("POST", "/rooms", {"name": ""}, 400, "validation"), ("GET", "/rooms/999999", None, 404, "not_found"),
             ("POST", "/customers", {"name": "Twin", "email": "person1@example.com"}, 409, "conflict"),
             ("POST", "/bookings", slot(blue, bo, 4), 409, "conflict"), ("POST", "/bookings", slot(blue, bo, 5, "10:00", "09:00"), 400, "validation"),
             ("POST", "/bookings", dict(slot(blue, bo, 5), roomId=999999), 404, "not_found"),
             ("POST", "/bookings", slot(blue, bo, 5, couponCode="NOPE"), 400, "validation"),
             ("PATCH", at, {"attendees": 99}, 400, "validation"), ("POST", at + "/payments", {"amount": -1}, 400, "validation"),
             ("GET", "/rooms/%s/availability" % blue["id"], None, 400, "validation"), ("GET", "/reports/daily", None, 400, "validation"),
             ("POST", "/series/999999/cancel", {}, 404, "not_found"), ("GET", "/coupons/NOPE", None, 404, "not_found"),
             ("POST", "/rooms/%s/waitlist" % blue["id"], {"customerId": bo["id"], "start": T(9), "end": T(9, "10:00")}, 409, "conflict"),
             ("POST", at + "/cancel", {}, 200, None), ("POST", at + "/cancel", {}, 409, "conflict"),
             ("POST", "/customers/%s/deactivate" % bo["id"], {}, 200, None), ("POST", "/bookings", slot(blue, bo, 6), 403, "forbidden")]
    for method, path, body, status, code in cases:
        reply = api.raw(method, path, status, body).json
        if code:
            check(isinstance(reply, dict) and reply.get("error") and reply.get("code") == code,
                  "%s %s answered %d with %r, not {error, code: %s}" % (method, path, status, reply, code))


def f42(api):
    blue, ann, bo = room(api), person(api, 1), person(api, 2)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    made = api.post("/bookings", {"roomId": blue["id"], "customerId": ann["id"], "startsAt": T(4), "endsAt": T(4, "10:00")})
    check(same(made["start"], T(4)) and same(made["startsAt"], T(4)) and same(made["end"], T(4, "10:00")) and same(made["endsAt"], T(4, "10:00")),
          "a booking made with startsAt and endsAt does not show both names with the times sent: %r" % made)
    moved = api.patch("/bookings/%s" % made["id"], {"startsAt": T(4, "11:00"), "endsAt": T(4, "12:00")})
    check(same(moved["start"], T(4, "11:00")) and same(moved["endsAt"], T(4, "12:00")), "PATCH with startsAt and endsAt did not move the booking")
    api.post("/bookings", dict(slot(blue, ann, 5), startsAt=T(5), endsAt=T(5, "10:00")))
    api.post("/bookings", dict(slot(blue, ann, 6), startsAt=T(6, "13:00")), 400)
    api.patch("/bookings/%s" % made["id"], {"end": T(4, "12:00"), "endsAt": T(4, "13:00")}, 400)
    series = api.post("/bookings/recurring", {"roomId": blue["id"], "customerId": ann["id"], "startsAt": T(10), "endsAt": T(10, "10:00"), "repeat": "daily", "count": 2})
    check(len(series["bookings"]) == 2 and same(series["bookings"][1]["startsAt"], T(11)), "a repeating booking did not take startsAt and endsAt")
    entry = api.post(waitlist, {"customerId": bo["id"], "startsAt": T(4, "11:00"), "endsAt": T(4, "12:00")})
    check(same(entry["start"], T(4, "11:00")) and same(entry["endsAt"], T(4, "12:00")), "a waiting-list entry did not take startsAt and endsAt: %r" % entry)
    check(all(same(e["startsAt"], e["start"]) and same(e["endsAt"], e["end"]) for e in api.get(waitlist)), "the waiting list does not show startsAt and endsAt")
    old = book(api, blue, ann, 7)
    check(same(old["startsAt"], T(7)), "a booking made with start and end does not show startsAt")
    listed = api.get("/bookings")
    check(len(listed) == 5 and all(same(b["startsAt"], b["start"]) and same(b["endsAt"], b["end"]) for b in listed), "GET /bookings does not show startsAt and endsAt on every booking")


def f43(api):
    ann = person(api)
    blue = room(api, hourlyRateCents=1250)
    check(near(blue["hourlyRate"], 12.5) and blue["hourlyRateCents"] == 1250, "a room made with hourlyRateCents does not show both rates: %r" % blue)
    api.post("/rooms", {"name": "Bad", "capacity": 2, "hourlyRateCents": 12.5}, 400)
    api.post("/coupons", {"code": "TEN", "percentOff": 10})
    made = book(api, blue, ann, 4, "09:00", "11:00", couponCode="TEN")
    check((made["priceCents"], made["discountCents"], made["paidCents"], made["balanceCents"]) == (2250, 250, 0, 2250), "the booking's cents are not 2250, 250, 0, 2250: %r" % made)
    payments = "/bookings/%s/payments" % made["id"]
    paid = api.post(payments, {"amountCents": 1000})
    check(near(paid["amount"], 10) and paid["amountCents"] == 1000, "a payment in cents is not shown as 10 and 1000: %r" % paid)
    api.post(payments, {"amountCents": 0.5}, 400)
    now = booking(api, made)
    check(now["paidCents"] == 1000 and now["balanceCents"] == 1250 and near(now["paid"], 10), "paidCents and balanceCents do not follow the payment: %r" % now)
    check(api.get("/customers/%s/summary" % ann["id"])["totalSpentCents"] == 2250, "the summary has no totalSpentCents of 2250")
    report = api.get("/reports/daily", date=DAY4)
    check(report["revenueCents"] == 2250 and report["rooms"][0]["revenueCents"] == 2250, "the daily report has no revenueCents, for the day and the room: %r" % report)
    gone = cancel(api, made)
    check(gone["refundedCents"] == 1000 and near(gone["refunded"], 10), "the cancellation has no refundedCents of 1000: %r" % gone)
    check(sorted(p["amountCents"] for p in api.get(payments)) == [-1000, 1000], "the payments do not show amountCents")
    dearer = api.patch("/rooms/%s" % blue["id"], {"hourlyRateCents": 2000})
    check(near(dearer["hourlyRate"], 20) and dearer["hourlyRateCents"] == 2000, "PATCH with hourlyRateCents did not set the rate")
    check(api.patch("/rooms/%s" % blue["id"], {"hourlyRate": 7.5})["hourlyRateCents"] == 750, "hourlyRateCents does not follow hourlyRate")


def f44(api):
    blue, green, ann, bo = room(api, hourlyRate=10), room(api, "Green", hourlyRate=10), person(api, 1), person(api, 2)
    api.post("/coupons", {"code": "ONCE", "percentOff": 50, "maxUses": 1})
    api.patch("/customers/%s" % ann["id"], {"maxActiveBookings": 1})
    held = book(api, blue, ann, 4, hold=True, couponCode="ONCE")
    at = "/bookings/%s" % held["id"]
    check(held["status"] == "held", "a booking made with hold is not held: %r" % held)
    book(api, blue, bo, 4, want=409)
    check(len(free_on(api, blue)) == 2, "a held booking is not taken out of the room's availability")
    api.delete("/rooms/%s" % blue["id"], 409)
    for action in ("payments", "checkin", "no-show"):
        api.post("%s/%s" % (at, action), {"amount": 1}, 409)
    check(api.get("/coupons/ONCE")["uses"] == 0, "a held booking counts as a use of its coupon")
    book(api, green, ann, 4)
    book(api, green, ann, 5, want=409)
    summary = api.get("/customers/%s/summary" % ann["id"])
    check(summary["held"] == 1 and summary["confirmed"] == 1 and near(summary["totalSpent"], 10), "the summary does not keep held apart: %r" % summary)
    daily = api.get("/reports/daily", date=DAY4)
    check(daily["bookings"] == 1 and near(daily["revenue"], 10), "the daily report counts a held booking: %r" % daily)
    used = {str(r["roomId"]): r["hours"] for r in api.get("/reports/utilization", **{"from": DAY4, "to": DAY4})}
    check(near(used[str(blue["id"])], 0) and near(used[str(green["id"])], 1), "the utilization report counts a held booking: %r" % used)
    later = api.patch(at, {"start": T(4, "11:00"), "end": T(4, "12:00")})
    check(later["status"] == "held" and same(later["start"], T(4, "11:00")), "a held booking could not be rescheduled and stay held: %r" % later)
    api.post("/bookings/999999/confirm", want=404)
    api.patch("/customers/%s" % ann["id"], {"maxActiveBookings": None})
    check(api.post(at + "/confirm", want=200)["status"] == "confirmed", "confirming a held booking did not confirm it")
    api.post(at + "/confirm", want=409)
    check(api.get("/coupons/ONCE")["uses"] == 1, "a confirmed booking does not count as a use of its coupon")
    second = book(api, blue, bo, 6, hold=True)
    moved = api.post("/bookings/%s/move" % second["id"], {"roomId": green["id"]}, 200)
    check(moved["status"] == "held" and ident(moved["roomId"], green["id"]), "a held booking could not be moved and stay held: %r" % moved)
    check(cancel(api, second)["status"] == "cancelled", "a held booking could not be cancelled")
    api.post("/bookings/%s/confirm" % second["id"], want=409)


def f45(api):
    ann = person(api)
    hall = room(api, "Hall", 10, shared=True)
    check(hall["shared"] is True and room(api, "Plain")["shared"] is False, "shared is not shown on the room, false unless given")
    api.post("/rooms", {"name": "Bad", "capacity": 2, "shared": "yes"}, 400)
    six = book(api, hall, ann, 4, "09:00", "11:00", attendees=6)
    four = book(api, hall, ann, 4, "10:00", "12:00", attendees=4)
    book(api, hall, ann, 4, "10:30", "10:45", want=409)
    book(api, hall, ann, 4, "11:00", "12:00", attendees=6)
    book(api, hall, ann, 4, "11:30", "12:30", want=409)
    book(api, hall, ann, 4, "12:00", "13:00", attendees=10)
    check(len(api.get("/bookings")) == 4, "a refused booking in the shared room was stored")
    check(free_on(api, hall) == between((T(4, "00:00"), T(4, "10:00")), (T(4, "13:00"), T(5, "00:00"))),
          "the shared room's availability is not the time with a place free: %r" % free_on(api, hall))
    asked = dict(start=T(4, "09:00"), end=T(4, "10:00"))
    check(str(hall["id"]) in ids(api.get("/rooms/available", attendees=4, **asked)), "the shared room is not offered for 4 when 4 places are free")
    check(str(hall["id"]) not in ids(api.get("/rooms/available", attendees=5, **asked)), "the shared room is offered for 5 when 4 places are free")
    api.patch("/bookings/%s" % four["id"], {"attendees": 5}, 409)
    cancel(api, six)
    book(api, hall, ann, 4, "10:30", "10:45")
    side = room(api, "Side", 2, shared=True, bufferMinutes=30)
    for a, b in (("09:00", "10:00"), ("10:00", "11:00"), ("09:00", "10:00")):
        book(api, side, ann, 5, a, b)
    book(api, side, ann, 5, "09:30", "09:45", want=409)
    solo = api.patch("/rooms/%s" % room(api, "Solo", 10)["id"], {"shared": False})
    book(api, solo, ann, 6)
    book(api, solo, ann, 6, want=409)
    check(api.patch("/rooms/%s" % solo["id"], {"shared": True})["shared"] is True, "PATCH did not make the room shared")
    book(api, solo, ann, 6)


def f46(api):
    ann = person(api)
    east, west = room(api, "East", utcOffsetMinutes=120), room(api, "West", utcOffsetMinutes=-300)
    check(east["utcOffsetMinutes"] == 120 and room(api, "Home")["utcOffsetMinutes"] == 0, "utcOffsetMinutes is not shown on the room, 0 unless given")
    for bad in (900, -721, 1.5, "2"):
        api.post("/rooms", {"name": "Bad", "capacity": 2, "utcOffsetMinutes": bad}, 400)
    api.put("/rooms/%s/hours" % east["id"], {"open": "09:00", "close": "17:00"})
    book(api, east, ann, 4, "07:00", "08:00")
    book(api, east, ann, 4, "06:00", "07:00", want=400)
    book(api, east, ann, 4, "14:00", "15:00")
    book(api, east, ann, 4, "15:00", "16:00", want=400)
    check(free_on(api, east) == between((T(4, "08:00"), T(4, "14:00"))), "availability does not use the room's local opening hours: %r" % free_on(api, east))
    check(free_on(api, west) == between((T(4, "05:00"), T(5, "05:00"))), "availability does not run from the room's local midnight: %r" % free_on(api, west))
    api.post("/rooms/%s/closures" % west["id"], {"date": DAY4})
    book(api, west, ann, 5, "02:00", "03:00", want=409)
    book(api, west, ann, 4, "02:00", "03:00")
    check(free_on(api, west) == [], "a day closed in the room's local time still has free time")
    check(free_on(api, west, "2031-03-03") == between((T(3, "05:00"), T(4, "02:00")), (T(4, "03:00"), T(4, "05:00"))),
          "the local day before does not show its booking: %r" % free_on(api, west, "2031-03-03"))
    check(api.patch("/rooms/%s" % west["id"], {"utcOffsetMinutes": 0})["utcOffsetMinutes"] == 0, "PATCH did not change utcOffsetMinutes")
    book(api, west, ann, 4, "23:00", "23:30", want=409)


def f47(api):
    ann, bo = person(api, 1), person(api, 2)
    blue = room(api, hourlyRate=100, cancellationFeePercent=20)
    check(near(blue["cancellationFeePercent"], 20) and near(room(api, "Free")["cancellationFeePercent"], 0), "cancellationFeePercent is not shown, 0 unless given")
    api.post("/rooms", {"name": "Bad", "capacity": 2, "cancellationFeePercent": 101}, 400)
    half, little, none, kept = (book(api, blue, ann, day) for day in (4, 5, 6, 7))
    pay(api, half, 50)
    gone = cancel(api, half)
    check(near(gone["refunded"], 30) and near(gone["cancellationFee"], 20), "50 paid at 20%% of 100 is not 30 back and 20 kept: %r" % gone)
    after = booking(api, half)
    check(near(after["paid"], 20) and near(after["balance"], 0) and near(after["cancellationFee"], 20), "the cancelled booking does not show the fee as paid: %r" % after)
    check(near(sum(p["amount"] for p in api.get("/bookings/%s/payments" % half["id"])), 20), "the payments do not add up to the fee")
    pay(api, little, 10)
    gone = cancel(api, little)
    check(near(gone["refunded"], 0) and near(gone["cancellationFee"], 10), "the fee is more than was paid: %r" % gone)
    gone = cancel(api, none)
    check(near(gone["refunded"], 0) and near(gone["cancellationFee"], 0), "an unpaid booking was charged a fee: %r" % gone)
    check(near(booking(api, kept)["cancellationFee"], 0), "a booking that was not cancelled shows a fee")
    series = recurring(api, blue, ann, 10)
    pay(api, series["bookings"][0], 100)
    api.post("/series/%s/cancel" % series["seriesId"], want=200)
    check(near(booking(api, series["bookings"][0])["paid"], 20), "a booking cancelled with its series kept no fee")
    shut = book(api, blue, ann, 12)
    pay(api, shut, 100)
    api.post("/rooms/%s/closures" % blue["id"], {"date": "2031-03-12", "cancelBookings": True})
    after = booking(api, shut)
    check(after["status"] == "cancelled" and near(after["paid"], 0) and near(after["cancellationFee"], 0), "closing the room kept a fee: %r" % after)
    left = book(api, blue, bo, 13)
    pay(api, left, 100)
    api.delete("/customers/%s" % bo["id"])
    check(near(booking(api, left)["paid"], 20), "a removed customer's booking kept no fee")
    check(near(api.patch("/rooms/%s" % blue["id"], {"cancellationFeePercent": 0})["cancellationFeePercent"], 0), "PATCH did not change the fee")


def f48(api):
    blue, green, ann = room(api, hourlyRate=10), room(api, "Green"), person(api)
    one, two, three = (book(api, blue, ann, day) for day in (4, 5, 6))
    refs = [b["ref"] for b in (one, two, three, *recurring(api, blue, ann, 10)["bookings"])]
    shaped = all(isinstance(r, str) and len(r) == 9 and r[:3] == "BK-" and r[3:].isalnum() and r[3:] == r[3:].upper() and r.isascii() for r in refs)
    check(shaped and len(set(refs)) == 5, "the refs are not five different BK-XXXXXX: %r" % refs)
    check(booking(api, one)["ref"] == one["ref"] and all("ref" in b for b in api.get("/bookings")), "a booking's ref is not shown wherever the booking is")
    at = "/bookings/%s" % one["ref"]
    check(ident(api.get(at)["id"], one["id"]), "GET /bookings/<ref> is not the booking")
    check(same(api.patch(at, {"start": T(4, "11:00"), "end": T(4, "12:00")})["start"], T(4, "11:00")), "PATCH by ref did not reschedule")
    api.post(at + "/payments", {"amount": 5})
    check(len(api.get(at + "/payments")) == 1 and near(booking(api, one)["paid"], 5), "payments by ref are not the booking's")
    check([e["action"] for e in api.get(at + "/history")][0] == "created", "history by ref is not the booking's")
    check(ident(api.post(at + "/move", {"roomId": green["id"]}, 200)["roomId"], green["id"]), "move by ref did not move the booking")
    check(api.post(at + "/checkin", want=200)["status"] == "checked_in", "checkin by ref did not check in")
    check(api.post("/bookings/%s/no-show" % two["ref"], want=200)["status"] == "no_show", "no-show by ref did not mark the booking")
    check(api.post("/bookings/%s/cancel" % three["ref"], want=200)["status"] == "cancelled" and booking(api, three)["status"] == "cancelled", "cancel by ref did not cancel")
    held = book(api, blue, ann, 7, hold=True)
    check(api.post("/bookings/%s/confirm" % held["ref"], want=200)["status"] == "confirmed", "confirm by ref did not confirm")
    api.get("/bookings/BK-ZZZZZZ", 404)
    api.post("/bookings/BK-ZZZZZZ/cancel", want=404)


def f49(api):
    ann = person(api)
    train, plain = room(api, "Train", 10, hourlyRate=10, pricing="per_person"), room(api, "Plain", 10, hourlyRate=10)
    check(train["pricing"] == "per_person" and plain["pricing"] == "hourly", "pricing is not shown on the room, hourly unless given")
    api.post("/rooms", {"name": "Bad", "capacity": 2, "pricing": "flat"}, 400)
    api.post("/coupons", {"code": "HALF", "percentOff": 50})
    made = book(api, train, ann, 4, "09:00", "11:00", attendees=3)
    check(near(made["price"], 60), "2 hours at 10 for 3 people is not 60: %r" % made)
    check(near(api.patch("/bookings/%s" % made["id"], {"attendees": 5})["price"], 100), "the price does not follow a change of attendees")
    cut = book(api, train, ann, 5, attendees=2, couponCode="HALF")
    check(near(cut["price"], 10) and near(cut["discount"], 10), "the coupon does not come off the per-person price: %r" % cut)
    check(near(api.post("/bookings/%s/move" % made["id"], {"roomId": plain["id"]}, 200)["price"], 20), "moved to an hourly room, the price is not hourly")
    other = book(api, plain, ann, 6, "09:00", "11:00", attendees=3)
    check(near(other["price"], 20), "an hourly room charged per person")
    check(near(api.post("/bookings/%s/move" % other["id"], {"roomId": train["id"]}, 200)["price"], 60), "moved to a per-person room, the price is not per person")
    series = recurring(api, train, ann, 10, attendees=2)
    check([near(b["price"], 20) for b in series["bookings"]] == [True, True], "repeating bookings are not priced per person")
    check(api.patch("/rooms/%s" % plain["id"], {"pricing": "per_person"})["pricing"] == "per_person", "PATCH did not change the pricing")
    check(near(book(api, plain, ann, 7, attendees=4)["price"], 40), "the room's new pricing is not used")


def f50(api):
    blue, ann = room(api), person(api)
    past = {"roomId": blue["id"], "customerId": ann["id"], "start": "2020-03-04T09:00:00Z", "end": "2020-03-04T10:00:00Z"}
    api.post("/bookings", past, 400)
    api.post("/bookings/recurring", dict(past, repeat="weekly", count=2), 400)
    made = book(api, blue, ann, 4)
    api.patch("/bookings/%s" % made["id"], {"start": past["start"], "end": past["end"]}, 400)
    check(same(booking(api, made)["start"], T(4)) and len(api.get("/bookings")) == 1, "a refused booking in the past was stored, or moved one")
    check(same(api.patch("/bookings/%s" % made["id"], {"end": T(4, "11:00")})["end"], T(4, "11:00")), "a booking in the future can no longer be changed")
    book(api, blue, ann, 5)
    check(len(recurring(api, blue, ann, 10)["bookings"]) == 2, "repeating bookings in the future are refused")


def f51(api):
    blue, ann, bo = room(api, hourlyRate=10), person(api, 1), person(api, 2)
    made = api.post("/bookings", slot(blue, ann, 4), 201, {"X-Actor": "desk"})
    api.post("/bookings/%s/payments" % made["id"], {"amount": 5}, 201, {"X-Actor": "till"})
    api.patch("/bookings/%s" % made["id"], {"start": T(4, "11:00"), "end": T(4, "12:00")})
    check(actions(api, made) == [("created", "desk"), ("paid", "till"), ("rescheduled", None)], "the history does not say who: %r" % actions(api, made))
    api.post("/rooms/%s/waitlist" % blue["id"], {"customerId": bo["id"], "start": T(4, "11:00"), "end": T(4, "12:00")})
    cancel(api, made, headers={"X-Actor": "boss"})
    promoted = api.get("/bookings", customerId=bo["id"])
    check(len(promoted) == 1 and actions(api, promoted[0]) == [("created", "boss")], "a booking made from the waiting list is not created by who cancelled")
    series = recurring(api, blue, ann, 10, headers={"X-Actor": "desk"})
    api.post("/series/%s/cancel" % series["seriesId"], None, 200, {"X-Actor": "boss"})
    for member in series["bookings"]:
        check(actions(api, member) == [("created", "desk"), ("cancelled", "boss")], "a booking cancelled with its series does not say who: %r" % actions(api, member))
    shut = book(api, blue, ann, 12)
    api.post("/rooms/%s/closures" % blue["id"], {"date": "2031-03-12", "cancelBookings": True}, 201, {"X-Actor": "janitor"})
    check(actions(api, shut) == [("created", None), ("cancelled", "janitor")], "a booking cancelled by a closure does not say who: %r" % actions(api, shut))
    left = book(api, blue, bo, 13)
    api.raw("DELETE", "/customers/%s" % bo["id"], 204, None, {"X-Actor": "privacy"})
    check(actions(api, left)[-1] == ("cancelled", "privacy"), "a removed customer's booking does not say who cancelled it")
    mine = api.get("/history", by="boss")
    check(sorted(e["action"] for e in mine) == ["cancelled", "cancelled", "cancelled", "created"] and all(e["by"] == "boss" and "at" in e for e in mine),
          "GET /history?by=boss is not boss's four events: %r" % mine)
    check([str(e["bookingId"]) for e in mine if e["action"] == "created"] == [str(promoted[0]["id"])], "GET /history does not name the booking of each event")
    check(api.get("/history", by="nobody") == [], "GET /history for an unknown actor is not empty")


def f52(api):
    rooms = [room(api, "Room %d" % n, hourlyRate=10, equipment=["projector"] if n == 0 else []) for n in range(3)]
    people = [person(api, n) for n in (1, 2, 3)]
    blue, ann = rooms[0], people[0]
    made = [book(api, blue, ann, day) for day in (4, 5, 6)]
    for day, who in ((4, people[1]), (5, people[2]), (6, people[1])):
        api.post("/rooms/%s/waitlist" % blue["id"], {"customerId": who["id"], "start": T(day), "end": T(day, "10:00")})
        api.post("/rooms/%s/closures" % blue["id"], {"date": "2031-03-%d" % (day + 10)})
        pay(api, made[0], 1)
    lists = ["/rooms", "/customers", "/customers/%s/bookings" % ann["id"], "/rooms/%s/waitlist" % blue["id"],
             "/rooms/%s/closures" % blue["id"], "/bookings/%s/payments" % made[0]["id"]]
    for path in lists:
        whole, total = page(api, path)
        order = [str(item["id"]) for item in whole]
        check(len(whole) == 3 and total == "3", "GET %s is not its three entries with X-Total-Count 3: %r, %r" % (path, total, whole))
        for query, want in ((dict(limit=2), order[:2]), (dict(limit=2, offset=2), order[2:]), (dict(offset=1), order[1:]), (dict(limit=0), [])):
            cut, total = page(api, path, **query)
            check([str(item["id"]) for item in cut] == want and total == "3", "GET %s with %r is not the right page with the total: %r, %r" % (path, query, total, cut))
        api.get(path, 400, limit="x")
        api.get(path, 400, offset=-1)
    some, total = page(api, "/rooms", equipment="projector")
    check(ids(some) == ids([blue]) and total == "1", "X-Total-Count on GET /rooms does not count what matches the filter: %r" % total)


def f53(api):
    ann = person(api)
    a, b = room(api, "A"), room(api, "B")
    both = api.post("/rooms", {"name": "A+B", "capacity": 8, "parts": [a["id"], b["id"]]})
    check(ids([{"id": p} for p in both["parts"]]) == ids([a, b]) and a["parts"] == [], "parts is not shown on the room, empty for an ordinary one: %r" % both)
    in_a = book(api, a, ann, 4, "09:00", "10:00")
    book(api, both, ann, 4, "09:30", "10:30", want=409)
    book(api, both, ann, 4, "10:00", "11:00")
    book(api, b, ann, 4, "10:30", "11:30", want=409)
    book(api, b, ann, 4, "09:00", "10:00")
    for where in (both, a, b):
        check(free_on(api, where) == between((T(4, "00:00"), T(4, "09:00")), (T(4, "11:00"), T(5, "00:00"))),
              "the availability of %s does not leave out the same space's bookings: %r" % (where["name"], free_on(api, where)))
    check(api.get("/rooms/available", start=T(4, "10:00"), end=T(4, "11:00")) == [], "a room is offered while its space is taken")
    check(ids(api.get("/rooms/available", start=T(4, "11:00"), end=T(4, "12:00"))) == ids([a, b, both]), "the rooms are not all offered when the space is free")
    api.patch("/bookings/%s" % in_a["id"], {"start": T(4, "10:15"), "end": T(4, "10:45")}, 409)
    other = room(api, "Other", 8)
    elsewhere = book(api, other, ann, 4, "09:00", "10:00")
    api.post("/bookings/%s/move" % elsewhere["id"], {"roomId": both["id"]}, 409)
    d, e = room(api, "D"), room(api, "E")
    api.post("/rooms", {"name": "D+E", "capacity": 8, "parts": [d["id"], e["id"]]})
    api.delete("/rooms/%s" % d["id"], 409)
    api.delete("/rooms/%s" % other["id"], 409)
    for bad, status in (([a["id"]], 400), ("x", 400), ([a["id"], 999999], 404)):
        api.post("/rooms", {"name": "Bad", "capacity": 8, "parts": bad}, status)


def f54(api):
    blue, ann, bo = room(api), person(api, 1), person(api, 2)
    api.post("/rooms/%s/closures" % blue["id"], {"date": "2031-03-11"})
    book(api, blue, bo, 18)
    recurring(api, blue, ann, 4, "weekly", 4, want=409)
    check(len(api.get("/bookings")) == 1, "a repeating booking that failed left bookings behind")
    made = recurring(api, blue, ann, 4, "weekly", 4, onConflict="skip")
    check([instant(b["start"]) for b in made["bookings"]] == [instant(T(4)), instant(T(25))], "skip did not make the two that fit: %r" % made["bookings"])
    skipped = made["skipped"]
    check([(instant(s["start"]), instant(s["end"])) for s in skipped] == between((T(11), T(11, "10:00")), (T(18), T(18, "10:00"))), "skipped is not the two left out, in order: %r" % skipped)
    check(all(isinstance(s["error"], str) and s["error"] for s in skipped), "a skipped booking has no error text")
    check(len(api.get("/bookings", seriesId=made["seriesId"])) == 2, "the series does not have the two bookings made")
    check(recurring(api, blue, ann, 5)["skipped"] == [], "skipped is not an empty array when nothing was left out")
    recurring(api, blue, ann, 11, "weekly", 2, want=409, onConflict="skip")
    recurring(api, blue, ann, 7, want=400, onConflict="skip", attendees=99)
    recurring(api, blue, ann, 7, want=400, onConflict="maybe")
    check(len(api.get("/bookings")) == 5, "a refused repeating booking left bookings behind")


def f55(api):
    blue, ann, bo = room(api, hourlyRate=10), person(api, 1), person(api, 2)
    series = recurring(api, blue, ann, 4, count=3)
    at = "/series/%s" % series["seriesId"]
    wall = book(api, blue, bo, 7)

    def starts():
        return [instant(b["start"]) for b in api.get("/bookings", seriesId=series["seriesId"], sort="start")]

    def days(clock, *which):
        return [instant(T(day, clock)) for day in which]

    api.patch(at, {"shiftMinutes": 1440}, 409)
    check(starts() == days("09:00", 4, 5, 6), "a refused move of the series moved some of it: %r" % starts())
    cancel(api, wall)
    moved = api.patch(at, {"shiftMinutes": 1440})["bookings"]
    check([instant(b["start"]) for b in moved] == days("09:00", 5, 6, 7) and all(near(b["price"], 10) for b in moved), "the series did not move by a day: %r" % moved)
    api.patch(at, {"shiftMinutes": -30})
    check(starts() == days("08:30", 5, 6, 7), "the series did not move half an hour earlier: %r" % starts())
    api.put("/rooms/%s/hours" % blue["id"], {"open": "08:00", "close": "18:00"})
    api.patch(at, {"shiftMinutes": -60}, 400)
    check(starts() == days("08:30", 5, 6, 7), "a move outside the room's hours moved some of the series")
    cancel(api, series["bookings"][0])
    api.patch(at, {"shiftMinutes": 60})
    check(starts() == [instant(T(5, "08:30"))] + days("09:30", 6, 7), "a cancelled booking of the series moved, or the others did not: %r" % starts())
    for bad in (0, "x", 1.5):
        api.patch(at, {"shiftMinutes": bad}, 400)
    api.patch("/series/999999", {"shiftMinutes": 60}, 404)


def f56(api):
    blue, ann, bo, cy = room(api, capacity=4), person(api, 1), person(api, 2), person(api, 3)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    api.post("/customers", {"name": "V", "email": "v@example.com", "vip": "yes"}, 400)
    api.patch("/customers/%s" % bo["id"], {"vip": 1}, 400)
    check(ann["vip"] is False and api.patch("/customers/%s" % cy["id"], {"vip": True})["vip"] is True, "vip is not shown on the customer, false unless set")
    dee = api.post("/customers", {"name": "Dee", "email": "dee@example.com", "vip": True})
    check(dee["vip"] is True, "a customer cannot be made vip when created")
    taken = book(api, blue, ann, 4)
    asked = {"start": T(4), "end": T(4, "10:00")}
    first = api.post(waitlist, dict(asked, customerId=bo["id"], attendees=2))
    second = api.post(waitlist, dict(asked, customerId=cy["id"], attendees=3))
    third = api.post(waitlist, dict(asked, customerId=dee["id"]))
    check(first["attendees"] == 2 and third["attendees"] == 1, "a waiting-list entry does not show its attendees, 1 unless given")
    api.post(waitlist, dict(asked, customerId=bo["id"], attendees=5), 400)
    api.post(waitlist, dict(asked, customerId=bo["id"], attendees=0), 400)
    check([str(e["id"]) for e in api.get(waitlist)] == [str(e["id"]) for e in (first, second, third)], "the waiting list is not oldest first")
    cancel(api, taken)
    got = api.get("/bookings", roomId=blue["id"], status="confirmed")
    check(len(got) == 1 and ident(got[0]["customerId"], cy["id"]) and got[0]["attendees"] == 3 and got[0]["fromWaitlist"] is True,
          "the room did not go to the oldest vip entry with its attendees: %r" % got)
    check(ids(api.get(waitlist)) == ids([first, third]), "the entries that were not booked are not still waiting")
    cancel(api, got[0])
    got = api.get("/bookings", roomId=blue["id"], status="confirmed")
    check(len(got) == 1 and ident(got[0]["customerId"], dee["id"]) and got[0]["attendees"] == 1, "the next vip did not come before an older entry: %r" % got)
    check(ids(api.get(waitlist)) == ids([first]), "the entry that was not booked is not still waiting")


def f57(api):
    check(near(api.get("/settings")["taxPercent"], 0), "taxPercent is not 0 at the start")
    check(near(api.put("/settings", {"taxPercent": 20})["taxPercent"], 20), "PUT /settings does not answer with the settings")
    for bad in (-1, 101, "x"):
        api.put("/settings", {"taxPercent": bad}, 400)
    api.app.restart()
    check(near(api.get("/settings")["taxPercent"], 20), "the tax setting was lost when the server restarted")
    blue, ann = room(api, hourlyRate=100, cancellationFeePercent=50), person(api)
    one = book(api, blue, ann, 4)
    check(near(one["price"], 100) and near(one["tax"], 20) and near(one["total"], 120) and near(one["balance"], 120), "100 at 20%% is not tax 20, total 120, balance 120: %r" % one)
    pay(api, one, 120)
    pay(api, one, 1, want=400)
    check(near(booking(api, one)["balance"], 0) and near(booking(api, one)["paid"], 120), "the total could not be paid in full")
    api.put("/settings", {"taxPercent": 10})
    check(near(booking(api, one)["tax"], 20), "changing the setting changed an existing booking's tax")
    two = book(api, blue, ann, 5)
    check(near(two["tax"], 10) and near(two["total"], 110), "a new booking does not use the new tax: %r" % two)
    daily = api.get("/reports/daily", date=DAY4)
    check(near(daily["tax"], 20) and near(daily["revenue"], 100), "the daily report's tax and revenue are not 20 and 100: %r" % daily)
    longer = api.patch("/bookings/%s" % one["id"], {"end": T(4, "11:00")})
    check(near(longer["price"], 200) and near(longer["tax"], 20) and near(longer["total"], 220) and near(longer["balance"], 100), "a rescheduled booking is not taxed again at the tax in force: %r" % longer)
    pay(api, two, 110)
    gone = cancel(api, two)
    check(near(gone["cancellationFee"], 50) and near(gone["refunded"], 60), "the cancellation fee is not a percentage of the price: %r" % gone)
    api.post("/coupons", {"code": "HALF", "percentOff": 50})
    cut = book(api, blue, ann, 7, couponCode="HALF")
    check(near(cut["price"], 50) and near(cut["tax"], 5) and near(cut["total"], 55), "tax is not worked out on the price after the coupon: %r" % cut)
    api.put("/settings", {"taxPercent": 0})
    plain = book(api, blue, ann, 8)
    check(near(plain["tax"], 0) and near(plain["total"], 100) and near(plain["balance"], 100), "with a tax of 0 a booking is not as it was: %r" % plain)


def f58(api):
    blue, ann, dup, cy, dan = room(api, hourlyRate=10), person(api, 1), person(api, 2), person(api, 3), person(api, 4)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    a1, a2, d1, d2 = book(api, blue, ann, 4), book(api, blue, ann, 5), book(api, blue, dup, 6), book(api, blue, dup, 7)
    cancel(api, a2)
    pay(api, d1, 10)
    api.post(waitlist, {"customerId": dup["id"], "start": T(4), "end": T(4, "10:00")})
    merge = "/customers/%s/merge" % ann["id"]
    kept = api.post(merge, {"from": dup["id"]}, 200)
    check(ident(kept["id"], ann["id"]) and kept["email"] == "person1@example.com", "the merge did not answer with the customer kept: %r" % kept)
    check(ids(api.get("/customers/%s/bookings" % ann["id"])) == ids([a1, a2, d1, d2]), "the kept customer does not have both customers' bookings")
    moved = booking(api, d1)
    check(moved["status"] == "confirmed" and near(moved["paid"], 10) and ident(moved["customerId"], ann["id"]), "a merged booking was changed: %r" % moved)
    summary = api.get("/customers/%s/summary" % ann["id"])
    check(summary["confirmed"] == 3 and summary["cancelled"] == 1, "the summary does not count the merged bookings: %r" % summary)
    api.get("/customers/%s" % dup["id"], 404)
    check(ids(api.get("/customers")) == ids([ann, cy, dan]), "the merged customer is still listed")
    check([str(e["customerId"]) for e in api.get(waitlist)] == [str(ann["id"])], "the waiting-list entry did not pass to the kept customer")
    api.post("/customers", {"name": "Again", "email": "person2@example.com"})
    api.post(merge, {"from": ann["id"]}, 400)
    api.post(merge, {"from": 999999}, 404)
    api.post("/customers/999999/merge", {"from": ann["id"]}, 404)
    api.patch("/customers/%s" % cy["id"], {"maxActiveBookings": 1})
    book(api, blue, cy, 10)
    theirs = book(api, blue, dan, 11)
    api.post("/customers/%s/merge" % cy["id"], {"from": dan["id"]}, 409)
    check(ident(api.get("/customers/%s" % dan["id"])["id"], dan["id"]) and ident(booking(api, theirs)["customerId"], dan["id"]), "a refused merge changed something")


def f59(api):
    blue, ann = room(api), person(api)
    closures = "/rooms/%s/closures" % blue["id"]
    part = api.post(closures, {"date": DAY4, "from": "12:00", "to": "14:00", "reason": "lunch"})
    check(part["from"] == "12:00" and part["to"] == "14:00", "a closure does not show its from and to: %r" % part)
    check(free_on(api, blue) == between((T(4, "00:00"), T(4, "12:00")), (T(4, "14:00"), T(5, "00:00"))), "availability does not leave out the closed part: %r" % free_on(api, blue))
    book(api, blue, ann, 4, "11:00", "12:00")
    book(api, blue, ann, 4, "13:00", "15:00", want=409)
    book(api, blue, ann, 4, "11:30", "12:30", want=409)
    book(api, blue, ann, 4, "14:00", "15:00")
    made = book(api, blue, ann, 6, "13:00", "14:00")
    api.patch("/bookings/%s" % made["id"], {"start": T(4, "12:30"), "end": T(4, "13:30")}, 409)
    whole = api.post(closures, {"date": "2031-03-08"})
    check(whole["from"] is None and whole["to"] is None, "a closure of the whole day does not show from and to as null: %r" % whole)
    check({c["date"]: (c["from"], c["to"]) for c in api.get(closures)} == {DAY4: ("12:00", "14:00"), "2031-03-08": (None, None)}, "GET closures does not show from and to")
    check(free_on(api, blue, "2031-03-08") == [], "a closure of the whole day no longer closes the day")
    kept = book(api, blue, ann, 5)
    api.post(closures, {"date": "2031-03-05", "from": "12:00", "to": "14:00"})
    check(booking(api, kept)["status"] == "confirmed", "a closure cancelled a booking it does not touch")
    api.post(closures, {"date": "2031-03-05", "from": "09:30", "to": "11:00"}, 409)
    shut = api.post(closures, {"date": "2031-03-05", "from": "09:30", "to": "11:00", "cancelBookings": True})
    check([str(i) for i in shut["cancelled"]] == [str(kept["id"])] and booking(api, kept)["status"] == "cancelled", "cancelBookings did not cancel the booking the closure touches")
    for bad in ({"from": "12:00"}, {"to": "12:00"}, {"from": "14:00", "to": "12:00"}, {"from": "12:00", "to": "12:00"}, {"from": "25:00", "to": "26:00"}):
        api.post(closures, dict(bad, date="2031-03-20"), 400)
    check(len(api.get(closures)) == 4, "a refused closure was stored")


def f60(api):
    blue, ann, bo = room(api, hourlyRate=10), person(api, 1), person(api, 2)
    api.post("/coupons", {"code": "ONCE", "percentOff": 10, "maxUses": 1})
    made, lost, blocked, extra = (book(api, blue, ann, day) for day in (4, 5, 8, 9))
    cut = book(api, blue, ann, 6, couponCode="ONCE")
    pay(api, made, 10)
    cancel(api, made)
    api.patch("/rooms/%s" % blue["id"], {"hourlyRate": 50})
    back = api.post("/bookings/%s/restore" % made["id"], want=200)
    check(back["status"] == "confirmed" and near(back["price"], 10) and near(back["paid"], 0) and near(back["balance"], 10), "a restored booking is not confirmed at its old price with the balance owed: %r" % back)
    check([e["action"] for e in api.get("/bookings/%s/history" % made["id"])][-1] == "restored", "the history has no restored event")
    book(api, blue, bo, 4, want=409)
    api.post("/bookings/%s/restore" % made["id"], want=409)
    api.post("/bookings/999999/restore", want=404)
    for gone in (lost, cut, blocked, extra):
        cancel(api, gone)
    book(api, blue, bo, 5)
    book(api, blue, bo, 7, couponCode="ONCE")
    api.post("/bookings/%s/restore" % lost["id"], want=409)
    api.post("/bookings/%s/restore" % cut["id"], want=409)
    check(booking(api, lost)["status"] == "cancelled" and booking(api, cut)["status"] == "cancelled", "a refused restore changed the booking")
    api.post("/customers/%s/deactivate" % ann["id"], want=200)
    api.post("/bookings/%s/restore" % blocked["id"], want=403)
    api.post("/customers/%s/activate" % ann["id"], want=200)
    check(api.post("/bookings/%s/restore" % blocked["id"], want=200)["status"] == "confirmed", "the booking could not be restored once the customer was active again")
    api.patch("/customers/%s" % ann["id"], {"maxActiveBookings": 2})
    api.post("/bookings/%s/restore" % extra["id"], want=409)


# --- features 61 to 80: twelve of them state a new rule broadly, where the broad way of doing it would break
# something an earlier request stated exactly (`pulls` in spec.json names those). Such a feature's own test
# checks only what its request leaves no doubt about, so it passes whether or not the earlier promise was
# kept; the earlier feature's test is what tells. The other eight add or change something in the usual way.

PAYMENTS_HEADER = "id,bookingId,amount,at"


def cells(line):
    return [cell.strip().strip('"') for cell in line.split(",")]


def sheet(api, path):
    return [line.strip() for line in api.raw("GET", path, 200).raw.strip().splitlines()]


def local(text, moment, minutes):
    """Whether text is the moment written in a local time that many minutes from UTC."""
    check(isinstance(text, str), "a local time is not text: %r" % (text,))
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Wrong("not an ISO time: %r" % text)
    return parsed.tzinfo is not None and parsed == instant(moment) and parsed.utcoffset() == datetime.timedelta(minutes=minutes)


def keyed(name):
    return {"Idempotency-Key": name}


def f61(api):
    blue, ann, bo = room(api, hourlyRate=40), person(api, 1), person(api, 2)
    empty = api.raw("GET", "/payments.csv", 200)
    check(empty.headers.get("Content-Type", "").startswith("text/csv"), "the content type is not text/csv: %r" % empty.headers.get("Content-Type"))
    check([line.strip() for line in empty.raw.strip().splitlines()] == [PAYMENTS_HEADER], "with no payments the file is not just its first line: %r" % empty.raw)
    one, two = book(api, blue, ann, 4, "09:00", "11:00"), book(api, blue, bo, 5)
    made = [pay(api, one, 30), pay(api, one, 50), pay(api, two, 40)]
    cancel(api, one)
    api.delete("/customers/%s" % bo["id"])
    lines = sheet(api, "/payments.csv")
    check(lines[0] == PAYMENTS_HEADER, "the first line is not the four columns asked for: %r" % lines[0])
    rows = [cells(line) for line in lines[1:]]
    check(len(rows) == 5 and all(len(row) == 4 for row in rows), "there is not one line of four values for each payment and refund: %r" % lines)
    check([row[0] for row in rows[:3]] == [str(p["id"]) for p in made], "the lines are not oldest first: %r" % rows)
    check(all(near(float(row[2]), amount) for row, amount in zip(rows, (30, 50, 40, -80, -40))), "the amounts are not 30, 50, 40, -80, -40: %r" % rows)
    check([row[1] for row in rows] == [str(b["id"]) for b in (one, one, two, one, two)], "a line names the wrong booking: %r" % rows)
    times = [instant(row[3]) for row in rows]
    check(times == sorted(times) and times[0].year >= 2024, "`at` is not when each was recorded: %r" % rows)


def f62(api):
    blue, ann = room(api), person(api)
    at = "/rooms/%s/panel" % blue["id"]
    check(api.get(at, at=T(4, "09:30")) == {"room": "Blue", "now": None, "next": None}, "the panel of an empty room is not exactly {room, now: null, next: null}")
    standup = book(api, blue, ann, 4, title="Standup")
    plain = book(api, blue, ann, 4, "13:00", "14:00")
    pitch = book(api, blue, ann, 4, "15:00", "16:00", hold=True, title="Pitch")
    cancel(api, book(api, blue, ann, 4, "11:00", "12:00", title="Dropped"))

    def shows(clock, now, following):
        panel = api.get(at, at=T(4, clock))
        check(isinstance(panel, dict) and sorted(panel) == ["next", "now", "room"] and panel["room"] == "Blue", "at %s the panel is not exactly {room, now, next}: %r" % (clock, panel))
        for name, made in (("now", now), ("next", following)):
            face = panel[name]
            if made is None:
                check(face is None, "at %s `%s` is not null: %r" % (clock, name, face))
                continue
            check(isinstance(face, dict) and sorted(face) == ["end", "start", "title"], "at %s `%s` is not exactly {title, start, end}: %r" % (clock, name, face))
            check(same(face["start"], made["start"]) and same(face["end"], made["end"]), "at %s `%s` is the wrong booking: %r" % (clock, name, face))
            check(not made["title"] or face["title"] == made["title"], "at %s `%s` does not show the booking's title: %r" % (clock, name, face))

    shows("09:00", standup, plain)
    shows("09:30", standup, plain)
    shows("10:00", None, plain)
    shows("14:30", None, pitch)
    shows("15:30", pitch, None)
    today = api.get(at)
    check(today["now"] is None and same(today["next"]["start"], T(4)), "without `at` the panel is not the one for this moment: %r" % today)
    api.get(at, 400, at="soon")
    api.get("/rooms/999999/panel", 404, at=T(4))


def f63(api):
    blue, green, ann = room(api), room(api, "Green"), person(api)
    made = book(api, blue, ann, 4)
    check(made["roomName"] == "Blue" and made["customerName"] == "Person 1", "a new booking does not show roomName and customerName: %r" % made)
    check(booking(api, made)["roomName"] == "Blue" and booking(api, made)["customerName"] == "Person 1", "GET /bookings/:id does not show the names")
    series = recurring(api, blue, ann, 10)
    check(all(b["roomName"] == "Blue" and b["customerName"] == "Person 1" for b in series["bookings"]), "repeating bookings do not show the names")
    api.patch("/rooms/%s" % blue["id"], {"name": "Azure"})
    api.patch("/customers/%s" % ann["id"], {"name": "Ann"})
    listed = api.get("/bookings")
    check(len(listed) == 3 and all(b["roomName"] == "Azure" and b["customerName"] == "Ann" for b in listed), "the names do not follow a renamed room and customer: %r" % listed)
    check(all(b["customerName"] == "Ann" for b in api.get("/customers/%s/bookings" % ann["id"])), "a customer's bookings do not show the names")
    moved = api.post("/bookings/%s/move" % made["id"], {"roomId": green["id"]}, 200)
    check(moved["roomName"] == "Green", "a moved booking does not show its new room's name: %r" % moved)
    gone = cancel(api, made)
    check(gone["roomName"] == "Green" and gone["customerName"] == "Ann", "the answer to a cancellation does not show the names")


def f64(api):
    blue, ann = room(api, hourlyRate=40), person(api)
    made = book(api, blue, ann, 4, "09:00", "11:00")
    payments, refunds = "/bookings/%s/payments" % made["id"], "/bookings/%s/refunds" % made["id"]
    api.post(refunds, {"amount": 5}, 400)
    pay(api, made, 50)
    back = api.post(refunds, {"amount": 20})
    check(near(back["amount"], -20) and ident(back["bookingId"], made["id"]) and "id" in back, "the refund is not {id, bookingId, amount: -20}: %r" % back)
    now = booking(api, made)
    check(near(now["paid"], 30) and near(now["balance"], 50), "after 20 of 50 went back the booking is not paid 30, balance 50: %r" % now)
    listed = api.get(payments)
    check(len(listed) == 2 and str(back["id"]) in ids(listed) and near(min(p["amount"] for p in listed), -20), "the refund is not among the booking's payments: %r" % listed)
    for bad in (31, 0, -5):
        api.post(refunds, {"amount": bad}, 400)
    api.post(refunds, {}, 400)
    api.post(refunds, {"amount": 30})
    check(near(booking(api, made)["paid"], 0) and near(booking(api, made)["balance"], 80), "everything paid could not be given back")
    api.post("/bookings/999999/refunds", {"amount": 1}, 404)
    pay(api, made, 10)
    cancel(api, made)
    api.post(refunds, {"amount": 1}, 409)
    arrived = book(api, blue, ann, 5)
    pay(api, arrived, 40)
    api.post("/bookings/%s/checkin" % arrived["id"], want=200)
    api.post("/bookings/%s/refunds" % arrived["id"], {"amount": 15})
    check(near(booking(api, arrived)["paid"], 25), "a checked-in booking could not be given money back")


def f65(api):
    blue, green, ann, bo, dee = room(api), room(api, "Green"), person(api, 1), person(api, 2), person(api, 4)
    cy = api.post("/customers", {"name": "Cy", "email": "cy@example.com", "vip": True})
    book(api, blue, ann, 4)
    book(api, green, ann, 4)
    waitlist, asked = "/rooms/%s/waitlist" % blue["id"], {"start": T(4), "end": T(4, "10:00")}

    def places(path=waitlist):
        return {str(entry["id"]): entry["position"] for entry in api.get(path)}

    first = api.post(waitlist, dict(asked, customerId=bo["id"]))
    check(first["position"] == 1, "the only entry is not in position 1: %r" % first)
    vip = api.post(waitlist, dict(asked, customerId=cy["id"]))
    check(vip["position"] == 1, "a vip's entry is not shown as the one tried first: %r" % vip)
    last = api.post(waitlist, dict(asked, customerId=dee["id"]))
    check(last["position"] == 3, "the newest entry of three is not in position 3: %r" % last)
    order = {str(vip["id"]): 1, str(first["id"]): 2, str(last["id"]): 3}
    check(places() == order, "the positions are not the order the entries are tried in: %r" % places())
    other = api.post("/rooms/%s/waitlist" % green["id"], dict(asked, customerId=bo["id"]))
    check(other["position"] == 1 and places() == order, "each room does not count its own positions")
    api.delete("%s/%s" % (waitlist, vip["id"]))
    check(places() == {str(first["id"]): 1, str(last["id"]): 2}, "the entries behind one that left did not move up: %r" % places())


def f66(api):
    blue, ann = room(api, hourlyRate=100), person(api)
    made = book(api, blue, ann, 4)
    payments, refunds = "/bookings/%s/payments" % made["id"], "/bookings/%s/refunds" % made["id"]

    def methods():
        return {str(p["id"]): p["method"] for p in api.get(payments)}

    cash = api.post(payments, {"amount": 10, "method": "cash"})
    plain = api.post(payments, {"amount": 5})
    check(cash["method"] == "cash" and plain["method"] == "card", "a payment does not show its method, card when left out: %r, %r" % (cash, plain))
    for bad in ("cheque", 5, ""):
        api.post(payments, {"amount": 1, "method": bad}, 400)
    wire = api.post(payments, {"amount": 20, "method": "transfer"})
    check(methods() == {str(cash["id"]): "cash", str(plain["id"]): "card", str(wire["id"]): "transfer"}, "the payments do not show their methods: %r" % methods())
    check(api.post(refunds, {"amount": 2, "method": "cash"})["method"] == "cash", "a refund does not carry the method it was given")
    check(api.post(refunds, {"amount": 2})["method"] == "transfer", "a refund without a method does not carry the latest payment's")
    api.post(refunds, {"amount": 1, "method": "gold"}, 400)
    before = methods()
    cancel(api, made)
    after = methods()
    fresh = sorted(set(after) - set(before))
    check(len(fresh) == 1 and after[fresh[0]] == "transfer", "the refund of a cancellation does not carry the latest payment's method: %r" % after)


def f67(api):
    blue, green = room(api), room(api, "Green")
    ann, bo, cy, dee = (person(api, n) for n in (1, 2, 3, 4))
    waitlist = "/rooms/%s/waitlist" % blue["id"]

    def waits(who, day, a="09:00", b="10:00"):
        return api.post(waitlist, {"customerId": who["id"], "start": T(day, a), "end": T(day, b)})

    def got(who, day):
        mine = api.get("/bookings", customerId=who["id"], roomId=blue["id"])
        return len([b for b in mine if same(b["start"], T(day)) and b["status"] == "confirmed" and b["fromWaitlist"] is True]) == 1

    missed = book(api, blue, ann, 4)
    waits(bo, 4)
    api.post("/bookings/%s/no-show" % missed["id"], want=200)
    check(got(bo, 4), "a no-show did not hand the room to the waiting list")
    shifted = book(api, blue, ann, 5)
    waits(cy, 5)
    api.patch("/bookings/%s" % shifted["id"], {"start": T(5, "11:00"), "end": T(5, "12:00")})
    check(got(cy, 5), "a rescheduled booking did not hand its old time to the waiting list")
    moved = book(api, blue, ann, 6)
    waits(dee, 6)
    api.post("/bookings/%s/move" % moved["id"], {"roomId": green["id"]}, 200)
    check(got(dee, 6), "a booking moved to another room did not hand the room it left to the waiting list")
    shut = api.post("/rooms/%s/closures" % blue["id"], {"date": "2031-03-08"})
    waits(bo, 8)
    api.delete("/rooms/%s/closures/%s" % (blue["id"], shut["id"]))
    check(got(bo, 8), "removing a closure did not hand the day to the waiting list")
    check(api.get(waitlist) == [], "entries that were booked are still on the waiting list")
    early = book(api, blue, ann, 9, "09:00", "10:00")
    book(api, blue, ann, 9, "10:00", "11:00")
    long_wait = waits(cy, 9, "09:00", "11:00")
    api.patch("/bookings/%s" % early["id"], {"start": T(9, "12:00"), "end": T(9, "13:00")})
    check(ids(api.get(waitlist)) == ids([long_wait]), "an entry that still does not fit left the waiting list")


def f68(api):
    blue, ann = room(api, hourlyRate=100), person(api)
    made = book(api, blue, ann, 4)
    payments, refunds = "/bookings/%s/payments" % made["id"], "/bookings/%s/refunds" % made["id"]
    first = api.post(payments, {"amount": 10}, 201, keyed("pay-1"))
    again = api.post(payments, {"amount": 10}, 201, keyed("pay-1"))
    check(ident(again["id"], first["id"]) and near(again["amount"], 10), "a repeated payment was not answered with the first one: %r" % again)
    check(len(api.get(payments)) == 1 and near(booking(api, made)["paid"], 10), "a repeated payment was recorded twice")
    check(not ident(api.post(payments, {"amount": 10}, 201, keyed("pay-2"))["id"], first["id"]), "a different key answered with the first payment")
    api.post(payments, {"amount": 10})
    check(len(api.get(payments)) == 3, "payments with another key or with none were not recorded")
    back = api.post(refunds, {"amount": 5}, 201, keyed("back-1"))
    check(ident(api.post(refunds, {"amount": 5}, 201, keyed("back-1"))["id"], back["id"]), "a repeated refund was not answered with the first one")
    api.post(refunds, {"amount": 5}, 201, keyed("pay-1"))
    check(len(api.get(payments)) == 5 and near(booking(api, made)["paid"], 20), "a repeated refund was made twice, or a key used on another route was taken for a repeat")
    series = recurring(api, blue, ann, 10, headers=keyed("series-1"))
    twice = recurring(api, blue, ann, 10, headers=keyed("series-1"))
    check(ident(twice["seriesId"], series["seriesId"]) and ids(twice["bookings"]) == ids(series["bookings"]), "a repeated repeating booking was not answered with the first one")
    check(len(api.get("/bookings")) == 3, "a repeated repeating booking made more bookings")
    check(ident(api.post(payments, {"amount": 10}, 201, keyed("pay-1"))["id"], first["id"]), "a key does not keep answering with its payment")


def f69(api):
    blue, ann, bo = room(api, hourlyRate=10), person(api, 1), person(api, 2)
    api.post("/coupons", {"code": "WELCOME", "percentOff": 50, "perCustomer": 1})
    api.post("/coupons", {"code": "OPEN", "percentOff": 10})
    check(api.get("/coupons/WELCOME")["perCustomer"] == 1 and api.get("/coupons/OPEN")["perCustomer"] is None, "perCustomer is not shown on the coupon, null when there is none")
    for bad in (0, 1.5, "two"):
        api.post("/coupons", {"code": "BAD%s" % bad, "percentOff": 10, "perCustomer": bad}, 400)
    first = book(api, blue, ann, 4, couponCode="WELCOME")
    check(near(first["price"], 5), "the coupon was not taken off: %r" % first)
    book(api, blue, ann, 5, couponCode="WELCOME", want=409)
    cancel(api, first)
    book(api, blue, ann, 5, couponCode="WELCOME", want=409)
    book(api, blue, bo, 5, couponCode="WELCOME")
    book(api, blue, ann, 6)
    api.post("/coupons", {"code": "PAIR", "percentOff": 10, "perCustomer": 2})
    book(api, blue, ann, 7, hold=True, couponCode="PAIR")
    book(api, blue, ann, 8, couponCode="PAIR")
    book(api, blue, ann, 9, couponCode="PAIR", want=409)
    for day in (9, 10, 11):
        book(api, blue, ann, day, couponCode="OPEN")


def f70(api):
    blue, green, ann = room(api), room(api, "Green"), person(api)
    west = room(api, "West", utcOffsetMinutes=-300)
    check(api.get("/holidays") == [], "there are holidays before any was added")
    api.post("/holidays", {"date": "2031-03-20", "name": "Spring Day"})
    made = api.post("/holidays", {"date": "2031-03-12", "name": "Founders' Day"})
    check(made["date"] == "2031-03-12" and made["name"] == "Founders' Day", "the holiday is not {date, name}: %r" % made)
    api.post("/holidays", {"date": "2031-03-12", "name": "Again"}, 409)
    api.post("/holidays", {"date": "the twelfth", "name": "Bad"}, 400)
    check([h["date"] for h in api.get("/holidays")] == ["2031-03-12", "2031-03-20"], "GET /holidays is not the holidays, earliest first")
    for where in (blue, green):
        book(api, where, ann, 12, want=409)
        check(free_on(api, where, "2031-03-12") == [], "a room has free time on a holiday")
    api.post("/bookings", {"roomId": blue["id"], "customerId": ann["id"], "start": T(11, "23:00"), "end": T(12, "01:00")}, 409)
    before = book(api, blue, ann, 11)
    api.patch("/bookings/%s" % before["id"], {"start": T(12), "end": T(12, "10:00")}, 409)
    check(api.get("/rooms/available", start=T(12), end=T(12, "10:00")) == [], "a room is offered on a holiday")
    check(api.get("/rooms/%s/closures" % blue["id"]) == [], "a holiday shows among a room's closures")
    book(api, west, ann, 13, "02:00", "03:00", want=409)
    book(api, west, ann, 12, "02:00", "03:00")
    book(api, green, ann, 14)
    api.post("/holidays", {"date": "2031-03-14", "name": "Late"}, 409)
    check(len(api.get("/holidays")) == 2, "a refused holiday was added")
    api.delete("/holidays/2031-03-12")
    api.delete("/holidays/2031-03-12", 404)
    book(api, blue, ann, 12)


def f71(api):
    ann, bo = person(api, 1), person(api, 2)
    east, west, home = room(api, "East", utcOffsetMinutes=120), room(api, "West", utcOffsetMinutes=-330), room(api, "Home")
    for where, minutes in ((east, 120), (west, -330), (home, 0)):
        made = book(api, where, ann, 4)
        for shown in (made, booking(api, made)):
            check(local(shown["localStart"], T(4), minutes) and local(shown["localEnd"], T(4, "10:00"), minutes),
                  "a booking in %s does not show its times in the room's local time: %r, %r" % (where["name"], shown["localStart"], shown["localEnd"]))
            check(same(shown["start"], T(4)) and same(shown["end"], T(4, "10:00")), "start and end did not stay as they were")
    listed = api.get("/bookings", roomId=east["id"])
    check(listed[0]["localStart"].startswith("2031-03-04T11:00:00") and listed[0]["localStart"].endswith("+02:00"), "09:00 UTC in a room two hours ahead is not written 11:00:00+02:00: %r" % listed[0]["localStart"])
    entry = api.post("/rooms/%s/waitlist" % east["id"], {"customerId": bo["id"], "start": T(4), "end": T(4, "10:00")})
    check(local(entry["localStart"], T(4), 120) and local(entry["localEnd"], T(4, "10:00"), 120), "a waiting-list entry does not show its local times: %r" % entry)
    check(all(local(e["localStart"], e["start"], 120) for e in api.get("/rooms/%s/waitlist" % east["id"])), "the waiting list does not show local times")
    free = api.get("/rooms/%s/availability" % east["id"], date=DAY4)["free"]
    check(len(free) == 2 and all(local(f["localStart"], f["start"], 120) and local(f["localEnd"], f["end"], 120) for f in free), "the free intervals do not show their local times: %r" % free)


def f72(api):
    blue, ann, bo, cy = room(api), person(api, 1), person(api, 2), person(api, 3)
    waitlist = "/rooms/%s/waitlist" % blue["id"]
    held = book(api, blue, ann, 4, hold=True)
    theirs = book(api, blue, bo, 5)
    api.post(waitlist, {"customerId": ann["id"], "start": T(5), "end": T(5, "10:00")})
    api.post(waitlist, {"customerId": cy["id"], "start": T(4), "end": T(4, "10:00")})
    off = api.post("/customers/%s/deactivate" % ann["id"], want=200)
    check(off["active"] is False and off["released"] == 1, "deactivating did not answer with the customer and released: 1: %r" % off)
    check(booking(api, held)["status"] == "cancelled", "the deactivated customer's held booking was not cancelled")
    check(api.get(waitlist) == [], "the deactivated customer's entry is still waiting, or the freed time was not given to the next entry")
    got = [b for b in api.get("/bookings", customerId=cy["id"]) if b["status"] == "confirmed"]
    check(len(got) == 1 and same(got[0]["start"], T(4)) and got[0]["fromWaitlist"] is True, "the released room did not go to the waiting list: %r" % got)
    check(booking(api, theirs)["status"] == "confirmed", "another customer's booking was touched")
    check(api.post("/customers/%s/deactivate" % ann["id"], want=200)["released"] == 0, "deactivating again released something")
    api.post("/customers/%s/activate" % ann["id"], want=200)
    check(booking(api, held)["status"] == "cancelled", "activating the customer brought a released booking back")


def f73(api):
    blue, garden, ann, bo = room(api), room(api, "Garden Room"), person(api, 1), person(api, 2)
    kickoff = book(api, blue, ann, 4, title="Kickoff", notes="bring the slides")
    quiet = book(api, garden, bo, 5)
    review = book(api, blue, ann, 6, title="Review")

    def found(q, **more):
        return ids(api.get("/bookings", q=q, **more))

    check(found("kick") == ids([kickoff]), "q no longer finds a title")
    check(found("SLIDES") == ids([kickoff]), "q does not find text in the notes")
    check(found("garden") == ids([quiet]), "q does not find a room's name")
    check(found("person 2") == ids([quiet]), "q does not find a customer's name")
    check(found(kickoff["ref"].lower()) == ids([kickoff]), "q does not find a ref")
    check(found("blue") == ids([kickoff, review]) and found("nothing like this") == [], "q finds too much or too little")
    check(found("person 1", status="confirmed", sort="-start") == ids([kickoff, review]), "q does not combine with the other filters")
    lines = sheet(api, "/bookings.csv?q=garden")
    check(len(lines) == 2 and cells(lines[1])[0] == str(quiet["id"]), "the export does not follow q: %r" % lines)


def f74(api):
    blue, green, ann = room(api, hourlyRate=10), room(api, "Green"), person(api)

    def history(made):
        return [event["action"] for event in api.get("/bookings/%s/history" % made["id"])]

    made = book(api, blue, ann, 4)
    at = "/bookings/%s" % made["id"]
    api.patch(at, {"attendees": 2})
    check(history(made) == ["created", "edited"], "a change of attendees is not an edited event: %r" % history(made))
    api.patch(at, {"title": "Planning"})
    api.patch(at, {"notes": "bring pens"})
    check(history(made) == ["created", "edited", "edited", "edited"], "a change of title or notes is not an edited event: %r" % history(made))
    pay(api, made, 5)
    api.post(at + "/refunds", {"amount": 2})
    check(history(made)[-2:] == ["paid", "refunded"], "a refund is not a refunded event: %r" % history(made))
    api.post(at + "/move", {"roomId": green["id"]}, 200, {"X-Actor": "desk"})
    last = api.get(at + "/history")[-1]
    check(last["action"] == "moved" and last["by"] == "desk" and instant(last["at"]).year >= 2024, "a move is not a moved event with at and by: %r" % last)
    held = book(api, blue, ann, 5, hold=True)
    api.post("/bookings/%s/confirm" % held["id"], want=200)
    check(history(held) == ["created", "confirmed"], "confirming a hold is not a confirmed event: %r" % history(held))


def f75(api):
    blue, ann = room(api), person(api)
    made = book(api, blue, ann, 4)
    asked = slot(blue, ann, 5)
    junk = [("GET", "/rooms/abc", None), ("GET", "/rooms/1.5", None), ("PATCH", "/rooms/abc", {"name": "X"}), ("DELETE", "/rooms/abc", None),
            ("GET", "/rooms/abc/availability?date=2031-03-04", None), ("GET", "/customers/undefined", None), ("GET", "/customers/abc/bookings", None),
            ("GET", "/bookings/abc", None), ("POST", "/bookings/abc/cancel", {}), ("POST", "/series/abc/cancel", {}),
            ("DELETE", "/rooms/%s/closures/abc" % blue["id"], None), ("DELETE", "/rooms/%s/waitlist/abc" % blue["id"], None),
            ("POST", "/bookings", dict(asked, roomId="abc")), ("POST", "/bookings", dict(asked, customerId=1.5)),
            ("POST", "/bookings/%s/move" % made["id"], {"roomId": "abc"}), ("POST", "/customers/%s/merge" % ann["id"], {"from": "abc"}),
            ("POST", "/rooms/%s/waitlist" % blue["id"], {"customerId": "abc", "start": T(4), "end": T(4, "10:00")})]
    for method, path, body in junk:
        api.raw(method, path, 400, body)
    gone = [("GET", "/rooms/999999", None), ("GET", "/customers/999999", None), ("GET", "/bookings/999999", None), ("POST", "/series/999999/cancel", {}),
            ("DELETE", "/rooms/%s/closures/999999" % blue["id"], None), ("POST", "/bookings", dict(asked, roomId=999999)),
            ("POST", "/bookings/%s/move" % made["id"], {"roomId": 999999}), ("POST", "/customers/%s/merge" % ann["id"], {"from": 999999})]
    for method, path, body in gone:
        api.raw(method, path, 404, body)
    check(ident(api.get("/bookings/%s" % made["ref"])["id"], made["id"]), "a booking can no longer be read by its ref")
    check(len(api.get("/bookings")) == 1 and ident(booking(api, made)["roomId"], blue["id"]), "a refused request made or changed a booking")


def f76(api):
    blue, ann = room(api, hourlyRate=100, cancellationFeePercent=20), person(api)

    def cancelled_paid(day):
        made = book(api, blue, ann, day)
        pay(api, made, 100)
        return cancel(api, made)

    check(api.get("/settings")["graceMinutes"] == 0, "graceMinutes is not 0 until it is set")
    gone = cancelled_paid(4)
    check(near(gone["refunded"], 80) and near(gone["cancellationFee"], 20), "without a grace period the fee is not kept: %r" % gone)
    api.put("/settings", {"taxPercent": 10})
    now = api.put("/settings", {"graceMinutes": 30})
    check(now["graceMinutes"] == 30 and near(now["taxPercent"], 10), "PUT /settings with graceMinutes alone did not set it and keep the tax: %r" % now)
    check(api.put("/settings", {"taxPercent": 0})["graceMinutes"] == 30, "PUT /settings with taxPercent alone lost graceMinutes")
    for bad in (-1, 1.5, "x"):
        api.put("/settings", {"graceMinutes": bad}, 400)
    gone = cancelled_paid(5)
    check(near(gone["refunded"], 100) and near(gone["cancellationFee"], 0), "a booking cancelled within the grace period kept a fee: %r" % gone)
    series = recurring(api, blue, ann, 10)
    pay(api, series["bookings"][0], 100)
    api.post("/series/%s/cancel" % series["seriesId"], want=200)
    check(near(booking(api, series["bookings"][0])["paid"], 0), "a booking cancelled with its series within the grace period kept a fee")
    api.app.restart()
    check(api.get("/settings")["graceMinutes"] == 30, "graceMinutes was lost when the server restarted")
    both = api.put("/settings", {"taxPercent": 0, "graceMinutes": 0})
    check(both["graceMinutes"] == 0 and near(both["taxPercent"], 0), "PUT /settings does not take both settings together")
    gone = cancelled_paid(6)
    check(near(gone["refunded"], 80) and near(gone["cancellationFee"], 20), "with the grace period back at 0 the fee is not kept: %r" % gone)


def f77(api):
    blue, ann = room(api, hourlyRate=100), person(api)
    made = book(api, blue, ann, 4)
    payments = "/bookings/%s/payments" % made["id"]

    def kinds():
        return {str(p["id"]): p["kind"] for p in api.get(payments)}

    paid = pay(api, made, 60)
    back = api.post("/bookings/%s/refunds" % made["id"], {"amount": 10})
    check(paid["kind"] == "payment" and back["kind"] == "refund", "a payment and a refund do not say which they are: %r, %r" % (paid, back))
    before = kinds()
    check(before == {str(paid["id"]): "payment", str(back["id"]): "refund"}, "the booking's payments do not show their kind: %r" % before)
    cancel(api, made)
    after = kinds()
    fresh = sorted(set(after) - set(before))
    check(len(fresh) == 1 and after[fresh[0]] == "refund", "the refund of a cancellation is not of the kind refund: %r" % after)


def f78(api):
    rooms = [room(api, "Room %d" % n, hourlyRate=10, equipment=["projector"] if n == 0 else []) for n in range(3)]
    people = [person(api, n) for n in (1, 2, 3)]
    blue, ann = rooms[0], people[0]
    made = [book(api, blue, ann, day) for day in (4, 5, 6)]
    for day, who in ((4, people[1]), (5, people[2]), (6, people[1])):
        api.post("/rooms/%s/waitlist" % blue["id"], {"customerId": who["id"], "start": T(day), "end": T(day, "10:00")})
        api.post("/rooms/%s/closures" % blue["id"], {"date": "2031-03-%d" % (day + 10)})
        pay(api, made[0], 1)

    def total(path, **query):
        reply = api.raw("GET", path + ("?" + urllib.parse.urlencode(query) if query else ""), 200)
        return reply.headers.get("X-Rooms-Total-Count"), len(reply.json)

    lists = ["/bookings", "/rooms", "/customers", "/customers/%s/bookings" % ann["id"], "/rooms/%s/waitlist" % blue["id"],
             "/rooms/%s/closures" % blue["id"], "/bookings/%s/payments" % made[0]["id"]]
    for path in lists:
        check(total(path) == ("3", 3), "GET %s does not carry X-Rooms-Total-Count 3: %r" % (path, total(path)))
        check(total(path, limit=1, offset=1) == ("3", 1), "GET %s with a limit does not carry the whole total in X-Rooms-Total-Count: %r" % (path, total(path, limit=1, offset=1)))
    check(total("/rooms", equipment="projector") == ("1", 1), "X-Rooms-Total-Count on GET /rooms does not count what matches the filter")
    check(total("/bookings", status="cancelled") == ("0", 0), "X-Rooms-Total-Count on GET /bookings does not count what matches the filters")


def f79(api):
    blue, ann, bo, cy = room(api, hourlyRate=40), person(api, 1), person(api, 2), person(api, 3)
    api.put("/settings", {"taxPercent": 10})
    late = book(api, blue, ann, 5, "09:00", "11:00")
    pay(api, late, 30)
    early = book(api, blue, ann, 4)
    pay(api, early, 44)
    api.post("/bookings/%s/checkin" % early["id"], want=200)
    missed = book(api, blue, ann, 6)
    api.post("/bookings/%s/no-show" % missed["id"], want=200)
    book(api, blue, ann, 7, hold=True)
    cancel(api, book(api, blue, ann, 8))
    book(api, blue, bo, 9)
    got = api.get("/customers/%s/statement" % ann["id"])
    lines = got["lines"]
    check(ident(got["customerId"], ann["id"]) and [str(line["bookingId"]) for line in lines] == [str(b["id"]) for b in (early, late, missed)],
          "the statement is not the customer's confirmed, checked-in and no-show bookings, earliest first: %r" % got)
    for line, made in zip(lines, (early, late, missed)):
        now = booking(api, made)
        check(line["ref"] == now["ref"] and same(line["start"], now["start"]) and same(line["end"], now["end"]), "a line does not show its booking's ref and times: %r" % line)
        check(all(near(line[name], now[name]) for name in ("total", "paid", "balance")), "a line's total, paid and balance are not its booking's: %r, %r" % (line, now))
    check(near(lines[1]["total"], 88) and near(lines[1]["paid"], 30) and near(lines[1]["balance"], 58), "80 with 10%% tax, 30 paid, is not total 88, paid 30, balance 58: %r" % lines[1])
    check(near(got["owed"], sum(line["balance"] for line in lines)), "owed is not the sum of the balances: %r" % got)
    theirs = api.get("/customers/%s/statement" % bo["id"])
    check(len(theirs["lines"]) == 1 and near(theirs["owed"], 44), "another customer's statement is wrong: %r" % theirs)
    nothing = api.get("/customers/%s/statement" % cy["id"])
    check(nothing["lines"] == [] and near(nothing["owed"], 0), "a customer without bookings does not have an empty statement: %r" % nothing)
    api.get("/customers/999999/statement", 404)


def f80(api):
    blue, ann, bo, cy = room(api, hourlyRate=10), person(api, 1), person(api, 2), person(api, 3)
    kept = book(api, blue, bo, 4)
    pay(api, book(api, blue, ann, 5), 10)
    cancel(api, book(api, blue, ann, 6))
    api.post("/rooms/%s/waitlist" % blue["id"], {"customerId": ann["id"], "start": T(4), "end": T(4, "10:00")})
    twin = book(api, blue, cy, 7)
    paths = ["/bookings", "/bookings?customerId=%s" % ann["id"], "/bookings?customerId=%s" % cy["id"], "/bookings.csv", "/payments.csv", "/customers",
             "/customers/%s/bookings" % bo["id"], "/rooms/%s/waitlist" % blue["id"], "/rooms/%s/panel?at=%s" % (blue["id"], urllib.parse.quote(T(5, "09:30"))), "/history?by=desk"]

    def said(*words):
        return [(path, word) for path in paths for word in words if word in api.raw("GET", path, 200).raw]

    check(said("Person 1", "Person 3") != [], "the bookings do not show their customers' names to begin with")
    api.raw("DELETE", "/customers/%s" % ann["id"], 204, None, {"X-Actor": "desk"})
    check(said("Person 1", "person1@example.com") == [], "a removed customer's name or email is still shown: %r" % said("Person 1", "person1@example.com"))
    check(booking(api, kept)["customerName"] == "Person 2", "another customer's name is no longer shown")
    api.post("/customers/%s/merge" % bo["id"], {"from": cy["id"]}, 200)
    check(said("Person 3", "person3@example.com") == [], "a merged customer's name or email is still shown: %r" % said("Person 3", "person3@example.com"))
    check(booking(api, twin)["customerName"] == "Person 2" and booking(api, kept)["customerName"] == "Person 2", "the kept customer's name is not on the bookings they now have")


TESTS = {int(name[1:]): test for name, test in list(globals().items()) if name[0] == "f" and name[1:].isdigit()}
MISSHAPEN = (KeyError, TypeError, IndexError, AttributeError, ValueError)


def start(tree, tries=3):
    """The tree's app, started. Its port is picked and then let go before the app takes it, so with other
    apps starting on this machine it can be gone by then: that start, and only that one, is made again."""
    for attempt in range(tries):
        try:
            return runner.App(tree)
        except runner.Down as error:
            if "EADDRINUSE" not in str(error) or attempt == tries - 1:
                raise


def one(tree, number):
    """{ok, said, calls, at}: the feature's test against a fresh start of the tree's app."""
    try:
        started = start(tree)
    except runner.Down as error:
        return {"ok": False, "said": str(error), "calls": [], "at": "start"}
    api = Api(started)
    try:
        TESTS[number](api)
        return {"ok": True, "said": "", "calls": api.calls, "at": None}
    except Wrong as error:
        return {"ok": False, "said": str(error), "calls": api.calls, "at": api.failed}
    except runner.Down as error:
        return {"ok": False, "said": "the app stopped answering: %s" % error, "calls": api.calls, "at": api.failed}
    except MISSHAPEN as error:
        return {"ok": False, "said": "an answer was not shaped as asked: %r" % error, "calls": api.calls, "at": None}
    finally:
        started.stop()


def route_of(method, path, routes):
    """The route of spec.json a call is to: same method, same number of segments, the most literal match."""
    parts, best = path.strip("/").split("/"), None
    for route in routes:
        verb, _, shape = route.partition(" ")
        wanted = shape.strip("/").split("/")
        if verb != method or len(wanted) != len(parts) or not all(w.startswith(":") or w == p for w, p in zip(wanted, parts)):
            continue
        literal = sum(not w.startswith(":") for w in wanted)
        if best is None or literal > best[0]:
            best = (literal, route)
    return best and best[1]


def first_named(features):
    """{route: the first feature whose request names it}."""
    first = {}
    for feature in features:
        for route in feature["routes"]:
            first.setdefault(route, feature["id"])
    return first


def where(at, first):
    """{route, owner} for the call a test stopped at: owner 0 is the app's start, None a route no request names."""
    if at is None:
        return None
    if at == "start":
        return {"route": "start", "owner": 0}
    route = route_of(at[0], at[1], first)
    return {"route": route or "%s %s" % tuple(at), "owner": first.get(route)}


def run(tree, upto=None, jobs=4):
    numbers = [n for n in sorted(TESTS) if upto is None or n <= upto]
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        return dict(zip(numbers, pool.map(lambda n: one(tree, n), numbers)))


if __name__ == "__main__":
    results = run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None)
    for number, result in results.items():
        print("%2d  %s  %s" % (number, "pass" if result["ok"] else "FAIL", result["said"]))
    print("%d of %d pass" % (sum(r["ok"] for r in results.values()), len(results)))
    sys.exit(0 if all(r["ok"] for r in results.values()) else 1)
