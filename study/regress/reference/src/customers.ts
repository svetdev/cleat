// Customers: who may book, and what they have booked.
import { all, cents, Fail, flag, given, id, one, round2, run, text, wholeOrNull } from "./core.ts";
import type { Db, Row } from "./core.ts";

export function customerJson(customer: Row): Row {
  return { id: customer.id, name: customer.name, email: customer.email, maxActiveBookings: customer.max_active, active: customer.active === 1, vip: customer.vip === 1 };
}

export function findCustomer(db: Db, customerId: unknown): Row {
  const customer = one(db, "SELECT * FROM customers WHERE id = ? AND deleted = 0", id(customerId));
  if (!customer) throw new Fail(404, "no such customer");
  return customer;
}

function fields(db: Db, body: Row, now: Row): Row {
  const name = text(given(body, "name", now.name), "name");
  const email = given(body, "email", now.email);
  if (typeof email !== "string" || !email.includes("@")) throw new Fail(400, "email must contain an @");
  if (one(db, "SELECT id FROM customers WHERE email = ? AND deleted = 0 AND id != ?", email, now.id ?? 0)) throw new Fail(409, "that email is taken");
  const most = wholeOrNull(given(body, "maxActiveBookings", now.max_active ?? null), "maxActiveBookings");
  return { name, email, max_active: most, vip: flag(given(body, "vip", now.vip === 1), "vip") };
}

export function createCustomer(db: Db, body: Row): Row {
  const f = fields(db, body, {});
  return findCustomer(db, run(db, "INSERT INTO customers (name, email, max_active, vip) VALUES (?, ?, ?, ?)", f.name, f.email, f.max_active, f.vip));
}

export function updateCustomer(db: Db, customerId: unknown, body: Row): Row {
  const now = findCustomer(db, customerId);
  const f = fields(db, body, now);
  run(db, "UPDATE customers SET name = ?, email = ?, max_active = ?, vip = ? WHERE id = ?", f.name, f.email, f.max_active, f.vip, now.id);
  return findCustomer(db, now.id);
}

export function setActive(db: Db, customerId: unknown, active: number): Row {
  const customer = findCustomer(db, customerId);
  run(db, "UPDATE customers SET active = ? WHERE id = ?", active, customer.id);
  return findCustomer(db, customer.id);
}

// The customer, if they may take on another booking: 404 unknown, 403 not active, 409 at their limit.
export function mayBook(db: Db, customerId: unknown, counted = true): Row {
  const customer = findCustomer(db, customerId);
  if (customer.active !== 1) throw new Fail(403, "the customer is not active");
  const held = one(db, "SELECT COUNT(*) AS n FROM bookings WHERE customer_id = ? AND status = 'confirmed'", customer.id)?.n ?? 0;
  if (counted && customer.max_active !== null && held >= customer.max_active) throw new Fail(409, "the customer has as many bookings as they may");
  return customer;
}

export function summary(db: Db, customerId: unknown): Row {
  const customer = findCustomer(db, customerId);
  const rows = all(db, "SELECT status, price FROM bookings WHERE customer_id = ?", customer.id);
  const count = (status: string) => rows.filter((row) => row.status === status).length;
  const spent = rows.filter((row) => row.status === "confirmed").reduce((sum, row) => sum + row.price, 0);
  return { confirmed: count("confirmed"), cancelled: count("cancelled"), noShows: count("no_show"), held: count("held"), totalSpent: round2(spent), totalSpentCents: cents(spent) };
}

// The other customer's bookings and waiting-list entries pass to the kept one, and the other is removed.
export function merge(db: Db, keepId: unknown, body: Row): Row {
  const keep = findCustomer(db, keepId);
  const other = findCustomer(db, body.from);
  if (keep.id === other.id) throw new Fail(400, "a customer cannot be merged into itself");
  const held = (customer: Row) => one(db, "SELECT COUNT(*) AS n FROM bookings WHERE customer_id = ? AND status = 'confirmed'", customer.id)?.n ?? 0;
  if (keep.max_active !== null && held(keep) + held(other) > keep.max_active) throw new Fail(409, "more bookings than the kept customer may have");
  run(db, "UPDATE bookings SET customer_id = ? WHERE customer_id = ?", keep.id, other.id);
  run(db, "UPDATE waitlist SET customer_id = ? WHERE customer_id = ?", keep.id, other.id);
  run(db, "UPDATE customers SET deleted = 1 WHERE id = ?", other.id);
  return findCustomer(db, keep.id);
}
