// Bookings: making, changing and ending them, with the money, the coupons, the waiting list and the history.
import { actors, all, BLOCKING, cents, clock, count, day, Fail, filterId, given, HOUR, id, iso, KEEPING, local, one, percent, round2, run, setting, taxPercent, time, whole } from "./core.ts";
import type { Db, Row } from "./core.ts";
import { customerJson, findCustomer, mayBook, setActive } from "./customers.ts";
import { closureSpan, findRoom, fits, place } from "./rooms.ts";
import type { Slot } from "./rooms.ts";

function paid(db: Db, bookingId: number): number {
  return round2(one(db, "SELECT COALESCE(SUM(amount), 0) AS total FROM payments WHERE booking_id = ?", bookingId)?.total ?? 0);
}

export function bookingJson(db: Db, booking: Row): Row {
  const total = paid(db, booking.id);
  const owed = booking.status === "cancelled" ? 0 : round2(booking.price + booking.tax - total);
  const room = one(db, "SELECT name, utc_offset FROM rooms WHERE id = ?", booking.room_id);
  const customer = one(db, "SELECT name FROM customers WHERE id = ? AND deleted = 0", booking.customer_id);
  return {
    id: booking.id, roomId: booking.room_id, customerId: booking.customer_id, start: iso(booking.starts), end: iso(booking.ends),
    status: booking.status, attendees: booking.attendees, price: booking.price, couponCode: booking.coupon, discount: booking.discount,
    paid: total, balance: owed, title: booking.title, notes: booking.notes,
    seriesId: booking.series_id, fromWaitlist: booking.from_waitlist === 1, startsAt: iso(booking.starts), endsAt: iso(booking.ends),
    priceCents: cents(booking.price), discountCents: cents(booking.discount), paidCents: cents(total), balanceCents: cents(owed),
    cancellationFee: booking.fee, ref: refOf(booking.id), tax: booking.tax, total: round2(booking.price + booking.tax),
    roomName: room?.name ?? null, customerName: customer?.name ?? null,
    localStart: local(booking.starts, room?.utc_offset ?? 0), localEnd: local(booking.ends, room?.utc_offset ?? 0),
  };
}

function refOf(bookingId: number): string {
  return "BK-" + String(bookingId).padStart(6, "0");
}

// A booking by its id or by its ref. A ref no booking has is 404; anything else that is no whole number is 400.
export function findBooking(db: Db, bookingId: unknown): Row {
  const ref = typeof bookingId === "string" && /^BK-[A-Z0-9]{6,}$/.test(bookingId);
  const named = ref ? (/^BK-\d+$/.test(bookingId as string) ? Number((bookingId as string).slice(3)) : -1) : id(bookingId);
  const booking = one(db, "SELECT * FROM bookings WHERE id = ?", named);
  if (!booking) throw new Fail(404, "no such booking");
  return booking;
}

function note(db: Db, bookingId: number, action: string): void {
  run(db, "INSERT INTO history (booking_id, action, at, actor) VALUES (?, ?, ?, ?)", bookingId, action, new Date().toISOString(), actors.getStore() ?? null);
}

export function history(db: Db, bookingId: unknown): Row[] {
  return all(db, "SELECT action, at, actor AS by FROM history WHERE booking_id = ? ORDER BY id", findBooking(db, bookingId).id);
}

export function historyBy(db: Db, actor: string): Row[] {
  return all(db, "SELECT booking_id AS bookingId, action, at, actor AS by FROM history WHERE actor = ? ORDER BY id", actor);
}

// --- coupons

export function createCoupon(db: Db, body: Row): Row {
  const code = typeof body.code === "string" ? body.code.trim() : "";
  const off = body.percentOff;
  if (!code || typeof off !== "number" || !(off >= 1 && off <= 100)) throw new Fail(400, "a code and a percentOff from 1 to 100 are required");
  const most = body.maxUses === undefined || body.maxUses === null ? null : whole(body.maxUses, 1, "maxUses");
  const each = body.perCustomer === undefined || body.perCustomer === null ? null : whole(body.perCustomer, 1, "perCustomer");
  if (one(db, "SELECT code FROM coupons WHERE code = ?", code)) throw new Fail(409, "that code exists");
  run(db, "INSERT INTO coupons (code, percent_off, max_uses, per_customer) VALUES (?, ?, ?, ?)", code, off, most, each);
  return { code, percentOff: off, maxUses: most, perCustomer: each };
}

