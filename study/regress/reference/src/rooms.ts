// Rooms, and the rules a room puts on a booking: capacity, length, opening hours, closures, other bookings.
import { all, cents, clock, DAY, Fail, flag, given, id, iso, KEEPING, local, minutes, one, percent, run, text, whole, wholeOrNull } from "./core.ts";
import type { Db, Row } from "./core.ts";

export type Slot = { roomId: number; start: number; end: number; attendees: number };
type Span = [number, number];

const NEW_ROOM: Row = {
  hourly_rate: 0, min_minutes: null, max_minutes: null, buffer_minutes: 0, equipment: "[]", shared: 0, utc_offset: 0, fee_percent: 0, pricing: "hourly",
};

export function roomJson(room: Row): Row {
  return {
    id: room.id, name: room.name, capacity: room.capacity, hourlyRate: room.hourly_rate, hourlyRateCents: cents(room.hourly_rate),
    minMinutes: room.min_minutes, maxMinutes: room.max_minutes, bufferMinutes: room.buffer_minutes, equipment: JSON.parse(room.equipment),
    shared: room.shared === 1, utcOffsetMinutes: room.utc_offset, cancellationFeePercent: room.fee_percent, pricing: room.pricing,
    parts: JSON.parse(room.parts),
  };
}

export function findRoom(db: Db, roomId: unknown): Row {
  const room = one(db, "SELECT * FROM rooms WHERE id = ? AND deleted = 0", id(roomId));
  if (!room) throw new Fail(404, "no such room");
  return room;
}

function equipment(value: unknown): string {
  if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) throw new Fail(400, "equipment must be an array of text");
  return JSON.stringify(value);
}

function rate(body: Row, now: Row): number {
  if ("hourlyRateCents" in body) return whole(body.hourlyRateCents, 0, "hourlyRateCents") / 100;
  const value = given(body, "hourlyRate", now.hourly_rate);
  if (typeof value !== "number" || !(value >= 0)) throw new Fail(400, "hourlyRate must be a number of 0 or more");
  return value;
}

function offset(value: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < -720 || value > 840) throw new Fail(400, "utcOffsetMinutes must be a whole number from -720 to 840");
  return value;
}

function pricing(value: unknown): string {
  if (value !== "hourly" && value !== "per_person") throw new Fail(400, "pricing is hourly or per_person");
  return value;
}

function fields(body: Row, now: Row): Row {
  return {
    name: text(given(body, "name", now.name), "name"),
    capacity: whole(given(body, "capacity", now.capacity), 1, "capacity"),
    hourly_rate: rate(body, now),
    min_minutes: wholeOrNull(given(body, "minMinutes", now.min_minutes), "minMinutes"),
    max_minutes: wholeOrNull(given(body, "maxMinutes", now.max_minutes), "maxMinutes"),
    buffer_minutes: whole(given(body, "bufferMinutes", now.buffer_minutes), 0, "bufferMinutes"),
    equipment: equipment(given(body, "equipment", JSON.parse(now.equipment))),
    shared: flag(given(body, "shared", now.shared === 1), "shared"),
    utc_offset: offset(given(body, "utcOffsetMinutes", now.utc_offset)),
    fee_percent: percent(given(body, "cancellationFeePercent", now.fee_percent), "cancellationFeePercent"),
    pricing: pricing(given(body, "pricing", now.pricing)),
  };
}

// The rooms a combined room is made of: two or more, each an existing room.
function parts(db: Db, value: unknown): string {
  if (value === undefined) return "[]";
  if (!Array.isArray(value) || value.length < 2) throw new Fail(400, "parts must be an array of two or more room ids");
  return JSON.stringify(value.map((part) => findRoom(db, part).id));
}

const COLUMNS = ["name", "capacity", "hourly_rate", "min_minutes", "max_minutes", "buffer_minutes", "equipment", "shared", "utc_offset", "fee_percent", "pricing"];

export function createRoom(db: Db, body: Row): Row {
  const f = fields(body, NEW_ROOM);
  const made = parts(db, body.parts);
  const roomId = run(db, `INSERT INTO rooms (${COLUMNS.join(", ")}, parts) VALUES (${COLUMNS.map(() => "?").join(", ")}, ?)`, ...COLUMNS.map((column) => f[column]), made);
  return findRoom(db, roomId);
}

