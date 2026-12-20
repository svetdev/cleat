// Conformance fixture: known escapes and one function of known complexity.
export const a: any = 1;
// @ts-ignore
export const b = (a as any).c;
const d = a!.e;
/* eslint-disable */
it.skip("x", () => {});
const notAnEscape = "Company"; // "any" inside a word is not an escape

// An assertion through `unknown`, and `!` wherever it can follow a value: each a site.
export const forced = (a as unknown as string).length;
export const forcedToo = ((a as unknown) as string).length;
const list: number[] | undefined = [1];
const first = list[0]!;
const text = String(d!);
const head = (d! as number[])[0];
const rest = list!
class Box { value!: number }

// Decoys: `as` that renames or narrows, `!` that negates or compares, `any` that is a word or a call.
import { readFile as read } from "node:fs";
export * as paths from "node:path";
export const frozen = ["x", "y"] as const;
const narrowed = d as string;
const differs = d!==b && d !== a && !d;
const shout = "It works!";
const some = any(list);
const identity = <T,>(x: T) => x;
// take one, any of them: it works!
/* nothing to see here! */

export function branchy(n: number): number {
  if (n === 1) { return 1; }
  if (n === 2) { return 2; }
  if (n === 3) { return 3; }
  if (n === 4) { return 4; }
  return 0;
}