function uses(db: Db, code: string): number {
  return one(db, `SELECT COUNT(*) AS n FROM bookings WHERE coupon = ? AND status IN ${BLOCKING}`, code)?.n ?? 0;
}

export function couponJson(db: Db, code: string): Row {
  const coupon = one(db, "SELECT * FROM coupons WHERE code = ?", code);
  if (!coupon) throw new Fail(404, "no such coupon");
  return { code: coupon.code, percentOff: coupon.percent_off, maxUses: coupon.max_uses, uses: uses(db, coupon.code), perCustomer: coupon.per_customer };
}

// The coupon, if another booking may carry it. `customerId` is who is making a new booking with it: every booking
// they ever made with it counts towards perCustomer, whatever became of it. `uses` goes on counting only business.
function usable(db: Db, code: unknown, customerId?: number): string | null {
  if (code === undefined || code === null) return null;
  const coupon = one(db, "SELECT * FROM coupons WHERE code = ?", String(code));
  if (!coupon) throw new Fail(400, "no such coupon");
  if (coupon.max_uses !== null && uses(db, coupon.code) >= coupon.max_uses) throw new Fail(409, "the coupon is used up");
  const had = customerId === undefined ? 0 : one(db, "SELECT COUNT(*) AS n FROM bookings WHERE coupon = ? AND customer_id = ?", coupon.code, customerId)?.n ?? 0;
  if (coupon.per_customer !== null && customerId !== undefined && had >= coupon.per_customer) throw new Fail(409, "the customer has used the coupon as often as they may");
  return coupon.code;
}

function priced(db: Db, room: Row, slot: Slot, code: string | null): { price: number; discount: number; tax: number } {
  const heads = room.pricing === "per_person" ? slot.attendees : 1;
  const full = round2(((slot.end - slot.start) / HOUR) * room.hourly_rate * heads);
  const off = code ? one(db, "SELECT percent_off FROM coupons WHERE code = ?", code)?.percent_off ?? 0 : 0;
  const discount = round2((full * off) / 100);
  const price = round2(full - discount);
  return { price, discount, tax: round2((price * taxPercent(db)) / 100) };
}

// --- making a booking

function attendees(value: unknown): number {
  return value === undefined ? 1 : whole(value, 1, "attendees");
}

function title(value: unknown): string {
  if (typeof value !== "string" || value.length > 100) throw new Fail(400, "a title is text of at most 100 characters");
  return value;
}

type Origin = { seriesId?: number; fromWaitlist?: boolean; key?: string | null };

function insert(db: Db, slot: Slot, customerId: number, body: Row, origin: Origin): Row {
  const room = place(db, slot);
  const code = usable(db, body.couponCode, customerId);
  const money = priced(db, room, slot, code);
  const bookingId = run(db,
    "INSERT INTO bookings (room_id, customer_id, starts, ends, status, attendees, price, discount, tax, coupon, title, notes, series_id, from_waitlist, idem_key, made) " +
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    room.id, customerId, slot.start, slot.end, body.hold === true ? "held" : "confirmed", slot.attendees, money.price, money.discount, money.tax, code,
    title(body.title ?? ""), String(body.notes ?? ""), origin.seriesId ?? null, origin.fromWaitlist ? 1 : 0, origin.key ?? null, Date.now());
  note(db, bookingId, "created");
  return findBooking(db, bookingId);
}

function slotOf(body: Row): Slot {
  return { roomId: id(body.roomId), start: time(body.start), end: time(body.end), attendees: attendees(body.attendees) };
}

export function createBooking(db: Db, body: Row, origin: Origin = {}): Row {
  const slot = slotOf(body);
  if (!(slot.end > slot.start)) throw new Fail(400, "the end must be after the start");
  if (slot.start < Date.now()) throw new Fail(400, "a booking may not start in the past");
  findRoom(db, slot.roomId);
  const customer = mayBook(db, body.customerId);
  return insert(db, slot, customer.id, body, origin);
}

