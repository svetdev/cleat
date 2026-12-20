// The database, the error type and the small readers every part of the reference shares.
import { AsyncLocalStorage } from "node:async_hooks";
import { DatabaseSync } from "node:sqlite";

export type Db = DatabaseSync;
// deno-lint-ignore no-explicit-any
export type Row = Record<string, any>;

export const HOUR = 3600000;
export const DAY = 86400000;
// BLOCKING: the bookings that are business (coupon uses, reports). KEEPING: the ones that keep their room, which a held one does too.
export const BLOCKING = "('confirmed', 'checked_in')";
export const KEEPING = "('confirmed', 'checked_in', 'held')";
// Who is asking: the request's X-Actor, for the history.
export const actors = new AsyncLocalStorage<string | null>();

export class Fail extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const SCHEMA = `
CREATE TABLE IF NOT EXISTS rooms (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, capacity INTEGER NOT NULL,
  hourly_rate REAL NOT NULL DEFAULT 0, opens TEXT, closes TEXT, min_minutes INTEGER, max_minutes INTEGER,
  buffer_minutes INTEGER NOT NULL DEFAULT 0, equipment TEXT NOT NULL DEFAULT '[]', deleted INTEGER NOT NULL DEFAULT 0,
  shared INTEGER NOT NULL DEFAULT 0, utc_offset INTEGER NOT NULL DEFAULT 0, fee_percent REAL NOT NULL DEFAULT 0,
  pricing TEXT NOT NULL DEFAULT 'hourly', parts TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL,
  max_active INTEGER, active INTEGER NOT NULL DEFAULT 1, deleted INTEGER NOT NULL DEFAULT 0, vip INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bookings (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL, customer_id INTEGER NOT NULL,
  starts INTEGER NOT NULL, ends INTEGER NOT NULL, status TEXT NOT NULL, attendees INTEGER NOT NULL, price REAL NOT NULL,
  discount REAL NOT NULL, coupon TEXT, title TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', series_id INTEGER,
  from_waitlist INTEGER NOT NULL DEFAULT 0, idem_key TEXT, fee REAL NOT NULL DEFAULT 0, tax REAL NOT NULL DEFAULT 0, made INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY AUTOINCREMENT, booking_id INTEGER NOT NULL, amount REAL NOT NULL,
  at TEXT NOT NULL DEFAULT '', method TEXT NOT NULL DEFAULT 'card');
CREATE TABLE IF NOT EXISTS closures (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL, date TEXT NOT NULL, reason TEXT,
  from_time TEXT, to_time TEXT);
CREATE TABLE IF NOT EXISTS coupons (code TEXT PRIMARY KEY, percent_off REAL NOT NULL, max_uses INTEGER, per_customer INTEGER);
CREATE TABLE IF NOT EXISTS waitlist (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL, customer_id INTEGER NOT NULL,
  starts INTEGER NOT NULL, ends INTEGER NOT NULL, attendees INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT, booking_id INTEGER NOT NULL, action TEXT NOT NULL, at TEXT NOT NULL, actor TEXT);
CREATE TABLE IF NOT EXISTS series (id INTEGER PRIMARY KEY AUTOINCREMENT);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value REAL NOT NULL);
CREATE TABLE IF NOT EXISTS holidays (date TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS replays (route TEXT NOT NULL, key TEXT NOT NULL, answer TEXT NOT NULL, PRIMARY KEY (route, key));
`;

export function open(file: string): Db {
  const db = new DatabaseSync(file);
  db.exec(SCHEMA);
  return db;
}

type Value = string | number | null;

export function one(db: Db, sql: string, ...values: Value[]): Row | undefined {
  return db.prepare(sql).get(...values) as Row | undefined;
}

export function all(db: Db, sql: string, ...values: Value[]): Row[] {
  return db.prepare(sql).all(...values) as Row[];
}

export function run(db: Db, sql: string, ...values: Value[]): number {
  return Number(db.prepare(sql).run(...values).lastInsertRowid);
}

export function round2(amount: number): number {
  return Math.round(amount * 100) / 100;
}

export function cents(amount: number): number {
  return Math.round(amount * 100);
}

export function iso(instant: number): string {
  return new Date(instant).toISOString();
}

export function time(value: unknown): number {
  const instant = typeof value === "string" ? Date.parse(value) : NaN;
  if (Number.isNaN(instant)) throw new Fail(400, "a valid ISO time is required");
  return instant;
}

export function day(value: unknown): number {
  const shaped = typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  const instant = shaped ? Date.parse(value + "T00:00:00Z") : NaN;
  if (Number.isNaN(instant) || iso(instant).slice(0, 10) !== value) throw new Fail(400, "a date like 2031-03-04 is required");
  return instant;
}

// An id from a path or a body: a whole number, or the request is wrong. One that names nothing is the caller's 404.
export function id(value: unknown): number {
  const digits = typeof value === "string" && /^\d+$/.test(value);
  if (!digits && !(typeof value === "number" && Number.isInteger(value) && value >= 0)) throw new Fail(400, "an id must be a whole number");
  return Number(value);
}

// An id in a query, where one that is no number simply matches nothing.
export function filterId(value: unknown): number {
  const number = Number(value);
  return Number.isInteger(number) ? number : -1;
}

export function whole(value: unknown, least: number, what: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < least) throw new Fail(400, what + " must be a whole number of at least " + least);
  return value;
}

export function wholeOrNull(value: unknown, what: string): number | null {
  return value === null || value === undefined ? null : whole(value, 1, what);
}

export function text(value: unknown, what: string): string {
  if (typeof value !== "string" || value.trim() === "") throw new Fail(400, what + " must not be empty");
  return value;
}

export function given(body: Row, key: string, otherwise: unknown): unknown {
  return key in body ? body[key] : otherwise;
}

export function flag(value: unknown, what: string): number {
  if (typeof value !== "boolean") throw new Fail(400, what + " must be true or false");
  return value ? 1 : 0;
}

export function percent(value: unknown, what: string): number {
  if (typeof value !== "number" || !(value >= 0 && value <= 100)) throw new Fail(400, what + " must be a number from 0 to 100");
  return value;
}

export function clock(value: unknown): string {
  if (typeof value !== "string" || !/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) throw new Fail(400, "a time like 08:30 is required");
  return value;
}

export function minutes(clockTime: string): number {
  return Number(clockTime.slice(0, 2)) * 60 + Number(clockTime.slice(3));
}

// A list's limit or offset from the query: null when not given.
export function count(value: string | undefined, what: string): number | null {
  if (value === undefined) return null;
  if (!/^\d+$/.test(value)) throw new Fail(400, what + " must be a whole number of 0 or more");
  return Number(value);
}

export function setting(db: Db, name: "taxPercent" | "graceMinutes"): number {
  return one(db, "SELECT value FROM settings WHERE name = ?", name)?.value ?? 0;
}

export function taxPercent(db: Db): number {
  return setting(db, "taxPercent");
}

// An instant in a room's local time, with the room's offset written out: 2031-03-04T11:00:00+02:00.
export function local(instant: number, offsetMinutes: number): string {
  const size = Math.abs(offsetMinutes);
  const two = (n: number) => String(n).padStart(2, "0");
  return iso(instant + offsetMinutes * 60000).slice(0, 19) + (offsetMinutes < 0 ? "-" : "+") + two(Math.floor(size / 60)) + ":" + two(size % 60);
}