export function updateRoom(db: Db, roomId: unknown, body: Row): Row {
  const f = fields(body, findRoom(db, roomId));
  run(db, `UPDATE rooms SET ${COLUMNS.map((column) => column + " = ?").join(", ")} WHERE id = ?`, ...COLUMNS.map((column) => f[column]), id(roomId));
  return findRoom(db, roomId);
}

// The rooms that are the same space as this one: its parts, and the combined rooms it is a part of.
function related(db: Db, room: Row): number[] {
  const own: number[] = JSON.parse(room.parts);
  const wholes = all(db, "SELECT id, parts FROM rooms WHERE deleted = 0").filter((other) => JSON.parse(other.parts).includes(room.id));
  return [...own, ...wholes.map((other) => other.id)];
}

export function deleteRoom(db: Db, roomId: unknown): void {
  const room = findRoom(db, roomId);
  if (one(db, `SELECT id FROM bookings WHERE room_id = ? AND status IN ${KEEPING}`, room.id)) throw new Fail(409, "the room still has bookings");
  if (related(db, room).length > JSON.parse(room.parts).length) throw new Fail(409, "the room is part of a combined room");
  run(db, "UPDATE rooms SET deleted = 1 WHERE id = ?", room.id);
}

export function listRooms(db: Db, wanted: string | undefined): Row[] {
  const items = wanted ? wanted.split(",").filter(Boolean) : [];
  return all(db, "SELECT * FROM rooms WHERE deleted = 0 ORDER BY id").filter((room) => {
    const has: string[] = JSON.parse(room.equipment);
    return items.every((item) => has.includes(item));
  });
}

export function setHours(db: Db, roomId: unknown, body: Row): Row {
  const room = findRoom(db, roomId);
  const opens = clock(body.open);
  const closes = clock(body.close);
  if (closes <= opens) throw new Fail(400, "close must be after open");
  run(db, "UPDATE rooms SET opens = ?, closes = ? WHERE id = ?", opens, closes, room.id);
  return { open: opens, close: closes };
}

export function clearHours(db: Db, roomId: unknown): void {
  run(db, "UPDATE rooms SET opens = NULL, closes = NULL WHERE id = ?", findRoom(db, roomId).id);
}

function withinLength(room: Row, slot: Slot): void {
  const length = (slot.end - slot.start) / 60000;
  if (room.min_minutes !== null && length < room.min_minutes) throw new Fail(400, "shorter than the room allows");
  if (room.max_minutes !== null && length > room.max_minutes) throw new Fail(400, "longer than the room allows");
}

// The instant the room's local day begins, for the local day that holds `instant`.
function localMidnight(room: Row, instant: number): number {
  const shift = room.utc_offset * 60000;
  return Math.floor((instant + shift) / DAY) * DAY - shift;
}

function dayWindow(room: Row, midnight: number): Span {
  if (room.opens === null) return [midnight, midnight + DAY];
  return [midnight + minutes(room.opens) * 60000, midnight + minutes(room.closes) * 60000];
}

function withinHours(room: Row, slot: Slot): void {
  if (room.opens === null) return;
  const [opens, closes] = dayWindow(room, localMidnight(room, slot.start));
  if (slot.start < opens || slot.end > closes) throw new Fail(400, "outside the room's opening hours");
}

// What a closure shuts, as instants: the room's whole local day, or the part of it between two clock times.
export function closureSpan(room: Row, date: string, from: string | null, to: string | null): Span {
  const midnight = Date.parse(date + "T00:00:00Z") - room.utc_offset * 60000;
  return from === null || to === null ? [midnight, midnight + DAY] : [midnight + minutes(from) * 60000, midnight + minutes(to) * 60000];
}