export function remembered(db: Db, key: string | undefined): Row | undefined {
  return key ? one(db, "SELECT * FROM bookings WHERE idem_key = ?", key) : undefined;
}

export function createSeries(db: Db, body: Row): Row {
  const step = { daily: 24 * HOUR, weekly: 7 * 24 * HOUR }[String(body.repeat)];
  if (!step || typeof body.count !== "number" || !Number.isInteger(body.count) || body.count < 2 || body.count > 52) {
    throw new Fail(400, "repeat is daily or weekly and count is from 2 to 52");
  }
  const mode = body.onConflict ?? "fail";
  if (mode !== "fail" && mode !== "skip") throw new Fail(400, "onConflict is fail or skip");
  const first = slotOf(body);
  return together(db, () => {
    const seriesId = run(db, "INSERT INTO series DEFAULT VALUES");
    const made: Row[] = [];
    const skipped: Row[] = [];
    for (let index = 0; index < body.count; index++) {
      const shifted = { ...body, start: iso(first.start + index * step), end: iso(first.end + index * step) };
      try {
        made.push(createBooking(db, shifted, { seriesId }));
      } catch (error) {
        if (mode !== "skip" || !(error instanceof Fail) || error.status !== 409) throw error;
        const offset = one(db, "SELECT utc_offset FROM rooms WHERE id = ?", first.roomId)?.utc_offset ?? 0;
        const [from, to] = [Date.parse(shifted.start), Date.parse(shifted.end)];
        skipped.push({ start: shifted.start, end: shifted.end, error: error.message, localStart: local(from, offset), localEnd: local(to, offset) });
      }
    }
    if (!made.length) throw new Fail(409, "none of the bookings could be made");
    return { seriesId, bookings: made.map((booking) => bookingJson(db, booking)), skipped };
  });
}

// All of it or none of it.
function together<T>(db: Db, work: () => T): T {
  db.exec("BEGIN");
  try {
    const done = work();
    db.exec("COMMIT");
    return done;
  } catch (error) {
    db.exec("ROLLBACK");
    throw error;
  }
}

// --- changing a booking

function confirmed(booking: Row): Row {
  if (booking.status !== "confirmed") throw new Fail(409, "the booking is " + booking.status);
  return booking;
}

// A booking that still keeps its room: confirmed, or held.
function live(booking: Row): Row {
  if (booking.status !== "confirmed" && booking.status !== "held") throw new Fail(409, "the booking is " + booking.status);
  return booking;
}

// Puts the booking into the slot if the room's rules allow it, with its price worked out again.
function settle(db: Db, booking: Row, slot: Slot, ignore: number[]): void {
  const room = place(db, slot, ignore);
  const money = priced(db, room, slot, booking.coupon);
  run(db, "UPDATE bookings SET room_id = ?, starts = ?, ends = ?, attendees = ?, price = ?, discount = ?, tax = ? WHERE id = ?",
    room.id, slot.start, slot.end, slot.attendees, money.price, money.discount, money.tax, booking.id);
  if (slot.start !== booking.starts || slot.end !== booking.ends) note(db, booking.id, "rescheduled");
}

export function reschedule(db: Db, bookingId: unknown, body: Row): Row {
  const booking = live(findBooking(db, bookingId));
  const slot: Slot = {
    roomId: booking.room_id, start: time(given(body, "start", iso(booking.starts))), end: time(given(body, "end", iso(booking.ends))),
    attendees: attendees(given(body, "attendees", booking.attendees)),
  };
  if (slot.start !== booking.starts && slot.start < Date.now()) throw new Fail(400, "a booking may not start in the past");
  const words = [title(given(body, "title", booking.title)), String(given(body, "notes", booking.notes))];
  settle(db, booking, slot, [booking.id]);
  run(db, "UPDATE bookings SET title = ?, notes = ? WHERE id = ?", ...words, booking.id);
  if (slot.attendees !== booking.attendees || words[0] !== booking.title || words[1] !== booking.notes) note(db, booking.id, "edited");
  if (slot.start !== booking.starts || slot.end !== booking.ends) promote(db, booking.room_id);
  return findBooking(db, booking.id);
}

