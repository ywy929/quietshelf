import { batteryWord, every, signalWord, stateWord } from "./words";

test("signal strength reads as a word a shopkeeper can use", () => {
  expect(signalWord(-55)).toBe("strong");
  expect(signalWord(-60)).toBe("strong");
  expect(signalWord(-61)).toBe("good");
  expect(signalWord(-70)).toBe("good");
  expect(signalWord(-79)).toBe("weak");
  expect(signalWord(-85)).toBe("poor");
});

test("battery reads as when to act", () => {
  expect(batteryWord(95)).toBe("fine");
  expect(batteryWord(30)).toBe("fine");
  expect(batteryWord(29.9)).toBe("change soon");
  expect(batteryWord(10)).toBe("change soon");
  expect(batteryWord(9.9)).toBe("change now");
});

test("intervals read in minutes or hours, and zero means off or none", () => {
  expect(every(3600, "tick")).toBe("every 1 h");
  expect(every(5400, "tick")).toBe("every 90 min");
  expect(every(60, "tick")).toBe("every 1 min");
  expect(every(0, "tick")).toBe("off");
  expect(every(900, "cooldown")).toBe("15 min");
  expect(every(0, "cooldown")).toBe("none (demo)");
});

test("each state has its word", () => {
  expect(stateWord("stocked")).toBe("Stocked");
  expect(stateWord("partial")).toBe("Partly empty");
  expect(stateWord("empty")).toBe("Empty");
  expect(stateWord("error")).toBe("Could not judge");
  expect(stateWord("no-shelf")).toBe("no-shelf"); // a new state is shown as it comes (§7.8)
});
