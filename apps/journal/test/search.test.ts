import assert from "node:assert/strict";
import { test } from "node:test";
import { rankSymbols } from "../src/lib/search.ts";

const SYMBOLS = ["3IINFOLTD", "BIOCON", "IOC", "IOCL", "LT", "LTIM", "LTTS", "MINDTREE"].sort();

test("exact symbol ranks first, then prefixes, then by position and length", () => {
  assert.equal(rankSymbols(SYMBOLS, "IOC")[0], "IOC");
  assert.deepEqual(rankSymbols(SYMBOLS, "IOC"), ["IOC", "IOCL", "BIOCON"]);
  assert.deepEqual(rankSymbols(SYMBOLS, "LT"), ["LT", "LTIM", "LTTS", "3IINFOLTD"]);
  assert.deepEqual(rankSymbols(SYMBOLS, "TREE"), ["MINDTREE"]);
});

test("empty term lists the first entries; cap holds", () => {
  assert.deepEqual(rankSymbols(SYMBOLS, ""), SYMBOLS.slice(0, 8));
  assert.equal(rankSymbols(SYMBOLS, "I", 2).length, 2);
});