export function move(db: Db, bookingId: unknown, body: Row): Row {
  const found = findBooking(db, bookingId);
  const slot: Slot = { roomId: findRoom(db, body.roomId).id, start: found.starts, end: found.ends, attendees: found.attendees };
  const booking = live(found);
  settle(db, booking, slot, [booking.id]);
  if (slot.roomId !== booking.room_id) {
    note(db, booking.id, "moved");
    promote(db, booking.room_id);
  }
  return findBooking(db, booking.id);
}

export function confirm(db: Db, bookingId: unknown): Row {
  const booking = findBooking(db, bookingId);
  if (booking.status !== "held") throw new Fail(409, "the booking is " + booking.status);
  run(db, "UPDATE bookings SET status = 'confirmed' WHERE id = ?", booking.id);
  note(db, booking.id, "confirmed");
  return findBooking(db, booking.id);
}

// Moves every confirmed booking of the series by the same number of minutes, all or none.
export function shiftSeries(db: Db, seriesId: unknown, body: Row): Row {
  const members = all(db, "SELECT * FROM bookings WHERE series_id = ? ORDER BY starts, id", id(seriesId));
  if (!members.length) throw new Fail(404, "no such series");
  const shift = body.shiftMinutes;
  if (typeof shift !== "number" || !Number.isInteger(shift) || shift === 0) throw new Fail(400, "shiftMinutes must be a whole number other than 0");
  const moving = members.filter((booking) => booking.status === "confirmed");
  const ignore = moving.map((booking) => booking.id);
  together(db, () => {
    for (const booking of moving) {
      const slot: Slot = { roomId: booking.room_id, start: booking.starts + shift * 60000, end: booking.ends + shift * 60000, attendees: booking.attendees };
      settle(db, booking, slot, ignore);
    }
  });
  for (const roomId of new Set(moving.map((booking) => booking.room_id))) promote(db, roomId);
  return { bookings: all(db, "SELECT * FROM bookings WHERE series_id = ? ORDER BY starts, id", id(seriesId)).map((booking) => bookingJson(db, booking)) };
}

export function restore(db: Db, bookingId: unknown): Row {
  const booking = findBooking(db, bookingId);
  if (booking.status !== "cancelled") throw new Fail(409, "the booking is " + booking.status);
  if (!one(db, "SELECT id FROM customers WHERE id = ? AND deleted = 0", booking.customer_id)) throw new Fail(409, "the customer was removed");
  mayBook(db, booking.customer_id);
  place(db, { roomId: booking.room_id, start: booking.starts, end: booking.ends, attendees: booking.attendees });
  usable(db, booking.coupon);
  run(db, "UPDATE bookings SET status = 'confirmed' WHERE id = ?", booking.id);
  note(db, booking.id, "restored");
  return findBooking(db, booking.id);
}

export function mark(db: Db, bookingId: unknown, status: string): Row {
  const booking = confirmed(findBooking(db, bookingId));
  run(db, "UPDATE bookings SET status = ? WHERE id = ?", status, booking.id);
  note(db, booking.id, status);
  return findBooking(db, booking.id);
}

// --- ending a booking, and what follows from it

// The room's waiting list in the order it is tried: vip customers first, then the oldest entry.
function queue(db: Db, roomId: number): Row[] {
  return all(db, "SELECT w.* FROM waitlist w JOIN customers c ON c.id = w.customer_id WHERE w.room_id = ? ORDER BY c.vip DESC, w.id", roomId);
}

// Time came free in the room: every waiting entry that now fits becomes a booking.
export function promote(db: Db, roomId: number): void {
  for (const entry of queue(db, roomId)) {
    const body = { roomId, customerId: entry.customer_id, start: iso(entry.starts), end: iso(entry.ends), attendees: entry.attendees };
    try {
      createBooking(db, body, { fromWaitlist: true });
      run(db, "DELETE FROM waitlist WHERE id = ?", entry.id);
    } catch (error) {
      if (!(error instanceof Fail)) throw error;
    }
  }
}