// When the room is shut: its own closures, and the holidays, which close every room for its whole local day.
function closedSpans(db: Db, room: Row, start: number, end: number): Span[] {
  const own = all(db, "SELECT * FROM closures WHERE room_id = ?", room.id).map((closure) => closureSpan(room, closure.date, closure.from_time, closure.to_time));
  const holidays = all(db, "SELECT date FROM holidays").map((holiday) => closureSpan(room, holiday.date, null, null));
  return [...own, ...holidays].filter(([from, to]) => start < to && end > from);
}

function taken(db: Db, roomIds: number[], start: number, end: number, ignore: number[] = []): Row[] {
  return all(db, `SELECT id, room_id, starts, ends, attendees FROM bookings WHERE status IN ${KEEPING} AND starts < ? AND ends > ? ORDER BY starts`, end, start)
    .filter((booking) => roomIds.includes(booking.room_id) && !ignore.includes(booking.id));
}

function people(bookings: Row[], moment: number): number {
  return bookings.filter((booking) => booking.starts <= moment && booking.ends > moment).reduce((sum, booking) => sum + booking.attendees, 0);
}

function clash(db: Db, room: Row, slot: Slot, ignore: number[]): void {
  if (taken(db, related(db, room), slot.start, slot.end, ignore).length) throw new Fail(409, "the same space is booked then under another room");
  if (room.shared === 1) {
    const others = taken(db, [room.id], slot.start, slot.end, ignore);
    const moments = [slot.start, ...others.map((other) => other.starts).filter((starts) => starts > slot.start)];
    const most = Math.max(...moments.map((moment) => people(others, moment)));
    if (most + slot.attendees > room.capacity) throw new Fail(409, "the room has no place left then");
    return;
  }
  const gap = room.buffer_minutes * 60000;
  if (taken(db, [room.id], slot.start - gap, slot.end + gap, ignore).length) throw new Fail(409, "the room is already booked then");
}

// The room a booking for this slot would go into, or the error that refuses it. `ignore` is the bookings being moved.
export function place(db: Db, slot: Slot, ignore: number[] = []): Row {
  if (!(slot.end > slot.start)) throw new Fail(400, "the end must be after the start");
  const room = findRoom(db, slot.roomId);
  if (slot.attendees > room.capacity) throw new Fail(400, "more attendees than the room holds");
  withinLength(room, slot);
  withinHours(room, slot);
  if (closedSpans(db, room, slot.start, slot.end).length) throw new Fail(409, "the room is closed then");
  clash(db, room, slot, ignore);
  return room;
}

export function fits(db: Db, slot: Slot): boolean {
  try {
    place(db, slot);
    return true;
  } catch (error) {
    if (error instanceof Fail) return false;
    throw error;
  }
}

function minus(free: Span[], spans: Span[]): Span[] {
  let left = free;
  for (const [from, to] of spans) {
    left = left.flatMap(([start, end]): Span[] => {
      if (to <= start || from >= end) return [[start, end]];
      const cut: Span[] = [[start, Math.max(start, from)], [Math.min(end, to), end]];
      return cut.filter(([a, b]) => b > a);
    });
  }
  return left;
}

// When the room itself has no place: every booking's time, or for a shared room the stretches where it is full.
function fullSpans(room: Row, bookings: Row[]): Span[] {
  if (room.shared !== 1) return bookings.map((booking): Span => [booking.starts, booking.ends]);
  const edges = [...new Set(bookings.flatMap((booking) => [booking.starts, booking.ends]))].sort((a, b) => a - b);
  const pairs = edges.slice(1).map((edge, index): Span => [edges[index], edge]);
  return pairs.filter(([from]) => people(bookings, from) >= room.capacity);
}

export function availability(db: Db, roomId: unknown, utcMidnight: number): Row[] {
  const room = findRoom(db, roomId);
  const [from, to] = dayWindow(room, utcMidnight - room.utc_offset * 60000);
  const others = taken(db, related(db, room), from, to).map((booking): Span => [booking.starts, booking.ends]);
  const shut = [...fullSpans(room, taken(db, [room.id], from, to)), ...others, ...closedSpans(db, room, from, to)];
  return minus([[from, to]], shut).map(([start, end]) => ({
    start: iso(start), end: iso(end), localStart: local(start, room.utc_offset), localEnd: local(end, room.utc_offset),
  }));
}