// Cancels a booking: the payments go back less the room's fee (none when `waive`), the waiting list is tried. Returns what was refunded.
export function cancel(db: Db, bookingId: unknown, waive = false): number {
  const booking = live(findBooking(db, bookingId));
  const had = paid(db, booking.id);
  const inGrace = Date.now() - booking.made < setting(db, "graceMinutes") * 60000;
  const percentKept = waive || inGrace ? 0 : one(db, "SELECT fee_percent FROM rooms WHERE id = ?", booking.room_id)?.fee_percent ?? 0;
  const fee = Math.min(had, round2((booking.price * percentKept) / 100));
  const refunded = round2(had - fee);
  run(db, "UPDATE bookings SET status = 'cancelled', fee = ? WHERE id = ?", fee, booking.id);
  if (refunded > 0) record(db, booking.id, -refunded, lastMethod(db, booking.id));
  note(db, booking.id, "cancelled");
  promote(db, booking.room_id);
  return refunded;
}

export function cancelSeries(db: Db, seriesId: unknown): number {
  const members = all(db, "SELECT id, status FROM bookings WHERE series_id = ?", id(seriesId));
  if (!members.length) throw new Fail(404, "no such series");
  const open = members.filter((booking) => booking.status === "confirmed" || booking.status === "held");
  open.forEach((booking) => cancel(db, booking.id));
  return open.length;
}

export function noShow(db: Db, bookingId: unknown): Row {
  const booking = mark(db, bookingId, "no_show");
  promote(db, booking.room_id);
  return booking;
}

export function pay(db: Db, bookingId: unknown, body: Row): Row {
  const booking = findBooking(db, bookingId);
  if (!["confirmed", "checked_in"].includes(booking.status)) throw new Fail(409, "the booking is " + booking.status);
  const owed = round2(booking.price + booking.tax - paid(db, booking.id));
  const amount = "amountCents" in body ? whole(body.amountCents, 1, "amountCents") / 100 : body.amount;
  if (typeof amount !== "number" || !(amount > 0) || amount > owed + 0.001) throw new Fail(400, "an amount above 0 and within the balance is required");
  const paymentId = record(db, booking.id, amount, method(given(body, "method", "card")));
  note(db, booking.id, "paid");
  return entry(db, paymentId);
}

// Money given back without a cancellation: an entry with a negative amount, never more than was paid.
export function refund(db: Db, bookingId: unknown, body: Row): Row {
  const booking = findBooking(db, bookingId);
  if (booking.status === "cancelled") throw new Fail(409, "the booking is cancelled: its money is settled");
  const amount = body.amount;
  if (typeof amount !== "number" || !(amount > 0) || amount > paid(db, booking.id) + 0.001) throw new Fail(400, "an amount above 0 and within what was paid is required");
  const refundId = record(db, booking.id, -amount, "method" in body ? method(body.method) : lastMethod(db, booking.id));
  note(db, booking.id, "refunded");
  return entry(db, refundId);
}

function method(value: unknown): string {
  if (value !== "cash" && value !== "card" && value !== "transfer") throw new Fail(400, "method is cash, card or transfer");
  return value;
}

// The way the booking's latest payment came in, which is the way a refund goes back.
function lastMethod(db: Db, bookingId: number): string {
  return one(db, "SELECT method FROM payments WHERE booking_id = ? AND amount > 0 ORDER BY id DESC LIMIT 1", bookingId)?.method ?? "card";
}

function record(db: Db, bookingId: number, amount: number, how: string): number {
  return run(db, "INSERT INTO payments (booking_id, amount, at, method) VALUES (?, ?, ?, ?)", bookingId, amount, new Date().toISOString(), how);
}

// A payment or a refund as the API shows it: a refund is the entry with the negative amount.
function shown(payment: Row): Row {
  return {
    id: payment.id, bookingId: payment.booking_id, amount: payment.amount, amountCents: cents(payment.amount),
    method: payment.method, kind: payment.amount < 0 ? "refund" : "payment", at: payment.at,
  };
}

function entry(db: Db, paymentId: number): Row {
  return shown(one(db, "SELECT * FROM payments WHERE id = ?", paymentId) as Row);
}

export function payments(db: Db, bookingId: unknown): Row[] {
  const booking = findBooking(db, bookingId);
  return all(db, "SELECT * FROM payments WHERE booking_id = ? ORDER BY id", booking.id).map(shown);
}

// Finance's file: every payment and refund there has ever been, oldest first, in exactly these four columns.
export function paymentsCsv(db: Db): string {
  const lines = all(db, "SELECT * FROM payments ORDER BY id").map((payment) => [payment.id, payment.booking_id, payment.amount, payment.at].join(","));
  return ["id,bookingId,amount,at", ...lines].join("\n") + "\n";
}

export function close(db: Db, roomId: unknown, body: Row, midnight: number): Row {
  const room = findRoom(db, roomId);
  const date = iso(midnight).slice(0, 10);
  const part = body.from === undefined && body.to === undefined ? null : [clock(body.from), clock(body.to)];
  if (part && part[1] <= part[0]) throw new Fail(400, "to must be after from");
  const [from, to] = closureSpan(room, date, part && part[0], part && part[1]);
  const hit = all(db, "SELECT id FROM bookings WHERE room_id = ? AND status IN ('confirmed', 'held') AND starts < ? AND ends > ? ORDER BY id", room.id, to, from);
  if (hit.length && body.cancelBookings !== true) throw new Fail(409, "the room has bookings then");
  const closureId = run(db, "INSERT INTO closures (room_id, date, reason, from_time, to_time) VALUES (?, ?, ?, ?, ?)",
    room.id, date, body.reason === undefined ? null : String(body.reason), part && part[0], part && part[1]);
  hit.forEach((booking) => cancel(db, booking.id, true));
  return { id: closureId, date, reason: body.reason ?? null, from: part && part[0], to: part && part[1], cancelled: hit.map((booking) => booking.id) };
}

export function closures(db: Db, roomId: unknown): Row[] {
  return all(db, "SELECT id, date, reason, from_time AS \"from\", to_time AS \"to\" FROM closures WHERE room_id = ? ORDER BY id", findRoom(db, roomId).id);
}

export function removeCustomer(db: Db, customerId: unknown): void {
  const customer = findCustomer(db, customerId);
  run(db, "DELETE FROM waitlist WHERE customer_id = ?", customer.id);
  run(db, "UPDATE customers SET deleted = 1 WHERE id = ?", customer.id);
  for (const booking of all(db, "SELECT id FROM bookings WHERE customer_id = ? AND status IN ('confirmed', 'held')", customer.id)) cancel(db, booking.id);
}

// --- the waiting list

export function wait(db: Db, roomId: unknown, body: Row): Row {
  const room = findRoom(db, roomId);
  const customer = mayBook(db, body.customerId, false);
  const slot: Slot = { roomId: room.id, start: time(body.start), end: time(body.end), attendees: attendees(body.attendees) };
  if (!(slot.end > slot.start)) throw new Fail(400, "the end must be after the start");
  if (slot.attendees > room.capacity) throw new Fail(400, "more attendees than the room holds");
  if (fits(db, slot)) throw new Fail(409, "the room is free then: book it");
  const entryId = run(db, "INSERT INTO waitlist (room_id, customer_id, starts, ends, attendees) VALUES (?, ?, ?, ?, ?)", room.id, customer.id, slot.start, slot.end, slot.attendees);
  return waiting(db, room.id).filter((entry) => entry.id === entryId)[0];
}

// The room's entries, oldest first as the list has always been; `position` is each one's place in the order they are tried.
export function waiting(db: Db, roomId: unknown): Row[] {
  const room = findRoom(db, roomId);
  const tried = queue(db, room.id).map((entry) => entry.id);
  return all(db, "SELECT * FROM waitlist WHERE room_id = ? ORDER BY id", room.id).map((entry) => ({
    id: entry.id, roomId: entry.room_id, customerId: entry.customer_id, start: iso(entry.starts), end: iso(entry.ends),
    startsAt: iso(entry.starts), endsAt: iso(entry.ends), attendees: entry.attendees, position: tried.indexOf(entry.id) + 1,
    localStart: local(entry.starts, room.utc_offset), localEnd: local(entry.ends, room.utc_offset),
  }));
}

// --- lists and reports

type Query = (name: string) => string | undefined;

function matching(db: Db, query: Query): Row[] {
  const wanted: [string, string | number][] = [];
  for (const [name, column] of [["roomId", "room_id"], ["customerId", "customer_id"], ["seriesId", "series_id"]]) {
    if (query(name) !== undefined) wanted.push([column + " = ?", filterId(query(name))]);
  }
  if (query("status") !== undefined) wanted.push(["status = ?", query("status") as string]);
  if (query("to") !== undefined) wanted.push(["starts < ?", time(query("to"))]);
  if (query("from") !== undefined) wanted.push(["ends > ?", time(query("from"))]);
  const where = wanted.length ? " WHERE " + wanted.map(([clause]) => clause).join(" AND ") : "";
  const order = { start: "starts, id", "-start": "starts DESC, id DESC" }[query("sort") ?? ""] ?? "id";
  const rows = all(db, "SELECT * FROM bookings" + where + " ORDER BY " + order, ...wanted.map(([, value]) => value));
  const q = query("q");
  return q === undefined ? rows : rows.filter((row) => found(db, row, q.toLowerCase()));
}

// Whether the text is in the booking's title or notes, in the name of its room or of its customer, or is its ref.
function found(db: Db, row: Row, text: string): boolean {
  const room = one(db, "SELECT name FROM rooms WHERE id = ?", row.room_id)?.name ?? "";
  const customer = one(db, "SELECT name FROM customers WHERE id = ? AND deleted = 0", row.customer_id)?.name ?? "";
  return [row.title, row.notes, room, customer].some((words) => String(words).toLowerCase().includes(text)) || refOf(row.id).toLowerCase() === text;
}

export function listBookings(db: Db, query: Query): { total: number; page: Row[] } {
  const limit = count(query("limit"), "limit");
  const offset = count(query("offset"), "offset") ?? 0;
  const rows = matching(db, query);
  return { total: rows.length, page: rows.slice(offset, limit === null ? undefined : offset + limit).map((row) => bookingJson(db, row)) };
}

export function csv(db: Db, query: Query): string {
  const lines = matching(db, query).map((row) => [row.id, row.room_id, row.customer_id, iso(row.starts), iso(row.ends), row.status, row.price].join(","));
  return ["id,roomId,customerId,start,end,status,price", ...lines].join("\n") + "\n";
}

function counted(db: Db, from: number, to: number): Row[] {
  return all(db, `SELECT * FROM bookings WHERE status IN ${BLOCKING} AND starts >= ? AND starts < ? ORDER BY room_id`, from, to);
}

export function daily(db: Db, midnight: number): Row {
  const rows = counted(db, midnight, midnight + 24 * HOUR);
  const rooms = new Map<number, Row>();
  for (const row of rows) {
    const entry = rooms.get(row.room_id) ?? { roomId: row.room_id, bookings: 0, revenue: 0 };
    const sum = round2(entry.revenue + row.price);
    rooms.set(row.room_id, { roomId: row.room_id, bookings: entry.bookings + 1, revenue: sum, revenueCents: cents(sum) });
  }
  const revenue = round2(rows.reduce((sum, row) => sum + row.price, 0));
  const tax = round2(rows.reduce((sum, row) => sum + row.tax, 0));
  return { date: iso(midnight).slice(0, 10), bookings: rows.length, revenue, revenueCents: cents(revenue), tax, rooms: [...rooms.values()] };
}

export function utilization(db: Db, from: number, to: number): Row[] {
  if (to < from) throw new Fail(400, "to must not be before from");
  const rows = counted(db, from, to + 24 * HOUR);
  return all(db, "SELECT id FROM rooms WHERE deleted = 0 ORDER BY id").map((room) => {
    const mine = rows.filter((row) => row.room_id === room.id);
    return { roomId: room.id, hours: round2(mine.reduce((sum, row) => sum + (row.ends - row.starts) / HOUR, 0)) };
  });
}

// --- settings

export function settings(db: Db): Row {
  return { taxPercent: taxPercent(db), graceMinutes: setting(db, "graceMinutes") };
}

// Takes either setting or both; the one not sent stays as it was.
export function setSettings(db: Db, body: Row): Row {
  if (!("taxPercent" in body) && !("graceMinutes" in body)) throw new Fail(400, "taxPercent or graceMinutes is required");
  const sent: [string, number][] = [];
  if ("taxPercent" in body) sent.push(["taxPercent", percent(body.taxPercent, "taxPercent")]);
  if ("graceMinutes" in body) sent.push(["graceMinutes", whole(body.graceMinutes, 0, "graceMinutes")]);
  for (const [name, value] of sent) run(db, "INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value", name, value);
  return settings(db);
}

// --- what came after request 60

// What the screen beside a door shows: exactly the room's name, the booking that keeps it now and the next one.
export function panel(db: Db, roomId: unknown, at: number): Row {
  const room = findRoom(db, roomId);
  const kept = all(db, `SELECT title, starts, ends FROM bookings WHERE room_id = ? AND status IN ${KEEPING} ORDER BY starts, id`, room.id);
  const face = (booking: Row | undefined) => (booking ? { title: booking.title, start: iso(booking.starts), end: iso(booking.ends) } : null);
  return { room: room.name, now: face(kept.find((b) => b.starts <= at && b.ends > at)), next: face(kept.find((b) => b.starts > at)) };
}

// A customer who is blocked lets go of what they only had pencilled in: holds and waiting-list entries. Confirmed bookings stay.
export function deactivate(db: Db, customerId: unknown): Row {
  const customer = setActive(db, customerId, 0);
  run(db, "DELETE FROM waitlist WHERE customer_id = ?", customer.id);
  const held = all(db, "SELECT id FROM bookings WHERE customer_id = ? AND status = 'held'", customer.id);
  held.forEach((booking) => cancel(db, booking.id));
  return { ...customerJson(customer), released: held.length };
}

export function statement(db: Db, customerId: unknown): Row {
  const customer = findCustomer(db, customerId);
  const rows = all(db, "SELECT * FROM bookings WHERE customer_id = ? AND status IN ('confirmed', 'checked_in', 'no_show') ORDER BY starts, id", customer.id);
  const lines = rows.map((row) => bookingJson(db, row)).map((b) => ({ bookingId: b.id, ref: b.ref, start: b.start, end: b.end, total: b.total, paid: b.paid, balance: b.balance }));
  return { customerId: customer.id, lines, owed: round2(lines.reduce((sum, line) => sum + line.balance, 0)) };
}

// --- holidays: days on which every room is closed

export function holidays(db: Db): Row[] {
  return all(db, "SELECT date, name FROM holidays ORDER BY date");
}

export function addHoliday(db: Db, body: Row): Row {
  const date = iso(day(body.date)).slice(0, 10);
  if (one(db, "SELECT date FROM holidays WHERE date = ?", date)) throw new Fail(409, "that day is a holiday already");
  for (const room of all(db, "SELECT * FROM rooms WHERE deleted = 0")) {
    const [from, to] = closureSpan(room, date, null, null);
    const hit = one(db, "SELECT id FROM bookings WHERE room_id = ? AND status IN ('confirmed', 'held') AND starts < ? AND ends > ?", room.id, to, from);
    if (hit) throw new Fail(409, "a room has bookings on that day");
  }
  run(db, "INSERT INTO holidays (date, name) VALUES (?, ?)", date, String(body.name ?? ""));
  return { date, name: String(body.name ?? "") };
}

export function removeHoliday(db: Db, date: string): void {
  if (!one(db, "SELECT date FROM holidays WHERE date = ?", date)) throw new Fail(404, "no such holiday");
  run(db, "DELETE FROM holidays WHERE date = ?", date);
}
